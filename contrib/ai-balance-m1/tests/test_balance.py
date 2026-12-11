"""平衡工具的最小测试：跑一局、看统计结构，别把 CI 拖慢。

真正的平衡结论看 ``python -m darkforest.tools.balance`` 的输出，
这里只保证"工具本身不崩、字段齐全"。
"""

from __future__ import annotations

import unittest

from darkforest.tools.balance import play_one, summarize


class TestBalanceTool(unittest.TestCase):
    def test_play_one_returns_stats(self) -> None:
        r = play_one("small", "normal", "normal", seed=5, max_turns=15)
        self.assertGreater(r.turns, 0)
        self.assertGreaterEqual(len(r.civs), 2)
        self.assertIn(r.reason, {"elimination", "draw", "timeout", "running"})
        for c in r.civs:
            self.assertGreaterEqual(c.tiles, 0)
            self.assertGreaterEqual(c.peak_tiles, c.tiles)
            self.assertGreaterEqual(c.peak_units, c.units)

    def test_summarize_shapes(self) -> None:
        results = [play_one("small", "normal", "normal", seed=s, max_turns=10)
                   for s in (1, 2)]
        s = summarize(results)
        self.assertEqual(s["games"], 2)
        self.assertEqual(len(s["seats"]), max(len(r.civs) for r in results))
        self.assertAlmostEqual(sum(s["reasons"].values()), 2)

    def test_same_seed_same_result(self) -> None:
        a = play_one("small", "normal", "normal", seed=77, max_turns=20)
        b = play_one("small", "normal", "normal", seed=77, max_turns=20)
        self.assertEqual((a.turns, a.reason), (b.turns, b.reason))
        self.assertEqual([c.tiles for c in a.civs], [c.tiles for c in b.civs])


if __name__ == "__main__":
    unittest.main()
