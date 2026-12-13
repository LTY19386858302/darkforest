"""③ 建造：回合数修正、下单、完工。

原版对应：``buildTurns`` / ``startBuild`` / ``finishBuild``（HTML 第 1300–1500 行）。

四个修正的**顺序不能换**（03 号文档"活儿 3"）::

    基础回合数 → 船坞 −1 → 快速建造 ceil(/2) → 曲率改造 +1

先减半再减 1 会算错，代码里按这个顺序写死，测试里也有交叉组合盯着。
"""

from __future__ import annotations

import math

from .events import LOG_BAD, LOG_EVT, LOG_GOOD, LOG_WARN, GameEvent
from .rules import BUILDINGS, CURV_COST_MULT, RUSH_COST_MULT, TECHS, UNIT_TYPES
from .state import Civ, Game, QueueItem, Tile


def item_key(kind: str, key: str) -> str:
    """建造进度字典的键：``b:research`` / ``u:ship1``。"""
    return f"{'b' if kind == 'building' else 'u'}:{key}"


def item_name(kind: str, key: str) -> str:
    if kind == "building":
        b = BUILDINGS.get(key)
        return b.name if b else key
    u = UNIT_TYPES.get(key)
    return u.name if u else key


def item_cost(kind: str, key: str, rush: bool = False, curv: bool = False) -> int:
    """这一单要多少能源（快速 3 倍、曲率 1.4 倍，向上取整）。"""
    if kind == "building":
        info = BUILDINGS.get(key)
        base = float(info.cost) if info else 0.0
    else:
        info = UNIT_TYPES.get(key)
        base = float(info.cost) if info else 0.0
    if rush:
        base *= RUSH_COST_MULT
    if curv:
        base *= CURV_COST_MULT
    return int(math.ceil(base))


def item_base_turns(kind: str, key: str) -> int:
    if kind == "building":
        info = BUILDINGS.get(key)
        return int(info.turns) if info else 2
    info = UNIT_TYPES.get(key)
    return int(info.turns) if info else 2


def tech_gate_missing(kind: str, key: str, civ: Civ) -> str | None:
    """这一单需要哪个还没研究的科技？不需要就返回 None。"""
    if kind == "building":
        b = BUILDINGS.get(key)
        if b is not None and b.req and b.req not in civ.researched:
            tech = TECHS.get(b.req)
            return tech.name if tech else b.req
        return None
    needed = [t for t in TECHS.values() if key in t.units]
    for t in needed:
        if t.id not in civ.researched:
            return t.name
    return None


# ====================================================================== 回合数
def build_turns(g: Game, t: Tile, kind: str, base: int, key: str) -> int:
    """建造所需回合数（含船坞 / 快速 / 曲率三个修正）。"""
    turns = max(1, int(base))

    if kind == "unit" and "orbitdock" in t.buildings:
        turns = max(1, turns - 1)               # 轨道船坞：造船 −1

    k = item_key(kind, key)
    if t.rushed.get(k):
        turns = max(1, math.ceil(turns / 2))    # 快速建造：减半
    if t.queue is not None and t.queue.kind == kind and t.queue.key == key \
            and t.queue.curvature:
        turns += 1                              # 曲率改造：多等一回合
    return turns


# ====================================================================== 下单
def begin_build(g: Game, t: Tile, kind: str, key: str) -> list[GameEvent]:
    """开始建造（普通速度、不装曲率）。"""
    return build_with(g, t, kind, key, rush=False, curv=False)


def build_with(g: Game, t: Tile, kind: str, key: str,
               rush: bool = False, curv: bool = False) -> list[GameEvent]:
    """开始建造（可快速 / 可曲率）。"""
    if kind not in ("building", "unit"):
        return [GameEvent.log(f"未知的建造类型：{kind}", LOG_BAD, t.owner)]
    if g.civ(t.owner) is None:
        return [GameEvent.log("这块地不属于任何人，先殖民再说。", LOG_BAD, None)]
    civ = g.civ(t.owner)
    assert civ is not None

    if t.queue is not None:
        return [GameEvent.log(
            f"{item_name(t.queue.kind, t.queue.key)} 还没造完，一次只能造一个。",
            LOG_WARN, civ.id)]
    if kind == "building":
        bdef = BUILDINGS.get(key)
        want_star = bool(getattr(bdef, "on_star", False))
        if want_star and t.kind != "star":
            return [GameEvent.log("这个建筑只能建在恒星上。", LOG_BAD, civ.id)]
        if not want_star and t.kind != "planet":
            return [GameEvent.log("建筑只能盖在行星上。", LOG_BAD, civ.id)]
        if key in t.buildings:
            return [GameEvent.log(f"{item_name(kind, key)} 已经建过了。", LOG_WARN, civ.id)]
        if key not in BUILDINGS:
            return [GameEvent.log(f"没有叫 {key} 的建筑。", LOG_BAD, civ.id)]
    elif key not in UNIT_TYPES:
        return [GameEvent.log(f"没有叫 {key} 的单位。", LOG_BAD, civ.id)]

    missing = tech_gate_missing(kind, key, civ)
    if missing is not None:
        return [GameEvent.log(
            f"要先研究完「{missing}」才能造 {item_name(kind, key)}。", LOG_BAD, civ.id)]

    if kind == "unit" and curv and "curvature" not in civ.researched:
        return [GameEvent.log("还没研究曲率驱动，装不了曲率引擎。", LOG_BAD, civ.id)]

    cost = item_cost(kind, key, rush=rush, curv=curv)
    if civ.energy < cost:
        return [GameEvent.log(
            f"能源不够：{item_name(kind, key)} 要 {cost}，你只有 {civ.energy:.0f}。",
            LOG_BAD, civ.id)]

    civ.energy -= cost
    k = item_key(kind, key)
    t.queue = QueueItem(kind=kind, key=key, curvature=curv)
    t.prog[k] = 0
    t.paid[k] = True
    t.rushed[k] = rush

    turns = build_turns(g, t, kind, item_base_turns(kind, key), key)
    tags = []
    if rush:
        tags.append("快速")
    if curv:
        tags.append("曲率改造")
    tail = f"（{'/'.join(tags)}，{cost} 能源）" if tags else f"（{cost} 能源）"
    return [GameEvent.log(
        f"【开工】{civ.name} 在 {t.q},{t.r} 开始造 {item_name(kind, key)}，"
        f"{turns} 回合{tail}。", LOG_EVT, civ.id)]


# ====================================================================== 完工
def complete_build(g: Game, t: Tile) -> list[GameEvent]:
    """结算一个已完工的建造项。"""
    q = t.queue
    if q is None:
        return []
    civ = g.civ(t.owner)
    k = item_key(q.kind, q.key)
    t.queue = None
    t.prog.pop(k, None)
    t.paid.pop(k, None)
    t.rushed.pop(k, None)

    if civ is None:                     # 建造途中家园丢了：东西造出来也没人认领
        return []

    if q.kind == "building":
        if q.key not in t.buildings:
            t.buildings.append(q.key)
        b = BUILDINGS.get(q.key)
        name = b.name if b else q.key
        return [GameEvent.log(
            f"【完工】{t.q},{t.r} 的 {name} 投入使用。", LOG_GOOD, civ.id)]

    from .units import spawn_unit, unit_label

    unit = spawn_unit(g, civ.id, q.key, t.q, t.r, curvature=q.curvature)

    return [GameEvent.log(
        f"【下水】{unit_label(unit)} 建造完成，泊在 {t.q},{t.r}。", LOG_GOOD, civ.id)]


# ====================================================================== 每回合推一格
def advance_builds(g: Game, c: Civ) -> list[GameEvent]:
    """把该文明所有在造的项推进 1 点进度，够数就完工。"""
    ev: list[GameEvent] = []
    for t in g.tiles_of(c.id):
        q = t.queue
        if q is None:
            continue
        k = item_key(q.kind, q.key)
        base = item_base_turns(q.kind, q.key)
        need = build_turns(g, t, q.kind, base, q.key)
        prog = t.prog.get(k, 0) + 1
        if prog >= need:
            ev += complete_build(g, t)
        else:
            t.prog[k] = prog
    return ev


# ====================================================================== 查询
def queue_info(g: Game, t: Tile) -> dict[str, object] | None:
    """给 UI 的队列信息：名称、进度、总回合、还剩几回合。"""
    q = t.queue
    if q is None:
        return None
    k = item_key(q.kind, q.key)
    need = build_turns(g, t, q.kind, item_base_turns(q.kind, q.key), q.key)
    prog = int(t.prog.get(k, 0))
    return {
        "kind": q.kind,
        "key": q.key,
        "name": item_name(q.kind, q.key),
        "progress": prog,
        "turns": need,
        "left": max(0, need - prog),
        "curvature": q.curvature,
    }


def buildable(g: Game, t: Tile, civ: Civ | None = None) -> list[dict[str, object]]:
    """这颗行星现在能造什么（给建造菜单用）。"""
    owner = civ or g.civ(t.owner)
    if owner is None or t.owner != owner.id:
        return []
    out: list[dict[str, object]] = []

    if t.kind == "planet":
        for b in BUILDINGS.values():
            if b.id in t.buildings:
                continue
            if tech_gate_missing("building", b.id, owner) is not None:
                continue
            out.append({"kind": "building", "key": b.id, "name": b.name,
                        "cost": item_cost("building", b.id),
                        "turns": build_turns(g, t, "building", b.turns, b.id)})

    for u in UNIT_TYPES.values():
        if tech_gate_missing("unit", u.id, owner) is not None:
            continue
        out.append({"kind": "unit", "key": u.id, "name": u.name,
                    "cost": item_cost("unit", u.id),
                    "turns": build_turns(g, t, "unit", u.turns, u.id)})
    return out
