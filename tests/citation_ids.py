"""Recognize stable public citation IDs for trial diagnostics and scoring."""

import re
from urllib.parse import urlsplit

# Same public repositories before / after a verified GitHub redirect.
ALIASES = {
    "vibrantlabsai/ragas": "explodinggradients/ragas",
    "vikparuchuri/marker": "datalab-to/marker",
    "ds4sd/docling": "docling-project/docling",
}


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
            repo = "/".join(parts[:2]).removesuffix(".git")
            found.add(ALIASES.get(repo, repo))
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
