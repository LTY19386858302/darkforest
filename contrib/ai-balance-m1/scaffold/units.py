# SCAFFOLD(④) —— 临时内核，仅用于验收 ai/simple_ai.py 与 tools/balance.py。
# 真实的 ②③ 实现落地后，本文件可整文件覆盖，不影响 ai/ 与 tools/。
# 若你负责 ②③：请把这行注释当作"未评审代码"的提示，按你的实现替换即可。
"""单位层：可达范围、移动、殖民。

M1 只做"最不让人意外"的规则：

* 移动按六边形距离算，一个单位一回合能走 ``moves`` 格；
* **敌方地块不能穿越**，但可以停在无主地块上；
* 殖民船停到无主行星上才能殖民，殖民后船消失。

不做的事（M2/M3）：
* 路径缓存、ZOC（控制区）、曲率跃迁；
* ``Tile.queue`` 里的建造进度——M1 的 AI 直接花钱出货。
"""

from __future__ import annotations

from collections import deque

from .events import GameEvent, LOG_BAD, LOG_GOOD
from .hex import DIRS, Coord, dist
from .rules import UNIT_TYPES
from .state import Game, Unit

#: 不能停放的地块类型（恒星太烫、虚空没东西踩）
IMPASSABLE = ("star",)


def reach_map(g: Game, u: Unit) -> set[Coord]:
    """本单位本回合可达的格子（含原地）。

    用 BFS 而不是"所有距离 ≤ moves 的格子"——后者会穿墙，
    在星图里表现为"隔着敌军跑到对面"，很难解释。
    """
    budget = max(0, u.moves)
    start = (u.q, u.r)
    seen: dict[Coord, int] = {start: 0}
    out: set[Coord] = {start}
    dq: deque[Coord] = deque([start])

    while dq:
        cur = dq.popleft()
        spent = seen[cur]
        if spent >= budget:
            continue
        for step in DIRS:
            nxt = (cur[0] + step[0], cur[1] + step[1])
            if nxt in seen:
                continue
            tile = g.tiles.get(nxt)
            if tile is None or tile.kind in IMPASSABLE:
                continue
            if tile.owner is not None and tile.owner != u.civ_id:
                continue                      # 敌方地盘不可穿越
            seen[nxt] = spent + 1
            out.add(nxt)
            dq.append(nxt)
    return out


def move_unit_to(g: Game, u: Unit, q: int, r: int) -> list[GameEvent]:
    """移动单位。目标不可达时什么都不做，返回空列表。"""
    target = (q, r)
    if target not in reach_map(g, u):
        return []

    cost = dist(u.q, u.r, q, r)
    u.q, u.r = q, r
    u.moves = max(0, u.moves - cost)

    tile = g.tiles[(q, r)]
    if tile.owner is not None and tile.owner != u.civ_id:
        return []

    civ = g.civ(u.civ_id)
    if civ is None:
        return []
    # 只给玩家播报，AI 的移动太吵
    if civ.is_player:
        return [GameEvent.log(f"{ut_name(u)} 移动到 ({q},{r})", civ_id=u.civ_id)]
    return []


def colonize(g: Game, u: Unit) -> list[GameEvent]:
    """殖民：把单位脚下的无主行星纳入版图。"""
    tile = g.tiles.get((u.q, u.r))
    if tile is None or tile.kind != "planet" or tile.owner is not None:
        return []
    if u.type != "colony":
        return []

    civ = g.civ(u.civ_id)
    if civ is None:
        return []

    tile.owner = u.civ_id
    tile.pop = 1
    tile.buildings = ["colony_hub"]
    g.colonized += 1

    # 殖民船用完即弃
    if u in g.units:
        g.units.remove(u)

    from .rules import PLANET_TYPES

    pt = PLANET_TYPES.get(tile.planet_type or "")
    label = pt.name if pt else "行星"
    return [GameEvent.log(f"{civ.name} 殖民了 {label} ({tile.q},{tile.r})",
                          LOG_GOOD, u.civ_id)]


def ut_name(u: Unit) -> str:
    ut = UNIT_TYPES.get(u.type)
    return ut.name if ut else u.type
