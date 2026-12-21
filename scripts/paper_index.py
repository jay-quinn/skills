"""One bounded Hugging Face Papers search. The index does not report a total."""

import argparse
import json
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError


def parse(data):
    if not isinstance(data, list):
        raise ValueError("unexpected paper list")
    items = {}
    for entry in data:
        paper = entry["paper"]
        aid = paper["id"]
        if not re.fullmatch(r"\d{4}\.\d{4,5}", aid) or not paper["title"]:
            raise ValueError("invalid paper")
        items[aid] = dict(
            id=aid,
            arxiv_id=aid,
            title=paper["title"],
            arxiv_url="https://arxiv.org/abs/" + aid,
        )
    return list(items.values())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--query", required=True)
    q = p.parse_args().query.strip()
    if not q:
        p.error("provide a public topic")
    url = "https://huggingface.co/api/papers/search?" + urlencode({"q": q, "limit": 25})
    row = dict(query=q, total=None, partial=True, items=[], error=None, pages=0)
    try:
        with urlopen(
            Request(url, headers={"User-Agent": "wide-search/2"}), timeout=15
        ) as response:
            row.update(items=parse(json.load(response)), pages=1)
    except HTTPError as exc:
        row["error"] = f"HTTP {exc.code}"
    except (OSError, ValueError, TypeError, KeyError) as exc:
        row["error"] = type(exc).__name__
    row["returned"] = len(row["items"])
    print(json.dumps(dict(source="hf_papers", queries=[row]), ensure_ascii=False))
    return 1  # Unknown total is always partial, even after a successful request.


if __name__ == "__main__":
    raise SystemExit(main())
