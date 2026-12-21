#!/usr/bin/env python3
"""分页读取 arXiv Atom API，并保留 totalResults 和失败状态。"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


API_URL = "https://export.arxiv.org/api/query"
ATOM = "http://www.w3.org/2005/Atom"
OPEN_SEARCH = "http://a9.com/-/spec/opensearch/1.1/"
VERSION = re.compile(r"v\d+$")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def normalise_id(value: str) -> str:
    value = value.strip().rstrip("/")
    value = value.rsplit("/", 1)[-1]
    return VERSION.sub("", value)


def build_url(endpoint: str, query: str, start: int, page_size: int, sort_by: str, sort_order: str) -> str:
    params = {
        "search_query": query,
        "start": start,
        "max_results": page_size,
        "sortBy": sort_by,
        "sortOrder": sort_order,
    }
    return f"{endpoint}?{urlencode(params)}"


def parse_atom(data: bytes | str) -> tuple[int, list[dict[str, Any]]]:
    root = ET.fromstring(data)
    total_node = root.find(f"{{{OPEN_SEARCH}}}totalResults")
    total = int(total_node.text or "0") if total_node is not None else 0
    entries: list[dict[str, Any]] = []
    for entry in root.findall(f"{{{ATOM}}}entry"):
        raw_id = entry.findtext(f"{{{ATOM}}}id", default="")
        authors = [
            author.findtext(f"{{{ATOM}}}name", default="")
            for author in entry.findall(f"{{{ATOM}}}author")
        ]
        entries.append(
            {
                "id": normalise_id(raw_id),
                "arxiv_url": raw_id,
                "title": " ".join(entry.findtext(f"{{{ATOM}}}title", default="").split()),
                "summary": " ".join(entry.findtext(f"{{{ATOM}}}summary", default="").split()),
                "published": entry.findtext(f"{{{ATOM}}}published", default=""),
                "updated": entry.findtext(f"{{{ATOM}}}updated", default=""),
                "authors": authors,
                "categories": [
                    node.attrib.get("term", "")
                    for node in entry.findall("{http://arxiv.org/schemas/atom}category")
                ],
            }
        )
    return total, entries


def request_page(url: str, timeout: float) -> bytes:
    request = Request(url, headers={"User-Agent": "wide-search-skill/1.0"})
    with urlopen(request, timeout=timeout) as response:
        return response.read()


def search_one(
    query: str,
    *,
    max_results: int,
    page_size: int,
    delay: float,
    timeout: float,
    endpoint: str,
    sort_by: str,
    sort_order: str,
) -> dict[str, Any]:
    started = utc_now()
    start = 0
    next_start: int | None = None
    pages = 0
    total_results = 0
    items: list[dict[str, Any]] = []
    error: str | None = None
    while len(items) < max_results:
        try:
            data = request_page(build_url(endpoint, query, start, page_size, sort_by, sort_order), timeout)
            total_results, page_items = parse_atom(data)
        except (HTTPError, URLError, TimeoutError, ET.ParseError, OSError, ValueError) as exc:
            error = f"{type(exc).__name__}: {exc}"
            break
        pages += 1
        remaining = max_results - len(items)
        items.extend(page_items[:remaining])
        next_start = start + len(page_items)
        if not page_items or len(page_items) < page_size or len(items) >= min(max_results, total_results):
            break
        start += len(page_items)
        if delay:
            time.sleep(delay)
    return {
        "query": query,
        "started_at": started,
        "finished_at": utc_now(),
        "pages": pages,
        "start": 0,
        "total_results": total_results,
        "returned": len(items),
        "has_more": bool(total_results > len(items)) and not error,
        "next_start": next_start if next_start is not None and total_results > next_start and not error else None,
        "error": error,
        "items": items,
    }


def deduplicate(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for result in results:
        for item in result.get("items", []):
            key = str(item.get("id") or item.get("arxiv_url") or item.get("title"))
            if key and key in seen:
                continue
            if key:
                seen.add(key)
            unique.append(item)
    return unique


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--query", action="append", default=[], help="arXiv search_query，可重复")
    parser.add_argument("--queries-file", help="每行一个 search_query")
    parser.add_argument("--max-results", type=int, default=50, help="每个查询最多读取多少条，默认 50")
    parser.add_argument("--page-size", type=int, default=50, help="每页数量，范围 1-2000，默认 50")
    parser.add_argument("--delay", type=float, default=3.0, help="连续请求间隔秒数，默认 3")
    parser.add_argument("--timeout", type=float, default=30.0, help="单次请求超时秒数，默认 30")
    parser.add_argument("--sort-by", default="relevance", choices=("relevance", "lastUpdatedDate", "submittedDate"))
    parser.add_argument("--sort-order", default="descending", choices=("ascending", "descending"))
    parser.add_argument("--endpoint", default=API_URL, help=argparse.SUPPRESS)
    parser.add_argument("--output", help="JSON 输出路径，省略时写标准输出")
    return parser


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


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not 1 <= args.page_size <= 2000 or args.max_results < 1 or args.delay < 0:
        parser.error("--page-size 需在 1-2000，--max-results 至少为 1，--delay 不能为负数")
    try:
        queries = read_queries(args.query, args.queries_file)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    results = [
        search_one(
            query,
            max_results=args.max_results,
            page_size=args.page_size,
            delay=args.delay,
            timeout=args.timeout,
            endpoint=args.endpoint,
            sort_by=args.sort_by,
            sort_order=args.sort_order,
        )
        for query in queries
    ]
    unique = deduplicate(results)
    payload = {
        "schema": "wide-search.arxiv.v1",
        "source": "arxiv",
        "retrieved_at": utc_now(),
        "queries": results,
        "items": unique,
        "summary": {
            "query_count": len(results),
            "returned": sum(result["returned"] for result in results),
            "unique": len(unique),
            "failed_queries": sum(bool(result["error"]) for result in results),
            "has_more_queries": sum(bool(result["has_more"]) for result in results),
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
