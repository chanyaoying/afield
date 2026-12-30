# How afield works

[← back to the README](../README.md)

afield keeps every Claude Code chat on the machine in **one copy**, reachable from three places
at once and surviving restarts and reboots:

| Where | How it reaches the session |
|---|---|
| SSH terminal | a tmux window (`afield` attaches) |
| Phone (Claude app) | Remote Control link (`claude.ai/code/session_…`) |
| Even G2 glasses | Even Terminal's wrapper types glasses prompts into the same TUI |

Each session is one interactive process:

```
node lib/even_wrapper.mjs claude --resume <uuid> --remote-control   # even-terminal claude …
```

It runs in a tmux window tagged `@afield_uuid=<uuid>` on the private tmux server
`-L afield`, in session `rc`. The phone, terminal and glasses all talk to that one process.

On a Mac the glasses are not supported, so the session runs as plain
`claude --resume <uuid> --remote-control`. See [Linux and macOS](#linux-and-macos).

## The services

```
systemd --user: afield.target groups them; all in afield.slice (MemoryHigh 6G, MemoryMax 8G)
├── afield.service            claude remote-control --no-create-session-in-dir   (cwd ~/afield)
│     where phone-started sessions are born, as headless children
├── afield-tmux.service       tmux -L afield new-session -d -s rc -n shell
│     window 0 = plain shell, one window per session after that
├── afield-supervisor.service python3 -I ~/.local/bin/afield supervise   (5 s tick)
│     reconciles the registry against processes and windows
├── even-terminal.service        OPTIONAL (install.sh --with-even): Even server on :3456 for the
│                                glasses; it also runs the glasses' per-turn Claude processes
└── afield-even-proxy.service    with Even and glasses_only_afield: takes the glasses' address
                                 (Even stays on 127.0.0.1) so they list only afield's sessions
```

`systemctl --user start|stop|restart afield.target` starts or stops everything at once
(stopping stops every session; they come back on their phone links when it starts again).
This is the Linux layout; macOS has three launch agents and no target ([below](#linux-and-macos)).

![The service manager keeps three services running: the Remote Control server, the tmux server and the supervisor. The tmux server holds a plain shell window and one window per chat. The supervisor moves a phone-started chat that has been quiet for 5 seconds from the server into a window.](img/processes.svg)

The diagram shows the processes on one machine. The service manager (systemd on Linux, launchd on
macOS) runs the Remote Control server, the tmux server and the supervisor, and starts each again
if it stops. The server starts chats made on the phone as headless processes. After 5 idle
seconds the supervisor stops one and resumes it in a tmux window, on the same phone link. On
Linux, Even Terminal can wrap each window's `claude` for the glasses.

Why separate units: tmux holds the sessions, so the supervisor can restart (every code change)
without touching them; the RC server is Claude Code's own process; Even is an optional add-on
with its own lifecycle. One timing rules everything the supervisor does with a session that has
gone quiet: **idle 5 s** (`IDLE_MS`), checked every 5 s, so a phone or glasses session is in its
window 5–10 s after its last reply.

## Even Terminal (optional)

Only the glasses need it. Without it, sessions run in the terminal and on the phone as usual,
started as plain `claude --resume <uuid> --remote-control`.

- Not installed or disabled: sessions start without the wrapper straight away. Sessions that
  were started with it are reopened without it.
- Installed but down (e.g. at boot): the supervisor waits up to 90 s, then starts without it.
- When it is up again, every session that started without it *only because it was down* is put
  back on the wrapper once it is idle (`should_rewrap`). A session started without the wrapper on
  purpose (the last of 3 launch attempts) is left alone.
- The unit runs `even-terminal` directly (`Restart=always`, in the slice). Its startup banner
  prints the full auth token and a pairing QR code, so stdout is discarded; the log is
  `~/.even-terminal/logs/even-terminal.log`, and `even-terminal config` shows pairing details.

## Networking

The phone and the glasses reach the machine in two different ways.

![The machine connects out to the Anthropic cloud, and the Claude app on the phone connects to the cloud too. A terminal reaches the machine over SSH. On Linux only, the Even app on the phone connects directly to the machine over HTTP on the Even port.](img/networking.svg)

The diagram shows who opens each connection. The machine opens its connection to Anthropic, the
phone opens its own, and you open SSH to the machine. Nothing on the machine listens for the
phone. The only listener is the glasses' path on Linux, drawn dashed.

- **Phone (Claude app):** each session's `--remote-control` connects *out* to Anthropic, and the
  Claude app connects to Anthropic as well. Nothing on the machine listens for it, so it works
  from any network, with no open ports, port forwarding or VPN.
- **Glasses (Even app):** the glasses pair with the Even app on your phone, and the app connects
  *directly* to the machine over HTTP, with Even's pairing token. So the phone must be able to
  reach the machine, for example on the same Tailscale network or LAN. Even's `network` setting
  in `~/.even-terminal/config.json` (`tailscale`, `lan` or an interface) picks the address.

With `glasses_only_afield` on (the default), Even itself listens only on `127.0.0.1:<even_port>`,
and `afield-even-proxy.service` listens on the address Even would have taken, on the same port.
The proxy passes on only token-checked `/api/` requests (see
[The glasses' session list](configuration.md#the-glasses-session-list)). Keep that address off
the public internet: a private network such as Tailscale is the intended setup. See also
[SECURITY.md](../SECURITY.md).

## Linux and macOS

afield runs on Linux (systemd) and, experimentally, on macOS (launchd). The sessions, the registry
and the supervisor's rules are the same; the service manager and what it measures differ.

| | Linux | macOS (experimental) |
|---|---|---|
| Service manager | systemd user services | launchd launch agents of your login (`gui/<uid>`) |
| Remote Control server | `afield.service` | `com.afield` |
| tmux server | `afield-tmux.service` | `com.afield.tmux` (a small `/bin/sh` script that starts the tmux session, waits while it exists and stops tmux when launchd stops it) |
| Supervisor | `afield-supervisor.service` | `com.afield.supervisor` |
| Grouping | `afield.target` | none (`afield status` has no `all` line) |
| Restart policy | `Restart=always`, `RestartSec` 10 s (server), 5 s (tmux), 10 s (supervisor) | `KeepAlive`, `ThrottleInterval` 10 s, 5 s, 10 s |
| Start | at boot with lingering on (`loginctl enable-linger`) | at login; an unattended Mac needs automatic login and no sleep |
| Logs | `journalctl --user -u <unit>`; `afield logs` | `~/Library/Logs/afield/{afield,tmux,supervisor}.log`; `afield logs` follows `supervisor.log` |
| Memory guard | `afield.slice` caps all sessions (`memory_max_gb`), and no reopens above `defer_above_gb` of the slice's working set | no slice and no cap: `memory_max_gb` is not applied. `defer_above_gb` still stops new reopens, measured as the resident memory (RSS) of the processes under the server and tmux agents |
| Out-of-memory kills | counted from the slice | not counted |
| Claude login for the phone API | `~/.claude/.credentials.json` | the `Claude Code-credentials` Keychain item |
| Retire notes | transient unit `afield-remember-*` | a detached process, logged in `remember.log` |
| Glasses (Even Terminal) | optional, 0.20.x | not supported; `install.sh --with-even` is refused |
| Platform-only contracts | SYSD-1, PROC-1 | LAUNCHD-1, PROC-2 |

`afield doctor` prints `n/a` for a contract that belongs to the other platform and does not run
it (see [CONTRACTS.md](../CONTRACTS.md#platforms)). The agents are written by
[`afield launchd-install`](commands.md#macos-notes). More in [macOS](macos.md).

## Files

| Path | What |
|---|---|
| `~/.local/state/afield/registry.json` | one entry per session: state, host, link, title, Even instance… |
| `~/.local/state/afield/registry.lock` | flock shared by the supervisor and every CLI command |
| `~/.local/state/afield/adopt-since` | glasses sessions created before this time are never adopted |
| `~/.claude/sessions/*.json` | Claude Code's own live-process records (pid, status, bridgeSessionId) |
| `~/.claude/projects/<cwd>/<uuid>.jsonl` | transcripts; the last `bridge-session` line picks the phone link |
| `~/.even-terminal/services/*.json` | identity of the running Even server (pid:startedAt) |

## What the supervisor does each tick

1. **Duplicates.** It stops a headless server child whose transcript is already open in a window.
2. **Records live sessions.** It classifies each process as `tmux`, `server`, `daemon` or `external`.
3. **Refreshes titles** (only with `phone_titles` on). It refreshes phone titles from `GET /v1/sessions/<link>`, which renames the windows.
   The titles and the archive list are fetched *before* the tick takes the registry lock
   (`prefetch`), so a slow API never holds up CLI commands.
4. **Archive sync, every 60 s** (only with `archive_sync` on). A *running* session that the app shows as `archived` is retired. So is one that lost its phone link because you deleted it in the app (its link gives a 404); `afield open --revive <id>` brings it back.
5. **Moves sessions into windows.** This covers an idle (5 s) phone child, a handed-over terminal session, or an old `--bg` job.
   The supervisor stops the process, makes sure the transcript's last `bridge-session` line names
   the existing link, then launches it in a window. The phone keeps the same entry and title.
   **One copy per session.** A chat started on the phone stays tied to the server it was created
   on. While that server runs, the cloud gives every new phone message for the chat to the
   server, not to the window. The server then starts a second copy, which takes over the phone
   connection (the window stands down, code 4090), while the window finishes the reply it was in.
   So once the server is empty again, and each moved window has been up a minute, holds its phone
   link and is idle, the supervisor restarts it (a few seconds, no chat interrupted), and from then on the phone reaches the chat in its window only. Until then, if a
   server copy appears while the window is still working, the supervisor presses Esc in the window
   to stop that reply. Nobody sees it, but it would otherwise keep editing files.
6. **Adopts glasses sessions.** These are `entrypoint: sdk-ts` transcripts, idle 5 s, created after `adopt-since`.
   A glasses turn registers as a live process while it runs, so it is never taken mid-turn.
7. **Reopens sessions.** It reopens sessions that died, plus everything after a tmux/server/Even restart or a reboot.
   It starts one per tick, at most 6 running, only transcripts younger than 14 days, and only while the slice's working set (memory minus reclaimable file cache) is under 5 GB.
   After 3 failed attempts a session is marked `failed`; the last attempt runs without the Even wrapper.
8. **Relaunches windows that need it** (idle 5 s): one whose Remote Control stood down (code 4090)
   or otherwise lost its phone link (its session file no longer has `bridgeSessionId`; `afield list`
   shows `PHONE DISCONNECTED`),
   and one that started without the glasses because Even was down, once Even is back.
9. **Window upkeep.** It closes dead or duplicate windows, renames windows, and auto-answers the trust prompt, only for the folders in `auto_trust_dirs` (none by default).
   It also answers Claude Code's "Teach auto mode about your environment?" pop-up with "Don't
   show again" (and closes its setup screen with Esc). The glasses send a message as typing plus
   Enter, so while that pop-up is open the Enter answers it and the message is lost. Contract SCREEN-2.
10. **Server health.** It logs every automatic restart of the Remote Control server; `afield status` warns at 3 in an hour.

Before each tick it also checks the **contracts** (see [Contract tests](#contract-tests)):
- at start
- when the `claude` or `even-terminal` version changes
- every 6 hours

With `alerts_url` set, a new contract failure (and the all-clear after it; "changed" is not sent)
is sent to your webhook, so it reaches your phone (see [Alerts](configuration.md#alerts)).

While a critical contract fails, steps 4, 5 and 6 pause, along with writing `bridge-session`
lines. Steps 7 to 9 keep running.

## Session lifecycle

![A phone-started chat runs under the Remote Control server, moves into a tmux window after 5 idle seconds and is then open. An open chat whose window dies is reopened up to 3 times, then marked failed. A chat you exit is closed. A chat retired or forgotten from any state is forgotten.](img/session-lifecycle.svg)

The diagram shows the states in the table below and what moves a chat between them. A chat
started on the phone begins as a headless child of the server. Once it has been idle for 5 seconds,
the supervisor moves it into a window and it is `open`. If the window dies, the supervisor
reopens it, and after 3 failed attempts marks it `failed`. A chat you exit yourself is `closed`,
and a retired or forgotten one is `forgotten`.

## Session states (`registry.json`)

| state | meaning |
|---|---|
| `open` | should be running; the supervisor keeps it up |
| `closed` | you exited it (it ran, then stopped while its host was unchanged); not reopened. A window that died before the session ever ran is a failed start and is retried |
| `failed` | 3 launch attempts failed; `afield reopen` |
| `forgotten` | a marker, kept so the session is never re-adopted; `--revive` brings it back |

## Contract tests

afield depends on internals nobody promised to keep stable: session files, transcript records, a
beta API, CLI flags, on-screen text, and Even's wrapper. Each assumption is a contract with an ID in
[CONTRACTS.md](../CONTRACTS.md), which also says why afield needs it, what breaks and how to fix it.

`afield doctor` checks all of them in about 2 s:
- **static:** the flags in `--help`, and the names inside the claude binary
- **live:** session files, transcripts, the sessions API (GET only), tmux, systemd, cgroups

`--e2e` adds a throwaway session to prove links survive a resume and archiving works.

Results compare against `contracts/snapshot.json`, so a change is reported as a diff, e.g.
`keys: +remoteSessionId -bridgeSessionId`, not just as pass or fail. The supervisor runs the
same checks on its own after every version change, and pauses the risky actions while a critical
one fails. `afield status` shows the last result.

Before upgrading Claude Code, run `afield doctor --candidate ~/.local/share/claude/versions/<new>`.
A broken contract is the playbook in CONTRACTS.md, step by step.

## Verified behaviour

Tested on CLI 2.1.319 and even-terminal 0.10.5 (0.20.2 since 30 Dec 2026). Each of these broke the setup once; the contract
tests (CONTRACTS.md) now check the ones that can be checked:

- Interactive `--resume --remote-control`, wrapped or not, keeps the session's existing link.
- `/clear` goes on under a new session id in the same process and keeps the phone link, so the old and
  the new conversation have the same one. Only one can use it: afield keeps the running one, or else the
  one with the newest message.
- The server runs with `--no-create-session-in-dir`, because a server-owned session gets
  reattached on restart, and that reattach rewrote the transcript from `ccr-tip.json`.
- `--continue` forces single-session mode and auto-sends a prompt. Never use it.
- There's no `--name` on resume: the phone title is the name, and the windows follow it.
- A clean exit archives the chat. A machine shutdown archives every chat, and reopening un-archives it.
  So archive sync only retires sessions that are **running**. To retire a session while the machine
  is down, type `/afield-retire` in the chat.
- When the Even server restarts, every wrapper exits. Sessions record their Even instance and
  are reopened when it changes.
- Even Terminal runs fine without a terminal (tested 2026-11-09 under plain systemd on a second
  port: it listened on localhost and Tailscale).
- "This folder is already served…" is a lease that clears after a few minutes.
- A revived old chat may deliver a phone message that was queued while it was disconnected.
- A phone-started chat's record (`GET /v1/sessions/<link>`, `environment_id`) names the server
  process that created it, and stays that way after the chat moves into a window. While that server
  runs, each phone message for the chat starts a server copy, even with the window connected
  (2026-11-15: 7 times in one chat, and two copies edited the same files). The server copy also
  rebuilds the local transcript from the cloud, which drops the window's latest turns. After the
  server restarts (new environment), messages reach the window: 19 of 19 takeovers since
  2026-11-09 happened while the creating server was still running.
