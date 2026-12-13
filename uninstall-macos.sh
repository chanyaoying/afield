#!/usr/bin/env bash
# Remove afield from a Mac: stop its launch agents and delete what install-macos.sh put in place.
# uninstall.sh runs this on a Mac. Stopping the agents stops every session they host (transcripts
# stay; `claude --resume <id>` reopens one by hand). Kept: ~/.config/afield, ~/.local/state/afield,
# ~/Library/Logs/afield and every transcript.
set -euo pipefail
[ "${1:-}" = --yes ] || { sed -n '2,6p' "$0" >&2; exit 2; }
DOMAIN=gui/$(id -u)
for label in com.afield.supervisor com.afield com.afield.tmux; do
  launchctl bootout "$DOMAIN/$label" 2>/dev/null || true
  rm -f "$HOME/Library/LaunchAgents/$label.plist" && echo "removed $label"
done
for f in ~/.local/bin/afield ~/.local/share/afield/test_afield.py ~/.claude/commands/afield-retire.md ~/.claude/skills/afield; do
  if [ -L "$f" ]; then rm "$f"; echo "removed $f"; fi
done
echo "afield removed. Kept: ~/.config/afield, ~/.local/state/afield, ~/Library/Logs/afield and your transcripts."
