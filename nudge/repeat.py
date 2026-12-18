"""Recurring events: check the model's pattern, write the RRULE, say it in words.

The model fills in `parse.Repeat`; nothing here trusts it. A pattern the
fields can't express, or one that contradicts itself, is refused rather than
approximated: a wrong series repeats its mistake every week, while a refusal
costs one more message.

The preview's description is built from the same Rule that becomes the RRULE,
never from the model's own words, so what you confirm is what gets written.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, timezone

DAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")  # index = date.weekday()
NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
SHORT = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
FREQS = {"daily": "DAILY", "weekly": "WEEKLY", "monthly": "MONTHLY", "yearly": "YEARLY"}
WEEKS = (1, 2, 3, 4, 5, -1)  # "1st".."5th" and "last" of a weekday in its month
LOOKAHEAD = 400  # days searched for the first occurrence; covers any monthly rule


class RepeatError(ValueError):
    """The pattern can't be written as one rule, or contradicts itself."""


@dataclass(frozen=True)
class Rule:
    freq: str  # daily | weekly | monthly | yearly
    interval: int = 1
    weekdays: tuple[int, ...] = ()  # 0 = Monday
    month_weeks: tuple[int, ...] = ()  # monthly by weekday: 1-5, -1 = last
    month_days: tuple[int, ...] = ()  # monthly by date: 1-31, -1 = last day
    count: int | None = None
    until: date | None = None


def _ordered(values, allowed) -> tuple[int, ...]:
    """Deduplicated, in calendar order with -1 (last) at the end."""
    values = set(values)
    if not values <= set(allowed):
        raise RepeatError(f"can't repeat on {sorted(values - set(allowed))}")
    return tuple(sorted(values, key=lambda v: (v < 0, v)))


def from_model(r) -> Rule:
    """Validate a `parse.Repeat`. Raises RepeatError."""
    freq = r.freq
    if freq not in FREQS:
        raise RepeatError(f"unknown repeat {freq!r}")
    interval = r.interval or 1
    if not 1 <= interval <= 99:
        raise RepeatError(f"can't repeat every {interval}")
    try:
        weekdays = tuple(sorted({DAYS.index(d) for d in r.weekdays}))
    except ValueError:
        raise RepeatError(f"unknown weekday in {r.weekdays}") from None
    weeks = _ordered(r.month_weeks, WEEKS)
    days = _ordered(r.month_days, (*range(1, 32), -1))

    if freq == "daily" and weekdays and interval == 1:
        freq = "weekly"  # "every weekday": the same series, said the usual way
    if freq == "weekly":
        if weeks or days:
            raise RepeatError("a weekly repeat can't also be tied to dates in the month")
    elif freq == "monthly":
        if days and (weeks or weekdays):
            raise RepeatError("a monthly repeat is by date or by weekday, not both")
        if bool(weeks) != bool(weekdays):
            raise RepeatError("a monthly repeat by weekday needs the day and which one, as in 2nd Tuesday")
    elif weekdays or weeks or days:
        raise RepeatError(f"a {freq} repeat can't be limited to particular days")

    count = r.count
    if count is not None and count < 1:
        raise RepeatError(f"can't repeat {count} times")
    until = None
    if r.until and count is None:  # both is a contradiction RFC 5545 forbids; the count is the stated number
        try:
            until = date.fromisoformat(r.until)
        except ValueError:
            raise RepeatError(f"bad end date for the repeat: {r.until}") from None
    return Rule(freq, interval, weekdays, weeks, days, count, until)


def _weeks_of(day: date) -> set[int]:
    """Which of 1st-5th, and whether last (-1), this weekday is in its month."""
    last = calendar.monthrange(day.year, day.month)[1]
    return {(day.day - 1) // 7 + 1} | ({-1} if day.day + 7 > last else set())


def matches(rule: Rule, day: date) -> bool:
    if rule.month_weeks:
        return day.weekday() in rule.weekdays and bool(_weeks_of(day) & set(rule.month_weeks))
    if rule.weekdays:
        return day.weekday() in rule.weekdays
    if rule.month_days:
        last = calendar.monthrange(day.year, day.month)[1]
        return day.day in rule.month_days or (-1 in rule.month_days and day.day == last)
    return True  # daily, yearly, or monthly on the start's own date


def settle(rule: Rule, day: date) -> tuple[Rule, date]:
    """The first occurrence on or after `day`, and the rule spelled out in full.

    Google counts the start as an occurrence even when it doesn't fit the
    rule, so a Monday start for "every Wednesday" would add a stray Monday.
    A weekly rule with no days named gets the start's own weekday, so the
    RRULE and the description say the same thing.
    """
    for i in range(LOOKAHEAD):
        first = day + timedelta(days=i)
        if matches(rule, first):
            break
    else:
        raise RepeatError("couldn't find a first date for that repeat")
    if rule.freq == "weekly" and not rule.weekdays:
        rule = replace(rule, weekdays=(first.weekday(),))
    if rule.until and rule.until < first:
        raise RepeatError("the repeat ends before it starts")
    return rule, first


def rrule(rule: Rule, start: datetime, all_day: bool) -> str:
    """The RRULE line for Google's `recurrence` field. `start` is aware."""
    parts = [f"FREQ={FREQS[rule.freq]}"]
    if rule.interval > 1:
        parts.append(f"INTERVAL={rule.interval}")
    if rule.month_weeks:
        parts.append("BYDAY=" + ",".join(f"{w}{DAYS[d]}" for w in rule.month_weeks for d in rule.weekdays))
    elif rule.weekdays:
        parts.append("BYDAY=" + ",".join(DAYS[d] for d in rule.weekdays))
    if rule.month_days:
        parts.append("BYMONTHDAY=" + ",".join(map(str, rule.month_days)))
    if rule.count:
        parts.append(f"COUNT={rule.count}")
    elif rule.until:
        if all_day:
            parts.append(f"UNTIL={rule.until:%Y%m%d}")
        else:
            # A zoned start needs a UTC UNTIL (RFC 5545). The end of the local
            # day, so an occurrence on the until date itself is kept.
            last = datetime.combine(rule.until, time(23, 59, 59), tzinfo=start.tzinfo)
            parts.append(f"UNTIL={last.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}")
    return "RRULE:" + ";".join(parts)


# --- in words, for the preview


def ordinal(n: int) -> str:
    if n == -1:
        return "last"
    suffix = "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _days(weekdays: tuple[int, ...]) -> str:
    return _and([NAMES[d] for d in weekdays]) if len(weekdays) <= 2 else ", ".join(SHORT[d] for d in weekdays)


def _every(n: int, unit: str) -> str:
    return f"Every {unit}" if n == 1 else f"Every other {unit}" if n == 2 else f"Every {n} {unit}s"


def describe(rule: Rule, start: date) -> str:
    """'Every Wednesday', 'Monthly on the 2nd and 4th Tuesday · until Jun 30', ..."""
    n = rule.interval
    if rule.freq == "daily":
        text = _every(n, "day")
    elif rule.freq == "weekly":
        if rule.weekdays == (0, 1, 2, 3, 4) and n == 1:
            text = "Every weekday"
        elif n == 1:
            text = f"Every {_days(rule.weekdays)}"
        elif len(rule.weekdays) == 1 and n == 2:
            text = f"Every other {NAMES[rule.weekdays[0]]}"
        else:
            text = f"{_every(n, 'week')} on {_days(rule.weekdays)}"
    elif rule.freq == "monthly":
        if rule.month_weeks:
            on = f"the {_and([ordinal(w) for w in rule.month_weeks])} {_days(rule.weekdays)}"
        elif rule.month_days:
            on = "the " + _and([ordinal(d) if d > 0 else "last day" for d in rule.month_days])
        else:
            on = f"the {ordinal(start.day)}"
        text = f"{'Monthly' if n == 1 else _every(n, 'month')} on {on}"
    else:
        text = f"{_every(n, 'year')} on {start:%b} {start.day}"

    if rule.count:
        text += f" · {rule.count} times"
    elif rule.until:
        text += f" · until {rule.until:%b} {rule.until.day}"
        if rule.until.year != start.year:
            text += f", {rule.until.year}"
    return text
