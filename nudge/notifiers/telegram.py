"""Telegram via a bot (@BotFather) messaging one chat."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from ..format import Message, as_html

API = "https://api.telegram.org/bot{token}/{method}"


class TelegramError(RuntimeError):
    pass


def call(token: str, method: str, params: dict | None = None, timeout: float = 10) -> dict:
    """POST a Bot API method. Errors never include the URL (it holds the token)."""
    req = urllib.request.Request(
        API.format(token=token, method=method),
        data=json.dumps(params or {}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.load(resp)["result"]
    except urllib.error.HTTPError as e:
        body = json.loads(e.read() or b"{}")
        err = TelegramError(f"Telegram {method} failed: HTTP {e.code} {body.get('description', '')}".strip())
        err.retry_after = body.get("parameters", {}).get("retry_after")
        raise err from None
    except urllib.error.URLError as e:
        raise TelegramError(f"Telegram {method} failed: {e.reason}") from None
    except (TimeoutError, OSError) as e:
        # A long-poll read that times out raises a bare TimeoutError, which
        # once crashed the service twice overnight. Never let it escape.
        raise TelegramError(f"Telegram {method} failed: {e}") from None


# Button label -> callback_data prefix. callback_data is "<action>:<ref>".
BUTTONS = [("💤 1 hour", "snooze60"), ("💤 1 day", "snooze1d"), ("💤 1 week", "snooze1w"), ("✅ Done", "done")]


def keyboard(ref: int) -> dict:
    return {"inline_keyboard": [[{"text": label, "callback_data": f"{action}:{ref}"} for label, action in BUTTONS]]}


class TelegramBot:
    name = "telegram"
    supports_actions = True  # renders Message.ref as snooze buttons

    def __init__(self, token: str, chat_id: int | str):
        self.token = token
        self.chat_id = chat_id
        self.update_offset = 0  # getUpdates cursor (see nudge.snooze)

    def payload(self, text: str, ref: int | None = None, reply_markup: dict | None = None) -> dict:
        p = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
        }
        if reply_markup is not None:  # an explicit keyboard (e.g. a create preview)
            p["reply_markup"] = reply_markup
        elif ref is not None:  # a reminder: snooze buttons
            p["reply_markup"] = keyboard(ref)
        return p

    def typing(self) -> None:
        """Show "typing…" in the chat. Best-effort: never fails a reply."""
        try:
            call(self.token, "sendChatAction", {"chat_id": self.chat_id, "action": "typing"})
        except TelegramError:
            pass

    def send(self, message: Message, reply_markup: dict | None = None) -> None:
        params = self.payload(as_html(message), message.ref, reply_markup)
        for attempt in range(3):
            try:
                call(self.token, "sendMessage", params)
                return
            except TelegramError as e:
                if e.retry_after and attempt < 2:  # rate limited
                    time.sleep(min(float(e.retry_after), 30))
                    continue
                raise


def recent_chats(token: str) -> dict[int, str]:
    """Chats that have messaged the bot recently (for finding chat_id).

    The running service consumes updates too, and it logs the chat of any
    incoming message, so check `journalctl -u nudge` if this comes back empty.
    """
    chats = {}
    for update in call(token, "getUpdates"):
        chat = (update.get("message") or update.get("my_chat_member") or {}).get("chat")
        if chat:
            chats[chat["id"]] = chat.get("first_name") or chat.get("title") or chat.get("type", "?")
    return chats
