#!/bin/bash
# Installs the gpt-design skill for Claude Code on a Mac. Safe to run again to update.
# What it writes:
#   ~/.claude/skills/gpt-design/        the skill
#   ~/.claude/CLAUDE.md                 one short section, so Claude uses it without being asked
#   ~/.codex/gpt-design.config.toml     the lock on GPT
#   ~/.local/share/gpt-design/          Playwright, so GPT can see its own drafts
#   ~/Design/                           where the design jobs go
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
SKILL="$HOME/.claude/skills/gpt-design"
LOCK="$HOME/.codex/gpt-design.config.toml"
RUNTIME="$HOME/.local/share/gpt-design"
RULES="$HOME/.claude/CLAUDE.md"
PLAYWRIGHT="1.64.1"
stop() { echo "STOPPED: $1" >&2; exit 1; }

[ "$(uname)" = "Darwin" ] || stop "this only works on a Mac (it uses the Mac's Terminal and Codex's Mac sandbox)."
/usr/bin/python3 -c 'pass' 2>/dev/null || stop "Apple's command line tools are missing. Run: xcode-select --install"
[ -x "$HOME/.local/bin/codex" ] || stop "the Codex CLI isn't at ~/.local/bin/codex. Install it with OpenAI's own installer (Homebrew and npm put it somewhere else), then run this again:
  curl -fsSL https://chatgpt.com/codex/install.sh | sh"
if [ -d "$SKILL" ] && [ ! -f "$SKILL/.claude-gpt-design" ]; then
  stop "there is already a different gpt-design skill at $SKILL. Move it away first; nothing was changed."
fi

echo "1. The skill"
mkdir -p "$SKILL"
cp "$HERE/skill/SKILL.md" "$HERE/skill/gpt_design.py" "$HERE/skill/shot.mjs" "$HERE/skill/markup.js" "$SKILL/"
if [ -f "$SKILL/house-rules.md" ] && ! cmp -s "$HERE/skill/house-rules.md" "$SKILL/house-rules.md"; then
  cp "$HERE/skill/house-rules.md" "$SKILL/house-rules.new.md"
  echo "   Kept your house-rules.md. The latest version is beside it as house-rules.new.md."
else
  cp "$HERE/skill/house-rules.md" "$SKILL/house-rules.md"
fi
touch "$SKILL/.claude-gpt-design"

echo "2. The lock on GPT"
mkdir -p "$HOME/.codex" "$HOME/Design"
if [ -f "$LOCK" ] && ! cmp -s "$HERE/lock/gpt-design.config.toml" "$LOCK"; then
  cp "$LOCK" "$LOCK.old"
  echo "   Your earlier lock file is saved as $LOCK.old"
fi
cp "$HERE/lock/gpt-design.config.toml" "$LOCK"

echo "3. The rule that makes it automatic"
if [ -f "$RULES" ] && grep -q "gpt-design:start" "$RULES"; then
  echo "   Already in $RULES"
else
  if [ -s "$RULES" ]; then echo >> "$RULES"; fi
  cat "$HERE/claude-md-rule.md" >> "$RULES"
  echo "   Added a short section to $RULES"
fi

echo "4. The renderer (GPT looks at its own drafts through it)"
NODE="$(command -v node || true)"
for p in /opt/homebrew/bin/node /usr/local/bin/node "$HOME/.local/node/bin/node"; do
  if [ -z "$NODE" ] && [ -x "$p" ]; then NODE="$p"; fi
done
if [ -z "$NODE" ]; then
  echo "   SKIPPED: Node isn't installed. It still works, but GPT designs without seeing its drafts."
  echo "   Install Node from https://nodejs.org and run this again."
else
  mkdir -p "$RUNTIME"
  export PATH="$(dirname "$NODE"):$PATH"
  npm install --prefix "$RUNTIME" --no-audit --no-fund --loglevel=error "playwright@$PLAYWRIGHT" >/dev/null
  "$RUNTIME/node_modules/.bin/playwright" install chromium
  "$NODE" -p 'process.execPath' > "$RUNTIME/node-path"
fi

echo "5. Testing the lock (no GPT call)"
/usr/bin/python3 "$SKILL/gpt_design.py" lock

if "$HOME/.local/bin/codex" login status >/dev/null 2>&1; then
  echo "Done. Start a new Claude Code session and ask for something that needs designing."
else
  echo "Nearly done. Sign Codex in to your ChatGPT account:  codex login"
fi
