from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from nudge import repeat
from nudge.parse import Repeat
from nudge.repeat import RepeatError

NY = ZoneInfo("America/New_York")
THU_OCT_1 = date(2026, 10, 1)  # Oct 2026: Tuesdays 6, 13, 20, 27; Fridays 2 ... 30


def rule(freq="weekly", **kw):
    base = dict(interval=1, weekdays=[], month_weeks=[], month_days=[], count=None, until=None)
    return repeat.from_model(Repeat(freq=freq, **{**base, **kw}))


def settled(r, day=THU_OCT_1, hour=19):
    """(first date, RRULE, words) for a timed event at `hour`."""
    r, first = repeat.settle(r, day)
    start = datetime(first.year, first.month, first.day, hour, tzinfo=NY)
    return first, repeat.rrule(r, start, all_day=False), repeat.describe(r, first)


# --- weekly


def test_weekly_with_no_days_named_takes_the_start_weekday():
    first, rr, words = settled(rule())
    assert first == THU_OCT_1
    assert rr == "RRULE:FREQ=WEEKLY;BYDAY=TH"  # explicit, so RRULE and words agree
    assert words == "Every Thursday"


def test_start_moves_to_the_first_matching_day():
    # Google counts the start as an occurrence even off-pattern: a Thursday
    # start for "every Wednesday" would add a stray Thursday.
    first, rr, words = settled(rule(weekdays=["WE"]))
    assert first == date(2026, 10, 7)
    assert rr == "RRULE:FREQ=WEEKLY;BYDAY=WE" and words == "Every Wednesday"


def test_several_days_in_calendar_order():
    first, rr, words = settled(rule(weekdays=["TH", "MO"]))
    assert first == THU_OCT_1
    assert rr == "RRULE:FREQ=WEEKLY;BYDAY=MO,TH"
    assert words == "Every Monday and Thursday"


def test_every_weekday():
    _, rr, words = settled(rule(weekdays=["MO", "TU", "WE", "TH", "FR"]))
    assert rr == "RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR" and words == "Every weekday"


def test_daily_on_weekdays_is_the_same_weekly_series():
    assert rule("daily", weekdays=["MO", "WE"]) == rule("weekly", weekdays=["MO", "WE"])


def test_every_other_and_every_n_weeks():
    assert settled(rule(interval=2, weekdays=["TU"]))[1:] == (
        "RRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=TU", "Every other Tuesday")
    assert settled(rule(interval=2, weekdays=["MO", "TH"]))[2] == "Every other week on Monday and Thursday"
    assert settled(rule(interval=3, weekdays=["MO", "WE", "FR"]))[2] == "Every 3 weeks on Mon, Wed, Fri"


# --- monthly


def test_nth_weekday_of_the_month():
    first, rr, words = settled(rule("monthly", weekdays=["TU"], month_weeks=[4, 2]))
    assert first == date(2026, 10, 13)  # the 2nd Tuesday, not Oct 6
    assert rr == "RRULE:FREQ=MONTHLY;BYDAY=2TU,4TU"
    assert words == "Monthly on the 2nd and 4th Tuesday"


def test_last_weekday_in_a_five_and_a_four_week_month():
    r = rule("monthly", weekdays=["FR"], month_weeks=[-1])
    first, rr, words = settled(r)
    assert first == date(2026, 10, 30) and rr == "RRULE:FREQ=MONTHLY;BYDAY=-1FR"
    assert words == "Monthly on the last Friday"
    assert repeat.settle(r, date(2026, 11, 1))[1] == date(2026, 11, 27)  # also the 4th


def test_days_of_the_month():
    first, rr, words = settled(rule("monthly", month_days=[15, 1]), day=date(2026, 10, 2))
    assert first == date(2026, 10, 15)
    assert rr == "RRULE:FREQ=MONTHLY;BYMONTHDAY=1,15" and words == "Monthly on the 1st and 15th"


def test_last_day_of_the_month():
    r = rule("monthly", month_days=[-1])
    first, rr, words = settled(r, day=date(2027, 2, 3))
    assert first == date(2027, 2, 28)
    assert rr == "RRULE:FREQ=MONTHLY;BYMONTHDAY=-1" and words == "Monthly on the last day"


def test_monthly_on_the_start_date():
    first, rr, words = settled(rule("monthly", interval=2), day=date(2026, 10, 15))
    assert first == date(2026, 10, 15)
    assert rr == "RRULE:FREQ=MONTHLY;INTERVAL=2" and words == "Every other month on the 15th"


# --- daily, yearly, and how it ends


def test_daily_and_yearly():
    assert settled(rule("daily"))[1:] == ("RRULE:FREQ=DAILY", "Every day")
    assert settled(rule("daily", interval=3))[2] == "Every 3 days"
    assert settled(rule("yearly"), day=date(2027, 3, 3))[1:] == ("RRULE:FREQ=YEARLY", "Every year on Mar 3")


def test_count():
    _, rr, words = settled(rule(weekdays=["TH"], count=10))
    assert rr == "RRULE:FREQ=WEEKLY;BYDAY=TH;COUNT=10" and words == "Every Thursday · 10 times"


def test_until_is_the_end_of_that_local_day_in_utc():
    # RFC 5545: a zoned start needs a UTC UNTIL. 11:59:59 PM EDT on Jun 30.
    _, rr, words = settled(rule(weekdays=["TH"], until="2027-06-30"))
    assert rr == "RRULE:FREQ=WEEKLY;BYDAY=TH;UNTIL=20270701T035959Z"
    assert words == "Every Thursday · until Jun 30, 2027"
    # ... and EST in winter
    assert settled(rule(weekdays=["TH"], until="2026-12-31"))[1].endswith("UNTIL=20270101T045959Z")
    assert settled(rule(weekdays=["TH"], until="2026-12-31"))[2] == "Every Thursday · until Dec 31"


def test_until_on_an_all_day_event_is_a_date():
    r, first = repeat.settle(rule(weekdays=["WE"], until="2027-06-30"), THU_OCT_1)
    start = datetime(first.year, first.month, first.day, tzinfo=NY)
    assert repeat.rrule(r, start, all_day=True) == "RRULE:FREQ=WEEKLY;BYDAY=WE;UNTIL=20270630"


def test_count_wins_over_until():
    assert rule(count=6, until="2027-01-01").until is None


# --- refused rather than approximated


@pytest.mark.parametrize("kw", [
    dict(freq="weekly", month_days=[1]),
    dict(freq="monthly", weekdays=["TU"]),  # which Tuesday?
    dict(freq="monthly", month_weeks=[2]),  # 2nd what?
    dict(freq="monthly", weekdays=["TU"], month_weeks=[2], month_days=[1]),
    dict(freq="yearly", weekdays=["TH"], month_weeks=[4]),
    dict(freq="daily", interval=2, weekdays=["MO"]),
    dict(freq="monthly", weekdays=["TU"], month_weeks=[6]),
    dict(freq="monthly", month_days=[32]),
    dict(freq="weekly", interval=-1),
    dict(freq="weekly", count=0),
    dict(freq="weekly", until="sometime"),
])
def test_contradictory_or_inexpressible_patterns_are_refused(kw):
    with pytest.raises(RepeatError):
        rule(**kw)


def test_until_before_the_first_occurrence_is_refused():
    with pytest.raises(RepeatError, match="ends before it starts"):
        repeat.settle(rule(weekdays=["WE"], until="2026-10-06"), THU_OCT_1)


def test_ordinals():
    assert [repeat.ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22, 23, 31, -1)] == [
        "1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "23rd", "31st", "last"]
