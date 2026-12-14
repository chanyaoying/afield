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

Needs Linux with systemd user services, tmux, Python 3.10+, and Claude Code signed in with a plan
that includes Remote Control. Even Terminal 0.10.x is needed only for the glasses.

```sh
git clone https://github.com/chanyaoying/afield.git ~/Projects/afield
cd ~/Projects/afield
./install.sh                    # add --with-even for the Even G2 glasses
afield new "My first chat"      # a chat with its own window and phone link
afield                          # attach; Ctrl-b d leaves it running
```

The [installation guide](docs/install.md) goes through each step, including what to check first.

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
- [How it works](docs/how-it-works.md): the services, what the supervisor does, and verified
  Claude Code behaviour
- [CONTRACTS.md](CONTRACTS.md): every Claude Code, Even, tmux and systemd detail afield relies on,
  and how `afield doctor` checks them
- [SECURITY.md](SECURITY.md): what afield does with your login and files
- [CONTRIBUTING.md](CONTRIBUTING.md) · [CHANGELOG.md](CHANGELOG.md)

Three settings use an undocumented Anthropic API with your Claude login. `phone_titles` (window names
from the app's chat titles) is on by default; `archive_sync` and `retire_archives` are off. Read
[At your own risk](docs/configuration.md#at-your-own-risk) first; `"phone_titles": false` turns the API off.

## Licence

MIT; see [LICENSE](LICENSE).
