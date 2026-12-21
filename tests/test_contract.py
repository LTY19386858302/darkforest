"""契约测试：接口必须齐全、还没实现的必须带 owner 标记并抛 NotImplementedError。

这条测试的价值：任何人误把占位实现删掉/改签名，CI 立刻红，
而不是等到 ④ 的 AI 调 ③ 的函数时才发现参数对不上。

② 交付后，``start_game`` / ``next_turn`` / ``to_json`` / ``from_json`` /
``validate_world`` 已经**不再是占位**，所以它们从下面的 stub 名单里移出去了；
反过来新增了一条 :meth:`test_core02_is_implemented` 盯着它们别再退化成占位。

③ 交付后同理：26 个规则函数全部实现，stub 名单只剩 ④ 的 2 个 + ⑥ 的 1 个，
并由 :meth:`test_core03_is_implemented` 逐个调一遍，防止谁把它们改回占位。
"""

from __future__ import annotations

import unittest

from darkforest.core import api

#: 第 0 周冻结的公开接口（docs/01 第 6.2 节），加上 ② 补入的 4 个
EXPECTED = [
    "start_game", "next_turn", "to_json", "from_json", "validate_world",
    "civ_income", "process_civ_turn", "build_turns", "begin_build", "build_with",
    "complete_build", "reach_map", "move_unit_to", "colonize", "power",
    "attack_unit", "attack_tile", "tile_defense", "capture_tile",
    "declare_war", "make_peace", "attitude_of",
    "do_broadcast", "process_strikes", "compute_fog",
    "check_elimination", "check_victory",
    "spawn_fractures", "process_fractures", "random_event", "auto_goto",
    "ai_turn", "steward_turn",
    "snapshot_for", "attitude_between", "victory_progress", "buildable", "queue_info",
    "can_colonize", "choose_research", "choose_civic", "adopt_policy", "unlocked_policies",
    "policy_info", "fortify_unit", "launch_ark", "use_lightbullet", "use_dualvector",
    "send_gift", "tile_label", "mood_text",
]


class TestContract(unittest.TestCase):
    def test_all_exported(self) -> None:
        for name in EXPECTED:
            self.assertTrue(hasattr(api, name), f"api 缺少 {name}")
            self.assertIn(name, api.__all__, f"__all__ 缺少 {name}")

    def test_ai_and_snapshot_are_implemented(self) -> None:
        from darkforest.core.demo import make_demo_game

        game = make_demo_game()
        self.assertIsInstance(api.ai_turn(game, game.civs[1]), list)
        self.assertIsInstance(api.steward_turn(game, game.civs[1]), list)
        snapshot = api.snapshot_for(game, 0)
        self.assertEqual(snapshot["v"], 1)
        self.assertEqual(api.from_json(snapshot).player().id, 0)

    def test_core03_is_implemented(self) -> None:
        """③ 的 26 个函数不能再抛 NotImplementedError，且返回值类型对得上。

        每个函数喂一局**新的** demo 世界——这里多数函数会改状态，
        共用一局后面就会看到被别人动过的棋盘，测出假红。
        """
        from darkforest.core.demo import make_demo_game
        from darkforest.core.state import Income

        def fresh():
            return make_demo_game()

        def income():
            g = fresh()
            return api.civ_income(g, g.civs[0])

        def process_civ():
            g = fresh()
            return api.process_civ_turn(g, g.civs[0])

        def build_turn_count():
            g = fresh()
            return api.build_turns(g, g.tiles[(1, 0)], "unit", 3, "ship1")

        def begin():
            g = fresh()
            return api.begin_build(g, g.tiles[(1, 0)], "unit", "ship1")

        def with_flags():
            g = fresh()
            return api.build_with(g, g.tiles[(1, 0)], "unit", "ship1", rush=True)

        def complete():
            g = fresh()
            return api.complete_build(g, g.tiles[(1, 0)])

        def reach():
            g = fresh()
            return api.reach_map(g, g.units[0])

        def move():
            g = fresh()
            return api.move_unit_to(g, g.units[0], 2, 0)

        def colonize():
            g = fresh()
            return api.colonize(g, g.units[0])

        def power():
            g = fresh()
            return api.power(g.units[0])

        def duel():
            g = fresh()
            return api.attack_unit(g, g.units[0], g.units[2])

        def hit_tile():
            g = fresh()
            return api.attack_tile(g, g.units[0], g.tiles[(1, 0)])

        def tdef():
            g = fresh()
            return api.tile_defense(g, g.tiles[(1, 0)])

        def capture():
            g = fresh()
            return api.capture_tile(g, g.civs[0].id, g.tiles[(1, 0)])

        def war():
            g = fresh()
            return api.declare_war(g, g.civs[0], g.civs[1])

        def peace():
            g = fresh()
            return api.make_peace(g, g.civs[0], g.civs[1])

        def attitude():
            g = fresh()
            return api.attitude_of(g, g.civs[1])

        def broadcast():
            g = fresh()
            return api.do_broadcast(g, g.galaxies[0].id, g.galaxies[1].id)

        def strikes():
            g = fresh()
            return api.process_strikes(g)

        def fog():
            g = fresh()
            api.compute_fog(g, 0)
            return g.visible

        def eliminate():
            g = fresh()
            return api.check_elimination(g)

        def victory():
            g = fresh()
            return api.check_victory(g, 0)

        def spawn():
            g = fresh()
            return api.spawn_fractures(g)

        def fractures():
            g = fresh()
            return api.process_fractures(g)

        def event():
            g = fresh()
            return api.random_event(g)

        def goto():
            g = fresh()
            return api.auto_goto(g)

        calls = {
            "civ_income": (income, Income),
            "process_civ_turn": (process_civ, list),
            "build_turns": (build_turn_count, int),
            "begin_build": (begin, list),
            "build_with": (with_flags, list),
            "complete_build": (complete, list),
            "reach_map": (reach, set),
            "move_unit_to": (move, list),
            "colonize": (colonize, list),
            "power": (power, float),
            "attack_unit": (duel, list),
            "attack_tile": (hit_tile, list),
            "tile_defense": (tdef, float),
            "capture_tile": (capture, list),
            "declare_war": (war, list),
            "make_peace": (peace, list),
            "attitude_of": (attitude, float),
            "do_broadcast": (broadcast, list),
            "process_strikes": (strikes, list),
            "compute_fog": (fog, set),
            "check_elimination": (eliminate, list),
            "check_victory": (victory, list),
            "spawn_fractures": (spawn, list),
            "process_fractures": (fractures, list),
            "random_event": (event, list),
            "auto_goto": (goto, list),
        }
        for name, (call, want) in calls.items():
            with self.subTest(name=name):
                try:
                    got = call()
                except NotImplementedError as exc:      # pragma: no cover
                    self.fail(f"api.{name} 还是占位：{exc}")
                self.assertIsInstance(got, want, f"api.{name} 返回值类型不对")

    def test_core02_is_implemented(self) -> None:
        """② 的 5 个函数不能再抛 NotImplementedError。"""
        calls = {
            "start_game": lambda: api.start_game("small", "normal", "normal", seed=3),
            "validate_world": lambda: api.validate_world(
                api.start_game("small", "normal", "normal", seed=3)),
            "next_turn": lambda: api.next_turn(
                api.start_game("small", "normal", "normal", seed=3)),
            "to_json": lambda: api.to_json(
                api.start_game("small", "normal", "normal", seed=3)),
            "from_json": lambda: api.from_json(
                api.to_json(api.start_game("small", "normal", "normal", seed=3))),
        }
        for name, call in calls.items():
            with self.subTest(name=name):
                try:
                    call()
                except NotImplementedError as exc:      # pragma: no cover
                    self.fail(f"api.{name} 还是占位：{exc}")


if __name__ == "__main__":
    unittest.main()
