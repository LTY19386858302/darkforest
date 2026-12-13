"""③ 视野：把"谁看得见哪一格"算出来。

原版对应：``computeFog``（HTML 第 2000 行附近）。

口径
----
- 每个单位按自己的 ``vision`` 半径照亮周围；自己占的行星再照亮相邻一圈。
- ``visible`` = 本回合看得见（UI 画亮）；``explored`` = 曾经看见过（UI 画暗）。
- 看见别人的单位或地盘，就记进 ``g.met``——这是"你已经知道它存在了"的唯一依据。

写入的集合必须全部落在 ``g.tiles`` 里，否则 ``validate_world`` 会报"图外坐标"。
"""

from __future__ import annotations

from collections.abc import Iterator

from .economy import civ_mods
from .hex import Coord, dist
from .rules import UNIT_TYPES
from .state import Game


def _disk(q: int, r: int, radius: int) -> Iterator[Coord]:
    """从 (q, r) 出发、半径 radius 的六边形圆盘（含自己）。"""
    if radius < 0:
        return
    for dq in range(-radius, radius + 1):
        lo = max(-radius, -dq - radius)
        hi = min(radius, -dq + radius)
        for dr in range(lo, hi + 1):
            yield (q + dq, r + dr)


def compute_fog(g: Game, civ_id: int = 0) -> None:
    """重算某个文明（默认玩家）的视野，并顺手更新"见过谁"。"""
    civ = g.civ(civ_id) or g.player()
    if civ is None:
        return

    bonus = int(civ_mods(g, civ).get("vision", 0))
    visible: set[Coord] = set()

    # 1) 单位照亮
    for u in g.units:
        if u.civ_id != civ.id or u.derelict:
            continue
        info = UNIT_TYPES.get(u.type)
        radius = (info.vision if info else 2) + bonus
        for coord in _disk(u.q, u.r, radius):
            if coord in g.tiles:
                visible.add(coord)

    # 2) 自己的地盘照亮相邻一圈
    for t in g.tiles.values():
        if t.owner != civ.id:
            continue
        for coord in _disk(t.q, t.r, 1):
            if coord in g.tiles:
                visible.add(coord)

    g.visible = visible
    g.explored |= visible

    # 3) 见过谁 / 见过哪个星系
    for coord in visible:
        t = g.tiles.get(coord)
        if t is None:
            continue
        if t.owner is not None and t.owner != civ.id:
            g.met.add(t.owner)
        if t.galaxy_id is not None:
            gal = g.galaxies[t.galaxy_id] if t.galaxy_id < len(g.galaxies) else None
            if gal is not None and dist(coord[0], coord[1], gal.q, gal.r) <= 1:
                g.known_gal.add(t.galaxy_id)

    for u in g.units:
        if u.civ_id != civ.id and (u.q, u.r) in visible:
            g.met.add(u.civ_id)


def is_visible(g: Game, coord: Coord) -> bool:
    return coord in g.visible


def is_known(g: Game, coord: Coord) -> bool:
    """没看见但探索过——UI 用它画"记忆里的地图"。"""
    return coord in g.explored
