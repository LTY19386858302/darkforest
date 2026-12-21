"""首次新手教程的关卡、记录与实际操作流程测试。"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from darkforest.core import api
from darkforest.core.demo import make_demo_game
from darkforest.core.tutorial import TUTORIAL_TARGET, TutorialGuide, make_tutorial_game
from darkforest.profile import PlayerProfile

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

try:
    import pygame
except ImportError:
    pygame = None

if pygame is not None:
    from darkforest.ui.app import DarkForestApp


class TestTutorialLevel(unittest.TestCase):
    def test_level_has_safe_training_opponent_and_colony_ship(self) -> None:
        game = make_tutorial_game(seed=7)
        self.assertEqual(game.size_key, "tutorial")
        self.assertEqual(len(game.units), 1)
        self.assertEqual(game.units[0].type, "colony")
        self.assertTrue(game.civs[1].human)
        self.assertFalse(game.civs[1].ai_managed)
        self.assertIsNone(game.tile(*TUTORIAL_TARGET).owner)

    def test_guide_only_advances_for_expected_action(self) -> None:
        guide = TutorialGuide()
        self.assertFalse(guide.notify("colonized"))
        for action in ("start", "select_colony", "move_mode", "moved_to_target",
                       "colonized", "turn_ended"):
            self.assertTrue(guide.notify(action))
        self.assertEqual(guide.step, "complete")

    def test_real_rules_complete_the_level(self) -> None:
        game = make_tutorial_game()
        ship = game.units[0]
        api.move_unit_to(game, ship, *TUTORIAL_TARGET)
        api.colonize(game, ship)
        self.assertEqual(game.tile(*TUTORIAL_TARGET).owner, 0)
        self.assertEqual(game.units, [])
        api.next_turn(game)
        self.assertEqual(game.turn, 2)
        self.assertFalse(game.over)

    def test_first_entry_record_is_persistent(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
            path = Path(folder) / "profile.json"
            profile = PlayerProfile(path)
            self.assertTrue(profile.needs_tutorial)
            profile.complete_tutorial()
            self.assertFalse(PlayerProfile(path).needs_tutorial)


@unittest.skipIf(pygame is None, "需要安装 pygame-ce")
class TestTutorialInteraction(unittest.TestCase):
    def setUp(self) -> None:
        pygame.init()
        pygame.display.set_mode((1280, 800))

    def tearDown(self) -> None:
        pygame.quit()

    def test_first_gui_entry_auto_selects_tutorial(self) -> None:
        from darkforest.__main__ import cmd_gui

        with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
            path = Path(folder) / "profile.json"
            with patch("darkforest.ui.app.run", return_value=0) as mocked_run:
                self.assertEqual(cmd_gui(False, 3, size="small", profile_path=path), 0)
                self.assertIsNotNone(mocked_run.call_args.kwargs["tutorial"])
                PlayerProfile(path).complete_tutorial()
                self.assertEqual(cmd_gui(False, 3, size="small", profile_path=path), 0)
                self.assertIsNone(mocked_run.call_args.kwargs["tutorial"])

    def test_complete_tutorial_enters_normal_game(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
            root = Path(folder)
            profile = PlayerProfile(root / "profile.json")
            app = DarkForestApp(make_tutorial_game(), "教程", save_root=root / "saves",
                                tutorial=TutorialGuide(), profile=profile,
                                normal_game_factory=make_demo_game)
            app.draw(pygame.display.get_surface())
            app.dispatch("tutorial_start")
            app.session.sel_unit = app.game.units[0]
            app.session.sel_tile = app.game.tile(app.game.units[0].q, app.game.units[0].r)
            app.tutorial.notify("select_colony")
            app.dispatch("unit_move")
            self.assertEqual(app.tutorial.step, "destination")
            app._move_to(TUTORIAL_TARGET)
            self.assertEqual(app.tutorial.step, "colonize")
            app.dispatch("unit_colonize")
            self.assertEqual(app.tutorial.step, "end_turn")
            app.end_turn()
            self.assertEqual(app.tutorial.step, "complete")
            app.draw(pygame.display.get_surface())
            app.dispatch("tutorial_finish")
            self.assertIsNone(app.tutorial)
            self.assertEqual(app.game.size_key, "tiny")
            self.assertFalse(profile.needs_tutorial)
            self.assertFalse(PlayerProfile(profile.path).needs_tutorial)

    def test_skip_also_marks_first_entry_complete(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
            root = Path(folder)
            profile = PlayerProfile(root / "profile.json")
            app = DarkForestApp(make_tutorial_game(), "教程", tutorial=TutorialGuide(),
                                profile=profile, normal_game_factory=make_demo_game)
            app.dispatch("tutorial_skip")
            self.assertIsNone(app.tutorial)
            self.assertFalse(PlayerProfile(profile.path).needs_tutorial)


if __name__ == "__main__":
    unittest.main()
