# Installing afield with Claude Code

[← back to the README](../README.md)

Hand this page to your Claude Code agent: "install afield following docs/INSTALL-WITH-CLAUDE.md".
It works on Linux and on an always-on Mac.

## What the agent runs

1. Clone the repo somewhere permanent, such as `~/Projects/afield` (the checkout is the running
   system), and `cd` into it.
2. Look first, change nothing:

   ```sh
   python3 -I bin/afield setup --dry-run --json
   ```

   Exit status 0 means the plan is fine. 3 means a prerequisite is missing: the JSON lists it
   under `missing`, with the exact fix line in each step's `fix`.
3. Show the user the plan in plain words: each step's `title`, what it `changes`, and every step
   with `sudo` or `system` set to true. Ask before going on.
4. After the user agrees, run:

   ```sh
   python3 -I bin/afield setup --yes
   ```

   Add `--dir <folder>` for another chat folder (on a Mac, not the repo clone; the default then
   becomes `~/afield-chats`) and `--with-even` for the Even G2 glasses (Linux only; a Mac refuses it).
5. Verify with `afield doctor` (it should end with `0 failed`) and `afield status` (every service
   `active`).

`afield setup` is safe to run again: steps that are done say so.

## Exit statuses

| Status | Meaning |
|---|---|
| 0 | done and verified (or, with `--dry-run`/`--json`, the plan is fine) |
| 1 | a step failed: report its output |
| 2 | wrong options |
| 3 | a prerequisite is missing; nothing changed |
| 4 | installed, but steps are left for the user (see below) |
| 5 | the user declined |

## Never do these without asking the user

- Run `sudo` (`afield setup` never does; it only prints the line, such as `sudo loginctl enable-linger $USER`).
- Change automatic login, FileVault, or `pmset` sleep settings.
- Delete files, or change login items or other launch agents.
- Install packages: print the fix lines from the plan and let the user run them or say yes.
- Answer the macOS Keychain dialog for the user.

## What only the user can do

- `claude auth login` (it opens a browser).
- On macOS, click **Always Allow** if a dialog asks whether `security` may read "Claude Code-credentials".
- Answer Claude Code's one-time "Enable Remote Control?" question (macOS) with
  `afield enable-remote-control` in a real terminal. If the agent cannot type into a terminal,
  tell the user to run it.
- Trust the chat folder once: `cd <folder> && claude`, choose "Yes, I trust this folder", quit.

## Report back

Say which steps ran, the last lines of `afield doctor`, anything `afield setup` left for the user
(its "for you" lines, with the exact commands), and the next command:
`afield new "My first chat"`.
