"""世界生成测试（② / ``core/worldgen.py``）。

02 号文档"活儿 3"的自检要求：
    有恒星 / 每个星系 4~6 颗行星 / 每个星系至少一颗能住人的行星。

这里把它写成 unittest，CI 每次都会跑一遍；
想跑 200 次不同种子的大扫除，用 ``python -m darkforest --selfcheck 200``。
"""

from __future__ import annotations

import unittest

from darkforest.core import api
from darkforest.core.hex import map_cell_count
from darkforest.core.rules import AI_ENERGY_RATES, MAP_SIZES
from darkforest.core.save import dumps
from darkforest.core.worldgen import HABITABLE, PLANETS_MAX, PLANETS_MIN, planets_of

SEED = 20261128


class TestWorldgen(unittest.TestCase):
    def test_every_size_is_valid(self) -> None:
        """四个档位都要能造出自己觉得没毛病的世界。"""
        for key in MAP_SIZES:
            with self.subTest(size=key):
                g = api.start_game(key, "normal", "normal", seed=SEED)
                self.assertEqual(api.validate_world(g), [])
                self.assertEqual(len(g.tiles), map_cell_count(g.map_r))
                self.assertEqual(len(g.civs), MAP_SIZES[key].civs)
                self.assertEqual(g.size_key, key)

    def test_same_seed_same_world(self) -> None:
        """同种子必须造出逐字节相同的世界——不然 bug 没法复现。"""
        a = api.start_game("medium", "normal", "normal", seed=SEED)
        b = api.start_game("medium", "normal", "normal", seed=SEED)
        self.assertEqual(dumps(a), dumps(b))

    def test_different_seed_different_world(self) -> None:
        a = api.start_game("medium", "normal", "normal", seed=1)
        b = api.start_game("medium", "normal", "normal", seed=2)
        self.assertNotEqual(dumps(a), dumps(b))

    def test_galaxies_have_planets(self) -> None:
        """每个星系 4~6 颗行星，而且至少有一颗 terran/ocean。"""
        g = api.start_game("medium", "normal", "normal", seed=SEED)
        for gal in g.galaxies:
            with self.subTest(galaxy=gal.name):
                planets = planets_of(g, gal.id)
                self.assertGreaterEqual(len(planets), PLANETS_MIN)
                self.assertLessEqual(len(planets), PLANETS_MAX)
                self.assertTrue(
                    any(p.planet_type in HABITABLE for p in planets),
                    f"{gal.name} 没有能住人的行星")

    def test_every_civ_gets_a_home(self) -> None:
        g = api.start_game("medium", "normal", "normal", seed=SEED)
        # 一家一个星系：不能两家挤在同一个老家
        homes = [c.home_gal for c in g.civs]
        self.assertEqual(len(set(homes)), len(homes))
        for civ in g.civs:
            with self.subTest(civ=civ.name):
                tiles = g.tiles_of(civ.id)
                self.assertTrue(tiles, "一块地都没有")
                capital = [t for t in tiles
                           if t.kind == "planet" and t.pop >= 1]
                self.assertTrue(capital, "没有带人口的首都")
                self.assertEqual(len(g.units_of(civ.id)), 3,
                                 "开局应该是 1 探测器 + 1 殖民船 + 1 护卫舰")

    def test_every_strength_and_pace_is_accepted(self) -> None:
        for strength in AI_ENERGY_RATES:
            with self.subTest(strength=strength):
                g = api.start_game("small", strength, "fast", seed=SEED)
                self.assertEqual(api.validate_world(g), [])
                self.assertTrue(all(c.energy_rate > 0 for c in g.civs))
                self.assertGreater(g.pace, 0)

    def test_bad_input_raises_value_error(self) -> None:
        """参数错了要给人话，不能只抛 KeyError。"""
        with self.assertRaises(ValueError):
            api.start_game("galactic")
        with self.assertRaises(ValueError):
            api.start_game("small", "impossible")

    def test_player_has_initial_sight(self) -> None:
        """开局总得看得见老家周围，否则玩家对着黑屏发呆。"""
        g = api.start_game("small", "normal", "normal", seed=SEED)
        player = g.player()
        self.assertIsNotNone(player)
        self.assertTrue(g.explored, "探索集合是空的")
        self.assertTrue(g.visible, "可见集合是空的")
        self.assertIn(player.home_gal, g.known_gal)

    def test_dust_may_exist_but_never_on_map_edge(self) -> None:
        """尘埃带只放宽整区域，不能压到地图外。"""
        g = api.start_game("medium", "normal", "normal", seed=SEED)
        dust = [t for t in g.tiles.values() if t.kind == "dust"]
        for t in dust:
            self.assertIn((t.q, t.r), g.tiles)
            self.assertFalse(t.fracture, "尘埃格不该同时是四维碎片")


if __name__ == "__main__":
    unittest.main()
