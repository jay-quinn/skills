from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]

class RoutingPolicy(unittest.TestCase):
    def test_standard_and_broad_rules_are_present(self):
        skill = (ROOT / "SKILL.md").read_text(encoding="utf8")
        dispatch = (ROOT / "references" / "multi-agent.md").read_text(encoding="utf8")
        self.assertIn("standard", skill)
        self.assertIn("broad", skill)
        self.assertIn("90", dispatch)
        self.assertIn("120", dispatch)
        self.assertIn("sufficient_candidates", dispatch)

    def test_benchmark_uses_standard_budget(self):
        text = (ROOT / "tests" / "benchmark.py").read_text(encoding="utf8")
        self.assertIn("standard", text)
        self.assertNotIn("8次请求", text)

if __name__ == "__main__":
    unittest.main()
