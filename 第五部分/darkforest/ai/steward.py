"""掉线真人文明的 AI 代管。"""

from __future__ import annotations

from ..core import api
from ..core.events import GameEvent
from ..core.state import Civ, Game


def steward_turn(g: Game, c: Civ) -> list[GameEvent]:
    return api.ai_turn(g, c, player_id=c.id)
