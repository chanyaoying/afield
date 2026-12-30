# Configuration

[← back to the README](../README.md)

Every setting is optional, and the defaults work; `afield config` prints the ones in use and `afield config help`
describes each. Change one with `afield config set <key> <value>` (or `unset <key>` for the
default): it checks the value, saves it and, for keys only the supervisor reads (`max_open`,
`defer_above_gb`, `idle_seconds`, `archive_sync`, `phone_titles`, `auto_trust_dirs`,
`adopt_ignore_dirs`), restarts the supervisor, which leaves sessions running. For the rest it says what to run: `memory_max_gb`
needs `./install.sh`; `served_dir`, `even_port` and `glasses_only_afield` need `./install.sh` and
only fully apply once the services restart, which restarts every session.

You can also edit `~/.config/afield/config.json` (or `$AFIELD_CONFIG`) by hand, then rerun `./install.sh`, which passes
the ones systemd needs to the units as drop-ins (`~/.config/systemd/user/<unit>.d/50-afield-config.conf`)
and restarts the supervisor. A key it does not know, or a value of the wrong type, is ignored and
shown by `afield status`.

| Key | Default | What it does |
|---|---|---|
| `served_dir` | `"~/afield"` | the folder the Remote Control server serves; new sessions run here |
| `even_port` | `3456` | Even Terminal's port (Linux only; not used on macOS) |
| `max_open` | `6` | sessions running at once (each costs roughly 300–500 MB) |
| `memory_max_gb` | `8` | hard memory cap for all sessions together (`afield.slice`; soft limit at 75%). Linux only: macOS has no slice, so nothing is capped (`afield status` still prints it as the size in "memory x of N GB") |
| `defer_above_gb` | `5` | no more reopens once the sessions use this much (on macOS, the resident memory of the processes under the server and tmux agents) |
| `idle_seconds` | `5` | idle this long before a session is moved, adopted or relaunched |
| `archive_sync` | `true` | archiving or deleting a chat in the app retires it here |
| `phone_titles` | `true` | name windows after the chat's title in the app (see [At your own risk](#at-your-own-risk)) |
| `retire_archives` | `false` | `afield retire` also archives the chat in the app (see [At your own risk](#at-your-own-risk)) |
| `retire_saves_memory` | `true` | retiring a chat writes a short note on it into Claude Code's memory (see [below](#notes-on-retired-chats)) |
| `alerts_url` | `""` | webhook told when a contract fails or passes again; empty: off (see [Alerts](#alerts)) |
| `alerts_format` | `"json"` | `json`, `ntfy`, `slack` or `discord` |
| `alerts_secret_file` | `"~/.config/afield/alerts-secret"` | `json`: HMAC key requests are signed with; `ntfy`: access token. Optional |
| `glasses_only_afield` | `true` | (Linux only) the glasses list only the sessions afield keeps open, under their phone titles (see [below](#the-glasses-session-list)) |
| `auto_trust_dirs` | `[]` | folders whose "trust this folder?" prompt is answered yes, e.g. `["~"]` (Claude Code never saves trust for the home folder, so it asks there on every launch) |
| `adopt_ignore_dirs` | `[]` | (glasses, so Linux only) folders (and their subfolders) whose glasses chats afield never moves into a window, e.g. the folder of a second Even Terminal you are trying out |

## On macOS

These settings do not apply on a Mac, where the glasses and the memory slice do not exist:
`memory_max_gb` (nothing is capped; `afield status` still shows it as the size in its memory
line), `even_port`, `glasses_only_afield` and `adopt_ignore_dirs`. `defer_above_gb` does apply,
measured as described in the table above. `served_dir` applies: choose a folder of its own, not
the repo clone. After changing one that the launch agents use, rerun `./install.sh`; it rewrites
the plists in `~/Library/LaunchAgents/`, and a changed server or tmux agent takes the new value
the next time it restarts, which restarts every session. See [macOS](macos.md).

`served_dir` must be a full path or start with `~/`. If `config.json` cannot be read (a stray comma,
say), `retire_saves_memory`, `retire_archives`, `archive_sync` and `phone_titles` are off until you
fix it, and the other settings are at their defaults. `afield config` shows the problem.

## Notes on retired chats

With `retire_saves_memory` on (the default), retiring a chat (`afield retire`, `/afield-retire`, or
archiving it in the app with `archive_sync`) leaves a short note on it in Claude Code's own memory
for that folder, `~/.claude/projects/<folder>/memory/`. Every chat started in the folder loads that
folder's `MEMORY.md`, so new chats can find the notes without any change to Claude Code:

- `memory/retired/<date>-<title>-<id>.md`: the note. It covers decisions, where things live, what
  did not work, open items and your corrections. It is at most about 40 lines, with secrets
  removed.
- `memory/retired/INDEX.md`: one line per note, newest first.
- `MEMORY.md` gets one line pointing at the index, so chats open a note only when its topic comes up.

How the note is written:
- **`/afield-retire` with no argument:** the chat writes its own note before it retires, since it
  still has the whole conversation in context.
- **Otherwise:** afield writes the note in the background, as a transient systemd unit
  (`journalctl --user -u 'afield-remember-*'`; on macOS, a detached process that logs to
  `~/Library/Logs/afield/remember.log`). It condenses the transcript to your messages, Claude
  Code's last context summary and the conversation since it, leaving out tool calls and their
  output. Then it runs `claude -p --model sonnet --no-session-persistence` with no tools, MCP
  servers or hooks. That is one Sonnet run on your login, and it is not saved as a chat.
- A chat with nothing worth keeping gets no note.
- `afield status` shows the last note on its `notes` line, or the error with
  `afield remember <id>` to retry.

## At your own risk

> **`archive_sync`, `phone_titles` and `retire_archives`** call
> Anthropic's undocumented sessions API (`api.anthropic.com/v1/sessions`, a beta) **with your own
> Claude login**: the OAuth token Claude Code keeps in `~/.claude/.credentials.json` (on a Mac, the
> `Claude Code-credentials` Keychain item; the first read can make macOS ask once, choose "Always Allow"). That API is
> not public, can change or disappear without notice, and using your login from a tool other than
> Claude Code may not be allowed by the terms that apply to your account. Check them before you
> turn any of these on. `phone_titles` and `archive_sync` are **on by default**; `retire_archives` is
> off. With all three off, afield never calls that API and never reads the token (set
> `"phone_titles": false` and `"archive_sync": false` for that). `afield doctor` checks the API (API-1, API-2) only while one is on.

With everything off, `afield retire` closes the window and stops tracking the chat, and you
archive it in the app yourself.

Example, with all three on:

```json
{"archive_sync": true, "phone_titles": true, "retire_archives": true, "auto_trust_dirs": ["~"]}
```

## The glasses' session list

The glasses ask Even Terminal for its sessions, and Even lists the
newest transcripts of every project, each under its transcript title. A window's
`--remote-control` without a name writes the folder's name as that title (`afield-eb`), so the
phone's title never shows. With `glasses_only_afield` on, `install.sh` keeps Even on 127.0.0.1
(`EVEN_HOST_MODE=interface`, `lo`) and starts `afield-even-proxy.service` on the address Even used
to take (from `network` in `~/.even-terminal/config.json`; tailscale, lan or interface). The proxy
passes the glasses' requests on and rewrites only `GET /api/sessions`: the sessions afield keeps
open, under their phone titles. The proxy passes on only
token-checked `/api/` routes, never an Upgrade, and never `/api/providers/<agent>/terminal`, which
gives out the token of the channel that types into terminals. Contracts EVEN-4 and EVEN-5 cover what it relies on.

## Alerts

afield can tell you when a contract fails (and when they all pass again), so a
Claude Code update that breaks something reaches your phone instead of only the log. Each failure
is sent once; a send that fails is retried every 10 minutes. Pick one:

| `alerts_format` | `alerts_url` | `alerts_secret_file` |
|---|---|---|
| `ntfy` | `https://ntfy.sh/<a long random topic>` or your own ntfy server | optional access token |
| `slack` | a Slack incoming-webhook URL | not used |
| `discord` | a Discord channel webhook URL | not used |
| `json` | anything that takes a POST of `{"source", "title", "text"}` (a Lambda function URL, n8n, Home Assistant, ...) | optional HMAC key |

What `alerts_secret_file` is for depends on the format. It is optional for all of them, and it
is a file (mode 600) rather than a setting so the secret never lands in `config.json`, which
`afield config` prints:
- **`json`:** a shared key both sides know. afield never sends it: it signs each request with it
  (below), and your receiver checks the signature, so nobody who finds the URL can send you fake
  alerts or replay old ones.
- **`ntfy`:** an access token for a protected topic, sent as `Authorization: Bearer <token>`.
- **`slack`, `discord`:** not used. The webhook URL itself is the secret.

After any change, `afield alert test` sends one message; the supervisor uses the new settings at
once (`afield config set` restarts it).

**ntfy, public topic** (install the ntfy app and subscribe to the same topic; pick a long random
name, since anyone who knows it can read and post):

```sh
afield config set alerts_format ntfy
afield config set alerts_url https://ntfy.sh/afield-7f3c9e1b2d
afield alert test
```

**ntfy, your own server with a protected topic:**

```sh
install -m 600 /dev/null ~/.config/afield/alerts-secret
printf '%s' 'tk_your_access_token' > ~/.config/afield/alerts-secret
afield config set alerts_format ntfy
afield config set alerts_url https://ntfy.example.com/afield
afield alert test
```

**Slack or Discord** (create an incoming webhook for a channel, then):

```sh
afield config set alerts_format slack      # or: discord
afield config set alerts_url https://hooks.slack.com/services/T000/B000/XXXX
afield alert test
```

**Your own endpoint, signed** (a serverless function, n8n, Home Assistant, a small web app):

```sh
install -m 600 /dev/null ~/.config/afield/alerts-secret
openssl rand -hex 32 > ~/.config/afield/alerts-secret    # give the receiver the same key
afield config set alerts_format json
afield config set alerts_url https://alerts.example.com/afield
afield alert test
```

afield then POSTs `{"source": "afield on <hostname>", "title": "...", "text": "..."}` with two
headers: `X-Timestamp` (Unix seconds) and `X-Signature: hex(HMAC-SHA256(key, "<timestamp>.<raw
body>"))`. The key itself is never sent. The receiver recomputes the signature over the exact
bytes it received, compares in constant time, and refuses old timestamps. In Python:

```python
import hashlib, hmac, time

def is_from_afield(key: bytes, headers: dict, body: bytes, max_age=300) -> bool:
    stamp = headers.get("x-timestamp", "")
    if not stamp.isdigit() or abs(time.time() - int(stamp)) > max_age:
        return False  # missing, or too old: a replay
    expected = hmac.new(key, stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, headers.get("x-signature", ""))
```

Without a secret file, `json` requests go unsigned; use that only for an endpoint that checks
something else, or one only this machine can reach (`alerts_url` may be `http://` only to this
machine, e.g. `http://localhost:8080/afield`). To turn alerts off: `afield config unset alerts_url`.

## Push notifications

Push notifications come from Claude Code itself, not afield. Turn them on in `/config`
("Push when Claude decides", "Push when actions required"), or in `~/.claude/settings.json`:
`"agentPushNotifEnabled": true` and `"inputNeededNotifEnabled": true`. The second toggle may not
show in `/config` for every account yet. Pushes are skipped while you are active in the terminal.
