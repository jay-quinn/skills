from __future__ import annotations

import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import arxiv_search  # noqa: E402
import coverage_report  # noqa: E402
import github_search  # noqa: E402


ATOM_FEED = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <opensearch:totalResults>2</opensearch:totalResults>
  <entry><id>http://arxiv.org/abs/1234.5678v2</id><title> A paper </title><summary> A summary. </summary><published>2026-01-01T00:00:00Z</published><updated>2026-01-02T00:00:00Z</updated><author><name>A. Author</name></author><arxiv:category term="cs.AI" /></entry>
  <entry><id>http://arxiv.org/abs/9999.0001v1</id><title>Another paper</title><summary>Second.</summary><published>2026-01-01T00:00:00Z</published><updated>2026-01-01T00:00:00Z</updated></entry>
</feed>"""


class ScriptTests(unittest.TestCase):
    def test_github_parser_and_deduplication(self) -> None:
        total, incomplete, items = github_search.parse_response(
            {
                "total_count": 2,
                "incomplete_results": False,
                "items": [{"id": 1, "full_name": "a/b"}],
            }
        )
        self.assertEqual((total, incomplete, len(items)), (2, False, 1))
        results = [{"items": [{"id": 1}, {"id": 2}]}, {"items": [{"id": 2}, {"id": 3}]}]
        self.assertEqual(
            [item["id"] for item in github_search.deduplicate(results)], [1, 2, 3]
        )

    def test_arxiv_parser_normalises_versions_and_categories(self) -> None:
        total, items = arxiv_search.parse_atom(ATOM_FEED)
        self.assertEqual(total, 2)
        self.assertEqual(items[0]["id"], "1234.5678")
        self.assertEqual(items[0]["categories"], ["cs.AI"])
        self.assertEqual(items[0]["title"], "A paper")

    def test_coverage_report_marks_failures_incomplete(self) -> None:
        result = coverage_report.summarize(
            [
                {
                    "source": "github",
                    "summary": {
                        "query_count": 2,
                        "returned": 4,
                        "unique": 3,
                        "failed_queries": 1,
                        "incomplete_queries": 0,
                    },
                },
                {
                    "source": "arxiv",
                    "summary": {
                        "query_count": 1,
                        "returned": 2,
                        "unique": 2,
                        "failed_queries": 0,
                        "incomplete_queries": 1,
                    },
                },
            ]
        )
        self.assertFalse(result["coverage_complete"])
        self.assertEqual(result["query_count"], 3)

    def test_invalid_github_items_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            github_search.parse_response({"total_count": 1, "items": "not-a-list"})


if __name__ == "__main__":
    unittest.main()
