"""Bounded first pages and evidence excerpts for a public research question."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from html import unescape
import json
import math
from pathlib import Path
import re
import sys
import time
from http.client import HTTPException
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen
from uuid import uuid4

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import arxiv_search
import github_search
import paper_index
from collect import collect


def fetch(source, query, timeout):
    if source == "ids":
        identifiers = query.split(",")
        _, partial, items = arxiv_search.by_ids(identifiers, timeout)
        indexed = {item["id"]: item for item in items}
        matched = [indexed[key] for key in identifiers if key in indexed]
        return len(matched), partial or len(matched) != len(items), matched
    if source == "github":
        return github_search.page(
            query, 0, 100, SimpleNamespace(sort=None, timeout=timeout)
        )
    if source == "arxiv":
        return arxiv_search.request(
            query,
            0,
            25,
            SimpleNamespace(
                timeout=timeout, sort_by="relevance", sort_order="descending"
            ),
        )
    if source == "paper":
        return None, True, paper_index.search(query, timeout, details=True)
    raise ValueError("unknown source")


def topic(text):
    """Broaden plain topics only. Leave quoted terms and search syntax intact."""
    parts = text.split()
    if (
        len(parts) >= 3
        and all(word.isalnum() for word in parts)
        and parts[-1].lower()
        in {
            "tool",
            "tools",
            "project",
            "projects",
            "library",
            "libraries",
            "framework",
            "frameworks",
            "server",
            "servers",
        }
    ):
        return " ".join(parts[:-1])
    return text


HAN = r"[\u3400-\u4dbf\u4e00-\u9fff]"


def terms(text):
    plain = re.sub(r"\b\w+:\S+", "", text.lower()).replace("_", " ")
    # Keep embedded identifiers such as CPU in a Chinese sentence searchable.
    return set(re.findall(HAN + r"+|[^\W\u3400-\u4dbf\u4e00-\u9fff]+", plain))


def excerpt(text, query, length=160, *, passages=1):
    parts = [
        " ".join(line.split())
        for line in re.split(r"\n|(?<=[.!?])\s+(?=[A-Z])", text)
        if line.strip()
    ]
    words = terms(query)
    if passages > 1:
        # A language switch or a download counter is not deployment evidence.
        parts = [
            line
            for line in parts
            if not line.startswith(("![", "[!"))
            and not re.fullmatch(
                r"(?:English|简体中文|繁體中文|中文)(?:\s*\|.*)?", line, re.I
            )
        ]

    def matches(line):
        tokens = terms(line)
        return {
            word
            for word in words
            if word in tokens
            or word + "s" in tokens
            or (word.endswith("s") and word[:-1] in tokens)
            or (re.fullmatch(HAN + "+", word) and word in line)
        }

    def weight(line):
        # README headings, badges, package names and example commands often
        # repeat the query without saying what the project does.
        noise = line.startswith(("#", "!", "[!", "~~~", "$ ", "pip ", "uvx ", "npm "))
        if passages > 1 and re.search(r"\[[\w.-]+\]|--\w+|=\w+", line):
            noise = False
        evidence = re.search(
            r"\b(?:supports?|search(?:es|ing)?|allows?|enables?|provides?|retriev\w+|"
            r"converts?|formats?|exports?|extract\w*|propose|introduce|present|achieve|outperform|evaluat\w*)\b",
            line,
            re.I,
        )
        found = matches(line)
        overlap = len(found)
        # Preserve concrete interface descriptions (tables and API lists).
        operation = (
            line.startswith(("|", "- ", "* ")) and bool(evidence) and overlap > 0
        )
        interface = operation and bool(re.match(r"^\|\s*\x60[\w.-]+\x60\s*\|", line))
        supported = bool(
            re.search(
                r"\b(?:supports?|formats?|extracts?|exports?|structure)\b|支持|内置|无需|安装|运行",
                line,
                re.I,
            )
        )
        return (
            bool(overlap),
            not noise,
            bool(overlap) or len(line) > 30,
            overlap + int(interface) + int(supported and line.startswith(("- ", "* "))),
            not noise and len(line) <= length,
            passages > 1 and bool(found & {"cpu", "gpu"}),
            supported and not interface,
            operation,
            not noise and len(line) > 35,
            bool(evidence),
            -line.count("http"),
            len(line) > 40,
        )

    if passages == 1:
        return max(parts, default="", key=weight)[:length]
    snippets = []
    # Pick complementary lines from the same README before asking for
    # another document. Remove a term only if it survived clipping.
    while parts and len(snippets) < passages:
        best = max(parts, key=weight)
        if snippets and not matches(best):
            break
        parts.remove(best)
        start = 0
        if len(best) > length:
            hit = next(
                (m for m in re.finditer(r"\w+", best.lower()) if matches(m[0])), None
            )
            if hit:
                # A continuous Chinese paragraph may be one regex match.
                token = hit[0]
                offset = min(
                    (token.find(w) for w in matches(token) if w in token), default=0
                )
                start = max(0, hit.start() + offset - length // 3)
        shown = ("…" if start else "") + best[start : start + length]
        if start + length < len(best):
            shown += "…"
        snippets.append(shown)
        words.difference_update(matches(shown))
        if not words:
            break
    return " / ".join(snippets)


def repo_order(row, focus):
    """Keep initial API hits and promote direct evidence further down the page."""
    words = terms(row["query"])
    intent = terms(focus) - words

    def relevance(pair):
        rank, item = pair
        # A query word in a linked article's URL says little about a tool.
        text = re.sub(r"https?://\S+", " ", item.get("description") or "")
        tokens = terms(item["full_name"].split("/")[-1] + " " + text)
        tokens |= {t[:-1] for t in tokens if t.endswith("s")}
        tokens |= {t[:-3] for t in tokens if t.endswith("ing")}
        coverage = len(words & tokens) / max(1, len(words))
        feature = len(intent & tokens) / max(1, len(intent))
        stars = min(1, math.log10(1 + item.get("stargazers_count", 0)) / 4)
        return (
            3 * coverage
            + 1.6 * feature
            + 0.6 * stars
            + 1.8 / (1 + rank / 6)
            + 0.25 * bool(text)
            - int(bool(item.get("archived")))
        )

    items = row["items"]
    # README-only evidence may not be repeated in the repository description.
    keep = 6 if re.search(r"\bin:[^\s]*readme\b", row["query"], re.I) else 4
    ranked = sorted(enumerate(items[keep:], keep), key=relevance, reverse=True)
    return items[:keep] + [item for _, item in ranked]


def ordered(row, focus=""):
    """Keep API relevance, favour direct matches and maintained projects."""
    if row["source"] == "ids":
        return row["items"]
    if row["source"] == "github":
        return repo_order(row, focus)
    words = terms(row["query"])

    def score(pair):
        rank, x = pair
        title = x["title"]
        overlap = len(terms(title) & words) / max(1, len(words))
        snippet = x.get("summary") or ""
        coverage = len(terms(snippet[:800]) & words) / max(1, len(words))
        return 2 * overlap + coverage + 2 / (1 + rank / 4)

    originals = row["items"]
    ranked = [x for _, x in sorted(enumerate(originals), key=score, reverse=True)]
    # Reserve one early slot for a matching overview without losing the top result.
    if len(words) > 1:
        for n, x in enumerate(ranked):
            title = terms(x["title"])
            if title & {"survey", "review", "overview"} and words <= title:
                if n > 2:
                    ranked.insert(2, ranked.pop(n))
                break
    return ranked


def prioritize_papers(results, rows, focus):
    """Reorder only discovery slots, keeping ID lookups and each query's lead."""

    def normalized(text):
        words = terms(text)
        return words | {
            word[:-1] for word in words if len(word) > 3 and word.endswith("s")
        }

    wanted = terms(focus)
    if not wanted:
        return results
    queries = [terms(row["query"]) for row in rows]
    seen = set()
    slots = []
    for i, item in enumerate(results):
        first = item["matches"][0]
        if rows[first]["source"] not in ("paper", "arxiv"):
            continue
        if first in seen:
            slots.append(i)
        seen.add(first)

    def relevant(item):
        title = item["title"].lower()
        abstract = (item.get("summary") or "")[:800].lower()
        headline = normalized(title)
        tokens = headline | normalized(abstract)
        for word in wanted:
            if re.fullmatch(HAN + "+", word):
                if word in title:
                    headline.add(word)
                if word in title or word in abstract:
                    tokens.add(word)
        overlap = len(tokens & wanted)
        if headline & wanted or overlap >= min(2, len(wanted)):
            return True
        # Preserve a specific title even if its terminology differs from focus.
        for index in item["matches"]:
            query = queries[index]
            if (len(query) > 1 and query <= headline) or (
                overlap and query and query <= tokens
            ):
                return True
        return False

    ranked = sorted((results[i] for i in slots), key=relevant, reverse=True)
    for i, item in zip(slots, ranked):
        results[i] = item
    return results


def shortlist(rows, focus=""):
    """Keep requested records first, then round robin across discovery queries."""
    unique = {}
    for i, row in enumerate(rows):
        if row["source"] == "ids":
            for item in row["items"]:
                unique.setdefault(
                    ("paper", item["id"]), dict(item, kind="paper", matches=[i])
                )
    queues = [iter(ordered(row, focus)) for row in rows]
    while True:
        previous = len(unique)
        for i, queue in enumerate(queues):
            kind = "repo" if rows[i]["source"] == "github" else "paper"
            for item in queue:
                key = (kind, item["id"])
                if key not in unique:
                    unique[key] = dict(item, kind=kind, matches=[i])
                    break
                found = unique[key]
                if i not in found["matches"]:
                    found["matches"].append(i)
                for k in ("repo", "summary", "doi"):
                    if item.get(k) and not found.get(k):
                        found[k] = item[k]
        if len(unique) == previous:
            break
    return prioritize_papers(list(unique.values()), rows, focus)


def valid_name(name):
    return bool(re.fullmatch(r"[\w.-]+/[\w.-]+", name)) and all(
        p not in (".", "..") for p in name.split("/")
    )


def abstract_repos(text):
    """Keep repository leads from the full abstract, with no extra requests."""
    links = {}
    for match in re.finditer(
        r"https?://github\.com/([a-z0-9-]+)/([a-z0-9_.-]+)", text, re.I
    ):
        org, repo = match.groups()
        if org.lower() in {"topics", "orgs", "search", "features", "collections"}:
            continue
        name = org + "/" + repo.rstrip(".").removesuffix(".git")
        if valid_name(name):
            links.setdefault(name.lower(), "https://github.com/" + name)
        if len(links) == 3:
            break
    return list(links.values())


def license_note(body):
    """Keep usage restrictions in context, without inferring an SPDX identifier."""
    restricted = re.compile(
        r"\b(?:non[- ]?commercial\w*|commercial (?:use|licen[cs]\w+)|"
        r"(?:research|evaluation|academic)(?: purposes?| use)? only|"
        r"(?:license|licence|by)-nc)\b|非商用|商业用途|商用授权|仅限(?:学术|研究|科研)",
        re.I,
    )
    notice = re.compile(
        r"\b(?:licensed under|(?:MIT|BSD|Apache|GPL|source code) licen[cs]e|"
        r"licen[cs]e\s*[:：]|Apache-2\.0|AGPL-3\.0|GPL-3\.0)|开源协议|许可协议",
        re.I,
    )
    heading = re.compile(
        r" {0,3}#{1,6}\s+[^\w#]*(?:licen[cs]e|许可证|许可协议|开源协议|라이선스)\s*#*\s*",
        re.I,
    )
    short_name = re.compile(
        r"(?:MIT|BSD-[23]-Clause|ISC|MPL-2\.0|Unlicense|Apache-2\.0|"
        r"[AL]?GPL-\d\.\d(?:-only|-or-later)?)\.?"
    )
    candidates = {}
    under_license = False
    fence = None
    for raw in body.splitlines():
        line = " ".join(raw.split())
        if not line:
            continue
        # A standalone name needs a heading, outside Markdown code examples.
        marker = re.match(r" {0,3}(\x60{3,}|~{3,})", raw)
        if marker:
            if fence is None:
                fence = marker[1]
            elif marker[1].startswith(fence) and not raw[marker.end() :].strip():
                fence = None
        indented = raw.startswith(("    ", "\t"))
        example = marker or fence or indented
        short = None
        if under_license and not example:
            short = short_name.fullmatch(line.strip("*_\x60")) or re.search(
                r"\b[A-Z][A-Za-z0-9.-]+\s+(?:라이선스|许可证)", line
            )
        under_license = not example and bool(heading.fullmatch(raw))
        limit = restricted.search(line)
        # Never hide a use restriction, even inside a quoted example.
        match = limit or short or (not example and notice.search(line))
        if match:
            start = max(0, match.start() - 70)
            snippet = ("…" if start else "") + line[start : start + 188]
            if start + 188 < len(line):
                snippet += "…"
            candidates.setdefault(snippet, bool(limit))
    # README text may describe a dependency, model weights, or the code itself.
    ranked = sorted(candidates, key=candidates.get, reverse=True)
    return " / ".join(ranked[:2])


README_LIMIT = 256_000
DIRECTORY_LIMIT = 2 * 1024 * 1024
DIRECTORY_ENTRY = re.compile(
    r"(?<!!)\[([^\[\]\n]{1,160})\]\(https://github\.com/"
    r"([a-z0-9][a-z0-9-]{0,38}/[a-z0-9_.-]{1,104})/?\)",
    re.I | re.ASCII,
)


def is_directory(name, start):
    """Only extend a read for likely project lists, never follow their links."""
    slug = name.partition("/")[2]
    return bool(
        re.match(r"awesome(?:[-_]|$)", slug, re.I)
        or re.search(rb"(?im)^#\s+(?:awesome\b|(?:a )?curated list of\b)", start[:4096])
    )


def directory_leads(body, owner, query):
    """Return focused, unverified list entries with their own descriptions."""
    words = terms(query)
    if not words:
        return []
    candidates = {}
    for line in body.splitlines():
        if len(line) > 4096 or not line.lstrip().startswith(("- ", "* ", "+ ", "|")):
            continue
        # Links from badges, issues, and multi-project comparisons cannot
        # establish which repository a description belongs to.
        clean = re.sub(r"!\[[^\]\n]*\]\([^)\n]*\)", "", line)
        if clean.lower().count("github.com/") != 1:
            continue
        entry = DIRECTORY_ENTRY.search(clean)
        if not entry:
            continue
        name = re.sub(r"\.git$", "", entry[2], flags=re.I)
        key = name.lower()
        if (
            not valid_name(name)
            or key == owner.lower()
            or key.partition("/")[0]
            in {
                "topics",
                "orgs",
                "search",
                "features",
                "collections",
                "users",
                "marketplace",
            }
        ):
            continue
        text = re.sub(
            r"\[[^\]]*\]\([^)\n]*\)|<[^>]*>|https?://\S+", " ", clean[entry.end() :]
        )
        text = " ".join(text.strip(" |*:-\t").split())
        tokens = terms(text)
        tokens.update({word[:-1] for word in tokens if word.endswith("s")})
        inline = (words & tokens) | {
            word for word in words if re.fullmatch(HAN + "+", word) and word in text
        }
        slug = terms(name.partition("/")[2])
        matches = inline | (slug & words)
        if not inline or len(matches) < min(2, len(words)):
            continue
        # A pair of words in both the slug and description breaks ties.
        rank = (len(matches), len(inline), len(slug & inline) >= 2)
        if key not in candidates or rank > candidates[key][0]:
            candidates[key] = (rank, dict(name=name, excerpt=text[:180]))
    ranked = sorted(candidates.values(), key=lambda pair: pair[0], reverse=True)
    return [entry for _, entry in ranked[:8]]


def verify(item, query, timeout):
    if item["kind"] == "repo":
        name = item["full_name"]
        if not valid_name(name):
            raise ValueError("invalid name")
        url = f"https://raw.githubusercontent.com/{name}/HEAD/README.md"
    else:
        url = "https://arxiv.org/abs/" + quote(item["id"], safe="/")
    with urlopen(
        Request(url, headers={"User-Agent": "wide-search/3"}), timeout=timeout
    ) as resp:
        maximum = README_LIMIT
        raw = resp.read(maximum + 1)
        directory = item["kind"] == "repo" and is_directory(name, raw)
        if directory and query.strip() and len(raw) > maximum:
            maximum = DIRECTORY_LIMIT
            raw += resp.read(maximum + 1 - len(raw))
    truncated = len(raw) > maximum
    body = raw[:maximum].decode("utf8", "replace")
    if directory:
        # A partial final line could turn a clipped URL into a different name.
        complete = body.rpartition("\n")[0] if truncated else body
        related = directory_leads(complete, name, query)
        return dict(
            url=url,
            excerpt="Project directory, not individual project documentation.",
            related_repos=related,
            truncated=truncated,
        )
    if item["kind"] == "paper":
        abstract = re.search(
            r'<blockquote[^>]*class="abstract[^"]*"[^>]*>(.*?)</blockquote>', body, re.S
        )
        if not abstract:
            raise ValueError("missing abstract")
        body = " ".join(unescape(re.sub(r"<[^>]+>", " ", abstract[1])).split())
    else:
        raw_readme = body
        body = re.sub(r"!\[[^\]\n]*\]\([^)\n]*\)", "", body)
        body = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", body)
        body = re.sub(r"<[^>]+>", " ", body)
    links = []
    if item["kind"] == "repo":
        links = list(
            dict.fromkeys(
                re.findall(
                    r"(?<![\w./@-])(?:(?:https?://)?(?:www\.)?arxiv\.org/"
                    r"(?:abs|pdf|html)/|arxiv[.: \t]+)"
                    r"(\d{2}(?:0[1-9]|1[0-2])\.\d{4,5})(?:v[1-9]\d*)?"
                    r"(?:\.pdf)?(?![\w/-]|\.\w)",
                    raw_readme,
                    re.I,
                )
            )
        )[:3]
    proof = (
        excerpt(body, query, 156, passages=3)
        if item["kind"] == "repo"
        else excerpt(body, query, 215, passages=2)
    )
    if not proof:
        raise ValueError("empty excerpt")
    evidence = dict(url=url, excerpt=proof, linked_papers=links, truncated=truncated)
    if item["kind"] == "repo":
        note = license_note(body)
        if note:
            evidence["license_note"] = note
    return evidence


def id_list(text):
    raw = text.split(",")
    if not all(re.fullmatch(r"\d{4}\.\d{4,5}(?:v[1-9]\d*)?", s.strip()) for s in raw):
        raise ValueError("use comma-separated modern arXiv IDs")
    ids = list(dict.fromkeys(arxiv_search.normalise_id(s) for s in raw))
    if len(ids) > 12:
        raise ValueError("at most 12 different IDs per list")
    return ",".join(ids)


def search(tasks, *, budget=4, check=0, limit=None, timeout=10, readmes=(), focus=""):
    normalize = {"github": topic, "ids": id_list}
    tasks = list(
        dict.fromkeys(
            (s, normalize[s](q.strip()) if s in normalize else q.strip())
            for s, q in tasks
        )
    )
    if limit is None:
        # A full id_list would otherwise hide every implementation.
        sources = {source for source, _ in tasks}
        limit = 20 if {"github", "ids"} <= sources else 12
    direct = {}
    for name in readmes:
        if not valid_name(name):
            raise ValueError("expected owner/repository")
        direct.setdefault(
            name.lower(), dict(kind="repo", id=name.lower(), full_name=name)
        )
    if (
        not (tasks or direct)
        or (not tasks and check)
        or any(not q or s not in ("github", "paper", "arxiv", "ids") for s, q in tasks)
        or not 1 <= budget <= 12
        or not 0 <= check <= limit <= 30
        or not limit
        or len(tasks) + check + len(direct) > budget
        or not 0 < timeout <= 30
    ):
        raise ValueError(
            "provide nonempty queries, 1-30 results and a sufficient budget (max 12)"
        )
    started = time.monotonic()
    run_id = uuid4().hex
    rows = [None] * len(tasks)

    def service(s):
        return "arxiv" if s == "ids" else s

    def lane(source):
        previous = None
        blocked = False
        size = 100 if source == "github" else 25
        for i, (s, query) in enumerate(tasks):
            if service(s) != source:
                continue
            if blocked:
                row = dict(
                    query=query,
                    items=[],
                    total=None,
                    returned=0,
                    error="skipped_after_limit",
                    partial=True,
                    trace=[],
                    pages=0,
                )
            else:
                delay = {"arxiv": 3.1, "github": 2.1, "paper": 0.2}[source]
                if previous is not None:
                    time.sleep(max(0, delay - (time.monotonic() - previous)))
                row = collect(
                    query,
                    lambda q, *_: fetch(s, q, timeout),
                    limit=size,
                    size=size,
                    cap=1000 if s == "github" else 30000,
                )
                previous = time.monotonic()
                blocked = row["error"] in ("HTTP 429", "HTTP 403")
            if s == "ids":
                found = {item["id"] for item in row["items"]}
                row["missing_ids"] = [x for x in query.split(",") if x not in found]
                row["partial"] |= bool(row["missing_ids"])
            row.update(source=s, span_id=uuid4().hex, parent_id=run_id)
            for event in row["trace"]:
                event.update(parent_id=row["span_id"], tool=s, run_id=run_id)
            rows[i] = row

    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lane, dict.fromkeys(service(s) for s, _ in tasks)))
    unique = shortlist(rows, focus)
    shown_ids = {x["id"] for x in unique[:limit] if x["kind"] == "paper"}
    for row in rows:
        if row["source"] == "ids":
            row["verified_not_shown"] = [
                x["id"] for x in row["items"] if x["id"] not in shown_ids
            ]
    checks = []
    paused = set()
    last_arxiv = (
        time.monotonic() if any(service(s) == "arxiv" for s, _ in tasks) else None
    )
    if any(
        service(r["source"]) == "arxiv" and r["error"] in ("HTTP 403", "HTTP 429")
        for r in rows
    ):
        paused.add("paper")
    targets = list(direct.values())
    targets.extend(
        x for x in unique[:check] if x.get("full_name", "").lower() not in direct
    )
    for item in targets:
        if item["kind"] in paused:
            continue
        if item["kind"] == "paper" and last_arxiv is not None:
            time.sleep(max(0, 3.1 - (time.monotonic() - last_arxiv)))
        begin = time.monotonic()
        evidence = dict(
            id=item["id"],
            name=item.get("full_name", item["id"]),
            span_id=uuid4().hex,
            parent_id=run_id,
            tool="readme" if item["kind"] == "repo" else "abstract",
            error=None,
        )
        try:
            query = rows[item["matches"][0]]["query"] if "matches" in item else ""
            evidence.update(verify(item, focus or query, timeout))
        except HTTPError as exc:
            evidence["error"] = f"HTTP {exc.code}"
            if exc.code in (403, 429):
                paused.add(item["kind"])
        except (HTTPException, OSError, ValueError) as exc:
            evidence["error"] = type(exc).__name__
        if item["kind"] == "paper":
            last_arxiv = time.monotonic()
        evidence["duration_ms"] = round((time.monotonic() - begin) * 1000)
        checks.append(evidence)
    return dict(
        run_id=run_id,
        finished_at=datetime.now(timezone.utc).isoformat(),
        duration_ms=round((time.monotonic() - started) * 1000),
        queries=rows,
        requests=sum(len(r["trace"]) for r in rows) + len(checks),
        budget=budget,
        partial=any(r["partial"] for r in rows)
        or any(c["error"] or c.get("truncated") for c in checks)
        or len(checks) < len(targets)
        or len(unique) < check,
        received=sum(r["returned"] for r in rows),
        unique=len(unique),
        results=unique[:limit],
        checks=checks,
    )


def render(r):
    lines = [
        f"requests={r['requests']}/{r['budget']} received={r['received']} unique={r['unique']} shown={len(r['results'])} partial={r['partial']} ms={r['duration_ms']} run_id={r['run_id']}"
    ]
    for i, q in enumerate(r["queries"]):
        total = q["total"] if q["total"] is not None else "?"
        lines.append(
            f"Q{i + 1} {q['source']} {q['query']} {q['returned']}/{total} {q['error'] or ('partial' if q['partial'] else 'ok')}"
        )
        if q.get("missing_ids"):
            lines.append("missing=" + ",".join(q["missing_ids"]))
        if q.get("verified_not_shown"):
            lines.append("verified_not_shown=" + ",".join(q["verified_not_shown"]))
    for item in r["results"]:
        i = item["matches"][0]
        q = r["queries"][i]["query"]
        tag = ",".join(str(a + 1) for a in item["matches"])
        if item["kind"] == "repo":
            # The first sentence identifies the project, subsequent clauses
            # often qualify offline support, setup requirements or capabilities.
            description = " ".join((item.get("description") or "").split())[:250]
            license_id = (item.get("license") or {}).get("spdx_id") or "?"
            archived = " archived" if item.get("archived") else ""
            text = f"https://github.com/{item['full_name']} {license_id}{archived} | {description}"
        else:
            summary = " ".join((item.get("summary") or "").split())
            if r["queries"][i]["source"] == "ids":
                snippet = excerpt(summary, item["title"], 215, passages=2)
            else:
                snippet = excerpt(summary, q, 240)
            # Keep each title beside its canonical link for direct citation.
            url = "https://arxiv.org/abs/" + quote(item["id"], safe="/")
            text = f"{item['title']} | {url} {item.get('repo', '')} | {snippet}"
            cited = [
                url
                for url in abstract_repos(summary)
                if url.lower() not in text.lower()
            ]
            if cited:
                text += " | abstract links (verify attribution): " + ", ".join(cited)
        lines.append(f"[{tag}] " + " ".join(text.split()))
    for c in r["checks"]:
        name = c["name"]
        if c["tool"] == "readme" and not c["error"]:
            name = "https://github.com/" + name
        lines.append(
            f"{c['tool']} {name} {c.get('url', '')} {c['error'] or c['excerpt']}"
        )
        if c.get("truncated"):
            lines.append("truncated: only the beginning of this document was read")
        if c.get("related_repos"):
            lines.append("directory leads (unverified):")
            for entry in c["related_repos"]:
                lines.append(f"https://github.com/{entry['name']} | {entry['excerpt']}")
        if c.get("license_note"):
            lines.append("README license (check scope): " + c["license_note"])
        if c.get("linked_papers"):
            lines.append(
                "README links (verify attribution): "
                + ", ".join(
                    "https://arxiv.org/abs/" + aid for aid in c["linked_papers"]
                )
            )
    return "\n".join(lines)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for source in ("repo", "paper", "arxiv", "ids"):
        p.add_argument("--" + source, action="append", default=[])
    p.add_argument("--check", type=int, default=0)
    p.add_argument("--readme", action="append", default=[], metavar="OWNER/REPO")
    p.add_argument(
        "--focus", default="", help="domain terms for ranking and evidence excerpts"
    )
    p.add_argument("--budget", type=int, default=4)
    p.add_argument(
        "--limit", type=int, help="shown items (20 for --repo with --ids, else 12)"
    )
    p.add_argument("--timeout", type=float, default=10)
    p.add_argument("--output", type=Path)
    a = p.parse_args()
    jobs = [
        (s, q)
        for s, qs in (
            ("github", a.repo),
            ("paper", a.paper),
            ("arxiv", a.arxiv),
            ("ids", a.ids),
        )
        for q in qs
    ]
    try:
        if a.output and a.output.exists():
            p.error("output exists")
        r = search(
            jobs,
            budget=a.budget,
            check=a.check,
            limit=a.limit,
            timeout=a.timeout,
            readmes=a.readme,
            focus=a.focus,
        )
        if a.output:
            with a.output.open("x", encoding="utf8") as file:
                json.dump(r, file, ensure_ascii=False)
    except (OSError, ValueError) as exc:
        p.error(str(exc))
    print(render(r))
    return int(r["partial"])


if __name__ == "__main__":
    sys.exit(main())
