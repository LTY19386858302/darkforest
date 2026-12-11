"""存档测试（② / ``core/save.py``）。

02 号文档"活儿 6"的验收标准只有一句，但很硬：

    **存 → 读 → 再存，两次的文本必须完全一样。**

为什么这么严格？因为它是"有没有偷偷丢字段"的唯一可靠探测法：
漏存一个字段时读出来是默认值，再存一遍文本就变了——测试立刻红。
"""

from __future__ import annotations

import contextlib
import json
import unittest
from pathlib import Path

from darkforest.core import api
from darkforest.core.rng import Rng
from darkforest.core.save import SAVE_VERSION, dumps, load_file, loads, save_file
from darkforest.core.state import Game

#: 仓库根目录。测试用的小目录建在 build/ 下（已在 .gitignore 里）。
ROOT = Path(__file__).resolve().parent.parent


def scratch_dir(name: str) -> Path:
    """建一个测试专用的空目录。

    不用 ``tempfile.TemporaryDirectory``：Windows 沙箱下删系统 temp 会被拒绝，
    而 ``ignore_cleanup_errors`` 也压不住那个 PermissionError。
    """
    path = ROOT / "build" / "test-tmp" / name
    path.mkdir(parents=True, exist_ok=True)
    for old in path.glob("*"):
        if old.is_file():
            with contextlib.suppress(OSError):
                old.unlink()
    return path


def make_running_game(seed: int = 5) -> Game:
    """造一局已经跑了几回合的游戏，比开局状态更能暴露漏字段的问题。"""
    g = api.start_game("small", "normal", "normal", seed=seed)
    for _ in range(3):
        api.next_turn(g)
    return g


class TestRoundTrip(unittest.TestCase):
    def test_text_is_identical_after_roundtrip(self) -> None:
        g = make_running_game()
        first = dumps(g)
        second = dumps(api.from_json(api.to_json(g)))
        self.assertEqual(first, second)

    def test_state_survives_roundtrip(self) -> None:
        g = make_running_game()
        g2 = api.from_json(api.to_json(g))
        self.assertEqual(g2.turn, g.turn)
        self.assertEqual(g2.map_r, g.map_r)
        self.assertEqual(g2.size_key, g.size_key)
        self.assertEqual(g2.seed, g.seed)
        self.assertEqual([c.name for c in g2.civs], [c.name for c in g.civs])
        self.assertEqual([(u.id, u.q, u.r) for u in g2.units],
                         [(u.id, u.q, u.r) for u in g.units])
        self.assertEqual(len(g2.tiles), len(g.tiles))
        self.assertEqual(g2.explored, g.explored)
        # 行星类型这种"看起来无关紧要"的字段最容易漏
        for key, tile in g.tiles.items():
            self.assertEqual(g2.tiles[key].kind, tile.kind)
            self.assertEqual(g2.tiles[key].planet_type, tile.planet_type)

    def test_rng_restarts_from_seed(self) -> None:
        """读档后随机序列应该和同种子的新序列一致（见 save.py 顶部说明）。"""
        g = make_running_game(seed=17)
        g2 = api.from_json(api.to_json(g))
        expect = Rng(17)
        self.assertEqual(g2.rng.randint(1, 100), expect.randint(1, 100))

    def test_file_roundtrip(self) -> None:
        g = make_running_game()
        path = scratch_dir("save") / "slot1.json"
        save_file(g, path)
        self.assertTrue(path.exists())
        self.assertFalse(path.with_name("slot1.json.tmp").exists())
        again = load_file(path)
        self.assertEqual(dumps(again), dumps(g))


class TestThreeRules(unittest.TestCase):
    """三条铁律，每条一个测试。"""

    def test_rule1_sets_are_sorted(self) -> None:
        g = make_running_game()
        data = api.to_json(g)
        for key in ("explored", "visible", "revealed", "met", "known_gal"):
            with self.subTest(field=key):
                self.assertEqual(data[key], sorted(data[key]))

    def test_rule2_missing_fields_fall_back_to_defaults(self) -> None:
        """老存档少了新字段，也必须有默认值，不能 KeyError。"""
        g = make_running_game()
        data = api.to_json(g)
        del data["civs"][0]["hunt_boost"]         # 以后新加的字段
        del data["civs"][0]["policies"]
        del data["units"][0]["fracture_power"]
        del data["tiles"][0]["flattened"]
        g2 = api.from_json(data)
        self.assertIsInstance(g2, Game)
        self.assertEqual(g2.civs[0].hunt_boost, 0.0)
        self.assertEqual(set(g2.civs[0].policies), {"eco", "mil", "sci"})

    def test_rule3_orphans_are_dropped(self) -> None:
        g = make_running_game()
        data = api.to_json(g)
        data["units"].append({"id": 9999, "civ_id": 9999,
                              "type": "probe", "q": 0, "r": 0})
        g2 = api.from_json(data)
        self.assertFalse([u for u in g2.units if u.id == 9999])

    def test_dead_civ_units_become_derelict(self) -> None:
        g = make_running_game()
        data = api.to_json(g)
        victim = data["civs"][1]
        victim["alive"] = False
        g2 = api.from_json(data)
        mine = [u for u in g2.units if u.civ_id == victim["id"]]
        self.assertTrue(mine, "这个文明本来应该有部队")
        for u in mine:
            self.assertTrue(u.derelict)
            self.assertEqual(u.moves, 0)
            self.assertIsNone(u.goto)


class TestBadInput(unittest.TestCase):
    def test_version_mismatch(self) -> None:
        data = api.to_json(api.start_game("small", "normal", "normal", seed=1))
        data["v"] = SAVE_VERSION + 99
        with self.assertRaises(ValueError) as ctx:
            api.from_json(data)
        self.assertIn("版本", str(ctx.exception))

    def test_missing_version(self) -> None:
        with self.assertRaises(ValueError):
            api.from_json({"turn": 3})

    def test_not_json(self) -> None:
        with self.assertRaises(ValueError):
            loads("这不是 JSON")

    def test_json_but_not_object(self) -> None:
        with self.assertRaises(ValueError):
            loads("[1, 2, 3]")

    def test_empty_tiles_is_rebuilt_from_map_r(self) -> None:
        """就算存档里一个格子都没存，也要按 map_r 把虚空铺回来。"""
        g = api.start_game("small", "normal", "normal", seed=1)
        data = api.to_json(g)
        data["tiles"] = []
        g2 = api.from_json(data)
        self.assertEqual(len(g2.tiles), len(g.tiles))

    def test_save_text_is_readable_chinese(self) -> None:
        """存档里直接写字，不要 \\uXXXX——出问题时要能用记事本看懂。"""
        text = dumps(api.start_game("small", "normal", "normal", seed=1))
        self.assertNotIn("\\u", text)
        json.loads(text)          # 顺便确认它还是合法 JSON


if __name__ == "__main__":
    unittest.main()
