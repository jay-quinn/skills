"""Combine stable identifiers, preserving provenance and gaps."""

import argparse
import json
import re
from pathlib import Path


def keys(source, item):
    if source == "github":
        name = item.get("full_name") or item["html_url"].split("github.com/")[-1]
        return {
            "repo:" + name.lower().strip("/").removesuffix(".git"),
            "github:" + str(item["id"]),
        }
    values = set()
    aid = item.get("arxiv_id") or (item.get("id") if source == "arxiv" else "")
    doi = re.sub(
        r"^(?:https?://(?:dx\.)?doi.org/|doi:\s*)",
        "",
        (item.get("doi") or "").strip().lower(),
    )
    if doi.startswith("10.48550/arxiv."):
        aid = doi.removeprefix("10.48550/arxiv.")
    if aid:
        values.add("arxiv:" + re.sub(r"v\d+$", "", aid.split("/abs/")[-1].lower()))
    if doi:
        values.add("doi:" + doi)
    if not values:
        raise ValueError("missing stable ID")
    return values


def summarize(documents):
    lookup = {}
    groups = {}
    queries = []
    errors = missing = received = 0
    for d, doc in enumerate(documents):
        source = doc["source"]
        if not doc.get("queries"):
            if "summary" not in doc:
                raise ValueError("missing query details")
            errors += doc["summary"].get("failed_queries", 0)
            missing += max(1, doc["summary"]["query_count"])
            continue
        for row in doc["queries"]:
            queries.append(
                dict(
                    source=source,
                    **{k: v for k, v in row.items() if k not in ("items", "trace")},
                )
            )
            errors += int(bool(row["error"]))
            missing += int(
                bool(
                    row["partial"]
                    or row["error"]
                    or row.get("has_more")
                    or row.get("incomplete_results")
                    or row.get("total") != len(row["items"])
                    or row["returned"] != len(row["items"])
                )
            )
            for item in row["items"]:
                received += 1
                ids = keys(source, item)
                merged = {lookup[k] for k in ids if k in lookup}
                key = min(merged, default=received)
                group = groups.setdefault(key, dict(ids=set(), queries=set()))
                for other in merged - {key}:
                    prior = groups.pop(other)
                    for field in group:
                        group[field].update(prior[field])
                group["ids"].update(ids)
                group["queries"].add(len(queries))
                for alias in group["ids"]:
                    lookup[alias] = key
    return dict(
        query_count=len(queries)
        + sum(d["summary"]["query_count"] for d in documents if not d.get("queries")),
        returned=received,
        unique=len(groups),
        duplicates=received - len(groups),
        failed_queries=errors,
        incomplete_queries=missing,
        coverage_complete=bool(queries) and not missing and not errors,
        queries=queries,
        groups=[{k: sorted(v) for k, v in g.items()} for g in groups.values()],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+")
    parser.add_argument("--output")
    a = parser.parse_args()
    try:
        summary = summarize(
            [json.loads(Path(p).read_text(encoding="utf-8-sig")) for p in a.inputs]
        )
        text = json.dumps(summary, ensure_ascii=False, indent=2)
        if a.output:
            with open(a.output, "x", encoding="utf8") as out:
                out.write(text + "\n")
            print({k: v for k, v in summary.items() if k not in ("queries", "groups")})
        else:
            print(text)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
        parser.error(str(e))
    raise SystemExit(int(not summary["coverage_complete"]))
