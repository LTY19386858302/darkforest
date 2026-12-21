"""新手教程关卡与步骤状态机。"""

from __future__ import annotations

from dataclasses import dataclass

from .events import GameEvent
from .hex import iter_map_cells
from .rng import Rng
from .rules import STARS
from .state import Civ, Galaxy, Game, MapConfig, Tile, Unit

TUTORIAL_HOME = (1, 0)
TUTORIAL_TARGET = (0, 1)
TUTORIAL_ORDER = ("welcome", "select", "move", "destination", "colonize", "end_turn", "complete")


@dataclass(slots=True)
class TutorialGuide:
    step: str = "welcome"

    @property
    def index(self) -> int:
        return TUTORIAL_ORDER.index(self.step)

    def notify(self, action: str) -> bool:
        expected = {
            "welcome": "start",
            "select": "select_colony",
            "move": "move_mode",
            "destination": "moved_to_target",
            "colonize": "colonized",
            "end_turn": "turn_ended",
        }
        if self.step == "complete" or expected.get(self.step) != action:
            return False
        self.step = TUTORIAL_ORDER[self.index + 1]
        return True


def make_tutorial_game(seed: int = 0) -> Game:
    """一张只有基础操作、训练对手不会主动行动的微型星图。"""
    game = Game(
        map_r=3,
        size_key="tutorial",
        seed=seed,
        rng=Rng(seed),
        cfg=MapConfig(label="新手教程", gal=1, map_r=3, min_d=0, civs=2, zoom=0.85),
        player_immune=True,
    )
    for q, r in iter_map_cells(game.map_r):
        game.tiles[(q, r)] = Tile(q=q, r=r)

    star = game.tiles[(0, 0)]
    star.kind = "star"
    star.galaxy_id = 0
    star.star_type = STARS["yellow"].id
    star.owner = 0
    home = game.tiles[TUTORIAL_HOME]
    home.kind = "planet"
    home.galaxy_id = 0
    home.planet_type = "terran"
    home.p_idx = 1
    home.owner = 0
    home.pop = 3
    target = game.tiles[TUTORIAL_TARGET]
    target.kind = "planet"
    target.galaxy_id = 0
    target.planet_type = "ocean"
    target.p_idx = 2
    game.galaxies = [Galaxy(id=0, name="摇篮星系", q=0, r=0)]

    player = Civ(id=0, name="人类", color="#4dd0e1", is_player=True,
                 energy=200.0, aggression=0.0, human=True)
    observer = Civ(id=1, name="训练观测站", color="#8291aa", human=True, aggression=0.0)
    game.civs = [player, observer]
    remote = game.tiles[(3, -2)]
    remote.kind = "planet"
    remote.planet_type = "desert"
    remote.owner = 1
    remote.pop = 1

    game.units = [Unit(id=1, civ_id=0, type="colony", q=TUTORIAL_HOME[0],
                       r=TUTORIAL_HOME[1], moves=2)]
    game.next_uid = 2
    game.unit_nums = {"0:colony": 1}
    for coord in iter_map_cells(2):
        game.explored.add(coord)
        game.visible.add(coord)
    game.known_gal = {0}
    game.revealed = {(0, 0)}
    game.logs = [GameEvent.log("欢迎进入新手教程。这里的时间只属于你，训练对手不会主动行动。")]
    return game
