from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from nudge import snooze
from nudge.engine import process_due
from nudge.format import Message
from nudge.notifiers import telegram
from nudge.notifiers.telegram import TelegramBot
from nudge.store import Store
from nudge.triggers import Trigger

NY = ZoneInfo("America/New_York")
NOW = datetime(2026, 9, 22, 19, 50, tzinfo=timezone.utc)  # 3:50 PM ET
CHAT = 42


@pytest.fixture
def api(monkeypatch):
    """Fake Telegram Bot API: records every call."""
    calls = []

    def fake_call(token, method, params=None, timeout=10):
        calls.append((method, params or {}))
        return {"message_id": 1} if method == "sendMessage" else True

    monkeypatch.setattr(telegram, "call", fake_call)
    monkeypatch.setattr(snooze, "call", fake_call)
    return calls


def sent_reminder(store, api, title="Dentist", now=NOW, all_day_start=None):
    """Run a due trigger through the engine; return (trigger, ref)."""
    if all_day_start:
        t = Trigger("cal", "e1", title, all_day_start, True, 0, now)
    else:
        t = Trigger("cal", "e1", title, now + timedelta(minutes=10), False, 10, now)
    process_due([t], store, [TelegramBot("1:x", CHAT)], now, NY, timedelta(minutes=15))
    send = [p for m, p in api if m == "sendMessage"][-1]
    ref = int(send["reply_markup"]["inline_keyboard"][0][0]["callback_data"].split(":")[1])
    return t, ref


def tap(store, action, ref, now=NOW, chat=CHAT):
    cq = {"id": "cq1", "data": f"{action}:{ref}", "message": {"message_id": 1, "chat": {"id": chat}}}
    snooze.handle_callback(TelegramBot("1:x", CHAT), _runtime(store), cq, now)


def test_reminder_gets_four_buttons_in_one_row(api):
    store = Store(":memory:")
    _, ref = sent_reminder(store, api)
    rows = [p for m, p in api if m == "sendMessage"][0]["reply_markup"]["inline_keyboard"]
    assert len(rows) == 1
    assert [b["text"] for b in rows[0]] == ["💤 1 hour", "💤 1 day", "💤 1 week", "✅ Done"]
    assert [b["callback_data"] for b in rows[0]] == [f"snooze60:{ref}", f"snooze1d:{ref}", f"snooze1w:{ref}", f"done:{ref}"]


def test_snooze_edits_message_and_refires_later(api):
    store = Store(":memory:")
    _, ref = sent_reminder(store, api)
    api.clear()
    tap(store, "snooze60", ref)
    assert api[0] == ("answerCallbackQuery", {"callback_query_id": "cq1", "text": "Snoozed until 4:50 PM"})
    method, edit = api[1]
    assert method == "editMessageText" and "reply_markup" not in edit  # buttons removed
    assert edit["text"].endswith("💤 <i>Snoozed until 4:50 PM</i>")

    bot = TelegramBot("1:x", CHAT)
    api.clear()
    snooze.fire_due([bot], store, NOW + timedelta(minutes=59), NY)
    assert api == []  # not yet
    snooze.fire_due([bot], store, NOW + timedelta(hours=1), NY)
    (method, resend), = api
    assert method == "sendMessage"
    assert resend["text"] == "🦷 <b>Dentist</b> · started 50 minutes ago"
    assert resend["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == f"snooze60:{ref}"
    api.clear()
    snooze.fire_due([bot], store, NOW + timedelta(hours=1, minutes=1), NY)
    assert api == []  # fired once only


def test_old_10_min_buttons_still_work(api):
    """Messages sent before 2026-12-03 still carry a 10 min button."""
    store = Store(":memory:")
    _, ref = sent_reminder(store, api)
    api.clear()
    tap(store, "snooze10", ref)
    assert api[0][1]["text"] == "Snoozed until 4:00 PM"


SAT = datetime(2026, 10, 31, 10, 0, tzinfo=NY).astimezone(timezone.utc)  # clocks fall back Sun Nov 1


def test_snooze_a_day_keeps_the_clock_time_across_dst(api):
    store = Store(":memory:")
    _, ref = sent_reminder(store, api, now=SAT)
    api.clear()
    tap(store, "snooze1d", ref, now=SAT)
    assert api[0][1]["text"] == "Snoozed until tomorrow at 10:00 AM"
    until = store.get_reminder(ref).snooze_until
    assert until.astimezone(NY) == datetime(2026, 11, 1, 10, 0, tzinfo=NY)
    assert until - SAT == timedelta(hours=25)  # not 24: the clocks went back

    api.clear()
    snooze.fire_due([TelegramBot("1:x", CHAT)], store, until, NY)
    assert api[0][1]["text"] == "🦷 <b>Dentist</b> · started yesterday at 10:10 AM"


def test_snooze_a_week_names_the_date(api):
    store = Store(":memory:")
    _, ref = sent_reminder(store, api, now=SAT)
    api.clear()
    tap(store, "snooze1w", ref, now=SAT)
    assert api[0][1]["text"] == "Snoozed until Sat Nov 7 at 10:00 AM"
    until = store.get_reminder(ref).snooze_until
    assert until.astimezone(NY) == datetime(2026, 11, 7, 10, 0, tzinfo=NY)

    api.clear()
    snooze.fire_due([TelegramBot("1:x", CHAT)], store, until, NY)
    assert api[0][1]["text"] == "🦷 <b>Dentist</b> · started Sat Oct 31 at 10:10 AM"


def test_all_day_chore_snoozed_a_week_comes_back_as_today(api):
    store = Store(":memory:")
    _, ref = sent_reminder(store, api, "Change water filters", now=SAT, all_day_start=datetime(2026, 10, 31, tzinfo=NY))
    tap(store, "snooze1w", ref, now=SAT)
    api.clear()
    snooze.fire_due([TelegramBot("1:x", CHAT)], store, store.get_reminder(ref).snooze_until, NY)
    assert api[0][1]["text"] == "💧 <b>Change water filters</b> · today"


def test_done_removes_buttons_and_cancels_snooze(api):
    store = Store(":memory:")
    _, ref = sent_reminder(store, api)
    tap(store, "snooze1w", ref)
    tap(store, "done", ref)
    assert store.get_reminder(ref).snooze_until is None
    assert api[-1][1]["text"].endswith("✅ <i>Done</i>")


def test_taps_from_other_chats_are_ignored(api):
    store = Store(":memory:")
    _, ref = sent_reminder(store, api)
    api.clear()
    tap(store, "snooze60", ref, chat=999)
    assert [m for m, _ in api] == ["answerCallbackQuery"]
    assert store.get_reminder(ref).snooze_until is None


def test_unknown_ref_says_expired(api):
    store = Store(":memory:")
    tap(store, "snooze60", 12345)
    assert api[0][1]["text"] == "This reminder has expired"
    assert api[1][0] == "editMessageReplyMarkup"


def test_discord_only_reminders_get_no_ref(api):
    from nudge.notifiers.discord import DiscordWebhook

    class FakeDiscord(DiscordWebhook):
        def __init__(self):
            self.got = []

        def send(self, message):
            self.got.append(message)

    store, d = Store(":memory:"), FakeDiscord()
    t = Trigger("cal", "e1", "x", NOW + timedelta(minutes=10), False, 10, NOW)
    process_due([t], store, [d], NOW, NY, timedelta(minutes=15))
    assert d.got[0].ref is None


def test_socket_timeout_becomes_a_telegram_error(monkeypatch):
    """A long-poll read timeout raised a bare TimeoutError and killed the
    service twice overnight (2026-09-23, 2026-09-24)."""
    def boom(req, timeout=None):
        raise TimeoutError("The read operation timed out")

    monkeypatch.setattr(telegram.urllib.request, "urlopen", boom)
    with pytest.raises(telegram.TelegramError) as e:
        telegram.call("1:x", "getUpdates", {})
    assert "getUpdates" in str(e.value) and "1:x" not in str(e.value)


def _runtime(store=None, svc=None):
    from nudge.config import Config
    from nudge.runtime import Runtime

    cfg = Config(calendars=["cal"], poll=timedelta(minutes=5), grace=timedelta(minutes=15), discord_webhook_url=None)
    return Runtime(cfg=cfg, store=store or Store(":memory:"), tz=NY, svc=svc)


def test_listen_survives_a_failing_getupdates(monkeypatch):
    slept = []
    monkeypatch.setattr(snooze.time, "sleep", slept.append)
    monkeypatch.setattr(snooze, "call", lambda *a, **k: (_ for _ in ()).throw(telegram.TelegramError("down")))
    snooze.listen(TelegramBot("1:x", CHAT), _runtime(), 30)  # must not raise
    assert slept == [30]


def test_repeat_tap_is_not_a_failure(monkeypatch):
    """A second Done tap from a stale phone view gets HTTP 400 "message is
    not modified" from editMessageText; that's harmless (2026-10-01)."""
    calls = []

    def fake_call(token, method, params=None, timeout=10):
        calls.append(method)
        if method == "editMessageText":
            raise telegram.TelegramError(
                "Telegram editMessageText failed: HTTP 400 Bad Request: message is not modified: "
                "specified new message content and reply markup are exactly the same"
            )
        return {"message_id": 1} if method == "sendMessage" else True

    monkeypatch.setattr(telegram, "call", fake_call)
    monkeypatch.setattr(snooze, "call", fake_call)
    store = Store(":memory:")
    t = Trigger("cal", "e1", "Garbage", NOW + timedelta(minutes=10), False, 10, NOW)
    process_due([t], store, [TelegramBot("1:x", CHAT)], NOW, NY, timedelta(minutes=15))
    tap(store, "done", 1)  # must not raise
    assert calls[-2:] == ["answerCallbackQuery", "editMessageText"]


def test_other_edit_errors_still_raise(monkeypatch):
    def fake_call(token, method, params=None, timeout=10):
        if method == "editMessageText":
            raise telegram.TelegramError("Telegram editMessageText failed: HTTP 400 Bad Request: message to edit not found")
        return {"message_id": 1} if method == "sendMessage" else True

    monkeypatch.setattr(telegram, "call", fake_call)
    monkeypatch.setattr(snooze, "call", fake_call)
    store = Store(":memory:")
    t = Trigger("cal", "e1", "Garbage", NOW + timedelta(minutes=10), False, 10, NOW)
    process_due([t], store, [TelegramBot("1:x", CHAT)], NOW, NY, timedelta(minutes=15))
    with pytest.raises(telegram.TelegramError):
        tap(store, "done", 1)
