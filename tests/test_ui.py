"""第五部分界面测试。

没有安装 pygame 的 CI 仍然可以跑其他零依赖测试，本文件会整体跳过。
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

try:
    import pygame
except ImportError:
    pygame = None

from darkforest.core.demo import make_demo_game
from darkforest.core.events import GameEvent
from darkforest.core.hex import pixel

if pygame is not None:
    from darkforest.ui import panels
    from darkforest.ui.app import DarkForestApp, run
    from darkforest.ui.camera import Camera
    from darkforest.ui.input import DragTracker
    from darkforest.ui.panels import SaveManager, tech_tree_layout
    from darkforest.ui.render_world import draw_unit_icon
    from darkforest.ui.theme import CYAN, Fonts


@unittest.skipIf(pygame is None, "需要安装 pygame-ce")
class TestCameraAndInput(unittest.TestCase):
    def test_coordinate_roundtrip(self) -> None:
        cam = Camera(100, 50, 0.8)
        screen = cam.world_to_screen(250, -80, (1280, 800))
        world = cam.screen_to_world(*screen, (1280, 800))
        self.assertAlmostEqual(world[0], 250)
        self.assertAlmostEqual(world[1], -80)

    def test_zoom_keeps_mouse_anchor(self) -> None:
        cam = Camera(100, 50, 0.8)
        mouse = (870, 360)
        before = cam.screen_to_world(*mouse, (1280, 800))
        cam.zoom_at(mouse, 2, (1280, 800))
        after = cam.screen_to_world(*mouse, (1280, 800))
        self.assertAlmostEqual(before[0], after[0])
        self.assertAlmostEqual(before[1], after[1])

    def test_drag_threshold_and_click(self) -> None:
        cam = Camera(0, 0, 1)
        drag = DragTracker()
        drag.begin((100, 100))
        self.assertFalse(drag.move((104, 104), cam))
        self.assertEqual((cam.x, cam.y), (0, 0))
        self.assertTrue(drag.move((107, 104), cam))
        self.assertNotEqual((cam.x, cam.y), (0, 0))
        self.assertFalse(drag.end())
        drag.begin((200, 200))
        self.assertTrue(drag.end())


@unittest.skipIf(pygame is None, "需要安装 pygame-ce")
class TestSaveManager(unittest.TestCase):
    def test_save_load_rename_export_import_delete(self) -> None:
        game = make_demo_game(seed=9)
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
            manager = SaveManager(Path(folder))
            path = manager.save(game, "测试存档")
            self.assertTrue(path.exists())
            self.assertEqual(manager.load(path).seed, 9)
            renamed = manager.rename(path, "第二回合")
            self.assertEqual(renamed.stem, "第二回合")
            exported = manager.export(renamed)
            imported, copy = manager.import_file(str(exported))
            self.assertEqual(imported.seed, 9)
            self.assertTrue(copy.exists())
            manager.delete(copy)
            self.assertFalse(copy.exists())

    def test_unsafe_filename_is_cleaned(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
            manager = SaveManager(Path(folder))
            path = manager.save(make_demo_game(), '测试:存档?"')
            self.assertNotIn(":", path.name)
            self.assertNotIn("?", path.name)


@unittest.skipIf(pygame is None, "需要安装 pygame-ce")
class TestRendering(unittest.TestCase):
    def setUp(self) -> None:
        pygame.init()
        pygame.display.set_mode((1280, 800))
        self.fonts = Fonts()

    def tearDown(self) -> None:
        pygame.quit()

    def test_all_nine_unit_icons(self) -> None:
        from darkforest.core.rules import UNIT_TYPES

        self.assertEqual(len(UNIT_TYPES), 9)
        surface = pygame.Surface((400, 100), pygame.SRCALPHA)
        for index, key in enumerate(UNIT_TYPES):
            draw_unit_icon(surface, key, (25 + index * 42, 50), 0.5, CYAN)
        pixels = pygame.image.tobytes(surface, "RGBA")
        self.assertTrue(any(pixels[3::4]), "9 个图标都应该真的画出像素")

    def test_side_panel_and_every_modal(self) -> None:
        game = make_demo_game()
        app = DarkForestApp(game, "测试", save_root=Path.cwd() / "tmp-ui-panel")
        app.session.sel_unit = game.units[0]
        app.session.sel_tile = game.tile(1, 0)
        screen = pygame.display.get_surface()
        app.draw(screen)
        self.assertTrue(app.buttons)
        for name in ("tech", "civics", "diplo", "save", "menu", "help", "victory", "network"):
            with self.subTest(name=name):
                app.panels.open(name, game)
                app.draw(screen)
                self.assertIsNotNone(app.buttons)

    def test_move_button_uses_rule_and_enters_move_mode(self) -> None:
        """③ 已接入后，移动按钮应计算可达范围，而不是再提示等待③。"""
        game = make_demo_game()
        app = DarkForestApp(game, "测试")
        app.session.sel_unit = game.units[0]
        app.dispatch("unit_move")
        self.assertEqual(app.mode, "move")
        self.assertTrue(app.session.move_mode)
        self.assertTrue(app.reachable)
        self.assertIn("移动", app.toast_text)

    def test_research_and_fortify_buttons_call_rules(self) -> None:
        game = make_demo_game()
        app = DarkForestApp(game, "测试")
        app.dispatch("tech_research", "basics")
        self.assertEqual(game.player().researching, "basics")
        app.session.sel_unit = game.units[0]
        app.dispatch("unit_fortify")
        self.assertTrue(game.units[0].fortified)

    def test_end_turn_and_log_limit(self) -> None:
        game = make_demo_game()
        app = DarkForestApp(game, "测试")
        app.end_turn()
        self.assertEqual(game.turn, 2)
        for i in range(230):
            app.bus.emit(GameEvent.log(str(i)))
        app._consume_events()
        self.assertEqual(len(app.logs), 200)
        self.assertEqual(app.logs[-1].text, "229")

    def test_tech_layout_has_four_layers(self) -> None:
        old = panels.TECHS
        try:
            panels.TECHS = {
                "a": {"name": "甲", "tier": 1},
                "b": {"name": "乙", "tier": 2, "requires": ["a"]},
                "c": {"name": "丙", "tier": 3, "requires": ["b"]},
                "d": {"name": "丁", "tier": 4, "requires": ["c"]},
            }
            result = tech_tree_layout(pygame.Rect(0, 0, 800, 500))
            self.assertEqual(list(result), ["a", "b", "c", "d"])
            self.assertTrue(result["a"].left < result["b"].left
                            < result["c"].left < result["d"].left)
        finally:
            panels.TECHS = old

    def test_mouse_click_selects_unit(self) -> None:
        game = make_demo_game()
        app = DarkForestApp(game, "测试")
        screen = pygame.display.get_surface()
        app.draw(screen)
        unit = game.units[0]
        pos = tuple(round(v) for v in app.camera.world_to_screen(
            *pixel(unit.q, unit.r), screen.get_size()))
        app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=pos))
        app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=pos))
        self.assertIs(app.session.sel_unit, unit)

    def test_autosave_after_five_turns(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
            game = make_demo_game()
            app = DarkForestApp(game, "测试", save_root=Path(folder))
            for _ in range(4):
                app.end_turn()
            self.assertEqual(game.turn, 5)
            files = list((Path(folder) / "auto").glob("*.json"))
            self.assertEqual(len(files), 1)
            self.assertEqual(files[0].name, "turn_0005.json")

    def test_complete_window_runs_two_frames(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
            result = run(make_demo_game(), max_frames=2, save_root=Path(folder))
        self.assertEqual(result, 0)


if __name__ == "__main__":
    unittest.main()
