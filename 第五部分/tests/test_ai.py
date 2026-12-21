from __future__ import annotations

import unittest

from darkforest.core import api
from darkforest.core.demo import make_demo_game
from darkforest.core.save import dumps
from darkforest.tools.balance import run_games


class TestAI(unittest.TestCase):
    def test_ai_produces_researches_builds_and_moves(self) -> None:
        game = make_demo_game(seed=8)
        civ = game.civs[1]
        before = civ.energy
        events = api.ai_turn(game, civ)
        self.assertTrue(events)
        self.assertNotEqual(civ.energy, before)
        self.assertIsNotNone(civ.researching)
        self.assertTrue(any(tile.queue is not None for tile in game.tiles_of(civ.id)))

    def test_same_seed_replays_identically(self) -> None:
        first = api.start_game("small", "normal", "normal", seed=19)
        second = api.start_game("small", "normal", "normal", seed=19)
        for _ in range(8):
            api.next_turn(first)
            api.next_turn(second)
        self.assertEqual(dumps(first), dumps(second))

    def test_steward_uses_same_complete_turn(self) -> None:
        game = make_demo_game(seed=3)
        civ = game.civs[1]
        civ.human = True
        civ.ai_managed = True
        self.assertTrue(api.steward_turn(game, civ))

    def test_balance_runner(self) -> None:
        result = run_games(1, "normal", size="small", turns=3, seed=2)
        self.assertEqual(result.games, 1)
        self.assertEqual(result.average_turns, 3)


class TestActions(unittest.TestCase):
    def test_research_policy_gift_and_fortify(self) -> None:
        game = make_demo_game()
        player, other = game.civs
        self.assertTrue(api.choose_research(game, player, "basics"))
        player.civics_done.add("tribe")
        self.assertTrue(api.adopt_policy(game, player, "planned"))
        self.assertIn("planned", player.policies.values())
        energy = other.energy
        api.send_gift(game, player, other)
        self.assertEqual(other.energy, energy + 50)
        unit = game.units[0]
        api.fortify_unit(game, unit)
        self.assertTrue(unit.fortified)
        self.assertEqual(unit.moves, 0)

    def test_ark_and_one_shot_weapons(self) -> None:
        game = make_demo_game()
        ark = game.units[0]
        ark.type = "ark"
        ark.q, ark.r = game.map_r, 0
        api.launch_ark(game, ark)
        self.assertEqual(game.arks_launched, 1)
        self.assertEqual(game.ark_civs, {0: 1})
        events = api.check_victory(game, 0)
        self.assertTrue(any(event.kind == "gameover" for event in events))

        bullet = next(unit for unit in game.units if unit.civ_id == 0)
        bullet.type = "lightbullet"
        bullet.q, bullet.r = game.galaxies[1].q, game.galaxies[1].r
        api.use_lightbullet(game, bullet, 1)
        self.assertEqual(game.strikes[-1]["kind"], "lightbullet")
        self.assertNotIn(bullet, game.units)

    def test_ai_ark_does_not_award_player_victory(self) -> None:
        game = make_demo_game()
        ark = game.units[2]
        ark.type = "ark"
        ark.q, ark.r = game.map_r, 0
        api.launch_ark(game, ark)
        self.assertEqual(game.ark_civs, {1: 1})
        self.assertFalse(game.won)
        self.assertFalse(any(event.kind == "gameover" for event in api.check_victory(game, 0)))


if __name__ == "__main__":
    unittest.main()
