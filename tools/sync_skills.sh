#!/usr/bin/env bash
# 从本地 skills 仓库快进更新 main，并安装 wide-search。
# 不自动 merge、commit、push 或删除用户目录。
set -euo pipefail

REPO="${REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
REMOTE="${REMOTE:-origin}"
MAIN_BRANCH="${MAIN_BRANCH:-main}"
SKILL_BRANCH="${SKILL_BRANCH:-skill/wide-search}"
SKILL_NAME="${SKILL_NAME:-wide-search}"
TARGET="${TARGET:-$HOME/.codex/skills}"

status="$(git -C "$REPO" status --porcelain)"
if [[ -n "$status" ]]; then
  echo '工作树有未提交改动。为保护本地内容，脚本没有 pull 或安装。' >&2
  exit 1
fi
branch="$(git -C "$REPO" branch --show-current)"
[[ "$branch" == "$MAIN_BRANCH" ]] || { echo "当前分支是 $branch，需要在 $MAIN_BRANCH 上运行同步。" >&2; exit 1; }
git -C "$REPO" fetch --prune "$REMOTE" "$MAIN_BRANCH" "$SKILL_BRANCH"
git -C "$REPO" pull --ff-only "$REMOTE" "$MAIN_BRANCH"
git -C "$REPO" cat-file -e "$REMOTE/$SKILL_BRANCH:SKILL.md"

staging="$(mktemp -d)"
trap 'rm -rf "$staging"' EXIT
git -C "$REPO" archive "$REMOTE/$SKILL_BRANCH" | tar -xf - -C "$staging"
[[ -f "$staging/SKILL.md" ]] || { echo '导出的 skill 缺少 SKILL.md。' >&2; exit 1; }
mkdir -p "$TARGET"
destination="$TARGET/$SKILL_NAME"
if [[ -d "$destination" ]]; then
  backup="$destination.bak-$(date +%Y%m%d%H%M%S)"
  mv "$destination" "$backup"
  echo "旧目录备份为 $backup。"
fi
mv "$staging" "$destination"
echo "已安装到 $destination。"
