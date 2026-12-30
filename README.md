# afield

[![tests](https://github.com/chanyaoying/afield/actions/workflows/tests.yml/badge.svg)](https://github.com/chanyaoying/afield/actions/workflows/tests.yml)

*Unofficial. Not affiliated with or endorsed by Anthropic or Even Realities. Claude and Claude Code
are trademarks of Anthropic, PBC.*

One Claude Code conversation, open everywhere at once: in an SSH terminal, in the Claude phone
app and on Even G2 glasses. It stays up across crashes and reboots, so you can step away from the
desk and pick the work up wherever you are.

![afield status and afield list in a terminal: every service active, four sessions each open in the terminal, on the phone and on the glasses](docs/afield-terminal.svg)

## Who this is for

You run multiple Claude Code session from your desk, phone or smart glasses. You want all your sessions to work on the same files and work off the same MCP servers and knowledge bases. afield is
a single-user, personal setup. Have it on a VPS, or an always-on homelab server.

## The problem it solves

Claude Code can reach a conversation from all three places, but each place starts its own
process:

- **Phone-started chats are invisible at the terminal.** Remote Control runs them as headless
  processes with no window to attach to.
- **Terminal chats die with your SSH connection,** and the phone can't reach them unless you
  started them with Remote Control.
- **Glasses chats are separate processes** that reach neither the terminal nor the phone.
- **Two processes on one conversation conflict,** and the phone can end up with duplicates.
- **A reboot ends everything,** and nothing comes back by itself.

afield keeps **exactly one process per conversation**, in a tmux window, connected to the phone
(Remote Control) and the glasses (Even Terminal) at the same time. A small supervisor checks
every 5 seconds:

- It moves chats started on the phone or the glasses into windows once they go quiet.
- It brings chats back on their *original* phone link after a crash or reboot.
- It keeps the phone's archive in step, if you turn that on.

You type wherever is handy, and the other two follow.

## Everything stays on one machine

Every chat runs on your own machine, whichever device you type on. The phone and the glasses
only send your messages and show the replies. The work itself happens in one place:

- **Your files and knowledge base:** repos, notes and documents are read and edited where they
  are. Nothing is copied to a cloud sandbox or synced between devices.
- **Your MCP servers and tools:** the same servers, CLIs and scripts serve every chat, whether it
  started on the phone, the glasses or the terminal.
- **Your credentials:** API keys, SSH keys, cloud profiles and CLI logins stay on that machine.
  They are never set up a second time on a phone or a laptop.
- **Your Claude Code setup:** every chat shares the same `CLAUDE.md`, memory, skills, hooks and
  settings.

A chat you start on your phone can therefore do anything a terminal chat can, with the same
access, and it never spreads your data or secrets to another device.

## Quick start

Needs Linux with systemd user services (or, experimentally, a Mac: see [macOS](#macos)), tmux,
Python 3.10+, and Claude Code signed in with a plan that includes Remote Control. Even Terminal
0.20.x is needed only for the glasses, which work on Linux only.

```sh
git clone https://github.com/chanyaoying/afield.git ~/Projects/afield
cd ~/Projects/afield
python3 bin/afield setup        # shows a plan, asks, then installs (Linux and macOS)
afield new "My first chat"      # a chat with its own window and phone link
afield                          # attach; Ctrl-b d leaves it running
```

`afield setup` checks what you need, prints the exact fix for anything missing, shows the whole
plan before it changes anything and can be run again. `python3 bin/afield setup --dry-run` only
shows the plan. To let Claude Code do it, give it
[docs/INSTALL-WITH-CLAUDE.md](docs/INSTALL-WITH-CLAUDE.md). The classic way, `./install.sh`
(`--with-even` for the Even G2 glasses), still works. The [installation guide](docs/install.md)
goes through each step, including what to check first.

## macOS

**Experimental.** afield also runs on an always-on Mac, such as an iMac or a Mac mini, with the
terminal and the phone. It uses launchd launch agents instead of systemd. A laptop that sleeps is
not supported: chats stop while the Mac sleeps. The Even G2 glasses (Even Terminal) are not
supported on macOS, and `install.sh --with-even` refuses to run there.

```sh
brew install tmux node python@3.12     # afield needs Python 3.10 or newer
npm install -g @anthropic-ai/claude-code
claude auth login
git clone https://github.com/chanyaoying/afield.git ~/Projects/afield
cd ~/Projects/afield
python3 -I bin/afield config set served_dir ~/afield-chats   # optional, see below
./install.sh
```

- Run `./install.sh` from a normal Terminal window on the Mac, not over SSH: the launch agents
  belong to your login session on the Mac itself.
- Do not leave the served folder as the repo clone. Chats run in `served_dir` (default `~/afield`),
  so point it at a folder of its own, as in the `config set` line above.
- `install.sh` runs `install-macos.sh`, which checks the requirements, runs the tests, links
  `afield`, the `/afield-retire` command and the skill, writes the three launch agents with
  [`afield launchd-install`](docs/commands.md#macos-notes) and loads them.

The installer tells you about three one-time steps:

1. **Trust the served folder.** Run `cd <served_dir> && claude` and choose Yes to "trust this
   folder", once.
2. **Answer the Remote Control prompt.** Claude Code asks "Enable Remote Control? (y/n)" once. The
   server agent cannot answer it, so until you do, `afield status` shows the server as
   `activating` and phones cannot start chats. The installer offers to do it; or run it yourself:

   ```sh
   afield enable-remote-control
   # type y, wait for "Remote Control is active", then press Ctrl-C
   ```
   It stops the server agent, asks the question in your terminal and loads the agent again.
3. **Allow the Keychain read.** macOS may ask once whether `security` may read the
   "Claude Code-credentials" Keychain item. Choose Always Allow. `phone_titles`, `archive_sync` and
   `retire_archives` read your login from there (see
   [At your own risk](docs/configuration.md#at-your-own-risk)).

Then check it as on Linux: `afield status`, `afield doctor`, `afield new "My first chat"`.

**After a restart.** Launch agents start when you log in, not at boot. For an unattended Mac, turn
on automatic login (System Settings > Users & Groups; FileVault must be off for that) and stop it
sleeping (`sudo pmset -a sleep 0`, or Energy settings). A LaunchDaemon, which would start at boot,
is a possible alternative that is not built.

**Where things live.** The launch agents are `~/Library/LaunchAgents/com.afield.plist`,
`com.afield.tmux.plist` and `com.afield.supervisor.plist`. Logs are in `~/Library/Logs/afield/`
(`afield.log`, `tmux.log`, `supervisor.log`); `afield logs` follows `supervisor.log`. Settings
and state are in the same places as on Linux, `~/.config/afield/config.json` and
`~/.local/state/afield/`.

**Uninstall.** `./uninstall.sh --yes` stops the agents and removes them and the links. It keeps
your settings, state, logs and chats. It stops every chat, so run it from a terminal that is not
inside one.

How macOS differs from Linux, and what has and has not been tested on a real Mac, is in
[macOS](docs/macos.md) and the [Linux and macOS table](docs/how-it-works.md#linux-and-macos).

## Everyday use

| Want to | Run |
|---|---|
| see every chat and where it runs | `afield list` |
| attach to the terminal view | `afield` (or `afield open <name>` for one chat) |
| start a new chat | `afield new [title]`, or just start one on the phone |
| check everything is healthy | `afield status` |
| bring back a chat that isn't running | `afield reopen <name>` |
| finish with a chat | `afield retire <name>`, or `/afield-retire` inside it |

When you retire a chat, afield saves a short note on it into Claude Code's memory, so later chats
can pick up its decisions and open items.

## Documentation

- [Installation](docs/install.md): requirements, step-by-step setup, updating, the glasses,
  uninstalling
- [Moving chats to another machine](docs/moving-sessions.md): by hand, for example laptop to homelab
- [Commands](docs/commands.md): every command, and what `afield list` shows
- [Configuration](docs/configuration.md): settings, notes on retired chats, alerts when
  something breaks, the glasses' session list
- [How it works](docs/how-it-works.md): the services, networking, what the supervisor does, a
  Linux and macOS comparison, and verified Claude Code behaviour
- [macOS](docs/macos.md): the experimental macOS port, and what has been tested
- [CONTRACTS.md](CONTRACTS.md): every Claude Code, Even, tmux and systemd detail afield relies on,
  and how `afield doctor` checks them
- [SECURITY.md](SECURITY.md): what afield does with your login and files
- [CONTRIBUTING.md](CONTRIBUTING.md) · [CHANGELOG.md](CHANGELOG.md)

Three settings use an undocumented Anthropic API with your Claude login. `phone_titles` (window names
from the app's chat titles) and `archive_sync` (archiving or deleting a chat in the app retires it here) are on by default; `retire_archives` is off. Read
[At your own risk](docs/configuration.md#at-your-own-risk) first; `"phone_titles": false` turns the API off.

## Licence

MIT; see [LICENSE](LICENSE).
