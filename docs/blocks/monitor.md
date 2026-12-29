# Monitor

**Purpose:** Background loop that polls Reservio for all subscribed courts, decides which slots were freed, and notifies chats: users' subscriptions and the group feed.
**Code:** `padel_bot/monitoring/matcher.py`, `padel_bot/monitoring/poller.py`

## Interface
- `Poller(bot, client, venues, store, interval_seconds, render=...).run()` — endless loop, started as an asyncio task by `main.py`; `render` (a `NotificationRenderer`) turns freed times into text + keyboard.
- `Poller.run_cycle() -> CycleOutcome` — one cycle: cleanup, fetch, plan, write, notify.
- `plan_cycle(...) -> CyclePlan` — pure decision function (no I/O, no clock); `FLAP_TIME`. The plan types live in [subscriptions](subscriptions.md).
- Pure helpers: `quiet_seconds`, `next_delay`.

## Owns
- External effects: Telegram notification messages; Reservio read load (one request per service per cycle, 8-day lookahead).
- Persistent: nothing directly — writes through [subscriptions](subscriptions.md) (`apply_cycle`, `mark_notified`, `delete_chat`, `cleanup`).
- In-memory: the loop itself (failure counter); one instance only.

## Depends on
- [reservio-client](reservio-client.md) — `get_slots`, `ReservioError.retry_after`.
- [subscriptions](subscriptions.md) — subscriptions, known matches, poll state, writes.
- [watch-ui](watch-ui.md) — `notification_message`, injected by `main.py` as `render`; the monitor imports nothing from `bot`.
- [availability](availability.md) — `court_slot`, `dedupe`.
- Shared `padel_bot/domain.py` — `TZ`, `current_play_day`.
- Telegram Bot API — `send_message`.

## Config
- `MONITOR_ENABLED` — start the loop (default true; subscription UI stays either way).
- `MONITOR_INTERVAL_SECONDS` — cycle interval, ≥ 60 (default 600) + up to 60 s jitter.
- `GROUP_FEED_CHAT_ID`, `GROUP_FEED_VENUE` (default `grand_padel`), `GROUP_FEED_DAYS` (default 2) — the group feed, synced into the store by `main.py` at startup (`set_feeds`). `GROUP_FEED_THREAD_ID` — forum topic for feed messages, passed to `Poller(feed_threads=...)` and sent as `message_thread_id`; unset → General. `GROUP_FEED_EXTRA_CHATS` — more groups with the same club and days, `<chat>` or `<chat>_<topic>`, comma separated; `Settings.group_feeds` merges them all.

## Tests
- `tests/test_matcher.py` — freed-slot rule scenarios, group feed days; `tests/test_poller.py` — group feed message and separate snapshots, silent first cycle, resend after failed send, merge per chat, unreachable chat, Retry-After, night sleep, 20-time cap.

## Notes
- Quiet hours 23:50–07:50 Batumi; backoff doubles to 1 h when every service fails; honours 429 `Retry-After`.
- Group feed: a `Feed` matches every start of its club (snapshot over the whole window) but `notifies` only on its nearest play days; freed slots further ahead are remembered silently. Planned by a second `plan_cycle` call on the same responses and poll state, since its ids and matches live in their own tables. Its message has URL buttons (`t.me/<bot>?start=s_…`, username from `bot.me()`). Every feed slot change is logged (`log_feed_changes`: `free, sent` / `free, silent` / `busy` / `back`, or a baseline count) to trace a group post back to the cycles before it.
- "Freed" = seen busy before and inside the service's known horizon; slots that just entered the booking window and flaps < 30 min are not notified.
- A club is skipped for the cycle unless all its services answered.
- Notification is recorded only after a successful send; `TelegramForbiddenError` / "bot was blocked" deletes the chat's subscriptions.
- A crash outside a cycle ends the task; `main.serve` (`main.py:62`) then alerts admins and exits with code 1 so Fly restarts the machine (`on-failure`, 10 retries).
