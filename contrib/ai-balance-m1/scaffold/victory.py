# SCAFFOLD(④) —— 临时内核，仅用于验收 ai/simple_ai.py 与 tools/balance.py。
# 真实的 ②③ 实现落地后，本文件可整文件覆盖，不影响 ai/ 与 tools/。
# 若你负责 ②③：请把这行注释当作"未评审代码"的提示，按你的实现替换即可。
"""胜负判定。

三个结局
--------
* ``elimination``：只剩一个文明活着；
* ``draw``：全部灭亡（同归于尽）；
* ``timeout``：到 ``DEFAULT_MAX_TURNS`` 还没分出胜负，判定僵局。

**结局原因不写进 Game 字段**（``Game`` 是 slots 冻结契约，加字段要评审），
而是往 ``g.logs`` 里塞一条 ``{"kind": "end", ...}``，balance.py 从那里读。
"""

from __future__ import annotations

from .events import GameEvent, LOG_BAD
from .state import Game

#: 安全阀：超过这个回合数强制判僵局。balance.py 通常比它更早收兵。
DEFAULT_MAX_TURNS = 300


def check_elimination(g: Game) -> list[GameEvent]:
    """**丢掉全部行星即灭亡**，残余舰队变成无主残骸。

    这条比"地块和单位都没了才算死"更符合直觉，也避免出现"一艘船在外面飘，
    整个文明永远不死"的僵局——那会让所有对局都拖到回合上限。
    """
    events: list[GameEvent] = []
    for c in g.civs:
        if not c.alive:
            continue
        if g.tiles_of(c.id):
            continue
        c.alive = False
        derelict = 0
        for u in g.units_of(c.id):
            u.derelict = True
            derelict += 1
        text = f"{c.name} 已灭亡"
        if derelict:
            text += f"，{derelict} 艘舰船成为无主残骸"
        events.append(GameEvent.log(text, LOG_BAD, c.id))
    return events


def check_victory(g: Game, player_id: int = 0,
                  max_turns: int | None = None) -> list[GameEvent]:
    """胜负判定。返回空列表表示游戏继续。"""
    if g.over:
        return []

    limit = DEFAULT_MAX_TURNS if max_turns is None else max_turns
    events: list[GameEvent] = []

    alive = [c for c in g.civs if c.alive]
    player = g.player()

    if len(alive) == 1:
        winner = alive[0]
        g.over = True
        g.won = bool(winner.is_player)
        reason = "elimination"
        events.append(GameEvent.gameover(
            g.won, "胜利" if g.won else "失败",
            f"{winner.name} 成为唯一的文明" if not g.won else "你活到了最后"))
        _record_end(g, reason, winner.id)
        return events

    if not alive:
        g.over = True
        g.won = False
        events.append(GameEvent.gameover(False, "同归于尽", "星图上已无文明"))
        _record_end(g, "draw", None)
        return events

    if g.turn > limit:
        g.over = True
        g.won = False
        events.append(GameEvent.gameover(
            False, "僵局", f"{limit} 回合内未分出胜负"))
        _record_end(g, "timeout", None)
        return events

    _ = player_id  # 预留：多人时用于判定"你的胜负"
    return events


def _record_end(g: Game, reason: str, winner_id: int | None) -> None:
    g.logs.append({
        "kind": "end",
        "reason": reason,
        "turn": g.turn,
        "winner": winner_id,
    })
