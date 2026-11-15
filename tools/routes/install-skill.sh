#!/bin/sh
# Copies the game-routes skill into the workspace's .claude/skills, where Claude Code sessions started in the
# workspace find it. Run again after the skill changes. Usage: tools/routes/install-skill.sh [workspace]
set -e
here=$(cd "$(dirname "$0")/../.." && pwd)
ws=${1:-$(cd "$here/../../.." && pwd)}
mkdir -p "$ws/.claude/skills/game-routes"
cp "$here/skills/game-routes/SKILL.md" "$ws/.claude/skills/game-routes/SKILL.md"
echo "installed $ws/.claude/skills/game-routes/SKILL.md"
