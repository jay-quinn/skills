"""Read arXiv Atom feeds with version-independent identifiers."""

import re
import xml.etree.ElementTree as ET
from urllib.parse import urlencode
from urllib.request import urlopen, Request
import sys
import importlib

# Keep the installed skill unchanged when called without python -B.
if __name__ == "__main__":
    sys.dont_write_bytecode = True
run = importlib.import_module("collect").run


def normalise_id(raw):
    return re.sub(r"v\d+$", "", raw.strip().split("/abs/")[-1])


def parse_atom(data):
    feed = ET.fromstring(data)
    total = int(feed.findtext("{*}totalResults", "-1"))
    if total < 0 or not feed.tag.endswith("}feed"):
        raise ValueError("missing total")
    entries = []
    for entry in feed.findall("{*}entry"):
        aid = normalise_id(entry.findtext("{*}id", ""))
        title = " ".join(entry.findtext("{*}title", "").split())
        if not re.fullmatch(r"(?:\d{4}\.\d{4,5}|[a-zA-Z.-]+/\d{7})", aid) or not title:
            raise ValueError("invalid entry or API error")
        entries.append(
            dict(
                id=aid,
                title=title,
                arxiv_url="https://arxiv.org/abs/" + aid,
                doi=entry.findtext("{*}doi", ""),
                summary=" ".join(entry.findtext("{*}summary", "").split()),
                published=entry.findtext("{*}published"),
                updated=entry.findtext("{*}updated"),
                authors=[node.text for node in entry.findall("{*}author/{*}name")],
                categories=[n.get("term") for n in entry.findall("{*}category")],
            )
        )
    return total, entries


def by_ids(identifiers, timeout):
    # Keep commas visible for the Atom API's id_list parameter.
    params = dict(id_list=",".join(identifiers), max_results=len(identifiers))
    return get_feed(params, timeout)


def request(q, offset, size, args):
    params = dict(
        search_query=q,
        start=offset,
        max_results=min(size, 30000 - offset),
        sortBy=args.sort_by,
        sortOrder=args.sort_order,
    )
    return get_feed(params, args.timeout)


def get_feed(params, timeout):
    url = "https://export.arxiv.org/api/query?" + urlencode(params, safe=",")
    with urlopen(
        Request(url, headers={"User-Agent": "wide-search/3"}), timeout=timeout
    ) as resp:
        total, items = parse_atom(resp.read())
    return total, False, items


if __name__ == "__main__":
    raise SystemExit(run("arxiv", request))
