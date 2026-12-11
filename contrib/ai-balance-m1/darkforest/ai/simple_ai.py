"""简版 AI（M1）：能扩张、能开战、能认输。

设计目标不是"聪明"，而是**可观测、可调节**：

* 每条决策都对应一个能被 balance.py 统计的行为（造了几个单位、占了几块地、
  打了几仗）；
* 所有随机都走 ``g.rng``，同种子可复现；
* 参数集中在 ``_AI`` 字典，调平衡只改数字。

④ 的正式 AI 会换成"经济 AI / 战争 AI / 外交 AI"三件套，
到时候把这个文件删掉即可——**对外只暴露 ``ai_turn()`` 这一个入口**。
"""

from __future__ import annotations

from ..core.events import GameEvent
from ..core.hex import Coord, dist
from ..core.rules import UNIT_TYPES
from ..core.state import Civ, Game, Unit

#: AI 行为参数
_AI = {
    "colony_keep": 1,          # 平时保留几艘殖民船
    "probe_keep": 2,           # 平时保留几个探测器
    "warship_energy": 110.0,   # 攒到这么多钱就造战舰
    "attack_ratio": 1.35,      # 战力比达到这个倍数才主动进攻
    "expand_radius": 40,       # 找殖民目标的范围（要能跨星系）
    "escalate_turn": 70,       # 从这回合起进入"决战期"
    "escalate_ratio": 0.9,     # 决战期的进攻门槛（不再要求 1.35 倍优势）
}

def _ratio(c: Civ, g: Game) -> float:
    """进攻门槛：前期保守、后期压上，避免两强对峙拖到回合上限。"""
    if g.turn >= _AI["escalate_turn"]:
        return _AI["escalate_ratio"]
    return _AI["attack_ratio"]


def ai_turn(g: Game, c: Civ, *, player_id: int = 0) -> list[GameEvent]:
    """一个 AI 文明的完整回合。

    顺序很重要：**先造（花掉上回合攒的钱），再动（用本回合的移动力）**。
    反过来的话，新造的单位当回合就能动，AI 会显得开挂。
    """
    events: list[GameEvent] = []
    if not c.alive:
        return events

    _refresh_moves(g, c)
    events.extend(_maybe_build(g, c))
    events.extend(_act_units(g, c))
    return events


# ============================================================ 造兵
def _maybe_build(g: Game, c: Civ) -> list[GameEvent]:
    events: list[GameEvent] = []

    colonies = [u for u in g.units_of(c.id) if u.type == "colony"]
    probes = [u for u in g.units_of(c.id) if u.type in ("probe", "sophon")]
    warships = [u for u in g.units_of(c.id) if UNIT_TYPES.get(u.type) and
                UNIT_TYPES[u.type].tag in ("战斗", "决战")]

    home = _home_tile(g, c)
    if home is None:
        return events

    # 殖民船：不够就补，且必须有空地可去
    if len(colonies) < _AI["colony_keep"] and c.energy >= UNIT_TYPES["colony"].cost:
        if _has_free_planet_near(g, c, home, _AI["expand_radius"]):
            c.energy -= UNIT_TYPES["colony"].cost
            _spawn(g, c, "colony", home)
            events.append(GameEvent.log(f"{c.name} 建造了殖民船", civ_id=c.id))

    # 探测器
    if len(probes) < _AI["probe_keep"] and c.energy >= UNIT_TYPES["probe"].cost:
        c.energy -= UNIT_TYPES["probe"].cost
        _spawn(g, c, "probe", home)

    # 战舰：按回合数逐步扩军，别把钱囤成死钱
    want_warships = 1 + g.turn // 40 + (2 if g.turn >= _AI["escalate_turn"] else 0)
    if len(warships) < want_warships and c.energy >= UNIT_TYPES["ship1"].cost:
        c.energy -= UNIT_TYPES["ship1"].cost
        _spawn(g, c, "ship1", home)
        events.append(GameEvent.log(f"{c.name} 建造了行星级战舰", civ_id=c.id))
    elif c.energy >= UNIT_TYPES["ship2"].cost + 100:
        c.energy -= UNIT_TYPES["ship2"].cost
        _spawn(g, c, "ship2", home)
        events.append(GameEvent.log(f"{c.name} 建造了恒星级战舰", civ_id=c.id))

    return events


# ============================================================ 行动
def _act_units(g: Game, c: Civ) -> list[GameEvent]:
    from ..core import combat, units as units_mod

    events: list[GameEvent] = []
    for u in list(g.units_of(c.id)):
        if u not in g.units:
            continue
        if u.moves <= 0:
            continue

        if u.type == "colony":
            events.extend(_do_colony(g, c, u))
        elif u.type in ("probe", "sophon"):
            events.extend(_do_probe(g, c, u))
        elif UNIT_TYPES.get(u.type) and UNIT_TYPES[u.type].tag in ("战斗", "决战"):
            events.extend(_do_warship(g, c, u))
    return events


def _do_colony(g: Game, c: Civ, u: Unit) -> list[GameEvent]:
    from ..core import units as units_mod

    tile = g.tiles.get((u.q, u.r))
    if tile and tile.kind == "planet" and tile.owner is None:
        return units_mod.colonize(g, u)

    target = _nearest_free_planet(g, u, _AI["expand_radius"])
    if target is None:
        return []
    step = _step_toward(g, u, target)
    if step is None:
        return []
    return units_mod.move_unit_to(g, u, step[0], step[1])


def _do_probe(g: Game, c: Civ, u: Unit) -> list[GameEvent]:
    from ..core import units as units_mod

    reach = units_mod.reach_map(g, u)
    # 优先走没去过的地方
    unexplored = [p for p in reach if p not in g.explored]
    target = g.rng.choice(sorted(unexplored)) if unexplored else None
    if target is None:
        return []
    return units_mod.move_unit_to(g, u, target[0], target[1])


def _do_warship(g: Game, c: Civ, u: Unit) -> list[GameEvent]:
    from ..core import combat, units as units_mod

    # 1) 相邻敌人先打
    for enemy in _enemies_near(g, c, u, radius=1):
        if (c.aggression >= 0.45
                and combat.power(u) >= combat.power(enemy) * _ratio(c, g)):
            return combat.attack_unit(g, u, enemy)

    # 2) 相邻敌地块试着拆
    for step in ((1, 0), (0, 1), (-1, 1), (-1, 0), (0, -1), (1, -1)):
        t = g.tiles.get((u.q + step[0], u.r + step[1]))
        if (t and t.kind == "planet" and t.owner is not None
                and t.owner != c.id and c.aggression >= 0.35):
            return combat.attack_tile(g, u, t)

    # 3) 否则往最近的敌人家门口挪
    enemy_tiles = [t for t in g.tiles.values()
                   if t.owner is not None and t.owner != c.id]
    if not enemy_tiles:
        return []
    target = min(enemy_tiles, key=lambda t: dist(u.q, u.r, t.q, t.r))
    step = _step_toward(g, u, (target.q, target.r))
    if step is None:
        return []
    return units_mod.move_unit_to(g, u, step[0], step[1])


# ============================================================ 工具
def _refresh_moves(g: Game, c: Civ) -> None:
    for u in g.units_of(c.id):
        ut = UNIT_TYPES.get(u.type)
        u.moves = ut.moves if ut else 2


def _step_toward(g: Game, u: Unit, target: Coord) -> Coord | None:
    """在可达格子里挑一个离目标最近的。找不到就原地不动。"""
    from ..core import units as units_mod

    reach = units_mod.reach_map(g, u)
    reach.discard((u.q, u.r))
    if not reach:
        return None
    return min(reach, key=lambda p: dist(p[0], p[1], target[0], target[1]))


def _nearest_free_planet(g: Game, u: Unit, radius: int) -> Coord | None:
    best: tuple[int, Coord] | None = None
    for t in g.tiles.values():
        if t.kind != "planet" or t.owner is not None:
            continue
        d = dist(u.q, u.r, t.q, t.r)
        if d > radius:
            continue
        if best is None or d < best[0]:
            best = (d, (t.q, t.r))
    return best[1] if best else None


def _has_free_planet_near(g: Game, c: Civ, home, radius: int) -> bool:
    return _nearest_free_planet(g, Unit(id=-1, civ_id=c.id, type="colony",
                                        q=home.q, r=home.r), radius) is not None


def _enemies_near(g: Game, c: Civ, u: Unit, radius: int) -> list[Unit]:
    out = []
    for other in g.units:
        if other.civ_id == c.id or other.derelict:
            continue
        if dist(u.q, u.r, other.q, other.r) <= radius:
            out.append(other)
    return out


def _home_tile(g: Game, c: Civ):
    tiles = [t for t in g.tiles_of(c.id) if t.kind == "planet"]
    if not tiles:
        return None
    return max(tiles, key=lambda t: t.pop)


def _spawn(g: Game, c: Civ, type_key: str, home) -> Unit:
    ut = UNIT_TYPES[type_key]
    u = Unit(id=g.next_uid, civ_id=c.id, type=type_key,
             q=home.q, r=home.r, hp=100, moves=0)
    g.next_uid += 1
    g.units.append(u)
    return u
