"""Turn a Telegram message into a proposed calendar event.

One Claude call per message, with structured outputs so the reply has to match
`ParsedEvent`. Nothing here touches Google Calendar: the caller shows the
result for confirmation first (nudge.create).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from . import repeat
from .config import ClaudeConfig, CreateConfig

log = logging.getLogger("nudge")

MAX_TOKENS = 2000
# Telegram's own limit, so a message is never cut: pasted booking
# confirmations run long, and a cut can drop the date.
MAX_MESSAGE_CHARS = 4096
# An all-day event starts at midnight, so a popup counts back from there: the
# timed default of 10 minutes would ping at 11:50 PM the night before. This is
# 9 AM the day before, Google's own default for all-day events.
ALL_DAY_REMINDER_MINUTES = 900


class ParseError(RuntimeError):
    """The model couldn't be reached, or answered with something unusable."""


Weekday = Literal["MO", "TU", "WE", "TH", "FR", "SA", "SU"]


class Repeat(BaseModel):
    """How an event repeats; checked and turned into an RRULE by nudge.repeat."""

    freq: Literal["daily", "weekly", "monthly", "yearly"]
    interval: int  # 1 = every, 2 = every other
    weekdays: list[Weekday]  # weekly: the days; monthly: the day in "2nd Tuesday"
    month_weeks: list[int]  # monthly by weekday: 1-5, -1 = last
    month_days: list[int]  # monthly by date, when several or the last (-1)
    count: Optional[int]  # occurrences, only when stated
    until: Optional[str]  # YYYY-MM-DD, last date it may happen, only when stated


class ParsedEvent(BaseModel):
    """What the model must return."""

    understood: bool
    problem: Optional[str]  # why not, when understood is false
    title: Optional[str]
    date: Optional[str]  # YYYY-MM-DD
    time: Optional[str]  # HH:MM 24-hour; null means all-day
    duration_minutes: Optional[int]
    reminder_minutes: Optional[int]
    calendar: Optional[Literal["family", "personal"]]
    end_date: Optional[str]  # YYYY-MM-DD, last day of a multi-day all-day event
    location: Optional[str]
    repeat: Optional[Repeat]
    note: Optional[str]  # anything it assumed


SYSTEM = """You turn short messages into calendar events for a home calendar.

Now: {now}. Time zone: {tz}.

Rules:
- date: YYYY-MM-DD. time: HH:MM 24-hour, or null for an all-day event.
- Resolve relative dates against "now". A bare weekday means the next one of
  those, never one in the past. "tonight" is today. For a repeating event,
  date is the first occurrence on or after today.
- duration_minutes: only when stated or implied by a range; otherwise null.
  A timed event that runs past midnight or over several days uses this too.
- end_date: the last day, inclusive, of an all-day event spanning several days
  ("beach Dec 26-30" -> 2026-12-30); otherwise null.
- reminder_minutes: minutes before the start, only when the message asks for a
  reminder lead time; otherwise null. An all-day event starts at midnight, so
  "the day before at 5pm" is 420.
- location: where the event happens, when the message gives a place or
  address ("at the library on Main St"); otherwise null.
- repeat: only when the message says the event repeats ("every", "each",
  "weekly", "on Tuesdays", "recurring"); otherwise null.
  - freq and interval: "every other week" is weekly with interval 2. interval
    is 1 unless the message says otherwise.
  - weekdays: weekly, the days it falls on ("Mondays and Thursdays" -> MO, TH;
    "every weekday" -> MO TU WE TH FR). Monthly by weekday, that weekday.
  - month_weeks: monthly by weekday only, which ones: 1-5, or -1 for the last
    ("2nd and 4th Tuesday" -> [2, 4], weekdays [TU]). Otherwise empty.
  - month_days: monthly by date, only for several dates or the last day ("the
    1st and 15th" -> [1, 15]; "last day of the month" -> [-1]). For one date
    ("the 15th of every month") leave it empty: date carries the day.
  - count: how many times, only if stated ("10 sessions"). until: the last
    date it may happen, only if stated ("until June" -> the last day of June).
    With neither, it repeats with no end.
  - If the pattern doesn't fit these fields, set understood=false and say why
    in problem. Never fall back to a single event or a near-miss series.
- calendar: "family" unless the message says it is personal, private, or just
  for the sender.
- title: the sender's own words, minus the date, time, reminder, repeat
  and location phrases.
  Keep their verbs and nouns as typed ("Schedule X", "Call Y", "Book Z"):
  never reword, shorten, or reinterpret what kind of thing it is. Capitalize
  the first word and any proper nouns, and fix obvious misspellings and
  typos ("dentst" -> "dentist", "teh" -> "the"). Leave names, places and
  words you aren't sure about as typed; leave the rest as written. Don't
  mention these fixes in the note.
- If there is no clear event, or no date can be worked out, set
  understood=false and say why in problem.
- note: anything you assumed or dropped, in a few words; otherwise null."""


@dataclass(frozen=True)
class Proposal:
    """A parsed event, resolved into real datetimes."""

    title: str
    start: datetime  # aware; local midnight for all-day
    end: datetime
    all_day: bool
    calendar_id: str
    reminder_minutes: int
    note: str | None = None
    location: str | None = None
    rrule: str | None = None  # "RRULE:FREQ=WEEKLY;BYDAY=WE", written to Google as is
    repeats: str | None = None  # the same rule in words, for the preview


def client(cfg: ClaudeConfig):
    import anthropic  # imported lazily: the service runs without it configured

    headers = {"anthropic-workspace-id": cfg.workspace_id} if cfg.workspace_id else None
    return anthropic.Anthropic(api_key=cfg.api_key, default_headers=headers)


def ask(cfg: ClaudeConfig, text: str, now: datetime, tz: ZoneInfo, api=None) -> ParsedEvent:
    """One model call. Raises ParseError if the API can't be used."""
    import anthropic

    api = api or client(cfg)
    system = SYSTEM.format(now=now.astimezone(tz).strftime("%A %Y-%m-%d %H:%M"), tz=tz.key)
    try:
        response = api.messages.parse(
            model=cfg.model,
            max_tokens=MAX_TOKENS,
            system=system,
            messages=[{"role": "user", "content": text[:MAX_MESSAGE_CHARS]}],
            output_format=ParsedEvent,
        )
    except anthropic.APIError as e:
        raise ParseError(str(e)) from None
    if response.parsed_output is None:
        raise ParseError("no structured output in the reply")
    log.info("parsed %r (in=%d out=%d)", text[:40], response.usage.input_tokens, response.usage.output_tokens)
    return response.parsed_output


def to_proposal(parsed: ParsedEvent, create: CreateConfig, tz: ZoneInfo) -> Proposal:
    """Resolve a ParsedEvent into datetimes and a calendar id.

    Raises ParseError when the model's fields don't make a usable event.
    """
    if not parsed.understood or not parsed.title or not parsed.date:
        raise ParseError(parsed.problem or "I couldn't find an event in that")
    try:
        day = date.fromisoformat(parsed.date)
        clock = time.fromisoformat(parsed.time) if parsed.time else None
    except ValueError:
        raise ParseError(f"bad date or time from the model: {parsed.date} {parsed.time}") from None

    all_day = clock is None
    span = timedelta(days=1)  # all-day: Google's end date is exclusive
    if all_day and parsed.end_date:
        try:
            last = date.fromisoformat(parsed.end_date)
        except ValueError:
            raise ParseError(f"bad end date from the model: {parsed.end_date}") from None
        if last < day:
            raise ParseError("the event ends before it starts")
        span = last - day + timedelta(days=1)

    rule = None
    if parsed.repeat:
        try:
            rule, day = repeat.settle(repeat.from_model(parsed.repeat), day)
        except repeat.RepeatError as e:
            raise ParseError(str(e)) from None

    start = datetime.combine(day, clock or time(), tzinfo=tz)
    if all_day:
        end = datetime.combine(day + span, time(), tzinfo=tz)
    else:
        end = start + timedelta(minutes=parsed.duration_minutes or int(create.duration.total_seconds() // 60))

    calendar_id = create.alt_calendar if parsed.calendar == "personal" else create.default_calendar
    if not calendar_id:
        raise ParseError("no calendar configured for new events")

    reminder = parsed.reminder_minutes
    if reminder is None:
        reminder = ALL_DAY_REMINDER_MINUTES if all_day else create.reminder_minutes
    return Proposal(
        title=parsed.title,
        start=start,
        end=end,
        all_day=all_day,
        calendar_id=calendar_id,
        reminder_minutes=max(0, min(reminder, 40320)),  # GCal's 4-week ceiling
        note=parsed.note,
        location=(parsed.location or "").strip() or None,
        rrule=repeat.rrule(rule, start, all_day) if rule else None,
        repeats=repeat.describe(rule, day) if rule else None,
    )
