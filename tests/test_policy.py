"""Verify real event handling and the routing contract, including failures."""

import json
from pathlib import Path
import sys
import unittest

from benchmark import counts, prompt, questions, run_process, schedule, command_for

ROOT = Path(__file__).resolve().parents[1]


class RoutingPolicy(unittest.TestCase):
    def test_research_queries_and_late_receipts_keep_results(self):
        guide = (ROOT / "SKILL.md").read_text(encoding="utf8")
        self.assertIn('--paper "主题三" --focus', guide)
        self.assertIn("主查先覆盖全部方向", guide)
        self.assertIn("先派发", guide)
        self.assertIn("保留主查表格", guide)
        self.assertIn("检索入口", guide)
        self.assertIn("不满足硬条件", guide)

    def test_dispatch_and_repository_discovery_keep_independent_fallbacks(self):
        for path in ("SKILL.md", "references/multi-agent.md"):
            guide = (ROOT / path).read_text(encoding="utf8")
            self.assertIn("宿主明确允许", guide)
            self.assertIn("同一次工具调用", guide)
            self.assertIn("禁止嵌套", guide)
            self.assertIn("不重复派发", guide)
            self.assertIn("不要两路都查 GitHub 搜索", guide)
        guide = (ROOT / "SKILL.md").read_text(encoding="utf8")
        self.assertIn("directory leads", guide)
        self.assertIn("未核实的线索", guide)
        self.assertIn("领域词和任务词", guide)

    def test_all_arms_can_opt_in_to_the_same_search_backend(self):
        cases = list(schedule("triple", None))
        self.assertEqual(len(cases), 18)
        self.assertEqual(len({cases[i][0] for i in [0, 3, 6]}), 3)
        for i in range(0, len(cases), 3):
            self.assertEqual(
                {m for m, _, _ in cases[i : i + 3]}, {"normal", "native", "skill"}
            )
            self.assertEqual(len({(q, t) for _, q, t in cases[i : i + 3]}), 1)
        cmds = [
            command_for("codex", m, standalone_provider="example-name")
            for m in ["normal", "native", "skill"]
        ]
        self.assertEqual(cmds[0], cmds[1])
        self.assertEqual(cmds[1], cmds[2])
        self.assertIn("features.standalone_web_search=true", cmds[0])
        self.assertIn(
            "model_providers.example-name.supports_standalone_web_search=true", cmds[0]
        )
        with self.assertRaises(ValueError):
            command_for("codex", "native", standalone_provider="other.setting")

    def test_equal_cli_flags_both_session_modes(self):
        for keep in [False, True]:
            cmds = [
                command_for("codex", mode, persistent_session=keep)
                for mode in ("normal", "skill")
            ]
            self.assertEqual(cmds[0], cmds[1])
            self.assertEqual("--ephemeral" in cmds[0], not keep)

    def test_interleaved_trials(self):
        trials = list(schedule("paired", None))
        self.assertEqual(len(trials), 12)
        self.assertEqual(
            [mode for mode, *_ in trials[:4]], ["normal", "skill", "skill", "normal"]
        )
        for a, b in zip(trials[0::2], trials[1::2]):
            self.assertEqual({a[0], b[0]}, {"normal", "skill"})
            self.assertEqual(a[1:], b[1:])

    def test_standard_and_broad_rules_are_present(self):
        skill = (ROOT / "SKILL.md").read_text(encoding="utf8")
        dispatch = (ROOT / "references/multi-agent.md").read_text(encoding="utf8")
        self.assertIn("standard` 是复杂问题的默认模式", skill)
        self.assertIn("两个相关来源", skill)
        self.assertIn("已覆盖核心问题时，直接合并现有回执并回答", skill)
        self.assertIn("官方功能文档", skill)
        self.assertIn("优先直接读论文正文", skill)
        self.assertIn("pdftotext", skill)
        self.assertIn("pymupdf", skill)
        self.assertIn("不调用 web_search", skill)
        self.assertIn("不要把语言、平台、硬件写进 --repo", skill)
        self.assertIn("只读简介的候选", skill)
        self.assertIn("候选也要给链接", skill)
        self.assertIn("公开仓库不等于开源", skill)
        self.assertIn("默认上下文", skill)
        self.assertIn("未核实许可", skill)
        self.assertIn("一个 --repo 加两个 --readme", skill)
        self.assertIn("abstract links", skill)
        self.assertIn("指标名、分子、分母", skill)
        self.assertIn("不重复列推荐顺序", skill)
        self.assertIn("没收到可读回执", skill)
        self.assertIn("UNAVAILABLE", skill)
        self.assertIn("帮助已给出答案就停止", skill)
        self.assertIn("不为链接再搜一次", skill)
        self.assertIn("一个编号只对应一篇论文", skill)
        self.assertIn("只选一种主查方式", skill)
        self.assertIn("主查用完三次即停止", skill)
        self.assertNotIn("只用本文件所在目录的脚本", skill)
        self.assertIn("broad` 只在用户明确", skill)
        self.assertIn("不要默认执行两轮补漏", dispatch)
        self.assertIn("共享 90 秒截止时间", dispatch)
        self.assertIn("启动三个来源 Agent", dispatch)
        self.assertIn("120", dispatch)
        self.assertIn("连续调用三次 spawn_agent", dispatch)
        self.assertIn("设置 github、papers、docs 等不同的 task_name", dispatch)
        self.assertIn("不要调用 list_agents、轮询或等齐三份回执", dispatch)
        self.assertIn("不要另行新建递归子任务", dispatch)
        self.assertIn("sufficient_candidates", dispatch)

    def test_benchmark_uses_standard_budget(self):
        for _, question, anchors in questions():
            a, b = [prompt(m, question) for m in ("normal", "skill")]
            self.assertEqual(a[a.index(question) :], b[b.index(question) :])
            self.assertIn("最多四次公开请求", b)
            for hidden in [
                "8次请求",
                "90 秒",
                "spawn_agent",
                "不要升级",
                "standard",
                *anchors,
            ]:
                self.assertNotIn(hidden, b)

    def test_both_routes_can_start_without_reading_another_guide(self):
        skill = (ROOT / "SKILL.md").read_text(encoding="utf8")
        self.assertIn("三个子 Agent", skill)
        self.assertIn("最多八次", skill)
        self.assertIn("每路一次", skill)
        self.assertIn("完整答复", skill)
        self.assertIn("最早提出", skill)

    def test_late_receipt_must_not_replace_the_answer_with_status(self):
        for name in ("SKILL.md", "references/multi-agent.md"):
            with self.subTest(name=name):
                guide = (ROOT / name).read_text(encoding="utf8")
                self.assertIn("不单发状态", guide)
                self.assertIn("保留原有链接", guide)
                self.assertIn("完整答复", guide)
                self.assertIn("论文编号", guide)
                self.assertIn("最多 10 秒", guide)
                self.assertIn("只等一次", guide)

    def test_collab_lifecycle(self):
        events = [
            ["item.started", "collab_tool_call", "spawn_agent", "in_progress", "a"],
            ["item.completed", "collab_tool_call", "spawn_agent", "completed", "a"],
            ["item.completed", "collab_tool_call", "spawn_agent", "failed", "b"],
            ["item.completed", "collab_tool_call", "wait", "completed", "w"],
        ]
        self.assertEqual(counts(events + [events[1]]), (1, 1))

    def test_partial_trace_on_timeout(self):
        event = {
            "type": "item.started",
            "item": {"type": "command_execution", "command": "secret", "id": "x"},
        }
        source = f"import time; print({json.dumps(event)!r},flush=True);time.sleep(10)"
        result = run_process([sys.executable, "-c", source], "probe", ROOT, 2)
        self.assertTrue(result["timed_out"])
        self.assertEqual(result["stop_reason"], "deadline")
        self.assertEqual(result["exit"], 124)
        self.assertEqual(result["events"][0][:2], ["item.started", "command_execution"])
        self.assertNotIn("secret", str(result))


if __name__ == "__main__":
    unittest.main()
