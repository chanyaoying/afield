# Moving chats to another machine

For example, from a laptop to an always-on machine. Claude Code has no official export or import
([open request](https://github.com/anthropics/claude-code/issues/31992)), so this copies its files
by hand. **This recipe has not been tested end to end.** Try it with one unimportant chat first.
The transcript format is internal to Claude Code and can change between versions; use the same
version on both machines.

A transcript can contain anything a chat printed, including secrets. Copy it only between your own
machines, over SSH.

1. **On the new machine**, install Claude Code and sign in at the machine itself.
2. **On the old machine**, quit the chats you are moving. Keep the originals until the copies work,
   and do not run the same chat on both.
3. **Copy the project folder**, ideally to the same path under the same username.
4. **Copy the chats.** They are in `~/.claude/projects/<folder>/`, where `<folder>` is the project's
   full path with every character that is not a letter or digit turned into `-`
   (`/Users/ann/code/app` becomes `-Users-ann-code-app`). If the path differs on the new machine,
   name the directory after the new path. From the old machine:

   ```sh
   rsync -r ~/.claude/projects/-Users-ann-code-app/ newmachine:.claude/projects/-Users-ann-code-app/
   ```

   `-r` without `-a` gives the copies today's date, so Claude Code's clean-up of old transcripts
   does not remove them at once. This directory also holds the project's auto memory, and any
   existing files of the same name there are overwritten.
5. **On the new machine**, from the project folder, run `claude --resume <id>`. With afield installed
   there, run `afield adopt --revive <id>` instead. `<id>` is the name of the `.jsonl` file.

Not copied by the steps above: rewind history (`~/.claude/file-history/<id>/`), tasks
(`~/.claude/tasks/`) and plans (`~/.claude/plans/`). Whether the old phone link carries over is not
known; if the phone does not show the chat, start Remote Control again with `/remote-control`.
See Claude Code's [sessions](https://code.claude.com/docs/en/sessions) and
[`~/.claude` directory](https://code.claude.com/docs/en/claude-directory) pages.
