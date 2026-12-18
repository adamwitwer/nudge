"""Load ~/.config/nudge/config.toml."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from pathlib import Path

from .format import DEFAULT_KEYWORDS, EMOJI, EmojiRules
from .gcal import CONFIG_DIR
from .perms import keep_private

CONFIG_FILE = CONFIG_DIR / "config.toml"


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class MorningConfig:
    """The once-a-day brief: today's agenda."""

    enabled: bool = True
    at: time = time(8, 30)
    agenda: bool = True  # list today's events (and say so on an empty day)
    days: int = 14  # `nudge audit` look-ahead
    via: tuple[str, ...] = ("telegram",)  # notifier names
    tag: str = "#nonudge"  # in an event's description: left out of the agenda and `nudge audit`


@dataclass(frozen=True)
class ClaudeConfig:
    """Parsing free text into events (nudge.parse)."""

    api_key: str | None = None
    model: str = "claude-opus-5-5"
    workspace_id: str | None = None  # only for org-level keys (wrkspc_...)

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)


@dataclass(frozen=True)
class CreateConfig:
    """Events created from Telegram."""

    enabled: bool = True
    default_calendar: str | None = None  # Family
    alt_calendar: str | None = None  # Personal
    duration: timedelta = timedelta(minutes=30)
    reminder_minutes: int = 10  # timed events; all-day ones use parse.ALL_DAY_REMINDER_MINUTES


@dataclass(frozen=True)
class HealthConfig:
    """Outside heartbeat (healthchecks.io or similar)."""

    ping_url: str | None = None


@dataclass(frozen=True)
class Config:
    calendars: list[str]
    poll: timedelta
    grace: timedelta
    discord_webhook_url: str | None
    telegram_bot_token: str | None = None
    telegram_chat_id: int | str | None = None
    emoji: EmojiRules = field(default_factory=EmojiRules)
    morning: MorningConfig = field(default_factory=lambda: MorningConfig())
    claude: ClaudeConfig = field(default_factory=ClaudeConfig)
    create: CreateConfig = field(default_factory=CreateConfig)
    health: HealthConfig = field(default_factory=HealthConfig)


def load(path: Path = CONFIG_FILE) -> Config:
    if not path.exists():
        raise ConfigError(f"Missing {path} (see config.example.toml)")
    if path.name == "config.toml":  # not the example, which is meant to be public
        keep_private(path)  # bot token and API key live here
    try:
        raw = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: {e}") from e

    calendars = raw.get("calendars")
    if not calendars or not all(isinstance(c, str) for c in calendars):
        raise ConfigError(f"{path}: `calendars` must be a non-empty list of calendar IDs")

    webhook = raw.get("discord", {}).get("webhook_url")
    if webhook and not webhook.startswith("https://"):
        raise ConfigError(f"{path}: discord.webhook_url doesn't look like a URL")

    telegram = raw.get("telegram", {})
    token = telegram.get("bot_token")
    if token and ":" not in token:
        raise ConfigError(f"{path}: telegram.bot_token doesn't look like a bot token")
    chat_id = telegram.get("chat_id")

    emoji_cfg = raw.get("emoji", {})
    user_keywords = {k.lower(): v for k, v in emoji_cfg.get("keywords", {}).items()}
    if not all(isinstance(v, str) and v for v in user_keywords.values()):
        raise ConfigError(f"{path}: emoji.keywords values must be non-empty strings")
    builtin = DEFAULT_KEYWORDS if emoji_cfg.get("builtin", True) else {}
    emoji = EmojiRules(
        keywords={**user_keywords, **{k: v for k, v in builtin.items() if k not in user_keywords}},
        default=emoji_cfg.get("default", EMOJI),
    )

    m = raw.get("morning", raw.get("audit", {}))  # [audit] was the old name
    try:
        at = datetime.strptime(m.get("time", "08:30"), "%H:%M").time()
    except ValueError:
        raise ConfigError(f"{path}: morning.time must be HH:MM (24-hour)") from None
    morning = MorningConfig(
        enabled=m.get("enabled", True),
        at=at,
        agenda=m.get("agenda", True),
        days=int(m.get("days", 14)),
        via=tuple(m.get("via", ["telegram"])),
        tag=m.get("tag", "#nonudge"),
    )

    claude_cfg = raw.get("claude", {})
    api_key = claude_cfg.get("api_key")
    if api_key and (api_key.startswith("PASTE") or not api_key.startswith("sk-")):
        raise ConfigError(f"{path}: claude.api_key doesn't look like an API key")
    claude = ClaudeConfig(
        api_key=api_key,
        model=claude_cfg.get("model", "claude-opus-5-5"),
        workspace_id=claude_cfg.get("workspace_id"),
    )

    c = raw.get("create", {})
    create = CreateConfig(
        enabled=c.get("enabled", True),
        default_calendar=c.get("default_calendar"),
        alt_calendar=c.get("alt_calendar"),
        duration=timedelta(minutes=c.get("duration_minutes", 30)),
        reminder_minutes=c.get("reminder_minutes", 10),
    )

    ping_url = raw.get("health", {}).get("ping_url")
    if ping_url and not ping_url.startswith("https://"):
        raise ConfigError(f"{path}: health.ping_url doesn't look like a URL")
    health = HealthConfig(ping_url=ping_url)

    return Config(
        calendars=calendars,
        poll=timedelta(minutes=raw.get("poll_minutes", 5)),
        grace=timedelta(minutes=raw.get("grace_minutes", 15)),
        discord_webhook_url=webhook,
        telegram_bot_token=token,
        telegram_chat_id=chat_id,
        emoji=emoji,
        morning=morning,
        claude=claude,
        create=create,
        health=health,
    )
