#!/usr/bin/env python3
"""合并 wide-search JSON 记录，生成可审阅的覆盖摘要。"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any


def load(path: str) -> dict[str, Any]:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} 顶层不是 JSON 对象")
    return value


def summarize(documents: list[dict[str, Any]]) -> dict[str, Any]:
    source_counts: Counter[str] = Counter()
    query_count = returned = unique = failed = incomplete = 0
    for document in documents:
        source = str(document.get("source", "unknown"))
        source_counts[source] += 1
        summary = document.get("summary", {})
        query_count += int(summary.get("query_count", len(document.get("queries", []))))
        returned += int(summary.get("returned", 0))
        unique += int(summary.get("unique", len(document.get("items", []))))
        failed += int(summary.get("failed_queries", 0))
        incomplete += int(summary.get("incomplete_queries", 0))
    return {
        "documents": len(documents),
        "sources": dict(source_counts),
        "query_count": query_count,
        "returned": returned,
        "unique_reported": unique,
        "failed_queries": failed,
        "incomplete_queries": incomplete,
        "coverage_complete": failed == 0 and incomplete == 0,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", help="github_search.py 或 arxiv_search.py 生成的 JSON 文件")
    parser.add_argument("--output", help="JSON 输出路径，省略时写标准输出")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        summary = summarize([load(path) for path in args.inputs])
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"读取记录失败：{exc}", file=sys.stderr)
        return 2
    text = json.dumps({"schema": "wide-search.coverage.v1", "summary": summary}, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0 if summary["coverage_complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
