#!/usr/bin/env python3
"""分页读取 GitHub REST repository search，并保留覆盖状态。

脚本只负责确定性的请求、分页和去重。它不会判断仓库是否真正符合用户问题。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


API_URL = "https://api.github.com/search/repositories"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def build_url(query: str, page: int, per_page: int) -> str:
    return f"{API_URL}?{urlencode({'q': query, 'page': page, 'per_page': per_page})}"


def parse_response(payload: dict[str, Any]) -> tuple[int, bool, list[dict[str, Any]]]:
    """读取 GitHub 响应中的计数、截断状态和仓库条目。"""

    total = int(payload.get("total_count", 0))
    incomplete = bool(payload.get("incomplete_results", False))
    items = payload.get("items", [])
    if not isinstance(items, list):
        raise ValueError("GitHub response items 不是数组")
    return total, incomplete, [item for item in items if isinstance(item, dict)]


def request_page(url: str, token: str | None, timeout: float) -> dict[str, Any]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "wide-search-skill/1.0",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(url, headers=headers)
    with urlopen(request, timeout=timeout) as response:
        return json.load(response)


def search_one(
    query: str,
    *,
    max_results: int,
    per_page: int,
    token: str | None,
    delay: float,
    timeout: float,
) -> dict[str, Any]:
    started = utc_now()
    pages = 0
    items: list[dict[str, Any]] = []
    total_count = 0
    incomplete = False
    error: str | None = None
    page = 1

    while len(items) < max_results:
        try:
            payload = request_page(build_url(query, page, per_page), token, timeout)
            total_count, incomplete, page_items = parse_response(payload)
        except (HTTPError, URLError, TimeoutError, ValueError, OSError) as exc:
            error = f"{type(exc).__name__}: {exc}"
            break

        pages += 1
        items.extend(page_items[: max_results - len(items)])
        if not page_items or len(page_items) < per_page or len(items) >= min(max_results, total_count):
            break
        if page * per_page >= 1000:
            error = "GitHub 单个查询最多可分页到 1,000 条，请拆分查询条件"
            break
        page += 1
        if delay:
            time.sleep(delay)

    return {
        "query": query,
        "started_at": started,
        "finished_at": utc_now(),
        "pages": pages,
        "total_count": total_count,
        "returned": len(items),
        "incomplete_results": incomplete,
        "error": error,
        "items": items,
    }


def deduplicate(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for result in results:
        for item in result.get("items", []):
            key = str(item.get("id") or item.get("html_url") or item.get("full_name"))
            if key and key in seen:
                continue
            if key:
                seen.add(key)
            unique.append(item)
    return unique


def read_queries(values: list[str], path: str | None) -> list[str]:
    queries = [value.strip() for value in values if value.strip()]
    if path:
        queries.extend(
            line.strip()
            for line in Path(path).read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        )
    if not queries:
        raise ValueError("至少提供一个 --query 或 --queries-file")
    return queries


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--query", action="append", default=[], help="GitHub 查询，可重复")
    parser.add_argument("--queries-file", help="每行一个查询，空行和 # 注释会忽略")
    parser.add_argument("--max-results", type=int, default=100, help="每个查询最多读取多少条，默认 100")
    parser.add_argument("--per-page", type=int, default=100, help="每页数量，范围 1-100，默认 100")
    parser.add_argument("--delay", type=float, default=1.0, help="连续请求间隔秒数，默认 1")
    parser.add_argument("--timeout", type=float, default=30.0, help="单次请求超时秒数，默认 30")
    parser.add_argument("--token-env", default="GITHUB_TOKEN", help="读取 Token 的环境变量名")
    parser.add_argument("--output", help="JSON 输出路径，省略时写标准输出")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not 1 <= args.per_page <= 100 or args.max_results < 1 or args.delay < 0:
        parser.error("--per-page 需在 1-100，--max-results 至少为 1，--delay 不能为负数")
    try:
        queries = read_queries(args.query, args.queries_file)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    token = os.environ.get(args.token_env) if args.token_env else None
    results = [
        search_one(
            query,
            max_results=args.max_results,
            per_page=args.per_page,
            token=token,
            delay=args.delay,
            timeout=args.timeout,
        )
        for query in queries
    ]
    payload = {
        "schema": "wide-search.github.v1",
        "source": "github",
        "retrieved_at": utc_now(),
        "queries": results,
        "items": deduplicate(results),
        "summary": {
            "query_count": len(results),
            "returned": sum(result["returned"] for result in results),
            "unique": len(deduplicate(results)),
            "failed_queries": sum(bool(result["error"]) for result in results),
            "incomplete_queries": sum(result["incomplete_results"] for result in results),
        },
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 1 if payload["summary"]["failed_queries"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
