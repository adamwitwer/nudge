# AGENTS.md

Guidance for AI agents (Claude Code and others) working in this repo. This
project is a collaboration: agents are expected to offer opinions, push back,
and suggest improvements, not just execute. Record that input here.

## Project

**nudge** is a small service for a Raspberry Pi. It reads Google Calendar events (from a
configured list of calendars) and sends each event's **popup** reminders as
Telegram messages (Discord is supported but retired) at the times set in GCal. The spec and plan
are in `miniPRD.txt`, which is the source of truth for requirements.

## Where we left off (2026-10-10)

**Live on the Pi** (`nudge.service`), Telegram only. Reminders + snooze +
8:30 AM brief (today's agenda only since 2026-12-03; events with no popup are
no longer flagged), and now **creating events from Telegram**: type an event at the
bot, Claude parses it, a preview with [✅ Create] [📅 Personal] [✖️ Cancel]
appears, and [↩️ Undo] deletes it again. Verified live 2026-09-28 (created
"Test event" on Family, then undid it). Commands: `/next`, `/today`, `/help`.

**New pieces:** `nudge/commands.py` (router), `nudge/parse.py` (one Claude
call, structured output), `nudge/create.py` (preview/confirm/write/undo, the
only code that writes to Google), `nudge/runtime.py` (Runtime passed to the
Telegram listener), `proposals` table in the store. Scope is now
`calendar.readonly` + `calendar.events`; the token on both Macs and the Pi was
re-issued 2026-09-28.

**Claude setup:** `[claude] api_key` in config.toml, model `claude-opus-5-5`,
~0.5 cent and 2.5-5 s per parse. The user's key is **org-level**, so
`claude.workspace_id` (`wrkspc_...`) is required - without it the API returns
400 "not scoped to a workspace". Without an api_key nudge stays read-only.

**Liveness (2026-09-29):** three layers - healthchecks.io ping after every
successful poll (`[health] ping_url`, `/fail` on a failed poll or auth error),
systemd watchdog (`Type=notify`, `WatchdogSec=120`, sd_notify from
`nudge/health.py`), and `/health` in Telegram. The watchdog was verified by
SIGSTOPping the process: killed and restarted two minutes later.

**Power-outage nudge (2026-10-10):** `nudge send "Title" --detail ...` sends
a one-off message with the snooze/Done buttons (`nudge/send.py`; `--quiet`
holds a 10 PM-to-brief nudge until the brief time). `outage/watch.sh` runs on
the **Plex-Mini** (macOS, Tailscale 100.123.45.48, UPS on USB) as the launchd
agent `nudge.outage-watch`: on a switch to UPS power it runs `nudge send` on
the Pi over ssh, and you get "⚡ Power outage at 2:14 PM · reset the clocks,
gaming PC, and plant lamp timers". The Mini has **no git clone**: the script
is a copy in `~/nudge-outage/`, so after editing it, `scp` it again and run
`launchctl kickstart -k gui/$(id -u)/nudge.outage-watch` there. Its log is
`~/Library/Logs/nudge-outage.log`. Details in `miniPRD.txt` section 10.

**Recurring events from Telegram (2026-12-18):** "book club every other
Tuesday 7pm", "HOA 2nd and 4th Tuesday", "rent on the 1st", "until Jan 29",
"8 lessons" all work; `nudge/repeat.py` owns the rule (miniPRD section 7).
Same change: multi-day all-day events, a location field, no 400-char cut, and
all-day events remind at 9 AM the day before instead of 11:50 PM.
**The dev Mac's `token.json` fails to refresh (`invalid_scope`, found
2026-12-18):** run `python -m nudge auth` there before testing against Google
from the Mac. The Pi's token is fine.

**Due summer 2027:** decide how the Pi gets off Python 3.11 (see the
2026-12-03 "Pi Python" entry in the input log).

**Ideas not built yet:** reply-to-amend (see the input log: designed, parked
on purpose), location/Meet lines for events that have them, `#emoji:`
overrides in a description, editing or deleting existing events from Telegram
(only Undo today).

## Working agreements

- Keep it simple. This is a personal tool, not a platform. Prefer the stdlib
  and a few dependencies over frameworks.
- **Public repo: never commit secrets.** OAuth client secrets, `token.json`,
  webhook URLs, bot tokens, chat IDs, Anthropic API keys, and real calendar
  IDs stay out of git. Never print config.toml or a key to the terminal
  either (it happened once, 2026-09-28; the key was rotated) - check secrets
  with a boolean, e.g. `print(bool(cfg.claude.api_key))`.
  Never print the Telegram token: it's embedded in API URLs, so keep URLs
  out of errors and logs.
  Commit `config.example.toml` only.
- Target is Python 3.11+ (the Pi has 3.11.2; the dev Mac has 3.14). Don't use
  newer syntax without checking.
- Trigger computation is the risky logic (all-day events, `useDefault`,
  time zones, DST), so it gets unit tests.
- Layout: `nudge/` package, run as `python -m nudge <command>`. Tests are in
  `tests/` (pytest). The architecture as built is in `miniPRD.txt` section 4.
- Deployment: Raspberry Pi 5 (`raspberrypi`: LAN 192.168.50.167, Tailscale
  100.107.81.122; Debian 12, Python 3.11.2). It follows the Pi's conventions:
  a git clone in `~/Projects/nudge` with a `venv/`, secrets beside the code
  (gitignored), and the unit in `systemd/nudge.service` copied to
  `/etc/systemd/system/`. Config lookup: `$NUDGE_CONFIG_DIR`, then the
  project folder if it has `config.toml`, then `~/.config/nudge` (dev Mac).
- Deploy an update: `ssh adam@100.107.81.122 'cd ~/Projects/nudge && git pull
  && venv/bin/pip install -q -e . && sudo systemctl restart nudge'`
- Reach the Pi over **Tailscale** (100.107.81.122) by default. The LAN
  address (.167) only works when the Mac is at home.
- Gotcha (macOS, Python 3.13+): macOS can flag the venv's editable-install
  `.pth` as hidden, and Python then skips it. pytest sets `pythonpath = ["."]`,
  and `python -m nudge` works from the repo root regardless.
- Run `pytest` before every commit.
- After a string-replace edit, verify the change actually landed (grep for it)
  - a missed replace is silent. Unit tests don't import `engine.run`'s
  startup path end to end, so also check `systemctl is-active nudge` and a
  fresh journal line after every deploy.
- When a requirement changes, update `miniPRD.txt` section 3 as well as the
  code.

## Agent input log

Suggestions, concerns, and opinions from agents, with their status. Newest
first. Status is one of: open / adopted / declined / done.

| Date | Input | Status |
|------|-------|--------|
| 2026-12-18 | The user: make Telegram event creation more robust, e.g. recurring meetings. The journal since 2026-09-28 showed three real failures: a weekly chore created once (the model's note said recurrence wasn't supported), a "location: ..." phrase left in a title, and pasted confirmations near the 400-char cut. Built repeats as **structured fields, not a model-written RRULE**, so the code can validate them, move the start onto the pattern, and describe exactly what gets written. **Refuse, don't approximate:** a wrong series repeats its mistake every week, while a refusal costs one message. Also found: the 10 min default on an all-day event fires at 11:50 PM the night before (popups count back from midnight). Created all-day events now default to 900 (9 AM the day before, GCal's own default). Chose a constant over a setting. | done |
| 2026-12-03 | The user's idea: longer snoozes, e.g. the water filters on a busy Saturday. Revisits the 2026-10-01 decline of presets, now with a real case. Buttons are now one row, 💤 1 hour · 💤 1 day · 💤 1 week · ✅ Done (the user chose to drop 10 min over a second row); `snooze10` still works for buttons already in the chat. A day or a week keeps the local clock time (wall-clock arithmetic in the account tz), tested across the 2026-11-01 fall-back. Wording fixed for long snoozes: "Snoozed until tomorrow at 10:00 AM" / "until Sat Nov 7 at 10:00 AM", and a timed re-send says "started yesterday at ..." / "started Sat Oct 31 at ..." instead of a bare clock time. All-day chores come back as "today". Known limit: a snooze doesn't follow the event, so if it is moved in GCal meanwhile both fire (Done clears either). | done |
| 2026-12-03 | **Pi Python:** the journal warns at startup that google-api-core drops Python 3.11 after 2027-10-24 (3.11 itself reaches end of life then too). Nothing breaks that day: the installed 2.38 keeps working, pip settles on the last 3.11-compatible release, and Debian 12 LTS patches python3.11 until mid-2028. The Pi also runs hydrawise-watcher, roku-launcher and three watchlog services, so upgrading the whole system is not a casual fix. **Plan:** around summer 2027, decide whether the Pi is due for a fresh Debian 13 install (brings Python 3.13 for everything). If not, give nudge alone a uv-installed Python 3.13: `uv python install 3.13`, build a new venv beside the old one, point the unit at it, keep `venv-3.11` for rollback; Debian's updates won't cover that Python, so update it by hand. Then update the "Python 3.11+" line in Working agreements. | open: revisit summer 2027 |
| 2026-12-03 | The user: an event with no popup is fine, so stop flagging it. The "N events with no popup notification" section is gone from the 8:30 brief, and the brief no longer fetches 14 days of events to look for them. `nudge audit` stays as a by-hand check (it never sent anything on its own). Chose removal over a config flag: nothing else needs it, and a flag would only be one more setting. | done |
| 2026-10-21 | Rotated the Anthropic key (the old `nudge2` was expiring): it lives in `config.toml` `[claude] api_key` on the Pi (`~/Projects/nudge/`) and in `~/.config/nudge/` on the Macs. The user's idea: fix obvious misspellings in parsed titles. Added to the title rule, with names, places and unsure words left alone and no note about the fix (the note was already noisy, 2026-09-29). Checked against 5 phrasings ("dentst apointment" -> "Dentist appointment"; "Kowalczyk", "Siobhan", "Mannix" untouched). | done |
| 2026-10-14 | "Did an un-Done reminder roll over to the next day?" No: nudge has no rollover, and Done only clears the buttons. The repeats (HVAC, Therapist search) were one non-recurring event the user moved forward, and a new start means a new dedupe key, which is the behavior they want for tasks. A "Done means finished" feature was **not recommended**: moving the event already is the rollover. The real gap is deadline events like Garbage, where a missed nudge has no second chance. Suggested first a zero-code fix (a second popup in GCal, e.g. 9 PM), then, only if the duplicate annoys, "re-nudge once if no tap within N min" (an `acked` flag on `reminders`, set by any tap, checked in `snooze.fire_due`; opt-in per event, e.g. `#nag`). **Decision:** the user is trying the second popup first and likes `#nag`; revisit after a couple of weeks. | open: trying option 1 |
| 2026-10-10 | The user's idea: detect a brief power outage and nudge to reset clocks and plant-lamp timers. Opinion: fits **if split** - detection stays outside nudge (a UPS daemon hook or a small watcher), and nudge only gains a generic `nudge send "text"` (ad-hoc message with the snooze/Done buttons). The Pi can't see an outage (no UPS on USB, no apcupsd/NUT), but the **Plex-Mini** (macOS, 100.123.45.48) can: its CyberPower CP850PFCLCD is on USB and macOS reads it natively, so `pmset -g pslog` streams power-source changes with nothing to install. The Mini never sleeps, its router is on the same UPS, and it can already ssh to the Pi. **Plug-pull test 2026-10-10:** a ~10 s pull was reported as 12 s on UPS power and a ~2 s pull as 3 s, both within a second (shorter blips untested). Built: `nudge send` (`nudge/send.py`; `--quiet` holds a 10 PM-to-brief nudge until the brief time by storing it already snoozed; a `fixed` column on `reminders`, migrated on open, keeps its detail text on a snoozed re-send) and `outage/watch.sh` + launchd plist for the Mini. Also suggested moving the lamps to the user's spare smart plugs so only the clocks need a nudge. **Deployed 2026-10-10:** Pi updated (db migrated, service active), agent running on the Mini, and a labelled test nudge sent through the Mini-to-Pi ssh path arrived. **Proven end to end 2026-10-10:** a plug pull at 1:37:13 PM produced the Telegram nudge via the launchd agent. The 30-minute cooldown has only been dry-run (fake `pmset`), not exercised by a second live pull. | done |
| 2026-10-04 | Security pass. Telegram handling was already sound: messages and taps are checked against `chat_id`, and `token.json` is chmodded on every save. Gap: nothing enforced the `chmod 600` that config.example.toml asks of `config.toml`. Both machines were already 600, but `state.db` (event titles, proposals) was 644. `nudge/perms.py` now tightens `config.toml` and `state.db` to 600 on open and logs when it had to. It never refuses to start: a loose file isn't worth a missed reminder. Also fixed `test_command_with_bot_suffix`, which read the real clock (same rot as 2026-09-30) and failed on days with no fixture events. | done |
| 2026-10-01 | Google Tasks support: **not needed.** The user's "tasks" are ordinary calendar events (e.g. "Flowers for Jenny"), which nudge already handles. If Google Tasks is ever wanted: the API has only a due date (no time, no reminders), so the 8:30 brief is the place for it, not timed nudges; it also needs a new scope and a re-auth. | declined |
| 2026-10-01 | Snooze presets ("this evening", "tomorrow 8am") dropped from the ideas list: the user rarely snoozes and finds 10 min / 1 hour enough. Done taps are now logged too, so a repeat tap can be told apart from the first. | declined (presets) / done (logging) |
| 2026-10-01 | "Done just spun" on a reminder: not a Pi or network fault. The first tap worked server-side but the phone never showed the edit, so a second tap hit Telegram's 400 "message is not modified", which was logged as a WARNING "button tap failed". That 400 is now ignored (logged at INFO). Phone-side stale views can't be fixed from our end. | done |
| 2026-09-30 | **False outage:** `/fail` was pinged on *any* poll exception, so a single transient SSL EOF (18:06, one of several a day) reported the service down while it had been up 25 h with 0 restarts. Now only auth errors ping `/fail`; transient failures rely on the 15-min grace. | done |
| 2026-09-30 | Test rot: `test_next_lists_upcoming_and_skips_started` used the real clock against fixture events with fixed dates and started failing a day later. Time-dependent tests take an explicit `now`. | done |
| 2026-09-29 | Title rule tightened: the model was dropping intent verbs ("Schedule HVAC maintenance with Mannix" -> "HVAC maintenance with Mannix") and explaining the edit in the note. The prompt now says to keep the sender's words, only fixing capitals. Checked against 5 real phrasings. | done |
| 2026-09-29 | Follow-up corrections don't work: each message is parsed alone, so "It is a task to book the appointment" was rejected for having no date. Designed **reply-to-amend** (Telegram `reply_to_message` -> revise the stored proposal -> `events.patch` for an already-created event, ~100 lines + an edit write path). **Deliberately not built:** the user prefers to re-send and Undo. Build it only when they say they want to adjust existing events (times more than titles). | open: decided to wait |
| 2026-09-29 | Dead-man's switch shipped: healthchecks.io heartbeat + systemd watchdog + `/health`. Watchdog proven with SIGSTOP (2 min to restart). | done |
| 2026-09-29 | **Deploy lesson:** a `sed`/replace against an import line silently missed (the line had changed in another session), every unit test still passed, and the service crash-looped on the Pi. `run()` is now covered by a smoke test, and a deploy is not done until `systemctl is-active` plus a fresh log line are checked. | done |
| 2026-09-28 | Event creation from Telegram shipped (Claude parse -> preview -> create -> undo). Gotchas: an org-level Anthropic key needs `anthropic-workspace-id`; the SDK logs every request at INFO (silenced); Telegram `sendChatAction` covers the 2.5-5 s parse. | done |
| 2026-09-28 | **Deploy hazard, hit once:** copying `config.toml` from a Mac to the Pi silently re-enabled Discord (the Mac copy still had the webhook). Diff the two before `scp`, or keep the retired block commented in both. | done (both configs now match) |
| 2026-09-28 | A dead Pi is still invisible: no reminders and no alert. Recommended an external heartbeat (healthchecks.io) as the next piece of work. | done (shipped 2026-09-29) |
| 2026-09-25 | Week-one review of the journal caught two silent crashes that the user hadn't noticed (uncaught socket timeout in the long-poll). Worth re-reading `journalctl -u nudge` for `NRestarts` and WARNING lines whenever the user reports back. | done |
| 2026-09-25 | Discord retired after the trial; Telegram only. Kept the notifier and a commented config block rather than deleting, so it can come back. | adopted |
| 2026-09-22 | Identity: the user picked the "Ping" concept (amber dot + two waves) from four; the disc went deep indigo #231F5E so the circle keeps its edge on dark chat backgrounds. Gotcha: **ImageMagick cannot render stroked paths or SVG arcs** (it drew only the fills), so `rsvg-convert` (brew librsvg) renders the PNGs. Discord webhook PATCH needs a `User-Agent` header or Cloudflare returns 403 code 1010. | done |
| 2026-09-22 | The user's idea: a daily audit for events with no popup. Built at 8:30 AM, Telegram only, 14 days, `#nonudge` opt-out, recurring listed once, email-only flagged. Against real data, the 14-day window is clean; over 365 days, 3 yearly birthday/anniversary events have no popup. | done |
| 2026-09-22 | Before recommending per-calendar default notifications: check what the API returns for an **all-day** event using defaults. Concern was unfounded — **tested 2026-09-25**: GCal materializes the all-day default onto the event as a concrete override (900 min = 1 day before at 9 AM); only timed events come back as `useDefault`. No code change. Caveat recorded: changing the all-day default later does not reach existing all-day events. | done |
| 2026-09-22 | Telegram snooze: the user chose 10 min / 1 hour / Done, with re-sends to Telegram only. The long-poll replaces the tick sleep. Gotchas: (1) only one getUpdates consumer at a time, so running `telegram-chats` on the Mac while the Pi service runs can 409 or miss messages (the service logs incoming chat IDs instead); (2) a `nudge test` sent from the Mac has buttons the Pi doesn't know (they answer "expired"), so run `nudge test` on the Pi. | done |
| 2026-09-22 | Emoji keyword rules: about 20 built-ins, overridable in config, word-start matching (so "Recall" doesn't match "call"). Next up, as agreed with the user: **Telegram snooze buttons**. Trial week of Discord and Telegram runs until about 2026-09-29. | done |
| 2026-09-22 | Telegram notifier added. Messages are now structured (`format.Message`) and rendered per destination (Discord markdown, Telegram HTML). The dedupe key gained a `|notifier` suffix. Existing rows no longer match, which was harmless at deploy time because no trigger was inside the grace window. | done |
| 2026-09-21 | M4: deployed to the Pi as `nudge.service` (enabled, active). Verified `upcoming` and `test` from the Pi. First live check: TEST EVENT FOR CLAUDE popup at 3:50 PM ET on 2026-09-22. Only one machine should run `nudge run`, or you get double sends. | done |
| 2026-09-21 | M2+M3 done: SQLite dedupe store, 30 s tick / 5 min poll loop, Discord webhook (mentions disabled so a title can't ping @everyone), `nudge test` and `nudge run`. The auth-failure alert (from M5) is also in. Sample message delivered to Discord. | done |
| 2026-09-21 | With more than one notifier, a send failure on the second means a retry re-sends on the first. That's fine while Discord is the only notifier. Track per-notifier sent state when Telegram is added. | done (key suffix `|notifier`) |
| 2026-09-21 | M1 verified against the real API: popup and email overrides come back exactly as set in GCal. The Family calendar's own tz is UTC, so display and all-day math use the **account** tz (`settings.get('timezone')`) instead. | done |
| 2026-09-21 | Existing recurring events (Trash Night, Yard Trash) use **email** reminders only, so nudge won't fire for them until popups are added. | done (user added popups 2026-09-22) |
| 2026-09-21 | Tested the secret iCal feed as an alternative to OAuth. **Rejected:** a test event with popup and email reminders came through with no VALARMs, and 0 of 23 events on the family calendar had reminders. The feed can't be trusted for reminder data. Proceed with OAuth (with branding and PRIVACY.md filled in). | declined |
| 2026-09-21 | Set the Google OAuth consent screen to "In production", not "Testing". Otherwise refresh tokens expire after 7 days and the Pi fails silently. | done |
| 2026-09-21 | Read the calendar as the user (OAuth), not with a service account. Reminders are per-user, so a service account would see none. | adopted |
| 2026-09-21 | Poll the API (every 5 min) rather than use push/watch, which needs a public HTTPS endpoint. | adopted |
| 2026-09-21 | Dedupe key `calendar:event:start:minutes` in SQLite. Moved events re-fire correctly and restarts don't double-send. | adopted |
| 2026-09-21 | Put a Notifier interface in front of Discord and Telegram and implement both. Each is about 30 lines. Telegram if phone push reliability matters most, Discord for richer formatting. | adopted: Discord first, Telegram later |
| 2026-09-21 | Add an alert (via the notifier) when Google auth fails, so the service can't die silently. | done (engine.py) |
| 2026-09-21 | Make sure NTP time sync is on for the Pi (it has no RTC). | done (NTPSynchronized=yes) |
| 2026-09-21 | A daily "today's agenda" digest message would fit well later. | done (the 8:30 AM brief) |
