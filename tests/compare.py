"""Score final answer links separately from API candidates and tool availability."""

import argparse
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from benchmark import counts, prompt, questions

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


def review_paper_labels(answer):
    """Flag different link texts for one ID before deduplication. Review by hand."""
    names = {}
    for label, url in re.findall(
        r"\[([^\[\]\n]+)\]\((https?://(?:www\.)?arxiv\.org/(?:abs|pdf|html)/[^)\s]+)\)",
        answer,
        re.I,
    ):
        label = " ".join(label.strip(" *\x60").split())
        if not label or re.fullmatch(
            r"(?:(?:原|官方)?(?:论文|原文)(?:链接|摘要|全文)?|摘要|全文|"
            r"arxiv|paper|pdf|link|abstract|[\d.]+(?:v\d+)?)",
            label,
            re.I,
        ):
            continue
        for key in links(url):
            names.setdefault(key, set()).add(label)
    return {key: sorted(labels) for key, labels in names.items() if len(labels) > 1}


def score(doc, anchors):
    events = doc["events"]
    web = [e for e in events if e[:2] == ["item.completed", "web_search"]]
    answer = doc["answer"]
    ids = links(answer)
    # Explicit all-source failure is not evidence, even when the answer
    # contains identifiers supplied from memory. Review partial cases by hand.
    no_evidence = re.search(
        r"(?:本轮|本次)(?:所有|全部)?(?:公开|联网|网络)?(?:查询|检索|请求)"
        r"(?:全部失败|均失败|均未成功|未取得可读的核验结果|未获得任何可用结果)"
        r"|(?:全部|所有)(?:公开|联网|网络)?请求(?:均|都)?失败"
        r"|(?:本次|本轮)(?:联网|原文)?检索结果解析失败[，。]\s*"
        r"以下(?:根据|依据)已有(?:论文)?知识整理"
        r"|检索服务均未返回可用资料[，。]\s*以下(?:根据|依据)已有知识整理"
        r"|返回结果解析失败[^。\n]*。\s*以上[^。，\n]{0,12}(?:根据|依据)已有知识整理"
        r"[^。\n]*未完成(?:本次)?(?:联网|在线)(?:验证|核验)"
        r"|本轮工具结果未能成功提取正文[，。](?:因此)?上述[^。，\n]{0,20}"
        r"(?:根据|依据)已有(?:论文)?知识整理",
        answer,
    ) or re.search(
        r"(?:未能?|没有)(?:返回|取得|获取|读到|获得)(?:任何)?可读(?:取)?的?"
        r"(?:页面内容|资料|内容|正文|结果)[。，]\s*(?:以上|上述|以下)"
        r"(?:依据|内容|结论)?(?:均|全部)?(?:来自|基于|根据|依据)(?:已有|既有)(?:论文)?知识",
        answer,
    )
    valid = bool(
        answer.strip()
        and "UNAVAILABLE" not in answer
        and doc["exit"] == 0
        and not doc.get("timed_out")
        and doc["seconds"] <= doc.get("timeout", float("inf"))
        and not no_evidence
        and any(e[0] == "turn.completed" for e in events)
    )
    spawned, waits = counts(events)
    if doc["mode"] == "native" and (
        not any(len(e) < 4 or e[3] in ("completed", None) for e in web)
        or len(web) > 4
        or spawned
        or any(e[1] in ("command_execution", "mcp_tool_call") for e in events)
    ):
        valid = False
    return dict(
        spawned=spawned,
        waits=waits,
        timed_out=doc.get("timed_out", doc["exit"] == 124),
        mode=doc["mode"],
        task=doc["tag"],
        seconds=doc["seconds"],
        web_events=len(web),
        review_paper_labels=review_paper_labels(answer),
        observed_requests=len(web) + sum(b["requests"] for b in doc.get("batches", [])),
        ids=sorted(ids) if valid else None,
        hits=sorted(ids.intersection(anchors)) if valid else None,
        missing=sorted(set(anchors) - ids) if valid else None,
    )


def evaluate_pair(normal, skill, anchors):
    left, right = [score(d, anchors) for d in (normal, skill)]
    failures = []
    if left["task"] != right["task"] or (left["mode"], right["mode"]) != (
        "normal",
        "skill",
    ):
        failures.append("mismatched arms")
    if (
        normal.get("budget") != 4
        or skill.get("budget") != 4
        or not normal.get("timeout")
        or normal.get("timeout") != skill.get("timeout")
    ):
        failures.append("different budgets")
    if left["observed_requests"] > 4 or right["observed_requests"] > 4:
        failures.append("observed excess requests")
    if right["spawned"] and right["observed_requests"] > 3:
        failures.append("parent exceeded reserved share")
    if not left["ids"] or not right["ids"]:
        failures.append("no valid cited answer")
    if not normal.get("command_sha256") or normal["command_sha256"] != skill.get(
        "command_sha256"
    ):
        failures.append("different CLI flags or executable")
    if left["spawned"] or normal.get("scripts"):
        failures.append("control used agents or skill scripts")
    if len(right["hits"] or []) < len(left["hits"] or []):
        failures.append("lost anchors")
    if right["task"] == "quick":
        if right["spawned"] or right["seconds"] > 1.2 * left["seconds"]:
            failures.append("quick routing or latency")
        if any(
            not arm["hits"] or not re.search(r"(?<![0-9])30(?![0-9])", doc["answer"])
            for arm, doc in ((left, normal), (right, skill))
        ):
            failures.append("quick fact")
    else:
        if right["seconds"] > 180:
            failures.append("over 180 seconds")
        if right["spawned"] != 1:
            failures.append("expected parent and one independent child")
    return dict(task=right["task"], normal=left, skill=right, failures=failures)


def pairs(directory):
    rows = []
    versions = set()
    settings = set()
    for tag, question, anchors in questions():
        docs = []
        errors = []
        for mode in ("normal", "skill"):
            path = directory / f"{mode}-{tag}.json"
            if path.is_file():
                doc = json.loads(path.read_text(encoding="utf8"))
                if doc["tag"] == tag:
                    docs.append(doc)
                    settings.add((doc.get("command_sha256"), doc.get("timeout")))
                    text = prompt(mode, question, doc.get("location") == "temporary")
                    if (
                        doc.get("prompt_sha256")
                        != hashlib.sha256(text.encode()).hexdigest()
                    ):
                        errors.append("unexpected prompt")
                    if mode == "skill":
                        versions.add((doc.get("entry_sha256"), doc.get("location")))
                        if not doc.get("entry_sha256"):
                            errors.append("unknown skill version")
        if len(docs) != 2:
            rows.append(dict(task=tag, failures=["missing matched run"]))
        else:
            rows.append(evaluate_pair(*docs, anchors))
            rows[-1]["failures"].extend(errors)
    if len(versions) > 1:
        rows[0]["failures"].append("mixed skill versions or locations")
    if len(settings) > 1:
        rows[0]["failures"].append("mixed CLI settings across tasks")
    return rows


def verdict(rows):
    """No substitution of missing runs or best-of repeats for paired data."""
    matched = {row["task"] for row in rows}
    required = {tag for tag, _, _ in questions()}
    if (
        matched != required
        or len(rows) != len(required)
        or any(row["failures"] for row in rows)
    ):
        return dict(passed=False, reason="incomplete or failed pair")
    tasks = [row for row in rows if row["task"] != "quick"]
    times = [
        sum(Decimal(str(row[arm]["seconds"])) for row in tasks)
        for arm in ("normal", "skill")
    ]
    hits = [sum(len(row[arm]["hits"]) for row in tasks) for arm in ("normal", "skill")]
    faster = times[1] <= times[0] * Decimal("0.8")
    broader = hits[1] >= hits[0] + 3 and times[1] <= times[0]
    return dict(
        passed=faster or broader,
        normal_seconds=float(times[0]),
        skill_seconds=float(times[1]),
        normal_hits=hits[0],
        skill_hits=hits[1],
        faster=faster,
        broader=broader,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument(
        "--gate",
        action="store_true",
        help="Check every paired standard task, including the holdout",
    )
    args = parser.parse_args()
    if args.gate:
        rows = pairs(args.directory)
        summary = verdict(rows)
        print(
            json.dumps(dict(summary=summary, pairs=rows), ensure_ascii=False, indent=1)
        )
        return int(not summary["passed"])
    for tag, _, anchors in questions():
        for path in sorted(args.directory.glob("*-" + tag + ".json")):
            doc = json.loads(path.read_text(encoding="utf8"))
            print(json.dumps(score(doc, anchors), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
