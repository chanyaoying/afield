# Installing afield

[← back to the README](../README.md)

afield runs on one always-on Linux machine, such as a home server or a homelab box. (An
always-on Mac is supported experimentally: see [macOS](macos.md) and the README's
[macOS section](../README.md#macos). The rest of this page is for Linux.) It sets up a
few systemd user services, and you then reach your Claude Code chats from a terminal, the Claude
phone app and, optionally, Even G2 glasses.

**Shortcut:** `python3 bin/afield setup` (after step 3) does steps 1, 4 and 5 for you: it checks
what you need, shows the plan, asks, runs `install.sh` and `afield doctor`. `--dry-run` only
shows the plan. To have Claude Code do it, give it [INSTALL-WITH-CLAUDE.md](INSTALL-WITH-CLAUDE.md).
See [Commands](commands.md#guided-install).

## 1. Check what you need

| Need | Why | Check |
|---|---|---|
| Linux with systemd user services | afield runs as `systemctl --user` units | `systemctl --user status` |
| cgroup v2 | the memory cap for all sessions | `grep memory /sys/fs/cgroup/cgroup.controllers` |
| tmux | every chat lives in a tmux window | `tmux -V` |
| Python 3.10 or newer | afield is one stdlib-only Python file | `python3 --version` |
| Claude Code, signed in | it runs the chats | `claude auth status` |
| a Claude plan with Remote Control | the phone link ([Remote Control docs](https://code.claude.com/docs/en/remote-control)) | start `claude --remote-control` once |
| Even Terminal 0.20.x (optional) | only for the Even G2 glasses | `even-terminal --version` |

If you use the glasses, install Even Terminal 0.20.2 first and pair the glasses by following its
instructions:

```sh
npm install -g --allow-scripts=node-pty @evenrealities/even-terminal@0.20.2
```

Know before you add the glasses: their service starts Even Terminal with Bash, Edit and Write
pre-approved, so a prompt from the glasses can run commands and change files without asking. See
[SECURITY.md](../SECURITY.md).

`--allow-scripts=node-pty` matters: npm 12 skips install scripts, and without that part no chat can
attach. afield's glasses support works with Even Terminal 0.20.x; `install.sh --with-even` stops if it
finds another version.

`install.sh` checks most of these itself and stops before changing anything if one is missing.

## 2. Let your services run without a login

By default, systemd stops your user services when you log out and doesn't start them at boot.
Turn on lingering once, so your chats keep running:

```sh
sudo loginctl enable-linger $USER
```

## 3. Get the code

The checkout *is* the running system: afield links its live files to it, so put it somewhere
permanent.

```sh
git clone https://github.com/chanyaoying/afield.git ~/Projects/afield
cd ~/Projects/afield
```

## 4. Run the installer

```sh
./install.sh                 # terminal + phone
./install.sh --with-even     # terminal + phone + Even G2 glasses
```

What it does:
- checks the requirements and runs the test suite, and changes nothing if either fails;
- links `afield`, the systemd units, the `/afield-retire` command and the afield skill for Claude
  to this checkout (a plain file it replaces is kept as `*.pre-repo`);
- writes the settings systemd needs as unit drop-ins;
- enables and starts `afield.target`.

It's safe to run again at any time. It only restarts the supervisor, so running chats keep going.

If `~/.local/bin` isn't on your `PATH`, add it so you can type `afield`.

## 5. Check it works

```sh
afield status     # every service should say "active"
afield doctor     # checks everything afield relies on in Claude Code; should end with "0 failed"
```

## 6. Start your first chat

```sh
afield new "My first chat"
```

This starts a chat in its own tmux window with a phone link. Then:

- **Terminal:** run `afield` to attach. `Ctrl-b n` / `Ctrl-b p` move between chats, and `Ctrl-b d`
  leaves them running.
- **Phone:** open the Claude app. The chat appears in the Code tab under the same title.
- **Glasses** (with `--with-even`): the chat appears in the glasses' session list.

Chats you start on the phone or the glasses move into a terminal window on their own once they
go quiet.

## 7. Optional settings

Everything works with the defaults. Common changes:

- `afield config set max_open 10` lets more chats run at once (each uses roughly 300–500 MB).
- `afield config set auto_trust_dirs ~` stops the "trust this folder?" prompt in your home
  folder.
- Alerts when a Claude Code update breaks something: see
  [Alerts](configuration.md#alerts).

All settings are in [Configuration](configuration.md).

## Updating

```sh
cd ~/Projects/afield
git pull
./install.sh
```

Coming from Even Terminal 0.10: update both together, from outside afield, because it restarts every
chat. `git pull`, `npm install -g --allow-scripts=node-pty @evenrealities/even-terminal@0.20.2`, then
`systemd-run --user systemctl --user restart afield.target`. The glasses stay paired; Even keeps your
old settings in `~/.even-terminal/config.json.v1.bak`. Stay on 0.20.x until afield supports a newer one.

## Installing or removing the glasses later

Adding, removing or reinstalling Even Terminal restarts the glasses wrapper, and with it every
chat that uses it. They come back on their phone links in about a minute. A chat that runs the
command is one of those that restart, so run it from outside afield:

```sh
systemd-run --user ~/Projects/afield/install.sh --with-even      # add the glasses
systemd-run --user ~/Projects/afield/install.sh --without-even   # remove them
```

## Where things end up

| Live path | Repo file |
|---|---|
| `~/.local/bin/afield` | `bin/afield` |
| `~/.local/share/afield/test_afield.py` | `tests/test_afield.py` |
| `~/.config/systemd/user/{afield.slice,afield.target,afield*.service,even-terminal.service}` | `systemd/` |
| `~/.config/systemd/user/<unit>.d/50-afield-config.conf` | written from your settings (not a link) |
| `~/.claude/commands/afield-retire.md` | `claude/commands/afield-retire.md` |
| `~/.claude/skills/afield` | `claude/skills/afield` |

Your settings are in `~/.config/afield/config.json` and afield's state is in
`~/.local/state/afield/`.

If a live path stops being a link (for example after `sed -i` or `mv` onto it), run
`./install.sh` again to repair it.

## Uninstalling

From outside afield:

```sh
systemd-run --user ~/Projects/afield/uninstall.sh --yes
```

This stops every chat and removes the links, units and drop-ins. Your transcripts stay, and so do
`~/.config/afield` and `~/.local/state/afield`. Your chats remain in the Claude app, and
`claude --resume <id>` still opens them.
