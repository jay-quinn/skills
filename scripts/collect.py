"""Shared pagination, evidence and failure accounting for public metadata."""

import argparse
from http.client import HTTPException
import json
import math
import os
from pathlib import Path
import sys
from subprocess import TimeoutExpired
import time
from uuid import uuid4
from urllib.error import HTTPError, URLError
from datetime import datetime, timezone
from xml.etree.ElementTree import ParseError


def now():
    return datetime.now(timezone.utc).isoformat()


def deduplicate(results):
    found = {}
    for result in results:
        for item in result["items"]:
            found.setdefault(item["id"], item)
    return list(found.values())


def collect(query, fetch, *, limit, size, cap, start=0):
    result = dict(
        query=query,
        started_at=now(),
        start=start,
        pages=0,
        trace=[],
        items=[],
        total=None,
        incomplete_results=False,
        error=None,
    )
    items = result["items"]
    while len(items) < limit and start + len(items) < cap:
        offset = start + len(items)
        event = dict(offset=offset, started_at=now(), span_id=uuid4().hex, attempt=1)
        result["trace"].append(event)
        tick = time.monotonic()
        try:
            total, partial, batch = fetch(query, offset, size)
            event.update(total=total, received=len(batch), incomplete=partial)
            if result["total"] is not None and result["total"] != total:
                result["incomplete_results"] = True
            result["total"] = total
            result["incomplete_results"] |= partial
            result["pages"] += 1
            items.extend(batch[: min(limit - len(items), cap - offset)])
            if total is None:
                # A ranked index may only expose a single page, without a count.
                result["incomplete_results"] = True
                break
            if offset + len(batch) >= total:
                break
            if not batch or (len(batch) < size and offset % size == 0):
                result["error"] = "short_page"
                break
        except HTTPError as exc:
            result["error"] = f"HTTP {exc.code}"
            event["retry_after"] = (exc.headers or {}).get("Retry-After")
            break
        except (
            URLError,
            HTTPException,
            TimeoutExpired,
            TimeoutError,
            OSError,
            ParseError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
        ) as exc:
            result["error"] = type(exc).__name__
            break
        finally:
            event.update(
                duration_ms=round((time.monotonic() - tick) * 1000),
                error=result["error"],
            )
    end = start + len(items)
    total = result["total"]
    if total is not None and (end > total or len(deduplicate([result])) != len(items)):
        result["incomplete_results"] = True
    more = None if total is None else total > end
    result.update(
        finished_at=now(),
        returned=len(items),
        has_more=more,
        next_start=end if more and end < cap else None,
        split_required=bool(total and total > cap),
        partial=bool(result["error"] or result["incomplete_results"] or more or start),
    )
    return result


def run(source, request):
    gh = source == "github"
    cap = 1000 if gh else 30000
    default = 100 if gh else 50
    parser = argparse.ArgumentParser(
        description=f"Collect public {source} metadata. Exit 1 indicates gaps."
    )
    parser.add_argument("--query", action="append", default=[])
    parser.add_argument("--queries-file")
    parser.add_argument("--max-results", type=int, default=default, help="per query")
    parser.add_argument(
        "--per-page" if gh else "--page-size", dest="size", type=int, default=default
    )
    parser.add_argument(
        "--start",
        type=int,
        default=0,
        help="zero-based offset; previous rows not counted",
    )
    parser.add_argument("--delay", type=float, default=2.1 if gh else 3.1)
    parser.add_argument("--timeout", type=float, default=30)
    parser.add_argument("--output")
    if gh:
        parser.add_argument("--sort", choices=["stars", "updated", "forks"])
    else:
        parser.add_argument(
            "--sort-by",
            default="relevance",
            choices=["submittedDate", "lastUpdatedDate", "relevance"],
        )
        parser.add_argument(
            "--sort-order", default="descending", choices=["ascending", "descending"]
        )
    a = parser.parse_args()
    if (
        not 1 <= a.size <= (100 if gh else 2000)
        or not 0 <= a.start < cap
        or not 1 <= a.max_results <= cap
        or not 0 < a.timeout <= 300
        or not math.isfinite(a.delay)
        or a.delay < (0 if gh else 3)
    ):
        parser.error("invalid page, limit, offset, timeout or delay")
    if a.queries_file:
        try:
            a.query.extend(
                Path(a.queries_file).read_text(encoding="utf-8-sig").splitlines()
            )
        except (OSError, ValueError) as e:
            parser.error(str(e))
    qs = list(
        dict.fromkeys(
            q.strip() for q in a.query if q.strip() and not q.lstrip().startswith("#")
        )
    )
    if not qs:
        parser.error("provide a public --query or --queries-file")
    if a.output and any(Path(a.output + suffix).exists() for suffix in ("", ".jsonl")):
        parser.error("output or trace already exists")
    run_id = os.getenv("WIDE_SEARCH_RUN_ID") or uuid4().hex
    last = None

    def fetch(q, offset, size):
        nonlocal last
        if last is not None:
            time.sleep(max(0, a.delay - (time.monotonic() - last)))
        try:
            return request(q, offset, size, a)
        finally:
            last = time.monotonic()

    results = []
    for q in qs:
        row = collect(
            q, fetch, limit=a.max_results, size=a.size, start=a.start, cap=cap
        )
        row["span_id"] = uuid4().hex
        row["total_count" if gh else "total_results"] = row["total"]
        for event in row["trace"]:
            event.update(run_id=run_id, parent_id=row["span_id"], tool=source)
        results.append(row)
        if row["error"] in ("HTTP 429", "HTTP 403"):
            for pending in qs[len(results) :]:
                results.append(
                    dict(
                        query=pending,
                        items=[],
                        trace=[],
                        pages=0,
                        total=None,
                        returned=0,
                        partial=True,
                        error="skipped_after_limit",
                    )
                )
            break
    items = deduplicate(results)
    summary = dict(
        query_count=len(results),
        returned=sum(r["returned"] for r in results),
        unique=len(items),
        failed_queries=sum(bool(r["error"]) for r in results),
        incomplete_queries=sum(r["partial"] for r in results),
    )
    payload = dict(
        schema="wide-search." + source + ".v2",
        source=source,
        run_id=run_id,
        retrieved_at=now(),
        settings={
            k: v
            for k, v in vars(a).items()
            if k not in ("output", "query", "queries_file")
        },
        queries=results,
        items=items,
        summary=summary,
    )
    text = json.dumps(payload, ensure_ascii=False) + "\n"
    if a.output:
        with Path(a.output).open("x", encoding="utf8") as out:
            out.write(text)
        with Path(a.output + ".jsonl").open("x", encoding="utf8") as trace:
            for row in results:
                for event in row["trace"]:
                    print(json.dumps(event), file=trace)
        print(json.dumps(summary))
    else:
        sys.stdout.write(text)
    return int(bool(summary["incomplete_queries"]))
