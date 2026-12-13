"""补测 ③ 之前缺的两条规则：天线用过、方舟胜利。"""

from __future__ import annotations

import unittest

from darkforest.core import api


class TestAntennaUsed(unittest.TestCase):
    def test_broadcast_marks_antenna_used(self) -> None:
        g = api.start_game("small", "normal", "normal", seed=3)
        p = g.player()
        gal = g.galaxies[0]
        star = g.tiles[(gal.q, gal.r)]
        star.owner = p.id
        star.buildings.append("antenna")
        p.energy = 500.0
        api.do_broadcast(g, gal.id, gal.id)
        self.assertTrue(star.antenna_used, "广播过的天线应该被标记")

    def test_doom_requires_all_antennas_used(self) -> None:
        g = api.start_game("small", "doom", "normal", seed=4)
        p = g.player()
        owned = [t for t in g.tiles.values() if t.owner == p.id]
        self.assertGreaterEqual(len(owned), 2)

        need = 3 if g.doom else 2
        for t in owned[:need]:
            t.buildings.append("antenna")
        p.civics_done.add("swordsman")

        # 只用了 1 座 → 末日档不判胜
        owned[0].antenna_used = True
        api.check_victory(g, p.id)
        self.assertFalse(g.won, "末日档必须所有天线都用过")

        # 全用过 → 判胜
        for t in owned[:need]:
            t.antenna_used = True
        api.check_victory(g, p.id)
        self.assertTrue(g.won)

    def test_normal_mode_does_not_require_used(self) -> None:
        g = api.start_game("small", "normal", "normal", seed=4)
        p = g.player()
        owned = [t for t in g.tiles.values() if t.owner == p.id]
        for t in owned[:2]:
            t.buildings.append("antenna")
        p.civics_done.add("swordsman")
        api.check_victory(g, p.id)
        self.assertTrue(g.won, "普通档建够 2 座就该赢")


class TestArkLaunch(unittest.TestCase):
    def test_ark_reaching_rim_launches(self) -> None:
        g = api.start_game("small", "normal", "normal", seed=5)
        p = g.player()
        home = g.galaxies[0]
        # 造一艘方舟，放在地图外圈附近
        from darkforest.core.units import spawn_unit
        from darkforest.core.hex import dist, iter_map_cells

        inner = next(c for c in iter_map_cells(g.map_r - 2) if True)
        u = spawn_unit(g, p.id, "ark", inner[0], inner[1])
        u.moves = 99

        rim = [c for c in iter_map_cells(g.map_r) if dist(0, 0, *c) == g.map_r]
        target = min(rim, key=lambda c: dist(c[0], c[1], u.q, u.r))
        api.move_unit_to(g, u, target[0], target[1])

        self.assertGreaterEqual(g.arks_launched, 1, "方舟到底外圈应触发跃迁")
        self.assertNotIn(u, g.units, "跃迁后方舟应从星图上消失")

        api.check_victory(g, p.id)
        self.assertTrue(g.won, "ark_launched>0 应判曲率航行胜利")


if __name__ == "__main__":
    unittest.main()
