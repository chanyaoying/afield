---
description: Retire an afield session (close its window, stop keeping it; archives it in the app when retire_archives is on, and saves a short memory note on it when retire_saves_memory is on)
argument-hint: [session name or id; default is this session]
allowed-tools: Bash(afield retire:*), Bash(afield config retire_saves_memory), Write
---
If I gave an argument, run `afield retire $ARGUMENTS` with the Bash tool and tell me its output in one line. afield writes the memory note on that chat itself. Do not do anything else.

If I gave no argument, this session is the one being retired:

1. Run `afield config retire_saves_memory`. If it prints `false`, skip to step 3 without `--note`.
2. Write a memory note on this chat to a new file in your scratchpad directory (or `/tmp` if you have none), named `afield-retire-note.md`. The note is for a future Claude Code session that comes back to this topic. Keep only what will still matter later: what the work was and how it ended, decisions and why, where things live (paths, repos, branches, URLs, services, how to run or deploy), what was tried and did not work, open items, and preferences or corrections I gave. Leave out the back-and-forth, narration, tool output and anything the code or git history already records. Never include a secret (token, password, key, connection string, private email address). Use absolute dates. Use exactly this form, at most 40 lines of short bullets under a few **bold labels**:

   ```
   ---
   name: <short-kebab-case-slug>
   description: <one line: what this chat was about and what it left>
   metadata:
     type: project
   ---
   <the bullets>
   ```

   If nothing in this chat is worth keeping, write the single word `NOTHING` instead.
3. Run `afield retire --note <that file>` (or plain `afield retire` if step 1 said false) and tell me its output in one line. Its window closes about five seconds later, so say goodbye briefly. Do not do anything else.
