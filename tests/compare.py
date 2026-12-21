"""Score final answer links separately from API candidates and tool availability."""

import argparse
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


def links(text):
    found = set()
    for u in re.findall(r"https?://[\w.-]+/[a-zA-Z0-9./_-]+", text):
        p = urlsplit(u)
        parts = p.path.lower().strip("/").rstrip(".").split("/")
        if (
            p.hostname == "github.com"
            and len(parts) >= 2
            and parts[0] not in ("search", "topics", "orgs")
        ):
            found.add("/".join(parts[:2]).removesuffix(".git"))
        if (
            p.hostname in ("arxiv.org", "www.arxiv.org")
            and len(parts) >= 2
            and parts[0] in ("pdf", "abs", "html")
        ):
            identifier = re.sub(r"v\d+$", "", parts[1].removesuffix(".pdf"))
            if re.fullmatch(r"\d{4}\.\d{4,5}", identifier):
                found.add(identifier)
        if p.hostname == "cli.github.com":
            found.add(p.hostname + p.path.rstrip("/"))
    return found


def score(doc, anchors):
    events = doc["events"]
    web = sum(e[0] == "item.completed" and e[1] == "web_search" for e in events)
    answer = doc["answer"]
    ids = links(answer)
    valid = bool(
        answer.strip()
        and "UNAVAILABLE" not in answer
        and doc["exit"] == 0
        and any(e[0] == "turn.completed" for e in events)
    )
    if doc["mode"] == "native" and not web:
        valid = False
    return dict(
        mode=doc["mode"],
        task=doc["tag"],
        seconds=doc["seconds"],
        web_events=web,
        ids=sorted(ids) if valid else None,
        hits=sorted(ids.intersection(anchors)) if valid else None,
        missing=sorted(set(anchors) - ids) if valid else None,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    for tag, _, anchors in json.loads(
        Path(__file__).with_name("cases.json").read_text(encoding="utf8")
    ):
        for path in sorted(args.directory.glob("*-" + tag + ".json")):
            doc = json.loads(path.read_text(encoding="utf8"))
            print(json.dumps(score(doc, anchors), ensure_ascii=False))
