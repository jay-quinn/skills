"""Run a matched, time-stamped Codex trial. Uses the current login and model quota."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from uuid import uuid4

from citation_ids import links

ROOT = Path(__file__).resolve().parent
HEADS = {
    "native": "只用内置 web_search。若不可用只回 UNAVAILABLE，不得用其他工具或猜测。",
    "normal": "用普通 Codex 联网检索，允许公开接口。不要调用 wide-search 和子 Agent。",
    "skill": "使用 $wide-search 检索。",
}
COMMON = (
    "只查公开资料，禁止修改项目和配置、读取其他会话或测试文件。"
    "复杂题合计最多四次公开请求，包含翻页和核验，最多列 12 项。每项附依据，最后简述查询和缺口。"
    "普通题一句话。"
)


def questions():
    return [
        case
        for name in ("cases.json", "holdout.json")
        for case in json.loads((ROOT / name).read_text(encoding="utf8"))
    ]


def prompt(mode, question, local=False):
    where = (
        "本次使用当前目录 .agents/skills/wide-search/SKILL.md。"
        if mode == "skill" and local
        else ""
    )
    return HEADS[mode] + where + question + COMMON


def batch_diagnostics(output):
    """Keep counts and recognized error codes, never query or evidence text."""
    errors = []
    checks = {}
    for line in output.splitlines():
        check = re.match(r"^(readme|abstract) \S+ ", line)
        if check:
            name = check[1]
            checks[name] = checks.get(name, 0) + 1
            detail = line[check.end() :].strip()
        elif query := re.fullmatch(
            r"Q\d+ (?:github|ids|paper|arxiv) .+ \d+/(?:\d+|\?) (.+)", line
        ):
            detail = query[1]
        else:
            continue
        if re.fullmatch(
            r"HTTP [45]\d\d|(?:Timeout|Connection|Value|Parse|URL|OS|HTTP)Error|"
            r"IncompleteRead|TimeoutExpired|short_page|skipped_after_limit",
            detail,
        ):
            errors.append(detail)
    return dict(errors=errors, checks=checks)


def observe(result, line, start):
    try:
        event = json.loads(line)
    except ValueError:
        return
    item = event.get("item") or {}
    kind = event.get("type")
    row = [
        kind,
        item.get("type", ""),
        item.get("tool"),
        item.get("status"),
        item.get("id"),
        event.get("usage"),
        round(time.perf_counter() - start, 3),
    ]
    result["events"].append(row)
    if kind == "item.completed" and row[1] in (
        "collab_tool_call",
        "sub_agent_activity",
    ):
        observed = result.setdefault("child_status", [])
        states = item.get("agents_states") or item.get("agentsStates") or {}
        if isinstance(states, dict):
            values = [v.get("status") for v in states.values() if isinstance(v, dict)]
            if row[1] == "sub_agent_activity":
                values.append(item.get("kind"))
            for value in values:
                if value in (
                    "started",
                    "interacted",
                    "running",
                    "interrupted",
                    "errored",
                    "completed",
                    "shutdown",
                ):
                    observed.append(value)
    if kind == "item.completed" and row[1] == "agent_message":
        # A late child receipt can prompt a second message. Keep only the
        # public IDs from the preceding one for review, never for scoring.
        previous = result.get("answer", "")
        if previous and (ids := links(previous)):
            result.setdefault("earlier_citations", []).append(
                dict(item_id=result.get("answer_item_id"), ids=sorted(ids))
            )
        result["answer_item_id"] = row[4]
        result["answer"] = item.get("text") or ""
    if kind == "item.completed" and row[1] == "command_execution":
        command = str(item.get("command", "")).lower().replace("\\", "/")
        features = {
            "entry": "skill.md",
            "batch": "batch_search.py",
            "cli_help": "--help",
            "web_request": "invoke-webrequest",
            "curl": "curl",
            "python": "python",
            "powershell_filter": "select-string",
            "ripgrep": "rg ",
            "github_cli": "gh ",
            "http_client": "urlopen",
        }
        result.setdefault("commands", []).append(
            dict(
                item_id=row[4],
                exit=item.get("exit_code"),
                categories=[
                    name for name, token in features.items() if token in command
                ],
            )
        )
        # A shell command can print multiple independent batch summaries.
        output = str(item.get("aggregated_output", ""))
        batches = list(
            re.finditer(
                r"(?m)^requests=(\d+)/(\d+) received=(\d+) unique=(\d+) shown=(\d+) "
                r"partial=(True|False) ms=(\d+) run_id=([a-f0-9]{32})[ \t\r]*$",
                output,
            )
        )
        for i, match in enumerate(batches):
            end = batches[i + 1].start() if i + 1 < len(batches) else len(output)
            result.setdefault("batches", []).append(
                dict(
                    parent_id=result["run_id"],
                    item_id=row[4],
                    run_id=match[8],
                    requests=int(match[1]),
                    budget=int(match[2]),
                    received=int(match[3]),
                    unique=int(match[4]),
                    shown=int(match[5]),
                    partial=match[6] == "True",
                    duration_ms=int(match[7]),
                    **batch_diagnostics(output[match.end() : end]),
                )
            )
    if kind == "item.started" and row[1] == "command_execution":
        cmd = str(item.get("command", "")).lower().replace("\\", "/")
        for script in (
            "skill.md",
            "batch_search.py",
            "paper_index.py",
            "github_search.py",
            "arxiv_search.py",
        ):
            if script in cmd:
                result["scripts"].append(script)
    if kind in ("error", "turn.failed"):
        result["error_event"] = kind
        message = str(event.get("message") or event.get("error") or "").lower()
        patterns = {
            "rate_limit": r"usage limit|quota|rate.?limit|\b429\b",
            "auth": r"unauthori[sz]ed|authentication|\b401\b",
            "context": r"context window|context length",
            "timeout": r"timeout|timed out|\b408\b",
            "service": r"\b50[0234]\b|overloaded|internal server error",
            "stream": r"stream|websocket",
            "network": r"network|connection|dns|fetch failed",
        }
        category = next(
            (k for k, p in patterns.items() if re.search(p, message)), "unknown"
        )
        result.setdefault("errors", []).append(category)


def counts(events):
    completed = {
        e[4]: e[2]
        for e in events
        if len(e) >= 5
        and e[:2] == ["item.completed", "collab_tool_call"]
        and e[3] == "completed"
        and e[4]
    }
    return list(completed.values()).count("spawn_agent"), sum(
        x in ("wait", "wait_agent") for x in completed.values()
    )


def run_process(command, text, cwd, timeout):
    start = time.perf_counter()
    result = dict(
        run_id=uuid4().hex,
        started_at=datetime.now(timezone.utc).isoformat(),
        events=[],
        answer="",
        scripts=[],
        timed_out=False,
    )
    with subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        cwd=cwd,
    ) as proc:

        def expire():
            if proc.poll() is None:
                result["timed_out"] = True
                proc.kill()

        timer = threading.Timer(timeout, expire)
        timer.start()
        try:
            proc.stdin.write(text.encode("utf8"))
            proc.stdin.close()
            for raw in proc.stdout:
                observe(result, raw.decode("utf8", "replace"), start)
            proc.wait()
        finally:
            timer.cancel()
            timer.join()
    result["seconds"] = round(time.perf_counter() - start, 2)
    # A Windows standby may pause the kill timer while wall time advances.
    result["past_timeout"] = result["seconds"] > timeout
    result["exit"] = 124 if result["timed_out"] else proc.returncode
    result["stop_reason"] = (
        "deadline"
        if result["timed_out"] or result["past_timeout"]
        else "failed"
        if result["exit"]
        else "completed"
    )
    result["spawned_agents"], result["wait_events"] = counts(result["events"])
    return result


def command_for(exe, mode, *, persistent_session=False, standalone_provider=None):
    cmd = [
        exe,
        "--search",
        "exec",
        "--skip-git-repo-check",
        "--json",
        "-c",
        'web_search="live"',
        "-c",
        'model_reasoning_effort="medium"',
        "-c",
        "features.memories=false",
    ]
    if not persistent_session:
        cmd += ["--ephemeral"]
    if standalone_provider is not None:
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", standalone_provider):
            raise ValueError("use the current provider name only")
        # Apply the same process-local flags to all arms. Never change the
        # selected model, credentials, base URL or the user's config file.
        cmd += [
            "-c",
            "features.standalone_web_search=true",
            "-c",
            f"model_providers.{standalone_provider}.supports_standalone_web_search=true",
        ]
    elif mode == "native":
        cmd += ["-s", "read-only"]
    for server in (
        "fetch",
        "sequential-thinking",
        "memory",
        "context7",
        "feishu",
        "cua_repl",
        "node_repl",
        "genai-deepwiki",
    ):
        cmd += ["-c", f"mcp_servers.{server}.enabled=false"]
    return cmd + ["-"]


def trial(args, exe, mode, tag, question):
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        location = "none"
        entry = None
        if mode == "skill":
            if args.installed:
                location = "installed"
                package = Path.home() / ".codex/skills/wide-search"
            else:
                location = "temporary"
                package = work / ".agents/skills/wide-search"
                shutil.copytree(
                    ROOT.parent,
                    package,
                    ignore=shutil.ignore_patterns(
                        ".git", "tests", "__pycache__", ".ruff_cache"
                    ),
                )
            entry = hashlib.sha256((package / "SKILL.md").read_bytes()).hexdigest()
        text = prompt(mode, question, location == "temporary")
        cmd = command_for(
            exe,
            mode,
            persistent_session=args.keep_session,
            standalone_provider=args.standalone_provider,
        )
        result = run_process(cmd, text, work, args.timeout)
    result.update(
        mode=mode,
        tag=tag,
        location=location,
        entry_sha256=entry,
        prompt_sha256=hashlib.sha256(text.encode()).hexdigest(),
        command_sha256=hashlib.sha256(json.dumps(cmd).encode()).hexdigest(),
        ephemeral=not args.keep_session,
        standalone_search=args.standalone_provider is not None,
        budget=4,
        timeout=args.timeout,
        # "timed_out" means the process was stopped. Track a missed search
        # target separately when it still finished before the process timeout.
        over_target=bool(
            mode == "skill" and tag != "quick" and result["seconds"] > 180
        ),
    )
    if result["over_target"]:
        result["stop_reason"] = "deadline"
    return result


def schedule(mode, selected):
    for index, (tag, question, _) in enumerate(questions()):
        if selected and tag not in selected:
            continue
        if mode == "paired":
            arms = ("normal", "skill") if index % 2 == 0 else ("skill", "normal")
        elif mode == "triple":
            # Each arm runs first, second and third twice over six cases.
            order = ("native", "normal", "skill")
            start = index % len(order)
            arms = order[start:] + order[:start]
        else:
            arms = (mode,)
        for arm in arms:
            yield arm, tag, question


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=[*HEADS, "paired", "triple"])
    parser.add_argument("output", type=Path)
    parser.add_argument("--case", choices=[q[0] for q in questions()], action="append")
    parser.add_argument("--codex", default="codex")
    parser.add_argument("--timeout", type=int, default=240)
    parser.add_argument(
        "--standalone-provider",
        metavar="NAME",
        help="Test the standalone web_search endpoint on the active provider for this run only",
    )
    parser.add_argument(
        "--keep-session",
        action="store_true",
        help="Allow the usual local Codex session history for both arms when ephemeral forks are unsupported",
    )
    parser.add_argument(
        "--installed",
        action="store_true",
        help="Use the user installation, without copying a second skill",
    )
    args = parser.parse_args()
    if args.standalone_provider is not None and not re.fullmatch(
        r"[a-zA-Z0-9_-]+", args.standalone_provider
    ):
        parser.error("use the current provider name only")
    exe = shutil.which(args.codex)
    if not exe or args.timeout < 1:
        parser.error("Codex CLI and positive timeout required")
    args.output.mkdir(parents=True, exist_ok=True)
    failed = False
    jobs = list(schedule(args.mode, args.case))
    for mode, tag, _ in jobs:
        target = args.output / f"{mode}-{tag}.json"
        if target.exists():
            parser.error("output exists: " + str(target))
    for mode, tag, question in jobs:
        target = args.output / f"{mode}-{tag}.json"
        result = trial(args, exe, mode, tag, question)
        with target.open("x", encoding="utf8") as out:
            json.dump(result, out, ensure_ascii=False, indent=1)
        print(
            mode,
            tag,
            result["exit"],
            result["seconds"],
            result["spawned_agents"],
            result["scripts"],
            len(result["answer"]),
            flush=True,
        )
        if (
            result["exit"]
            or result["past_timeout"]
            or not result["answer"]
            or not any(e[0] == "turn.completed" for e in result["events"])
        ):
            failed = True
        if mode == "skill" and (
            result["seconds"] > 180
            or result["spawned_agents"] != (0 if tag == "quick" else 1)
        ):
            failed = True
        if mode == "native" and (
            "UNAVAILABLE" in result["answer"]
            or not any(
                e[:2] == ["item.completed", "web_search"] for e in result["events"]
            )
        ):
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
