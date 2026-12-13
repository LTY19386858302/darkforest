"""AI 决策（适配原版数值表后的版本）。

设计约束（docs/04）：
- 只通过 ``core.api`` 行动，不直接改 energy / units；
- 随机走 ``g.rng``，同种子可复现；
- 一次只做一个决策，避免一回合内把能源花光。
"""

from __future__ import annotations

from ..core import api
from ..core.events import GameEvent
from ..core.hex import dist
from ..core.hex import neighbor_list as neighbors
from ..core.rules import BUILDINGS, TECHS, UNIT_TYPES
from ..core.state import Civ, Game, Unit

#: 建造优先级：先经济，后军事
BUILD_ORDER = ("industry", "lab", "monument", "ship1")


def _available_techs(g: Game, c: Civ) -> list[str]:
    return [k for k, v in TECHS.items()
            if k not in c.researched
            and all(r in c.researched for r in v.reqs)]


def _pick_research(g: Game, c: Civ) -> None:
    if c.researching:
        return
    avail = _available_techs(g, c)
    if avail:
        # 优先低层，避免一上来就啃最贵的
        avail.sort(key=lambda k: (TECHS[k].tier, TECHS[k].cost))
        c.researching = avail[0]


def _build(g: Game, c: Civ) -> list[GameEvent]:
    """挑一个空闲行星下单：缺什么造什么。"""
    ev: list[GameEvent] = []
    planets = [t for t in g.tiles_of(c.id) if t.kind == "planet" and t.queue is None]
    if not planets:
        return ev

    for t in planets:
        for key in BUILD_ORDER:
            kind = "unit" if key in UNIT_TYPES else "building"
            before = t.queue
            out = api.begin_build(g, t, kind, key)
            if t.queue is not None and t.queue is not before:
                return ev + out
    return ev


def _nearest_enemy_tile(g: Game, c: Civ):
    best, best_d = None, 10 ** 9
    for t in g.tiles.values():
        if t.owner is None or t.owner == c.id:
            continue
        d = dist(t.q, t.r, 0, 0)
        if d < best_d:
            best, best_d = t, d
    return best


def _act(g: Game, c: Civ) -> list[GameEvent]:
    """单位行动：能打就打，殖民船找空行星，其余向敌人推进。"""
    ev: list[GameEvent] = []
    enemy_tile = _nearest_enemy_tile(g, c)

    for u in list(g.units):
        if u.civ_id != c.id or u.derelict or u.moves <= 0:
            continue

        # 1) 贴脸就打
        target = None
        for other in g.units:
            if other.civ_id != c.id and other.q == u.q and other.r == u.r:
                target = other
                break
        if target is not None and u.type in ("ship1", "ship2", "droplet"):
            ev += api.attack_unit(g, u, target)
            continue

        # 2) 殖民船：落地
        if u.type == "colony":
            tile = g.tiles.get((u.q, u.r))
            if tile is not None and tile.owner is None and tile.kind in ("planet", "star"):
                ev += api.colonize(g, u)
                continue
            free = [t for t in g.tiles.values()
                    if t.kind == "planet" and t.owner is None]
            if free:
                tgt = min(free, key=lambda t: dist(t.q, t.r, u.q, u.r))
                ev += api.move_unit_to(g, u, tgt.q, tgt.r)
            continue

        # 2.5) 邻近敌方领地就攻城（不打就永远僵局）
        if u.type in ("ship1", "ship2", "droplet"):
            attacked = False
            for nq, nr in neighbors(u.q, u.r):
                nt = g.tiles.get((nq, nr))
                if nt is not None and nt.owner is not None and nt.owner != c.id:
                    ev += api.attack_tile(g, u, nt)
                    attacked = True
                    break
            if attacked:
                continue

        # 3) 其余：向最近的敌人推进
        if enemy_tile is not None and u.type in ("ship1", "ship2", "probe"):
            reach = api.reach_map(g, u)
            if reach:
                step = min(reach, key=lambda p: dist(p[0], p[1], enemy_tile.q, enemy_tile.r))
                ev += api.move_unit_to(g, u, step[0], step[1])
    return ev


def ai_turn(g: Game, c: Civ, *, player_id: int = 0) -> list[GameEvent]:
    """一个 AI 文明的回合：研究 → 建造 → 行动。"""
    if not c.alive or g.over:
        return []
    ev: list[GameEvent] = []
    _pick_research(g, c)
    ev += _build(g, c)
    ev += _act(g, c)
    return ev
