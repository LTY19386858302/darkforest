"""③ 战斗：战力、对拼、攻城、地块防御、占领。

原版对应：``power`` / ``combatUnit`` / ``attackTile`` / ``tileDefense``（HTML 第 1100–1300 行）。

三条原版规则，写错任何一条都会让手感变味：

1. **双方同时掉血，没有先手。** 弱的也能还手，所以"残血反杀"是可能的。
2. **残血不是 0 战力。** ``power = combat × (0.3 + 0.7 × hp%)``，10% 血还有 37% 战力。
3. **攻击方打完移动力归零。** 不能"打完就跑"。

攻城比野战划算：反击系数从 30 降到 20，但行星有防御力（建筑 + 驻军）。
"""

from __future__ import annotations

from .economy import civ_mods
from .events import LOG_BAD, LOG_GOOD, LOG_WARN, GameEvent
from .rules import (
    BUILDINGS,
    COMBAT_DAMAGE_BASE,
    DAMAGE_JITTER,
    TECHS,
    TILE_DAMAGE_BASE,
    UNIT_TYPES,
)
from .state import Game, Tile, Unit
from .units import unit_label as _label

#: 攻城时的最低伤害（野战是 3）。
MIN_TILE_DAMAGE = 3.0
#: 被攻城时，地块方最低反击伤害。
MIN_COUNTER_DAMAGE = 1.0
#: 攻城后地块剩多少血（新主人接手时）。
CAPTURED_HP = 30
#: 驻军算进防御力的比例。
GARRISON_WEIGHT = 0.5


# ====================================================================== 战力
def power(u: Unit) -> float:
    """单位战力 = ``combat × (0.3 + 0.7 × hp/100)``。纯函数。"""
    info = UNIT_TYPES.get(u.type)
    base = float(info.combat) if info is not None else 1.0
    hp = max(0.0, min(100.0, float(u.hp)))
    return base * (0.3 + 0.7 * hp / 100.0)


def _civ_combat_mult(g: Game, civ_id: int) -> float:
    civ = g.civ(civ_id)
    if civ is None:
        return 1.0
    mods = civ_mods(g, civ)
    return 1.0 + mods.get("combat_mult", 0.0)


def effective_power(g: Game, u: Unit) -> float:
    """算上文明倍率（学院 / 思想钢印 / 闪击）之后的战力。"""
    return power(u) * _civ_combat_mult(g, u.civ_id)


def _jitter(g: Game) -> float:
    lo, hi = DAMAGE_JITTER
    if g.rng is None:
        return 1.0
    return g.rng.rand(lo, hi)


def _untargetable(u: Unit) -> bool:
    info = UNIT_TYPES.get(u.type)
    return bool(info is not None and info.untargetable)


# ====================================================================== 对拼
def attack_unit(g: Game, a: Unit, d: Unit) -> list[GameEvent]:
    """两个单位打一架。双方同时结算伤害，然后各自认尸。"""
    ev: list[GameEvent] = []
    if a is d:
        return ev
    if a.civ_id == d.civ_id:
        return [GameEvent.log("那是自己人。", LOG_BAD, a.civ_id)]
    if _untargetable(d):
        return [GameEvent.log(
            f"{_label(d)} 无法被锁定（智子 / 二向箔不参战）。", LOG_WARN, a.civ_id)]
    if _untargetable(a):
        return [GameEvent.log("这支部队不能主动攻击。", LOG_WARN, a.civ_id)]

    pa, pd = effective_power(g, a), effective_power(g, d)
    if pa <= 0:
        return [GameEvent.log(f"{_label(a)} 已经没有战斗力了。", LOG_BAD, a.civ_id)]
    if pd <= 0.01:
        pd = 0.01

    dmg_to_d = max(MIN_TILE_DAMAGE, pa / pd * COMBAT_DAMAGE_BASE * _jitter(g))
    dmg_to_a = max(MIN_COUNTER_DAMAGE, pd / pa * COMBAT_DAMAGE_BASE * _jitter(g))

    d.hp -= int(round(dmg_to_d))
    a.hp -= int(round(dmg_to_a))
    a.moves = 0
    a.sleeping = False

    if not d.derelict:
        ev += declare_war_quietly(g, a.civ_id, d.civ_id)
    ev += _fire_eureka(g, a.civ_id, "battle")
    ev += _fire_eureka(g, d.civ_id, "battle")

    ev.append(GameEvent.log(
        f"【交火】{_label(a)} → {_label(d)}：造成 {int(round(dmg_to_d))}，"
        f"自身受到 {int(round(dmg_to_a))}。", LOG_WARN, a.civ_id))

    ev += _resolve_deaths(g, [a, d])
    return ev


# ====================================================================== 攻城
def tile_defense(g: Game, t: Tile) -> float:
    """地块防御力 = 基础 10 + 建筑 + 驻军 + 文明修正。恒星额外 +10。"""
    df = 10.0
    for bid in t.buildings:
        b = BUILDINGS.get(bid)
        if b is not None:
            df += float(b.mods.get("defense", 0.0))
    for u in g.units:
        if u.q == t.q and u.r == t.r and not u.derelict:
            df += effective_power(g, u) * GARRISON_WEIGHT
    if t.kind == "star":
        df += 10.0
    civ = g.civ(t.owner) if t.owner is not None else None
    if civ is not None:
        df += civ_mods(g, civ).get("defense", 0.0)
    return max(1.0, df)


def attack_tile(g: Game, u: Unit, t: Tile) -> list[GameEvent]:
    """舰队攻城。打穿就占领，打不穿就互相掉血。"""
    ev: list[GameEvent] = []
    if t.owner is None:
        return [GameEvent.log("这块地没人要，直接殖民就行。", LOG_BAD, u.civ_id)]
    if t.owner == u.civ_id:
        return [GameEvent.log("那是自己的地盘。", LOG_BAD, u.civ_id)]
    if _untargetable(u):
        return [GameEvent.log("这支部队不能主动攻击。", LOG_WARN, u.civ_id)]

    pu = effective_power(g, u)
    if pu <= 0:
        return [GameEvent.log(f"{_label(u)} 已经没有战斗力了。", LOG_BAD, u.civ_id)]

    df = tile_defense(g, t)
    dmg_tile = max(MIN_TILE_DAMAGE, pu / df * TILE_DAMAGE_BASE * _jitter(g))
    dmg_unit = max(MIN_COUNTER_DAMAGE, df / pu * TILE_DAMAGE_BASE * _jitter(g))

    t.hp -= int(round(dmg_tile))
    u.hp -= int(round(dmg_unit))
    u.moves = 0
    u.sleeping = False

    ev += declare_war_quietly(g, u.civ_id, t.owner)
    ev += _fire_eureka(g, u.civ_id, "battle")

    ev.append(GameEvent.log(
        f"【攻城】{_label(u)} 攻击 ({t.q},{t.r})：地块 −{int(round(dmg_tile))}，"
        f"自身 −{int(round(dmg_unit))}。", LOG_WARN, u.civ_id))

    if t.hp <= 0:
        ev += capture_tile(g, u.civ_id, t)
    ev += _resolve_deaths(g, [u])
    return ev


# ====================================================================== 占领
def capture_tile(g: Game, civ_id: int, t: Tile) -> list[GameEvent]:
    """把地块换主人：建筑保留一半、人口砍半、建造队列作废。"""
    ev: list[GameEvent] = []
    new_owner = g.civ(civ_id)
    if new_owner is None:
        return ev

    old_owner = g.civ(t.owner) if t.owner is not None else None
    t.owner = civ_id
    t.hp = CAPTURED_HP
    t.pop = max(0, t.pop // 2)
    t.queue = None
    t.prog.clear()
    t.paid.clear()
    t.rushed.clear()

    # 建筑保留，但被战火毁掉一半（向下取整，至少留 0 个）
    if len(t.buildings) > 1:
        t.buildings = t.buildings[: max(1, len(t.buildings) // 2)]

    where = f"({t.q},{t.r})"
    ev.append(GameEvent.log(
        f"【沦陷】{new_owner.name} 占领了 {where}。", LOG_GOOD, civ_id))
    if old_owner is not None and old_owner.id != civ_id:
        ev.append(GameEvent.log(
            f"【失去领地】{old_owner.name} 丢掉了 {where}。", LOG_BAD, old_owner.id))
    return ev


# ====================================================================== 内部
def declare_war_quietly(g: Game, a_id: int, b_id: int) -> list[GameEvent]:
    """打仗等于自动宣战。已经是敌对关系就不重复播报。"""
    a, b = g.civ(a_id), g.civ(b_id)
    if a is None or b is None or a_id == b_id:
        return []
    if b_id in a.war_with:
        return []
    from .diplo import declare_war

    return declare_war(g, a, b)


def _resolve_deaths(g: Game, units: list[Unit]) -> list[GameEvent]:
    ev: list[GameEvent] = []
    for u in units:
        if u.hp > 0:
            continue
        if u in g.units:
            g.units.remove(u)
        ev.append(GameEvent.log(f"【战损】{_label(u)} 被击毁。", LOG_BAD, u.civ_id))
    return ev


def _fire_eureka(g: Game, civ_id: int, tag: str) -> list[GameEvent]:
    """一次性奖励：第一次打仗，送"行星际航行"一截进度（03 号文档的尤里卡）。"""
    civ = g.civ(civ_id)
    if civ is None or civ_id is None:
        return []
    key = f"{tag}:interplanetary"
    if key in civ.eureka_fired:
        return []
    tech = TECHS.get("interplanetary")
    if tech is None or "interplanetary" in civ.researched:
        return []
    civ.eureka_fired.add(key)
    civ.tech_prog["interplanetary"] = civ.tech_prog.get("interplanetary", 0.0) + 30.0
    return [GameEvent.log(
        "【尤里卡】首次交火带来了行星际航行的灵感（+30 科研进度）。", LOG_GOOD, civ_id)]


# ====================================================================== 查询
def enemies_at(g: Game, civ_id: int) -> list[Unit]:
    """这一格附近（含本格）能打的敌人。UI 的"攻击"按钮用它列目标。"""
    return [u for u in g.units if u.civ_id != civ_id and not u.derelict]
