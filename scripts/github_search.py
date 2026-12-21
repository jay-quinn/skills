"""Search public GitHub repositories. Use the existing gh session when available."""

import json
import os
import shutil
import subprocess
from urllib.request import urlopen, Request
from urllib.parse import urlencode
import sys
import importlib

# Keep the installed skill unchanged when called without python -B.
if __name__ == "__main__":
    sys.dont_write_bytecode = True
collect = importlib.import_module("collect")
run, deduplicate = collect.run, collect.deduplicate


def parse_response(payload):
    total, partial, items = (
        payload.get(k) for k in ("total_count", "incomplete_results", "items")
    )
    if (
        type(total) is not int
        or total < 0
        or type(partial) is not bool
        or not isinstance(items, list)
    ):
        raise ValueError("invalid search response")
    keys = "id full_name html_url description topics stargazers_count license pushed_at default_branch archived fork".split()
    if any(
        not x.get("id") or not x.get("full_name") or x.get("private") for x in items
    ):
        raise ValueError("invalid repository")
    return total, partial, [{k: x[k] for k in keys if k in x} for x in items]


def page(q, offset, size, args):
    params = dict(
        q=q if "is:public" in q.split() else q + " is:public",
        page=1 + offset // size,
        per_page=size,
    )
    if args.sort:
        params["sort"] = args.sort
    path = "search/repositories?" + urlencode(params)
    if shutil.which("gh") and (
        os.getenv("GH_TOKEN")
        or os.getenv("GITHUB_TOKEN")
        or subprocess.run(
            ["gh", "auth", "status", "--hostname", "github.com"],
            capture_output=True,
            timeout=10,
        ).returncode
        == 0
    ):
        res = subprocess.run(
            ["gh", "api", "--hostname", "github.com", path],
            capture_output=True,
            timeout=args.timeout,
            env={**os.environ, "GH_PROMPT_DISABLED": "1"},
        )
        if res.returncode:
            import re
            from urllib.error import HTTPError

            match = re.search(rb"HTTP (\d{3})", res.stderr)
            if match:
                raise HTTPError("", int(match[1]), "GitHub", {}, None)
            raise OSError("gh failed")
        return parse_response(json.loads(res.stdout))
    headers = {"User-Agent": "wide-search/2"}
    token = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    with urlopen(
        Request("https://api.github.com/" + path, headers=headers), timeout=args.timeout
    ) as resp:
        return parse_response(json.load(resp))


def request(q, offset, size, args):
    total, partial, items = page(q, offset, size, args)
    return total, partial, items[offset % size :]


if __name__ == "__main__":
    raise SystemExit(run("github", request))
