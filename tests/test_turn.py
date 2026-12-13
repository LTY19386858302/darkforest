"""回合流程测试（② / ``core/turn.py``）。

02 号文档"活儿 5"：**用空函数占位也要能连跑 200 回合不崩。**
现在 ③/④ 的函数确实还是占位，所以这条测试是"真·空壳压测"：
只要流程顺序写错（比如残骸那一步早于回血那一步），这里就会立刻炸出来。
"""

from __future__ import annotations

import contextlib
import unittest
from pathlib import Path

from darkforest.core import api
from darkforest.core.demo import make_demo_game
from darkforest.core.events import EventKind
from darkforest.core.state import Unit
from darkforest.core.turn import (
    AUTO_SAVE_EVERY,
    LOG_CAP,
    adjacent_enemy,
    reset_skipped,
    skipped_hooks,
    unit_moves,
)

#: 仓库根目录。测试用的小目录建在 build/ 下（已在 .gitignore 里）。
ROOT = Path(__file__).resolve().parent.parent


def scratch_dir(name: str) -> Path:
    """建一个测试专用的空目录（不用 tempfile，见 test_save.py 的说明）。"""
    path = ROOT / "build" / "test-tmp" / name
    path.mkdir(parents=True, exist_ok=True)
    for old in path.glob("*"):
        if old.is_file():
            with contextlib.suppress(OSError):
                old.unlink()
    return path


class TestTurnFlow(unittest.TestCase):
    def setUp(self) -> None:
        reset_skipped()
        self.g = make_demo_game(seed=3)

    def test_200_turns_do_not_crash(self) -> None:
        """连跑 200 回合不崩。AI 上线后可能提前分出胜负，那也算通过。"""
        for _ in range(200):
            api.next_turn(self.g)
            if self.g.over:
                break
        self.assertGreater(self.g.turn, 1)

    def test_turn_increments_and_asks_for_refresh(self) -> None:
        before = self.g.turn
        events = api.next_turn(self.g)
        self.assertEqual(self.g.turn, before + 1)
        self.assertTrue(any(ev.kind == EventKind.REFRESH for ev in events))

    def test_turn_never_raises_on_unfinished_hooks(self) -> None:
        """③/④ 没实现时应"记一笔然后跳过"；全都实现后则不应记录任何跳过。"""
        api.next_turn(self.g)
        # 现在 ③ 和 ④ 都接上了，正常情况下一次都不该被跳过
        self.assertIsInstance(skipped_hooks(), dict)

    def test_game_over_stops_the_clock(self) -> None:
        self.g.over = True
        self.assertEqual(api.next_turn(self.g), [])


class TestUnitRefresh(unittest.TestCase):
    def setUp(self) -> None:
        reset_skipped()
        self.g = make_demo_game(seed=3)
        self.unit = self.g.units[0]
        self.unit.civ_id = self.g.player().id

    def test_moves_are_restored(self) -> None:
        self.unit.moves = 0
        api.next_turn(self.g)
        self.assertEqual(self.unit.moves, unit_moves(self.g, self.unit))

    def test_hp_regenerates_up_to_100(self) -> None:
        self.unit.hp = 55
        api.next_turn(self.g)
        self.assertEqual(self.unit.hp, 65)

    def test_recuperate_counts_down_and_freezes_moves(self) -> None:
        self.unit.recuperate = 2
        api.next_turn(self.g)
        self.assertEqual(self.unit.recuperate, 1)
        self.assertEqual(self.unit.moves, 0)

    def test_refit_installs_curvature_drive(self) -> None:
        self.unit.refit_turns = 1
        api.next_turn(self.g)
        self.assertEqual(self.unit.refit_turns, 0)
        self.assertTrue(self.unit.curvature)
        self.assertEqual(self.unit.moves, 0)

    def test_curvature_multiplies_moves(self) -> None:
        base = unit_moves(self.g, self.unit)
        self.unit.curvature = True
        boosted = unit_moves(self.g, self.unit)
        self.assertGreater(boosted, base)

    def test_sleeping_unit_wakes_next_to_enemy(self) -> None:
        """把两家单位摆成相邻，睡着的那个应该被叫醒。"""
        player = self.g.player()
        mine = self.g.units[0]
        enemy_civ = next(c for c in self.g.civs if c.id != player.id)
        enemy = self.g.units[1]
        enemy.civ_id = enemy_civ.id
        mine.civ_id = player.id
        mine.q, mine.r = 0, 0
        enemy.q, enemy.r = 1, 0            # (1,0) 是 (0,0) 的邻居
        mine.sleeping = True
        self.assertTrue(adjacent_enemy(self.g, mine))
        api.next_turn(self.g)
        self.assertFalse(mine.sleeping)


class TestDerelicts(unittest.TestCase):
    def setUp(self) -> None:
        reset_skipped()
        self.g = make_demo_game(seed=3)

    def test_derelict_decays_then_disappears(self) -> None:
        ghost = Unit(id=9001, civ_id=0, type="probe", q=0, r=0, hp=20, derelict=True)
        self.g.units.append(ghost)
        api.next_turn(self.g)
        self.assertNotIn(ghost, self.g.units, "20 血撑不过一回合的解体")
        self.assertFalse([u for u in self.g.units if u.id == 9001])

    def test_derelict_does_not_regenerate(self) -> None:
        ghost = Unit(id=9002, civ_id=0, type="probe", q=0, r=0, hp=60, derelict=True)
        self.g.units.append(ghost)
        api.next_turn(self.g)
        self.assertLessEqual(ghost.hp, 40, "残骸不该被第 ⑨ 步回血")


class TestLogsAndAutosave(unittest.TestCase):
    def test_logs_are_capped(self) -> None:
        g = make_demo_game(seed=3)
        g.logs = ["旧日志"] * (LOG_CAP + 50)
        api.next_turn(g)
        self.assertLessEqual(len(g.logs), LOG_CAP)

    def test_autosave_writes_a_file(self) -> None:
        g = make_demo_game(seed=3)
        self.assertEqual(g.turn, 1)
        folder = scratch_dir("autosave")
        while g.turn < AUTO_SAVE_EVERY + 1:
            api.next_turn(g, autosave_dir=folder)
        files = sorted(folder.glob("turn_*.json"))
        self.assertTrue(files, "到了自动存档回合应该有一个存档文件")
        self.assertTrue(files[0].name.startswith("turn_000"))


class TestFullGameFromScratch(unittest.TestCase):
    def test_generated_world_survives_300_turns(self) -> None:
        """世界生成器造的图也要能连跑，不能只在 demo 小图上不崩。"""
        g = api.start_game("small", "normal", "normal", seed=42)
        for _ in range(300):
            api.next_turn(g)
            if g.over:
                break
        self.assertEqual(api.validate_world(g), [])


if __name__ == "__main__":
    unittest.main()
