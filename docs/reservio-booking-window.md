# Окно бронирования Reservio — можно ли обойти через API

Исследование от 2026-11-16. Коротко: **нет, нельзя.** Ограничение «нельзя бронировать
дальше, чем на неделю» — это серверное правило Reservio, а не ограничение интерфейса.

## Вопрос

UI Reservio не даёт забронировать корт дальше, чем на 7 дней вперёд. Проверяли две гипотезы:

1. Можно ли получить **слоты** на более поздний срок через API?
2. Можно ли **забронировать**, минуя интерфейс, на день, который для всех ещё не открыт?

## Результат

| Путь | Результат |
|---|---|
| Получить слоты за окном (`booking-slots`) | ❌ API отдаёт 0 за пределами +7 дней |
| `ignoreBookingBoundaries=1` в запросе слотов | ❌ ничего не меняет (видимо, работает только с авторизацией бизнеса) |
| Создать черновик + `setTime` на дату за окном | ⚠️ проходит, но ничего не значит |
| `placeOrder` на дату за окном | ❌ слот → `TIME_NOT_AVAILABLE`, заказ не финализируется |

**Вывод:** окно валидируется на сервере дважды — в выдаче слотов и повторно на шаге
`placeOrder`. Обойти нельзя.

## Как устроено бронирование Reservio (booking-front)

Эндпоинт GraphQL: `https://<subdomain>.reservio.com/api/graphql/booking-front`
(интроспекция отключена; имена операций вытащены из JS-бандла booking-page, формы
input'ов — через ошибки валидации GraphQL).

Полная цепочка оформления заказа:

```
GET /booking?step=2&serviceId=..&resourceId=..   → редирект с orderId (черновик)
setTimeToAppointmentOrderItem                     → время
setClientToOrderItem                              → клиент (на кого бронь)
setShopperToOrder                                 → покупатель
placeOrder                                        → размещение заказа
payOrderAtVenue | payOrderAdyenOnline(Hosted)     → оплата (финализация)
```

Все 13 мутаций заказа: `SetTimeToAppointmentOrderItem`, `SetResourceToAppointmentOrderItem`,
`SetServiceToAppointmentOrderItem`, `SetServiceAndResourceToAppointmentOrderItem`,
`SetServiceAndAnyResourceAvailableToAppointmentOrderItem`,
`SetAnyResourceAvailableToAppointmentOrderItem`, `SetEventToEventOrderItem`,
`SetPassToPassOrderItem`, `SetVoucherToVoucherOrderItem`, `SetClientToOrderItem`,
`SetShopperToOrder`, `SetShopperToOrderAndClientToOrderItem`, `SetNoteToOrderItem`,
`SetAnswerToCustomQuestionToOrderItem`, `SetAssignedPassToOrderItem`,
`RemoveAssignedPassFromOrderItem`, `SetClientToOrderItem`, `PlaceOrder`,
`PayOrderAtVenue`, `PayOrderAdyenOnline`, `PayOrderAdyenOnlineHosted`,
`SubmitAdditionalPaymentDetails`, `SignUpUser`, `ConnectUserToClient`.

### Обязательные поля (через ошибки валидации)

- `ClientInput` / `ShopperInput`: `firstName`, `lastName`, `email`, `phone` — все `String!`.
- `ClientInput` также: `businessConsent: ConsentInput!` (можно `{}`).
- `ShopperInput` также: `shouldSignUp: Boolean!`, `reservioConsent: ConsentInput!` (можно `{}`).
- `PlaceOrderInput` / `PayOrderAtVenueInput`: `businessId`, `orderId` (`ID!`).
- `ConsentInput` — все поля опциональны (пустой объект принимается).

## Ключевые наблюдения

1. **`setTime` не валидирует доступность вообще** — принимает любое время: ночь, когда
   клуб закрыт; кривые минуты (`:17`); даже прошедшую дату. Поэтому «ОК» при создании
   черновика ничего не доказывает про бронируемость.

2. **Валидация окна — на `placeOrder`.** Для даты за окном `placeOrder` формально
   проходит, но:
   ```
   order.state = WAITING_FOR_SHOPPERS_REVIEW   (застревает, не подтверждён)
   item.state  = UNAVAILABLE
   item.unavailabilityReason = TIME_NOT_AVAILABLE
   payOrderAtVenue → InvalidOrderStateTransitionException  (оплата невозможна)
   ```
   До `placeOrder` (сразу после `setTime`) item у дат в окне и за окном одинаков:
   `state = INITIATED`, без причины недоступности. Разница появляется только на
   размещении — то есть именно там отрабатывает правило окна.

3. **Отмены в публичном booking-front API нет.** Среди всех мутаций единственное
   «удаление» — `RemoveAssignedPassFromOrderItem` (убрать абонемент из черновика).
   `reservationsCancelAllowed` — это флаг из настроек бизнеса (показывать ли клиенту
   текст об отмене), а не операция. Отмена живёт на другой поверхности: личный кабинет
   клиента / ссылка из письма-подтверждения / админка клуба.

4. **Оплата на месте возможна** (`payOrderAtVenue`, без карты) — но только из валидного
   состояния заказа, которого для даты за окном не достичь.

## Что это значит на практике

- Обойти окно бронирования нельзя ни выдачей слотов, ни прямым размещением заказа.
- Единственный технический способ «успеть раньше всех» — **ловить момент открытия окна**:
  бронировать ровно тогда, когда нужная дата входит в горизонт +7. Это автоматизируемо
  через ту же цепочку (`create_checkout_url` в `padel_bot/reservio/client.py` +
  `placeOrder`/`payOrderAtVenue`).
- Альтернатива — договариваться с клубом напрямую.

## Воспроизведение

Пробные скрипты писались разово в scratchpad (в репозиторий не коммитились).
Схема проверки: брать `business_id`/`service_id` из `venues.yaml`, `resource_id` — из
любого слота в окне (`booking-slots`), затем прогонять цепочку выше с датой `+8` и
читать `item.state` / `unavailabilityReason` после `placeOrder`. См. также
`scripts/show_slots.py` для быстрой проверки выдачи слотов.
