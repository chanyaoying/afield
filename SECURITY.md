# Security

afield keeps Claude Code sessions running on your machine and reachable from the Claude app and,
optionally, from Even G2 glasses. Whoever can send a message to those sessions can make Claude act on
your machine with the permissions you gave it. Treat access to your Claude account, and to the Even
Terminal server, as access to the machine.

What afield itself does to your machine and accounts, all as your user (systemd user services;
nothing needs root):

**Your Claude login.** afield reads your Claude Code OAuth token (`~/.claude/.credentials.json`)
only when `archive_sync`, `phone_titles` or `retire_archives` is on, to call Anthropic's
undocumented sessions API. `archive_sync` and `phone_titles` are **on by default**;
`retire_archives` is off. With all three off, afield never opens your login. On macOS the token is
read from the "Claude Code-credentials" Keychain item. afield never logs or prints the token. Using it from a tool other than Claude Code may not be allowed by
the terms for your account: at your own risk (see [Configuration](docs/configuration.md#at-your-own-risk)).

**Notes on retired chats.** With `retire_saves_memory` on (the default), retiring a chat sends a
condensed copy of it (your messages and Claude's replies, without tool calls or their output) to
Claude through `claude -p` on your login, the same as typing it into Claude Code. The note it writes
stays on your machine, in Claude Code's memory folder. afield removes token-like strings from it,
and the prompt tells the run never to copy a secret. Turn it off with
`afield config set retire_saves_memory false`.

To warn you before your login ends, `afield status`, `afield doctor` and the supervisor (every
6 h) run `claude auth status --json` and keep only `loggedIn` and `loginExpiresAt`. That output
also holds your email; afield never prints, logs or stores it.

**Your transcripts.** It appends one `bridge-session` line to a session's transcript when it moves
a phone chat into a window, so the window reuses the chat's phone link. It never changes or
removes existing lines.

**Keys it presses in your sessions** (tmux `send-keys`, only on exact matches of the screen text
listed in CONTRACTS.md, SCREEN-1 and SCREEN-2):
- "Yes" to the folder-trust prompt, only for folders in `auto_trust_dirs` (none by default).
- Esc in a window still replying after a second copy of its chat took over the phone, so only
  one copy works on your files.
- "Don't show again" to Claude Code's "Teach auto mode about your environment?" pop-up. This
  changes a Claude Code setting for every session (`autoModeEnvSetup.dismissed` in
  `~/.claude.json`).

**Tools pre-approved for the glasses.** The Even Terminal unit starts Even with
`--claude-allowed-tools` including Bash, Edit and Write, so a prompt from the glasses can run
commands and change files without asking. Edit `systemd/even-terminal.service` to narrow it.

**What listens on the network.** Even Terminal listens on `even_port` (3456). With
`glasses_only_afield` on, Even listens on 127.0.0.1 only and `afield even-proxy` takes the
address Even used (your Tailscale or LAN address). The proxy passes on only token-checked `/api/`
routes, refuses bodies over 1 MB and more than 64 requests at once. Keep both off public networks
(e.g. behind Tailscale); Even's startup banner, which contains a token, is kept out of the logs.

**What it sends out.** Besides the sessions API above (only if you turn it on), only alerts:
with `alerts_url` set, contract failures go there with this machine's hostname. Nothing else
leaves the machine.

**Files.** State (`~/.local/state/afield`, which names your chats and their phone links) is made
private to you (mode 700). Keep `alerts_secret_file` mode 600; afield warns if it is not.

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private vulnerability reporting
("Security" tab → "Report a vulnerability") on this repository. Expect a reply within a week.

Problems in Claude Code or Remote Control themselves go to Anthropic
(https://www.anthropic.com/responsible-disclosure-policy); problems in Even Terminal go to Even Realities.
