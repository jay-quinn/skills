import sys
import unittest
from pathlib import Path
from urllib.error import HTTPError
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import collect
import arxiv_search
import coverage_report
import github_search
import paper_index


class Pages(unittest.TestCase):
    def test_zero_is_valid(self):
        row = collect.collect("q", lambda *_: (0, False, []), size=1, limit=2, cap=1000)
        self.assertFalse(row["partial"])
        self.assertEqual(row["pages"], 1)

    def test_timeout_flag_is_sticky(self):
        f = Mock(side_effect=[(2, True, [{"id": 1}]), (2, False, [{"id": 2}])])
        r = collect.collect("q", f, size=1, limit=2, cap=1000)
        self.assertEqual(r["returned"], 2)
        self.assertTrue(r["partial"])
        self.assertTrue(r["incomplete_results"])

    def test_429_preserves_page(self):
        f = Mock(
            side_effect=[
                (3, False, [{"id": 1}]),
                HTTPError("", 429, "hidden", {"Retry-After": "60"}, None),
            ]
        )
        r = collect.collect("q", f, size=1, limit=2, cap=1000)
        self.assertEqual(
            (r["next_start"], r["returned"], r["error"]), (1, 1, "HTTP 429")
        )
        self.assertEqual(r["trace"][1]["retry_after"], "60")
        self.assertNotIn("hidden", str(r))

    def test_cap(self):
        f = Mock(return_value=(1005, False, [{"id": i} for i in range(100)]))
        r = collect.collect("q", f, size=100, limit=100, cap=1000, start=900)
        self.assertTrue(r["partial"] and r["split_required"])
        self.assertIsNone(r["next_start"])

    def test_short(self):
        r = collect.collect("q", lambda *_: (2, False, []), size=1, limit=2, cap=1000)
        self.assertEqual(r["error"], "short_page")

    def test_limit(self):
        r = collect.collect(
            "q",
            lambda *_: (3, False, [{"id": 1}, {"id": 2}]),
            size=2,
            limit=1,
            cap=1000,
        )
        self.assertEqual(r["next_start"], 1)
        self.assertTrue(r["partial"])

    def test_legacy(self):
        self.assertEqual(
            arxiv_search.normalise_id("https://arxiv.org/abs/hep-th/9901001v3"),
            "hep-th/9901001",
        )

    def test_bad_data(self):
        with self.assertRaises(ValueError):
            arxiv_search.parse_atom("<feed/>")
        with self.assertRaises(ValueError):
            github_search.parse_response({"items": []})
        self.assertFalse(coverage_report.summarize([])["coverage_complete"])

    def test_cross_source_alias(self):
        docs = []
        for source, item in [
            ("arxiv", dict(id="2508.07999")),
            (
                "openalex",
                dict(id="W1", doi="https://doi.org/10.48550/arXiv.2508.07999"),
            ),
            ("arxiv", dict(id="2508.07999v2", doi="10.1000/ABC")),
            ("crossref", dict(id="X", doi="10.1000/abc")),
        ]:
            docs.append(
                dict(
                    source=source,
                    queries=[
                        collect.collect(
                            "q",
                            lambda *_: (1, False, [item]),
                            size=1,
                            limit=1,
                            cap=1000,
                        )
                    ],
                )
            )
        s = coverage_report.summarize(docs)
        self.assertEqual(s["unique"], 1)
        self.assertEqual(s["duplicates"], 3)
        self.assertEqual(s["groups"][0]["queries"], [1, 2, 3, 4])
        self.assertTrue(s["coverage_complete"])

    def test_secondary_index(self):
        item = {"paper": {"id": "2508.07999", "title": "Test"}}
        self.assertEqual(
            paper_index.parse([item, item]),
            [
                dict(
                    id="2508.07999",
                    arxiv_id="2508.07999",
                    title="Test",
                    arxiv_url="https://arxiv.org/abs/2508.07999",
                )
            ],
        )
        self.assertEqual(paper_index.parse([]), [])
        with self.assertRaises(ValueError):
            paper_index.parse({"error": "quota"})

    def test_index_not_complete(self):
        row = dict(items=[], returned=0, total=None, error=None, partial=True)
        self.assertFalse(
            coverage_report.summarize([dict(source="hf_papers", queries=[row])])[
                "coverage_complete"
            ]
        )
