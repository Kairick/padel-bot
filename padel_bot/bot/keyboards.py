from datetime import date, datetime, timedelta

from aiogram import F
from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.utils.magic_filter import MagicFilter

from padel_bot.bot.formatting import day_button_label, fmt_price, group_by_start
from padel_bot.bot.i18n import WEEKDAYS_SHORT, t
from padel_bot.domain import WHOLE_DAY, Lang, TimeRange
from padel_bot.reservio.models import CourtSlot, Venue
from padel_bot.reservio.service import Availability

BOOKING_WINDOW_DAYS = 7
NOOP = "noop"
DAYS = "days"

# Labels live in i18n under "range_<key>" and "range_btn_<key>".
RANGES: dict[str, TimeRange] = {
    "m": TimeRange(6, 13),
    "a": TimeRange(13, 17),
    "e": TimeRange(17, 30),
    "w": WHOLE_DAY,
}
DEFAULT_RANGE = "w"


class DayCb(CallbackData, prefix="d"):
    day: str  # YYYYMMDD
    rng: str
    refresh: bool = False


class SlotCb(CallbackData, prefix="s"):
    day: str
    rng: str
    v: int  # venue index
    hm: str  # HHMM of slot start


class FeedSlotCb(SlotCb, prefix="f"):
    """A slot button of a group feed message: the same slot view, counted apart in stats."""


class WatchDayCb(CallbackData, prefix="wh"):
    """Hour grid of a day: the first step of a subscription."""

    day: str
    rng: str  # range of the day screen, for the Back button


class WatchHourCb(CallbackData, prefix="wn"):
    day: str
    hour: int  # hour of the play day, 25 means 01:00


class WatchCb(CallbackData, prefix="wt"):
    """Subscription card: open it, toggle a field, delete, done."""

    sid: int
    action: str


WATCH = "watch"


def start_link(bot_username: str, data: CallbackData) -> str:
    """Link that opens the private chat on the screen of button `data`.

    For group messages: the screens behind it create booking orders or subscriptions, which
    must stay private. A /start parameter allows only [A-Za-z0-9_-], so ':' becomes '_'.
    """
    return f"https://t.me/{bot_username}?start={data.pack().replace(':', '_')}"


def is_start_link(cls: type[CallbackData]) -> MagicFilter:
    """Magic filter for a CommandObject whose /start parameter came from start_link(cls)."""
    return F.args.startswith(f"{cls.__prefix__}_")


def parse_start_link[T: CallbackData](args: str | None, cls: type[T]) -> T | None:
    """Callback data back from a /start parameter, or None if it is garbage.

    Like callback data, the parameter can be forged: the day still goes through parse_day.
    """
    if not args:
        return None
    try:
        return cls.unpack(args.replace("_", ":"))
    except TypeError, ValueError:
        return None


def normalize_range(rng: str) -> str:
    return rng if rng in RANGES else DEFAULT_RANGE


def encode_day(day: date) -> str:
    return f"{day:%Y%m%d}"


def decode_day(value: str) -> date:
    return datetime.strptime(value, "%Y%m%d").date()


def try_decode_day(value: str) -> date | None:
    try:
        return decode_day(value)
    except ValueError:
        return None


def parse_day(value: str, today: date) -> date | None:
    """Day from callback data, or None if it is malformed or outside the booking window.

    Callback data comes from the client and can be forged, so it is never trusted as is.
    """
    day = try_decode_day(value)
    if day is None:
        return None
    return day if today <= day < today + timedelta(days=BOOKING_WINDOW_DAYS) else None


def days_keyboard(today: date, lang: Lang, rng: str = DEFAULT_RANGE) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for i in range(BOOKING_WINDOW_DAYS):
        day = today + timedelta(days=i)
        kb.button(
            text=day_button_label(day, today, lang),
            callback_data=DayCb(day=encode_day(day), rng=rng),
        )
    kb.adjust(2, 3, 2)
    return kb.as_markup()


def day_keyboard(
    availability: Availability,
    venues: list[Venue],
    rng: str,
    lang: Lang,
    bot_username: str | None = None,
) -> InlineKeyboardMarkup:
    """Day view buttons; with `bot_username` (a group chat) slots and Watch lead to private."""
    day = encode_day(availability.day)

    def private_button(text: str, data: CallbackData) -> InlineKeyboardButton:
        if bot_username is None:
            return InlineKeyboardButton(text=text, callback_data=data.pack())
        return InlineKeyboardButton(text=text, url=start_link(bot_username, data))

    rows: list[list[InlineKeyboardButton]] = []

    rows.append(
        [
            InlineKeyboardButton(
                text=("✓ " if key == rng else "") + t(lang, f"range_btn_{key}"),
                callback_data=DayCb(day=day, rng=key).pack(),
            )
            for key in RANGES
        ]
    )

    by_venue = availability.by_venue()
    for idx, venue in enumerate(venues):
        groups = group_by_start(by_venue.get(venue.key, []))
        if not groups:
            continue
        rows.append([InlineKeyboardButton(text=f"— {venue.short_label} —", callback_data=NOOP)])
        buttons = [
            private_button(
                f"{start:%H:%M} ({len(items)})",
                SlotCb(day=day, rng=rng, v=idx, hm=f"{start:%H%M}"),
            )
            for start, items in groups
        ]
        # Telegram draws an arrow on URL buttons: in groups 4 per row cut the time on phones.
        per_row = 4 if bot_username is None else 3
        rows += [buttons[i : i + per_row] for i in range(0, len(buttons), per_row)]

    # Two rows: three labels don't fit one row on phones, or in groups next to the link arrow.
    rows.append([private_button(t(lang, "watch_btn"), WatchDayCb(day=day, rng=rng))])
    rows.append(
        [
            InlineKeyboardButton(text=t(lang, "other_day_btn"), callback_data=DAYS),
            InlineKeyboardButton(
                text=t(lang, "refresh_btn"),
                callback_data=DayCb(day=day, rng=rng, refresh=True).pack(),
            ),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def notification_keyboard(
    starts: list[tuple[Venue, date, datetime]],
    venues: list[Venue],
    today: date,
    lang: Lang,
    bot_username: str | None = None,
) -> InlineKeyboardMarkup:
    """One button per freed time, leading to the usual slot view with booking links.

    With `bot_username` (a group feed message) the buttons are links to the private chat.
    """
    kb = InlineKeyboardBuilder()
    for venue, play_day, start in starts:
        if parse_day(encode_day(play_day), today) is None:
            continue  # beyond the days the bot shows: the slot view would reject it
        text = f"{WEEKDAYS_SHORT[lang][play_day.weekday()]} {start:%H:%M} · {venue.name}"
        data = SlotCb(
            day=encode_day(play_day), rng=DEFAULT_RANGE, v=venues.index(venue), hm=f"{start:%H%M}"
        )
        if bot_username is None:
            kb.button(text=text, callback_data=data)
        else:
            kb.button(text=text, url=start_link(bot_username, FeedSlotCb(**data.model_dump())))
    kb.adjust(2)
    return kb.as_markup()


def slot_keyboard(
    links: list[tuple[CourtSlot, str]], day: date, rng: str, lang: Lang
) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for s, url in links:
        kb.button(text=f"{s.court.name} · {fmt_price({s.price})}", url=url)
    kb.adjust(2)
    kb.row(
        InlineKeyboardButton(
            text=t(lang, "back"), callback_data=DayCb(day=encode_day(day), rng=rng).pack()
        )
    )
    return kb.as_markup()
