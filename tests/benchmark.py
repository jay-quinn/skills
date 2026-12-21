"""Run one evaluation arm using the current Codex login and quota."""

import argparse
import shutil
import subprocess as sp
import time
import json
import tempfile
import collections
from pathlib import Path

root = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("mode", choices=["native", "normal", "skill"])
parser.add_argument("output", type=Path)
parser.add_argument("--case", choices=["quick", "dev", "paper", "algo"])
parser.add_argument("--codex", default="codex")
a = parser.parse_args()
exe = shutil.which(a.codex)
if not exe:
    parser.error("Codex CLI missing")
mode = a.mode
a.output.mkdir(parents=True, exist_ok=True)
failed = False
for tag, p, keys in json.loads((root / "cases.json").read_text(encoding="utf8")):
    if a.case and a.case != tag:
        continue
    head = {
        "native": "仅使用内置 web_search 工具，若未暴露请只回 UNAVAILABLE，禁止用 shell、MCP 或猜测替代。",
        "normal": "使用普通 Codex 联网检索，可用公开接口，不调用 wide-search 或子代理。",
        "skill": "使用 $wide-search 检索。",
    }[mode]
    prompt = (
        head
        + p
        + " 仅查询公开信息，不改项目和配置，不查其他会话。复杂题最多列出12项，检索预算共8次请求（含补漏），每条简述依据，末尾标出实际查询与缺口。普通题一句话。"
    )
    start = time.time()
    out = a.output / (mode + "-" + tag)
    data = []
    answer = ""
    counts = collections.Counter()
    cmd = [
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
    if mode == "native":
        cmd += ["-s", "read-only"]
    for m in [
        "fetch",
        "sequential-thinking",
        "memory",
        "context7",
        "feishu",
        "cua_repl",
        "node_repl",
        "genai-deepwiki",
    ]:
        cmd += ["-c", f"mcp_servers.{m}.enabled=false"]
    with tempfile.TemporaryDirectory() as d:
        if mode == "skill":
            shutil.copytree(
                root.parent,
                Path(d) / ".agents/skills/wide-search",
                ignore=shutil.ignore_patterns(".git", "tests"),
            )
        if out.with_suffix(".json").exists():
            parser.error("output exists")
        try:
            x = sp.run(
                cmd + ["-"],
                input=prompt,
                encoding="utf8",
                errors="replace",
                capture_output=True,
                cwd=d,
                timeout=550,
            )
        except sp.TimeoutExpired:
            x = sp.CompletedProcess(cmd, 124, "", "")
    for line in x.stdout.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        i = e.get("item", {})
        k = i.get("type", "")
        counts[e.get("type", "") + "/" + k] += 1
        data.append(
            [
                e.get("type"),
                k,
                i.get("tool"),
                i.get("status"),
                i.get("id"),
                e.get("usage"),
            ]
        )
        if k == "agent_message" and e["type"] == "item.completed":
            answer = i.get("text", "")
    result = dict(
        mode=mode,
        tag=tag,
        exit=x.returncode,
        seconds=round(time.time() - start, 1),
        events=data,
        answer=answer,
    )
    out.with_suffix(".json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf8"
    )
    print(mode, tag, x.returncode, result["seconds"], counts, answer[:150], flush=True)
    if x.returncode or not answer:
        failed = True


raise SystemExit(int(failed))
