import unittest
from compare import links, score


class Evaluation(unittest.TestCase):
    def test_native_without_tool_has_no_score(self):
        doc = dict(
            mode="native",
            tag="quick",
            seconds=2,
            answer="https://cli.github.com/manual/gh_search_repos",
            exit=0,
            events=[["turn.completed", ""]],
        )
        self.assertIsNone(score(doc, [])["hits"])
        doc["events"].append(["item.completed", "web_search"])
        self.assertEqual(len(score(doc, [])["ids"]), 1)

    def test_identifiers(self):
        self.assertEqual(
            links(
                "https://arxiv.org/pdf/2401.12345v2.pdf https://arxiv.org/abs/2401.12345 https://github.com/A/B/tree/main https://github.com/a/b.git https://github.com/search?q=a"
            ),
            {"2401.12345", "a/b"},
        )
