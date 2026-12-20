#!/usr/bin/env bash
# afield on macOS (experimental; always-on Macs, terminal + phone; the glasses are not supported).
# install.sh runs this on a Mac.
#
#   ./install.sh                 RC server, tmux and supervisor as launch agents of your login
#
# Written for the bash that ships with macOS (3.2). Stopping or restarting the server or tmux agent
# restarts every session, so a rerun only loads what is missing and restarts the supervisor.
set -euo pipefail
REPO=$(cd "$(dirname "$0")" && pwd)
case "${1:-}" in
  "") ;;
  --without-even) ;;
  --with-even) echo "The Even G2 glasses are not supported on macOS. Nothing changed." >&2; exit 2 ;;
  *) sed -n '2,8p' "$0" >&2; exit 2 ;;
esac

addpath() { if [ -d "$1" ]; then case ":$PATH:" in *":$1:"*) ;; *) PATH="$PATH:$1" ;; esac; fi; }
for d in /opt/homebrew/bin /usr/local/bin "$HOME/.local/bin" "$HOME/.npm-global/bin" "$HOME/.bun/bin"; do addpath "$d"; done
command -v npm >/dev/null 2>&1 && addpath "$(npm prefix -g 2>/dev/null)/bin"

missing=""
for p in claude tmux python3; do command -v $p >/dev/null 2>&1 || missing="$missing $p"; done
[ -z "$missing" ] || { echo "missing:$missing (brew install tmux python@3.12; npm install -g @anthropic-ai/claude-code). Nothing changed." >&2; exit 1; }
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || \
  { echo "afield needs Python 3.10 or newer ($(python3 --version)); macOS's own python3 is older: brew install python@3.12. Nothing changed." >&2; exit 1; }

DOMAIN=gui/$(id -u)
launchctl print "$DOMAIN" >/dev/null 2>&1 || {
  echo "no login session for $USER on this Mac ($DOMAIN is missing). Launch agents run inside it:" >&2
  echo "log in on the Mac itself once (or turn on automatic login), then run this again. Nothing changed." >&2
  exit 1
}

for t in test_afield test_contracts; do
  python3 -I "$REPO/tests/$t.py" >/dev/null 2>&1 || { echo "tests/$t.py fails; nothing changed" >&2; exit 1; }
done

link() {  # link <repo file> <live path> [derived: the repo copy is meant to differ]
  local src=$REPO/$1 dst=$2 derived=${3:-}
  mkdir -p "$(dirname "$dst")"
  if [ -L "$dst" ] && [ "$(readlink "$dst")" = "$src" ]; then echo "ok      $dst"; return; fi
  if [ -e "$dst" ] && ! [ -L "$dst" ]; then
    if [ -z "$derived" ] && ! cmp -s "$src" "$dst"; then
      echo "DIFFERS $dst (live copy differs from the repo; commit it first, or rerun with FORCE=1)" >&2
      [ "${FORCE:-}" = 1 ] || exit 1
    fi
    mv "$dst" "$dst.pre-repo"
  fi
  ln -sfn "$src" "$dst"; echo "linked  $dst"
}
link bin/afield                       ~/.local/bin/afield
link tests/test_afield.py             ~/.local/share/afield/test_afield.py derived
link claude/commands/afield-retire.md ~/.claude/commands/afield-retire.md
link claude/skills/afield             ~/.claude/skills/afield

SERVED=$(python3 -I "$REPO/bin/afield" config served_dir)
mkdir -p "$SERVED"
changes=$(python3 -I "$REPO/bin/afield" launchd-install)
echo "$changes"

loaded() { launchctl print "$DOMAIN/$1" >/dev/null 2>&1; }
state_of() { echo "$changes" | awk -v l="$1" '$2 == l { print $1 }'; }
for label in com.afield.tmux com.afield com.afield.supervisor; do
  plist=$HOME/Library/LaunchAgents/$label.plist
  if ! loaded "$label"; then
    launchctl bootstrap "$DOMAIN" "$plist"; echo "loaded  $label"
  elif [ "$(state_of "$label")" = changed ] && [ "$label" = com.afield.supervisor ]; then
    # launchd reads a plist only when it loads it; reloading the supervisor touches no session.
    launchctl bootout "$DOMAIN/$label"; sleep 2; launchctl bootstrap "$DOMAIN" "$plist"; echo "reloaded $label"
  elif [ "$(state_of "$label")" = changed ]; then
    echo "NOTE: $label's settings changed. It applies the next time it restarts, which restarts every session:" >&2
    echo "      launchctl bootout $DOMAIN/$label; sleep 2; launchctl bootstrap $DOMAIN $plist   (pick a quiet moment)" >&2
  fi
done
launchctl kickstart -k "$DOMAIN/com.afield.supervisor"
echo "done; supervisor restarted. Logs: afield logs (~/Library/Logs/afield/)"

# What an always-on Mac needs so the agents are running after a restart and stay running.
if [ -z "$(defaults read /Library/Preferences/com.apple.loginwindow autoLoginUser 2>/dev/null || true)" ]; then
  echo "NOTE: automatic login is off, so afield starts only after you log in at the Mac. For an unattended" >&2
  echo "      Mac: System Settings > Users & Groups > Automatically log in as (needs FileVault off)." >&2
fi
if pmset -g 2>/dev/null | awk '$1 == "sleep" && $2 != 0 { found = 1 } END { exit !found }'; then
  echo "NOTE: this Mac sleeps, and sessions stop while it does. For an always-on Mac:" >&2
  echo "      sudo pmset -a sleep 0 (or System Settings > Energy > Prevent automatic sleeping)." >&2
fi
# One-time steps that Claude Code asks for at a keyboard (folder trust, "Enable Remote Control?").
if ! python3 -I "$REPO/bin/afield" setup-check && [ -t 0 ]; then
  printf "Answer the Remote Control question now? [Y/n] "; read -r reply
  case "$reply" in n|N) ;; *) python3 -I "$REPO/bin/afield" enable-remote-control ;; esac
fi
python3 -I "$REPO/bin/afield" doctor | tail -3 || echo "a contract failed: see afield doctor and CONTRACTS.md" >&2
