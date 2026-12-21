"""Run one reproducible Codex evaluation arm."""

import argparse
import collections
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time


ROOT = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("mode", choices=["native", "normal", "skill"])
parser.add_argument("output", type=Path)
parser.add_argument("--case", choices=["quick", "dev", "paper", "algo"])
parser.add_argument("--codex", default="codex")
args = parser.parse_args()
exe = shutil.which(args.codex)
if not exe:
    parser.error("Codex CLI missing")

args.output.mkdir(parents=True, exist_ok=True)
failed = False
for tag, question, _anchors in json.loads(
    (ROOT / "cases.json").read_text(encoding="utf8")
):
    if args.case and args.case != tag:
        continue

    head = {
        "native": "Use only the built-in web_search tool. If it is unavailable, return UNAVAILABLE. Do not use shell, MCP, or guesses.",
        "normal": "Use ordinary Codex web research with public interfaces. Do not call wide-search or subagents.",
        "skill": "Use $wide-search. This benchmark fixes the mode to standard. Do not upgrade to broad.",
    }[args.mode]
    if args.mode == "skill":
        budget = (
            "For a complex question, use two relevant lanes, at most two public queries per lane, "
            "and a shared 90-second first-round deadline. Do not start a third agent, auto-fill gaps, "
            "or wait repeatedly."
        )
    else:
        budget = "For a complex question, use at most four public queries and keep the answer concise."
    prompt = (
        head + " " + question + " Only inspect public information. Do not modify projects or configuration "
        "and do not read other conversations. " + budget + " List at most 12 items, state evidence, "
        "actual queries, elapsed time, and gaps. For a simple question, answer in one sentence."
    )
    start = time.time()
    output = args.output / f"{args.mode}-{tag}"
    if output.with_suffix(".json").exists():
        parser.error(f"output exists: {output.with_suffix('.json')}")
    command = [
        str(exe),
        "--search",
        "exec",
        "--ephemeral",
        "--skip-git-repo-check",
        "--json",
        "-c",
        'web_search="live"',
        "-c",
        'model_reasoning_effort="medium"',
        "-c",
        "features.memories=false",
    ]
    if args.mode == "native":
        command += ["-s", "read-only"]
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
        command += ["-c", f"mcp_servers.{server}.enabled=false"]

    timed_out = False
    with tempfile.TemporaryDirectory() as work:
        if args.mode == "skill":
            shutil.copytree(
                ROOT.parent,
                Path(work) / ".agents/skills/wide-search",
                ignore=shutil.ignore_patterns(".git", "tests", "__pycache__"),
            )
        try:
            process = subprocess.run(
                command + ["-"],
                input=prompt,
                encoding="utf8",
                errors="replace",
                capture_output=True,
                cwd=work,
                timeout=240 if args.mode == "skill" else 550,
            )
        except subprocess.TimeoutExpired:
            timed_out = True
            process = subprocess.CompletedProcess(command, 124, "", "deadline")

    events = []
    answer = ""
    counts = collections.Counter()
    for line in process.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        item = event.get("item", {})
        item_type = item.get("type", "")
        counts[f"{event.get('type', '')}/{item_type}"] += 1
        events.append(
            [
                event.get("type"),
                item_type,
                item.get("tool"),
                item.get("status"),
                item.get("id"),
                event.get("usage"),
            ]
        )
        if event.get("type") == "item.completed" and item_type == "agent_message":
            answer = item.get("text", "")
    collab = [event for event in events if event[0] == "item.completed" and event[1] == "collab_tool_call"]
    result = {
        "mode": args.mode,
        "tag": tag,
        "exit": process.returncode,
        "seconds": round(time.time() - start, 1),
        "spawned_agents": sum(event[2] == "spawn_agent" for event in collab),
        "wait_events": sum(event[2] == "wait" for event in collab),
        "timed_out": timed_out,
        "events": events,
        "answer": answer,
    }
    output.with_suffix(".json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf8"
    )
    print(
        args.mode,
        tag,
        process.returncode,
        result["seconds"],
        counts,
        f"spawned={result['spawned_agents']}",
        answer[:150],
        flush=True,
    )
    if process.returncode or not answer:
        failed = True
    if args.mode == "skill" and result["seconds"] > 180:
        failed = True
    if args.mode == "skill" and result["spawned_agents"] > 1:
        failed = True

raise SystemExit(int(failed))
