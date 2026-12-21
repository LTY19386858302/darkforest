"""③ 胜负：灭亡判定与四种结局。

原版对应：``checkElimination`` / ``checkVictory``（HTML 第 2400 行附近）。

灭亡条件最容易写错的一条
------------------------
> 既没有殖民行星、也没有殖民船 = 灭亡。

**不是"没地盘就死"**：只要还有一艘殖民船在飘，这个文明就还活着，
它的舰队也还能打仗（原版的"流浪文明"）。这条写在 ``check_elimination`` 里，
改动前先想清楚会不会把玩家的最后一艘殖民船算成死亡。
"""

from __future__ import annotations

from .events import LOG_BAD, GameEvent
from .rules import ANTENNA_WIN
from .state import Game

#: 四种结局的名字，UI 的结算面板直接用。
ENDING_CONQUEST = "统治胜利"
ENDING_SWORDHOLDER = "执剑人胜利"
ENDING_CURVATURE = "曲率航行胜利"
ENDING_DESTROYED = "文明毁灭"


def home_planets(g: Game, civ_id: int) -> list:
    """这个文明还活着的殖民行星。"""
    return [t for t in g.tiles.values()
            if t.owner == civ_id and t.kind == "planet" and not t.ruined]


def has_colony_ship(g: Game, civ_id: int) -> bool:
    return any(u.civ_id == civ_id and u.type == "colony" and not u.derelict
               for u in g.units)


def check_elimination(g: Game) -> list[GameEvent]:
    """把满足灭亡条件的文明请出场，它的舰队变成无主残骸。"""
    ev: list[GameEvent] = []
    for c in g.civs:
        if not c.alive:
            continue
        if home_planets(g, c.id) or has_colony_ship(g, c.id):
            continue

        c.alive = False
        doomed = [u for u in g.units if u.civ_id == c.id]
        for u in doomed:
            u.derelict = True
            u.moves = 0
        ev.append(GameEvent.log(
            f"【文明灭亡】{c.name} 失去了最后一颗行星与殖民船。", LOG_BAD, c.id))
        if c.is_player:
            ev.append(GameEvent.gameover(
                False, ENDING_DESTROYED,
                f"{c.name} 的最后一座城市熄灭，宇宙里再没有人记得你的名字。"))
    return ev


def check_victory(g: Game, player_id: int = 0) -> list[GameEvent]:
    """判定玩家是否赢了。已经结束的局不重复判定。"""
    if g.over:
        return []
    player = g.civ(player_id) or g.player()
    if player is None:
        return []
    ev: list[GameEvent] = []

    # 1) 玩家没了
    if not player.alive:
        g.over = True
        g.won = False
        g.winner = None
        ev.append(GameEvent.gameover(
            False, ENDING_DESTROYED, "你的文明已经不复存在。"))
        return ev

    # 2) 其他文明全灭 → 统治胜利
    others = [c for c in g.civs if c.id != player.id and c.alive]
    if not others:
        g.over = True
        g.won = True
        g.winner = player.id
        ev.append(GameEvent.gameover(
            True, ENDING_CONQUEST, "星图上再没有别的文明。黑暗森林里，你成了唯一的光。"))
        return ev

    # 3) 执剑人：引力波天线建够，且握着开关
    need = ANTENNA_WIN + (1 if g.doom else 0)
    antennas = [t for t in g.tiles.values()
                if t.owner == player.id and "antenna" in t.buildings]
    if ("swordholder" in player.researched
            and len(antennas) >= need):
        g.over = True
        g.won = True
        g.winner = player.id
        ev.append(GameEvent.gameover(
            True, ENDING_SWORDHOLDER,
            f"{len(antennas)} 座天线同时指向宇宙。从今天起，你就是执剑人。"))
        return ev

    # 4) 曲率航行胜利：当前玩家的方舟已经开出地图边缘
    if g.ark_civs.get(player.id, 0) > 0:
        g.over = True
        g.won = True
        g.winner = player.id
        ev.append(GameEvent.gameover(
            True, ENDING_CURVATURE, "星舰方舟驶出了星图边缘，身后是整片黑暗。"))
    return ev


def victory_progress(g: Game, player_id: int = 0) -> dict[str, object]:
    """给 UI 的"胜利进度"面板：每条路走到哪了。"""
    player = g.civ(player_id) or g.player()
    if player is None:
        return {}
    need = ANTENNA_WIN + (1 if g.doom else 0)
    antennas = [t for t in g.tiles.values()
                if t.owner == player.id and "antenna" in t.buildings]
    others = [c for c in g.civs if c.id != player.id and c.alive]
    return {
        "conquest": {"left": len(others), "done": not others},
        "swordholder": {
            "antennas": len(antennas),
            "need": need,
            "tech": "swordholder" in player.researched,
            "done": "swordholder" in player.researched and len(antennas) >= need,
        },
        "curvature": {"launched": g.ark_civs.get(player.id, 0),
                      "done": g.ark_civs.get(player.id, 0) > 0},
    }
