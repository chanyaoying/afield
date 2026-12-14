# macOS

[← back to the README](../README.md)

**Experimental.** afield runs on an always-on Mac, such as an iMac or a Mac mini, with the
terminal and the phone. A laptop that sleeps is not supported: chats stop while the Mac sleeps.
The Even G2 glasses are not supported on macOS, and `install.sh --with-even` is refused there.

The install steps, the three one-time steps and what to do after a restart are in the README's
[macOS section](../README.md#macos). This page covers the rest.

## What is different from Linux

macOS has launchd instead of systemd, and no cgroups. afield runs the same three services as
three launch agents of your login, `com.afield` (the Remote Control server), `com.afield.tmux` and
`com.afield.supervisor`. Each is set to `KeepAlive` and `RunAtLoad`, with a `ThrottleInterval` of
10, 5 and 10 seconds. The table in
[How it works](how-it-works.md#linux-and-macos) sets the two side by side. In short:

- There is no memory cap, so [`memory_max_gb`](configuration.md#on-macos) does not apply.
  `defer_above_gb` does.
- Agents start at login, not at boot, so an unattended Mac needs automatic login and no sleep.
- The Even Terminal settings do nothing.
- Your Claude login is read from the macOS Keychain.
- `afield doctor` runs LAUNCHD-1 and PROC-2 and prints `n/a` for SYSD-1 and PROC-1.

A LaunchDaemon, which would start before anyone logs in, is a possible alternative. It is not
built.

## Where things live

| What | Path |
|---|---|
| launch agents | `~/Library/LaunchAgents/com.afield.plist`, `com.afield.tmux.plist`, `com.afield.supervisor.plist` |
| logs | `~/Library/Logs/afield/afield.log`, `tmux.log`, `supervisor.log` (and `remember.log` for retire notes) |
| settings | `~/.config/afield/config.json` |
| state | `~/.local/state/afield/` |
| chats' folder | `served_dir` (default `~/afield`; choose a folder that is not the repo clone) |

`afield logs` follows `supervisor.log`. Ask launchd about one agent with
`launchctl print gui/$(id -u)/com.afield`.

## macOS status: what has and has not been verified

Verified on one Mac: a MacBook Air (Apple silicon) with macOS 27.2.1, Claude Code 2.1.346,
tmux 3.8a and Homebrew in `/opt/homebrew`:

- the installer
- the three launch agents running
- the Remote Control server serving (Spawn mode same-dir) after the one-time answer
- creating a chat from a phone and from a desktop, with the Mac as the location
- the supervisor moving that chat into a tmux window
- `afield doctor` with 0 failed
- phone window titles, using the login held in the Keychain

Untested:

- a window killed and brought back by the supervisor
- surviving log out and log in
- automatic login after a restart
- behaviour across sleep and wake
- Intel Macs
- older macOS versions
- a LaunchDaemon
- Homebrew in `/usr/local`

If you try one of these, the result is useful, whichever way it goes.
