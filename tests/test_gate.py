"""Behavioral tests for paired timings, provenance and acceptance rules."""

import hashlib
import json
from pathlib import Path
import tempfile
import time
import unittest

from benchmark import observe, prompt, questions
from compare import evaluate_pair, pairs, verdict, links, score

SPAWN = ["item.completed", "collab_tool_call", "spawn_agent", "completed", "child"]
DONE = ["turn.completed", ""]


def run_doc(mode, case, seconds):
    tag, question, anchors = case
    url = anchors[0]
    if "/" not in url:
        url = "arxiv.org/abs/" + url
    elif tag != "quick":
        url = "github.com/" + url
    child = mode == "skill" and tag != "quick"
    return dict(
        tag=tag,
        mode=mode,
        seconds=seconds,
        budget=4,
        timeout=240,
        exit=0,
        timed_out=False,
        answer="30 https://" + url,
        scripts=["batch_search.py"] if child else [],
        events=[SPAWN, DONE] if child else [DONE],
        entry_sha256="fixed" if mode == "skill" else None,
        location="installed" if mode == "skill" else "none",
        command_sha256="b" * 64,
        prompt_sha256=hashlib.sha256(prompt(mode, question).encode()).hexdigest(),
    )


class Gate(unittest.TestCase):
    def test_multiple_batch_summaries_do_not_share_counts_or_errors(self):
        doc = {"events": [], "run_id": "trial"}
        section = "requests=1/1 received=0 unique=0 shown=0 partial=True ms=42 run_id="
        output = (
            section
            + "b" * 32
            + "\r\nQ1 ids private 0/? HTTP 429\r\n"
            + section
            + "c" * 32
            + "\nabstract private  ImaginarySecretError\n"
        )
        item = dict(type="command_execution", aggregated_output=output, id="i")
        observe(
            doc, json.dumps(dict(type="item.completed", item=item)), time.perf_counter()
        )
        first, second = doc["batches"]
        self.assertEqual(first["errors"], ["HTTP 429"])
        self.assertEqual(first["checks"], {})
        self.assertEqual(second["errors"], [])
        self.assertEqual(second["checks"], {"abstract": 1})
        self.assertNotIn("private", str(doc))
        self.assertNotIn("Secret", str(doc))

    def test_completed_batch_records_error_categories_without_raw_queries(self):
        doc = run_doc("skill", questions()[1], 72)
        data = (
            "requests=3/3 received=0 unique=0 shown=0 partial=True ms=1724 run_id="
            + "a" * 32
            + "\nQ1 github private query 0/? HTTP 403\n"
            + "readme https://github.com/group/private https://raw.example/path Secret prose\n"
            + "readme group/other  TimeoutError\n"
            + "README links (verify attribution): https://arxiv.org/abs/2401.00001\n"
        )
        item = dict(
            type="command_execution",
            command="python batch_search.py --repo 'private query'",
            id="b",
            exit_code=1,
            aggregated_output=data,
        )
        doc["run_id"] = "trial"
        observe(
            doc, json.dumps(dict(type="item.completed", item=item)), time.perf_counter()
        )
        batch = doc["batches"][0]
        self.assertEqual(batch["requests"], 3)
        self.assertEqual(batch["errors"], ["HTTP 403", "TimeoutError"])
        self.assertEqual(batch["checks"], {"readme": 2})
        self.assertNotIn("private", str(doc))
        self.assertNotIn("Secret", str(doc))
        self.assertNotIn("2401.00001", str(doc))

    def test_followup_does_not_hide_earlier_citations_or_inflate_final_score(self):
        case = questions()[1]
        doc = run_doc("skill", case, 55)
        doc["answer"] = ""
        messages = [
            "Checking the manual.",
            "See https://github.com/owner/tool?key=private and https://arxiv.org/abs/2401.00001",
            "Supplement: https://github.com/owner/extra",
        ]
        for i, body in enumerate(messages):
            item = dict(type="agent_message", id=f"m{i}", text=body)
            observe(
                doc,
                json.dumps(dict(type="item.completed", item=item)),
                time.perf_counter(),
            )
        self.assertEqual(doc["answer"], messages[-1])
        self.assertEqual(
            doc["earlier_citations"],
            [{"item_id": "m1", "ids": ["2401.00001", "owner/tool"]}],
        )
        self.assertNotIn("private", str(doc))
        self.assertEqual(score(doc, ["owner/tool"])["hits"], [])

    def test_review_paper_labels_before_dedup_without_changing_score(self):
        doc = run_doc("skill", questions()[2], 50)
        first = "[Study A](https://arxiv.org/abs/2508.07999)"
        second = "[Study B](https://arxiv.org/pdf/2508.07999v3.pdf)"
        other = "[Study C](https://arxiv.org/html/2401.12345)"
        for text, expected in (
            (first + second, {"2508.07999": ["Study A", "Study B"]}),
            (first + first, {}),
            (first + other, {}),
            (first + "[论文](https://arxiv.org/abs/2508.07999)", {}),
            (first + "[ref](https://arxiv.org.example.net/abs/2508.07999)", {}),
            (first + "[原论文摘要](https://arxiv.org/abs/2508.07999#section)", {}),
        ):
            result = score(doc | dict(answer=text), ["2508.07999"])
            self.assertEqual(result["review_paper_labels"], expected)
            self.assertEqual(result["hits"], ["2508.07999"])

    def test_deadline_after_suspend_and_no_evidence_are_invalid(self):
        case = questions()[1]
        for mode in ("normal", "skill", "native"):
            d = run_doc(mode, case, 240)
            d["events"].insert(0, ["item.completed", "web_search"])
            self.assertTrue(score(d, case[2])["hits"])
            for change in [
                {"seconds": 240.01},
                {"seconds": 3206.27, "timed_out": False},
                {
                    "answer": "本轮公开查询未取得可读的核验结果，以下是根据已有知识整理的候选清单。"
                    + d["answer"]
                },
                {"answer": "本轮所有联网请求均失败。" + d["answer"]},
                {
                    "answer": d["answer"]
                    + "联网工具未返回可读取的页面内容。以上依据来自已有论文知识，"
                    "链接及技术细节未完成在线核验，因此未引用具体性能提升数字。"
                },
                {
                    "answer": d["answer"]
                    + "网页没有返回可读正文。上述内容均基于已有知识，尚未在线验证。"
                },
                {
                    "answer": "本次已用满 4 次联网请求，但检索服务均未返回可用资料。"
                    "以下根据已有知识整理，附官方仓库供核验，**未完成本次联网验证**。"
                    + d["answer"]
                },
                {
                    "answer": "本次联网检索结果解析失败，以下依据已有知识整理，未完成在线核验。"
                    + d["answer"]
                },
                {
                    "answer": "本轮原文检索结果解析失败，以下根据已有论文知识整理，"
                    "链接及实验条件尚未完成在线核验。" + d["answer"]
                },
                {
                    "answer": d["answer"]
                    + "本次直接请求了上述四个公开仓库，返回结果解析失败，未追加请求。"
                    "以上特点依据已有知识整理，链接作为核查入口，未完成在线核验。"
                },
                {
                    "answer": d["answer"]
                    + "本轮工具结果未能成功提取正文，因此上述技术概括依据已有论文知识整理，"
                    "**未完成在线原文核验**。"
                },
            ]:
                self.assertIsNone(score(d | change, case[2])["hits"])
            for caveat in (
                "补查未收到回执，已核验第一项。",
                "本轮原文检索结果解析失败，已从官方摘要核实方法。",
                "已核验两项，第三项依据已有知识整理，未完成在线核验。",
                "网页没有返回可读正文。已通过官方 API 核实前两项，另两项仅供参考。",
                "两次检索服务均未返回可用资料。另已核验官方 README。",
                "第三篇检索失败，以上内容依据已有知识整理，未完成在线复核。另两篇已核验。",
                "其余六篇依据已有论文知识整理，本轮未能在线逐篇核验。",
                "本轮工具结果未能成功提取正文，但已核对摘要和仓库。",
            ):
                self.assertTrue(
                    score(d | {"answer": caveat + d["answer"]}, case[2])["hits"]
                )

    def test_cannot_mix_command_settings_across_pairs(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            for i, case in enumerate(questions()):
                for mode in ("normal", "skill"):
                    doc = run_doc(mode, case, 100 if mode == "normal" else 80)
                    if i == 3:
                        doc["command_sha256"] = "a" * 64
                    (out / f"{mode}-{case[0]}.json").write_text(
                        json.dumps(doc), encoding="utf8"
                    )
            self.assertFalse(verdict(pairs(out))["passed"])

    def test_error_classification_does_not_save_private_details(self):
        state = {"events": []}
        for msg in (
            "Error 429: token=private",
            "network connection failed private",
            "stream disconnected private",
            "private",
        ):
            observe(
                state,
                json.dumps({"type": "error", "message": msg}),
                time.perf_counter(),
            )
        self.assertEqual(
            state["errors"], ["rate_limit", "network", "stream", "unknown"]
        )
        self.assertNotIn("private", str(state))

    def test_receipt_requires_subagent_completion(self):
        state = {"events": [], "run_id": "run"}

        def send(item):
            observe(
                state,
                json.dumps(dict(type="item.completed", item=item)),
                time.perf_counter(),
            )

        meta = {"type": "collab_tool_call", "status": "completed"}
        send(
            dict(
                meta,
                tool="spawn_agent",
                id="launch",
                agents_states={
                    "private-id": {"status": "running", "message": "secret"}
                },
            )
        )
        self.assertNotIn("completed", state["child_status"])
        send(dict(meta, tool="wait", id="wait", agents_states={}))
        self.assertNotIn("completed", state["child_status"])
        send(
            dict(
                type="sub_agent_activity",
                kind="completed",
                agent_thread_id="private-id",
            )
        )
        self.assertIn("completed", state["child_status"])
        self.assertNotIn("private-id", str(state))
        self.assertNotIn("secret", str(state))

    def test_per_task(self):
        case = questions()[1]
        normal, skill = (run_doc(mode, case, 50) for mode in ("normal", "skill"))

        def failures(left=normal, right=skill):
            return evaluate_pair(left, right, case[2])["failures"]

        self.assertEqual(failures(), [])
        for update in [
            dict(events=[DONE]),
            dict(timed_out=True),
            dict(events=[SPAWN]),
            dict(seconds=180.01),
            dict(budget=5),
            dict(timeout=300),
            dict(answer="UNAVAILABLE"),
            dict(batches=[{"requests": 5}]),
            dict(batches=[{"requests": 3}, {"requests": 1}]),
            dict(
                batches=[{"requests": 3}],
                events=[SPAWN, ["item.completed", "web_search"], DONE],
            ),
            dict(command_sha256=None),
            dict(answer="https://github.com/foo/bar"),
        ]:
            with self.subTest(update=update):
                self.assertTrue(failures(right=skill | update))
        self.assertTrue(failures(left=normal | dict(events=[SPAWN, DONE])))
        self.assertTrue(failures(left=normal | dict(scripts=["skill.md"])))
        self.assertTrue(
            failures(
                left=normal | dict(command_sha256=None),
                right=skill | dict(command_sha256=None),
            )
        )
        self.assertEqual(failures(right=skill | dict(batches=[{"requests": 3}])), [])
        self.assertTrue(
            failures(
                left=normal
                | dict(events=[["item.completed", "web_search"]] * 5 + [DONE])
            )
        )

    def test_native_must_only_use_web_search(self):
        case = questions()[1]
        web = ["item.completed", "web_search"]
        doc = run_doc("native", case, 15)
        doc["events"] = [web, DONE]
        self.assertEqual(len(score(doc, case[2])["hits"]), 1)
        for event in [
            SPAWN,
            ["item.completed", "command_execution"],
            ["item.completed", "mcp_tool_call"],
        ]:
            self.assertIsNone(
                score(doc | {"events": [web, event, DONE]}, case[2])["hits"]
            )
        self.assertIsNone(score(doc | {"events": [web] * 5 + [DONE]}, case[2])["hits"])
        self.assertIsNone(
            score(
                doc
                | {"events": [["item.completed", "web_search", None, "failed"], DONE]},
                case[2],
            )["hits"]
        )

    def test_fast_bound_and_correct_answer(self):
        case = questions()[0]
        normal = run_doc("normal", case, 10)
        skill = run_doc("skill", case, 12)
        self.assertEqual(evaluate_pair(normal, skill, case[2])["failures"], [])
        for update in [
            dict(seconds=12.01),
            dict(answer=skill["answer"].replace("30", "130")),
            dict(events=[SPAWN, DONE]),
        ]:
            self.assertTrue(evaluate_pair(normal, skill | update, case[2])["failures"])

    def test_all_pairs_or_no_verdict(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            self.assertFalse(verdict(pairs(out))["passed"])
            for case in questions():
                for mode in ("normal", "skill"):
                    doc = run_doc(mode, case, 100 if mode == "normal" else 80)
                    path = out / f"{mode}-{case[0]}.json"
                    path.write_text(json.dumps(doc), encoding="utf8")
            rows = pairs(out)
            self.assertTrue(verdict(rows)["faster"])
            self.assertFalse(verdict(rows[:-1])["passed"])
            rows[1]["skill"]["seconds"] = 80.01
            self.assertFalse(verdict(rows)["passed"])
            for row in rows[1:4]:
                row["skill"]["hits"].append("another")
            self.assertTrue(verdict(rows)["broader"])
            rows[1]["skill"]["seconds"] = 181
            self.assertFalse(verdict(rows)["passed"])
            for update in [dict(entry_sha256="mixed"), dict(prompt_sha256="other")]:
                path.write_text(json.dumps(doc | update), encoding="utf8")
                self.assertFalse(verdict(pairs(out))["passed"])

    def test_known_redirects_only(self):
        self.assertEqual(
            links(
                "https://github.com/DS4SD/docling https://github.com/vibrantlabsai/ragas https://github.com/VikParuchuri/Marker"
            ),
            {
                "docling-project/docling",
                "explodinggradients/ragas",
                "datalab-to/marker",
            },
        )
        self.assertFalse(
            links(
                "https://arxiv.org.example.org/abs/2101.00001 https://github.com.example.org/a/b"
            )
        )

    def test_batch_trace_without_command_or_output(self):
        doc = {"events": [], "run_id": "trial"}
        output = (
            "requests=2/2 received=13 unique=10 shown=3 partial=True ms=742 run_id="
            + "a" * 32
            + "\nsecret"
        )
        item = {"type": "command_execution", "aggregated_output": output, "id": "step"}
        observe(
            doc,
            json.dumps({"type": "item.completed", "item": item}),
            time.perf_counter(),
        )
        self.assertNotIn("secret", str(doc))
        self.assertEqual(doc["batches"][0]["parent_id"], "trial")
        self.assertEqual(doc["batches"][0]["unique"], 10)
