#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
exec python3 -B -X utf8 "$here/sync_skills.py" --repo "${REPO:-$here/..}" --target "${TARGET:-$HOME/.codex/skills}" "$@"
