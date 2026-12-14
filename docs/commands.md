# Commands

[← back to the README](../README.md)

## Everyday

```
afield                       attach to the tmux view (one window per chat)
afield new [title]           start a new chat with its own window and phone link
afield open <name|id>        attach, focused on one chat (moves or reopens it first if needed)
afield list                  tracked chats: id, name, where each runs (or starting / queued /
                                failed), its memory, its phone link
afield status                services, server health, glasses, memory, chats vs the cap, login,
                                retire notes, contracts
afield retire [name|id]      stop keeping a chat: close its window 5 s later, archive it in the
                                app (with retire_archives) and save a memory note on it (with
                                retire_saves_memory). No argument: the chat you run it from
/afield-retire [name|id]     the same, typed inside any chat
```

In tmux: `Ctrl-b n` / `Ctrl-b p` for the next or previous chat, `Ctrl-b w` to pick one from a list,
and `Ctrl-b d` to leave. Chats keep running when you leave.

## Guided install

```
afield setup                 check what you need, show the plan, ask, then install (Linux and macOS)
afield setup --dry-run       only show the plan; change nothing
afield setup --json          the plan as JSON, for agents; change nothing
afield setup --yes           accept the defaults and ask nothing (still prints the plan)
afield setup --dir <folder>  the folder chats run in (default: the current setting; never the repo clone)
afield setup --with-even     also install the Even G2 glasses support (Linux only; refused on macOS)
afield setup --without-even  remove it
```

It runs `install.sh` with the right flags, so it changes nothing `install.sh` would not, and it
never runs `sudo` or installs packages: it prints the command for you. Steps already done say so.
Exit status: 0 done (or the plan is fine, with `--dry-run`/`--json`); 1 a step failed; 2 wrong
options; 3 a prerequisite is missing, nothing changed; 4 installed, steps for you remain (folder
trust, the Remote Control answer); 5 you declined. See
[INSTALL-WITH-CLAUDE.md](INSTALL-WITH-CLAUDE.md) for the agent version.

## Bringing chats back

```
afield reopen <name|id>      bring back a closed, failed or queued chat
afield reopen --revive <id>  same, for a forgotten or never-tracked chat (finds its transcript)
afield open --revive <id>    attach to it as well
afield list --all            also forgotten and untracked chats from the last 14 days, with their
                                first message: the ids to give --revive
afield adopt <id>            hand over a chat running in a plain terminal; once it has been idle
                                5 s it is stopped there and resumed in a window
afield adopt --revive <id>   same; if it is not running anywhere, revive and reopen it
afield forget <name|id>      stop tracking a chat (its transcript and phone entry stay)
afield remember <id>         (re)write the memory note on a retired chat, e.g. after a failure
afield retire <id> --note F  retire, using the note in file F instead of writing one
```

## Settings and checks

```
afield config [key]          the settings in use: defaults plus ~/.config/afield/config.json
afield config set <key> <value...>
                             check and save one setting; restarts the supervisor when that is all
                                it needs, otherwise says what to run
afield config unset <key>    put a setting back to its default
afield config help           every setting: value, default, what a change needs
afield status --json         afield status as JSON, for scripts and monitoring
afield logs                  follow the supervisor's log (journalctl; on macOS tail of
                                ~/Library/Logs/afield/supervisor.log)
afield doctor                check everything afield relies on in Claude Code, Even, tmux and
                                systemd (see CONTRACTS.md)
afield doctor --e2e          also end to end: a throwaway chat whose link must survive a resume,
                                then archived and removed (adds one short-lived chat to the phone)
afield doctor --candidate P  check a claude binary before switching to it
afield doctor --update-snapshot   accept today's shapes as the new baseline (commit the file)
afield alert test            send a test message to alerts_url
afield help                  usage
afield --version             afield's version
afield supervise             the supervisor loop (run by afield-supervisor.service or, on
                                macOS, the com.afield.supervisor agent)
afield launchd-install       macOS: write the launch agents (run by install-macos.sh)
```

If a command prints "waiting for the supervisor…", the supervisor is in the middle of moving or
starting a chat. That takes a few seconds, rarely up to a minute, and the command then continues
by itself.

## What `afield list` shows

| State | Meaning |
|---|---|
| `terminal+phone+glasses` | running in its window, reachable from all three |
| `terminal+phone` | running without the glasses wrapper (Even Terminal is off or down) |
| `PHONE DISCONNECTED` | running, but its phone link dropped; afield relaunches it when idle |
| `phone (moving to terminal)` | a phone chat that moves into a window once idle |
| `open elsewhere` | running outside afield, e.g. a `claude` you started in another terminal |
| `queued` | waiting: `max_open` chats are already running (`afield reopen` starts it anyway) |
| `closed` | you exited it; not reopened by itself (`afield reopen`) |
| `failed` | 3 attempts to start it failed (`afield reopen`) |
| `forgotten` | retired or forgotten; shown by `list --all` (`--revive` brings it back) |

## macOS notes

- `afield logs` follows `~/Library/Logs/afield/supervisor.log`. The server's and tmux's output are
  in `afield.log` and `tmux.log` in the same folder.
- `afield launchd-install` is run by `install-macos.sh`; you rarely run it yourself. It writes
  `com.afield.plist`, `com.afield.tmux.plist` and `com.afield.supervisor.plist` into
  `~/Library/LaunchAgents/` from your settings (the served folder, and the folders that hold
  `claude`, `tmux` and `python3`), creates `~/Library/Logs/afield/`, and prints `new`, `changed`
  or `ok` for each. It leaves a file alone if its content is the same. It does not load or restart
  anything: the installer does that.
- `./uninstall.sh --yes` stops and removes the three agents and the links. It keeps
  `~/.config/afield`, `~/.local/state/afield`, `~/Library/Logs/afield` and your transcripts.

See [macOS](macos.md).
