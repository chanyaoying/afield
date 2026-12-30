# Changelog

All notable changes. Versions follow [semantic versioning](https://semver.org) from v0.1.0.

## Unreleased

- Changed: the glasses now need Even Terminal 0.20.x (it was 0.10.x). A long, busy chat no longer
  freezes them: 0.10 read the whole chat again on every change. See [Updating](docs/install.md#updating).
- Fixed: with Even Terminal 0.20, a reply could reach the glasses only at the start of the next turn.
  afield's own wrapper (`lib/even_wrapper.mjs`) reports a turn's end once Claude Code has saved it, and
  answers Claude's hooks about five times faster than Even's.

- Fixed: `afield doctor` no longer reports the transcript entrypoint values `remote-control` and
  `claude-desktop` as a change (TRANS-3). Neither is a glasses chat.

- Fixed: Claude Code 2.1.353 words its trust screen differently ("Trust this folder?", not
  "Accessing workspace:"), which would have failed SCREEN-1 and paused moving and adopting chats,
  archive sync and link writes. Both wordings work.

- Added: `afield setup`, a guided installer for Linux and macOS (checks prerequisites with the exact
  fix, shows the plan and asks before changing anything, runs `install.sh`, then the one-time steps
  and `afield doctor`; `--yes`, `--dry-run`, `--json`, `--dir`, `--with-even`), and
  [docs/INSTALL-WITH-CLAUDE.md](docs/INSTALL-WITH-CLAUDE.md), a guide to hand to a Claude Code agent.

- Added: macOS support (experimental), for an always-on Mac with the terminal and the phone (not
  the glasses, and not a laptop that sleeps). It runs as three launchd launch agents
  (`install-macos.sh`, `uninstall-macos.sh`, `afield launchd-install`); `install.sh` and
  `uninstall.sh` hand over to them on a Mac. Contracts are tagged by platform (SYSD-1 and PROC-1
  Linux, LAUNCHD-1 and PROC-2 macOS), and `afield doctor` prints `n/a` for the other platform's.
  A macOS job runs in CI. See [macOS](docs/macos.md).

- Changed: `phone_titles` and `archive_sync` now default to on (archiving a running chat in the app
  retires it here). Set them to `false` to turn the API off; `retire_archives` is still off.

- Fixed (found on a real Mac): a session's start time is read in UTC, so chats are no longer
  taken for stale in time zones other than UTC.

- Fixed (found on a real Mac): the login is read from the macOS Keychain, where Claude Code keeps
  it, instead of a file that does not exist there.

- Fixed: SECURITY.md said the API features were off by default.
- Fixed: `afield setup` showed a trusted `~/...` folder as not trusted, failed the sign-in check when
  `claude auth status` gave no end date or did not answer, and did not say when `~/.local/bin` is
  missing from PATH.
- Fixed: on macOS, the advised `launchctl kickstart -k` did not apply changed service settings.
- Fixed: after `/clear` in a chat, afield kept the old conversation open next to the new one. Both have
  the same phone link, so after a restart they took it from each other every few seconds. afield now
  closes the old one (its transcript stays), refuses to reopen it while the new one is open, and
  retiring it no longer archives the new one on the phone.
- Fixed: `afield doctor` reported a change when a chat had other API fields than the last one it looked
  at (API-2). It now checks only the fields afield reads.

## v0.3.7 (2026-12-26)

- Fixed: `afield doctor` no longer reports three harmless differences as changes: the link field
  `noHistoryBackfill` (TRANS-2), the API field `delete_disconnects` (API-1, API-2) and chats started by
  T3 Code (TRANS-3).
- Fixed: a chat deleted in the app came back as a new one ("Chat on <machine>"). With `archive_sync`
  on, afield now retires it, as it does for an archived chat. Its transcript stays.

## v0.3.6 (2026-12-20)

- Changed: `afield list` also says when `config.json` has a problem.
- Added: [docs/moving-sessions.md](docs/moving-sessions.md), moving chats to another machine by hand
  (not yet tested end to end).

## v0.3.5 (2026-12-20)

- Fixed: `afield doctor` no longer reports the transcript entrypoint values `remote-control` and
  `claude-desktop` as a change (TRANS-3). Neither is a glasses chat.

## v0.3.4 (2026-12-19)

- Fixed: Claude Code 2.1.353 words its trust screen differently ("Trust this folder?", not
  "Accessing workspace:"), which would have failed SCREEN-1 and paused moving and adopting chats,
  archive sync and link writes, and left `auto_trust_dirs` folders unanswered. Both wordings work.

## v0.3.3 (2026-12-19)

- Fixed: `afield open <chat>` (and `reopen`) crashed with `NameError: name 'state' is not defined`
  for a chat that had no window yet. A new test now fails on any name a function reads but nothing
  defines.

## v0.3.2 (2026-12-18)

- Fixed: with Claude Code 2.1.347, SCREEN-2 failed although nothing afield does had changed.
- Fixed: a `config.json` that could not be read put every setting back to its default, so memory
  notes you had turned off came back on. Those and the API features are now off until it is fixed.
- Fixed: a `registry.json` that could not be read was taken for an empty one and overwritten. afield
  now changes nothing and says so.
- Fixed: a relative `served_dir` (or one with `$HOME`) was accepted, and each service resolved it
  differently. It must be a full path or start with `~/`.
- Fixed: a chat idle for over 14 days showed `starting` for ever after a reboot. It now shows
  `dormant (afield reopen)`.
- Fixed: `afield adopt` on a chat with no messages yet could stop it with nothing to resume.
- Fixed: with Tailscale installed but unused, the glasses services waited for it and never started.
- Fixed: `uninstall.sh` and `install.sh --without-even` disabled an `even-terminal.service` you had
  written yourself.

## v0.3.1 (2026-12-12)

- Fixed: a chat whose window died before the chat ever ran (for example when Even Terminal refused
  the wrapper with "in use elsewhere") was taken for one you had closed, and was never reopened.
  It is now retried, the last attempt without the wrapper, and marked `failed` only after that. A
  chat you exit yourself is still `closed`.

## v0.3.0 (2026-12-08)

- Fixed: with Claude Code 2.1.339, SCREEN-1 and SCREEN-2 failed although the screens had not changed,
  which paused moving, adopting, archive sync and link writes. The new build stores its text
  differently.

- Fixed: a background session whose daemon was started from a chat in a window was taken to have a
  window of its own. It was never moved into one, and TRANS-2 failed, which paused afield.
  `afield doctor` also no longer reports SESS-1 or SESS-3 as changed just because a background
  session is running.

- Added: setting `adopt_ignore_dirs`, folders whose glasses chats afield leaves alone, e.g. a
  second Even Terminal you are trying out.

- Docs: a [Networking](docs/how-it-works.md#networking) section on how the phone and the glasses
  reach the machine.

## v0.2.0 (2026-12-02)

- Changed: the README is a short overview, with the details in `docs/`: a new step-by-step
  [installation guide](docs/install.md), [commands](docs/commands.md),
  [configuration](docs/configuration.md) and [how it works](docs/how-it-works.md). The
  repository layout moved to CONTRIBUTING.md.

- Changed: Even Terminal 0.10.x is the supported version for the glasses. Even Terminal 0.20
  redesigned how wrapped terminals attach and how sessions are listed, which afield's glasses
  support is built on. `install.sh` now refuses other versions (with the command to install
  0.10.5), `afield doctor` names an unsupported version in EVEN-1, and CI checks the newest Even
  Terminal in a separate job that reports without failing the run.

- Added: retiring a chat leaves a short note on it in Claude Code's memory for its folder
  (`memory/retired/`, listed in `retired/INDEX.md`, with one pointer line in `MEMORY.md`), so new
  chats can pick up decisions, locations and open items. `/afield-retire` lets the chat write
  its own note. Otherwise afield condenses the transcript (no tool calls or output) and runs one
  headless `claude -p` with Sonnet in the background. New setting `retire_saves_memory` (on by
  default), new commands `afield retire --note FILE` and `afield remember <id>`, a `notes` line in
  `afield status`, and new contracts CLI-3, TRANS-5 and MEM-1 (none pauses anything).

- Fixed: a chat branched off with a slash command can start as a Claude Code background session
  (`claude daemon`), outside afield's windows. afield showed it as "open elsewhere", and because it
  has no phone-link line in its transcript TRANS-2 failed, which paused moving, adoption and archive
  sync (for 42 hours on 2026-11-25). TRANS-2 now checks only sessions running in afield's windows,
  and the supervisor moves an idle background session into a window like a phone chat
  (`claude stop`, `claude rm`, then resume on its phone link). New contract SESS-3 (pauses nothing).

- Added: `afield status` and `afield doctor` show when your Claude login ends (from
  `claude auth status`). New contract AUTH-1 fails, and so sends an alert, when under 3 days are
  left, since every session stops when the login ends. It pauses nothing.

## v0.1.0 (2026-11-19)

First release. Changes since the first import (2026-11-09):

- Changed: `afield retire` no longer archives the chat in the app unless `retire_archives` is on.
  With `archive_sync`, `phone_titles` and `retire_archives` all off (the default), afield never
  reads your Claude login token; the README and SECURITY.md say what turning them on means.
- Changed: the `/retire` command is now `/afield-retire`, so it cannot clash with another tool's.
  `install.sh` removes the old link.
- Changed: Python 3.10 or newer (3.8 and 3.9 are past their end of life; CI could no longer get 3.8).
- Fixed: `afield new` refuses a title starting with `-`, which claude would have read as a flag.
- Security: the state folder is made private (700); afield warns about a secret file others can
  read; the glasses proxy refuses bodies over 1 MB and more than 64 requests at once. SECURITY.md
  now lists everything afield does to your machine and what it sends out.
- Install: the units find `python3` and `tmux` on PATH instead of in /usr/bin; `install.sh` checks
  for tmux, Python 3.10+, a systemd user manager, lingering and the cgroup memory controller.

- Added: contract alerts. With `alerts_url` set, each new contract failure, and the all-clear
  after it, is sent once to your webhook: `alerts_format` json (POST {source, title, text},
  HMAC-signed when `alerts_secret_file` exists), ntfy, slack or discord. Failed sends retry every
  10 minutes. `afield alert test` sends a test message. `afield config` hides webhook paths.

- Fixed: messages from the glasses were lost in windows showing Claude Code's new "Teach auto mode
  about your environment?" pop-up. The glasses type the message and press Enter; the Enter answered
  the pop-up (or started its setup) instead. afield now answers "Don't show again" (which Claude
  Code saves for every session) and closes the setup screen with Esc, recognising the pop-up only
  by whole lines at the bottom of a window. New contract SCREEN-2 checks the pop-up's text and
  option order in the claude binary; it reports but pauses nothing.

- Fixed: a window could stay off the phone for good while `afield list` looked fine. The server
  restart that unties a moved chat ran 5 s after its window started, while it took its first
  phone message, and the window stood down (4090). The notice scrolled off screen, so it was never
  relaunched. Now the restart waits until each moved window has been up a minute, holds its link
  and is idle; a window whose session file has lost its phone link is relaunched (at most every
  5 minutes); and `afield list` shows `PHONE DISCONNECTED`.
- Fixed: a chat started on the phone could run as two copies at once, its window and a copy on
  the server, which split your messages between them and edited the same files. The cloud gives
  such a chat's phone messages to the server that created it for as long as that server runs. The
  supervisor now restarts the server once it is empty after moving a chat into a window, which
  unties the chat. Until then, a window still working when a server copy takes over is stopped
  (Esc). SCREEN-1 now also checks "esc to interrupt"; SESS-1 knows the `shell` status.
- The glasses list only the sessions afield keeps open, under their phone titles: `afield even-proxy`
  (`afield-even-proxy.service`) takes the glasses' address and Even Terminal stays on 127.0.0.1.
  Config `glasses_only_afield` (on by default). New contracts EVEN-4 and EVEN-5.
- `afield doctor` no longer crashes on a fresh install with no state folder yet.
- Glasses sessions wait at most 90 s for a broken Even Terminal, then start without it (they used
  to wait forever). `afield status` warns when Even restarts 3 times in an hour, and `afield doctor`
  fails EVEN-1/EVEN-2 when its unit is enabled but `even-terminal` cannot be found.
- `install.sh` finds `claude` and `even-terminal` in the usual install folders even under
  `systemd-run`, and stops before changing anything if either is missing.
- TRANS-2 no longer fails on a busy phone chat still hosted by the server; SESS-1 no longer flickers
  "changed" while a session without a phone link runs.
- MIT licence.
- Config file `~/.config/afield/config.json` (`afield config` shows the settings in use):
  served folder, Even port, session and memory caps, idle time. `install.sh` passes the ones systemd
  needs to the units as drop-ins.
- The undocumented sessions API is opt-in: `archive_sync` and `phone_titles` are off by default, and
  their contracts (API-1, API-2) are skipped while off.
- No folder's trust prompt is answered unless it is listed in `auto_trust_dirs` (it used to be `~`).
- Units contain no personal paths (`%h`, `/usr/bin/env`); PATH comes from where `install.sh` finds
  `claude` and `even-terminal`. The Tailscale wait is skipped when Tailscale is not installed.
- Remote Control server health: automatic restarts are logged, and `afield status` warns at 3 in
  an hour (the phone may not be able to start new chats).
- `afield status --json`; `afield list` shows each session's memory.
- The 5 GB reopen limit counts the slice's working set, not reclaimable file cache (which was about half
  of `memory.current`, enough to hold back reopens for no reason).
- `uninstall.sh`; CI (tests on every push, nightly static contracts on the newest Claude Code);
  SECURITY.md, CONTRIBUTING.md, issue templates.

## 2026-11-09 (before versioning)

- Contract tests (`afield doctor`, CONTRACTS.md): every Claude Code, Even, tmux and systemd internal
  afield relies on, checked at start, on version changes and every 6 h; a failed critical contract
  pauses moves, adoption, archive sync and link writes.
- Supervisor tick 57% cheaper: batched systemctl and tmux calls, registry written only on change.
- Even Terminal optional; everything under `afield.target`; 5 s idle everywhere; sessions go back
  on the glasses once Even returns.
- `install.sh` enables instead of re-enabling (disabling a linked unit deletes it).
- CLI: `list --all`, `status`, `logs`, `open --revive`, `help`; says when it waits on the supervisor.
- First import: supervisor, units, tests, `/retire`, skill and README.
