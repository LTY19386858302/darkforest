# SCAFFOLD(④) —— 临时内核，仅用于验收 ai/simple_ai.py 与 tools/balance.py。
# 真实的 ②③ 实现落地后，本文件可整文件覆盖，不影响 ai/ 与 tools/。
# 若你负责 ②③：请把这行注释当作"未评审代码"的提示，按你的实现替换即可。
"""回合推进（M1）。

一回合里发生什么
----------------
1. 回合数 +1；
2. 每个活着的文明结算经济（产出、科研、人口）；
3. 每个 AI 文明行动（造兵 + 移动）；
4. 判定灭亡与胜负。

**玩家不自动行动**：玩家单位的移动力在这里只做重置，具体的走位由 UI 触发。
无头模式下玩家文明等同于"挂机"，这也是平衡测试想看的极端情况之一。
"""

from __future__ import annotations

from . import economy, victory
from .events import GameEvent
from .rules import UNIT_TYPES
from .state import Game


def next_turn(g: Game, *, player_id: int = 0) -> list[GameEvent]:
    """推进一个回合，返回期间产生的事件。"""
    if g.over:
        return []

    g.turn += 1
    events: list[GameEvent] = []

    # 1) 经济
    for c in g.civs:
        if not c.alive:
            continue
        events.extend(economy.process_civ_turn(g, c))

    # 2) 行动
    for c in g.civs:
        if not c.alive:
            continue
        if c.is_player:
            _refresh_player_moves(g, c)
            continue
        from ..ai.simple_ai import ai_turn
        events.extend(ai_turn(g, c, player_id=player_id))

    # 3) 判定
    events.extend(victory.check_elimination(g))
    events.extend(victory.check_victory(g, player_id))

    return events


def _refresh_player_moves(g: Game, c) -> None:
    for u in g.units_of(c.id):
        ut = UNIT_TYPES.get(u.type)
        u.moves = ut.moves if ut else 2
