"""③ 经济：产出、维护费、科技与市政推进。

原版对应：HTML 里的 ``civIncome`` / ``processCivTurn`` 系列（约第 970–1500 行）。

三条纪律
--------
1. ``civ_income`` 是**纯函数**：不写任何字段，谁调、调几次，结果都一样。
   UI 顶栏、建造菜单、AI 估值都靠它，一旦它有副作用，三处就会打架。
2. 所有"改状态"的动作都在 ``process_civ_turn`` 里，一回合只跑一次。
3. 产出、维护费、科研、建造都只走 ``rules.py`` 的表，不在这里写死数字。
"""

from __future__ import annotations

from .events import LOG_BAD, LOG_EVT, LOG_GOOD, GameEvent
from .rules import (
    BUILDINGS,
    CIVICS,
    DISMANTLE_REFUND,
    PLANET_TYPES,
    POLICIES,
    POP_GROW_EVERY,
    TECHS,
    UNIT_TYPES,
)
from .state import Civ, Game, Income, Tile

#: 科研树满了以后，科研按这个倍率换成能源。
SCI_TO_ENERGY = 1.5
#: 文化树满了以后，文化按这个倍率换成能源。
CUL_TO_ENERGY = 1.0


# ====================================================================== 修正表
def civ_mods(g: Game, c: Civ) -> dict[str, float]:
    """把"已研究科技 + 已挂政策"的修正合成一张表。

    同名键**相加**（+15% 和 +10% 合起来是 +25%），再在用处乘一次。
    建筑不加在这里——建筑是"长在格子上的"，由 :func:`civ_income` 逐格累加，
    否则拆掉一颗行星不会掉产出。
    """
    m: dict[str, float] = {}

    def add(mods: dict[str, float]) -> None:
        for k, v in mods.items():
            m[k] = m.get(k, 0.0) + float(v)

    for tid in c.researched:
        tech = TECHS.get(tid)
        if tech is not None:
            add(tech.mods)
    for cid in c.civics_done:
        civic = CIVICS.get(cid)
        if civic is not None:
            add(civic.mods)
    for pid in c.policies.values():
        if not pid:
            continue
        pol = POLICIES.get(pid)
        if pol is not None:
            add(pol.mods)
    return m


def pop_cap(g: Game, t: Tile) -> int:
    """这颗行星能住多少人（基础容量 + 农场/掩体加成）。"""
    ptype = PLANET_TYPES.get(t.planet_type or "")
    cap = ptype.cap if ptype is not None else 2
    for bid in t.buildings:
        b = BUILDINGS.get(bid)
        if b is not None:
            cap += int(b.mods.get("pop_cap", 0))
    return cap


# ====================================================================== 产出
def civ_income(g: Game, c: Civ) -> Income:
    """某文明每回合的产出。**纯函数，不改任何字段。**

    一颗行星的算法（03 号文档"活儿 1"）::

        能源 = 行星基础值 + 人口
        科研 = 行星基础值 + 人口 // 2
        文化 = 人口 // 2

    再加建筑，最后乘科技/政策/难度/进程倍率。
    """
    mods = civ_mods(g, c)
    prod = sci = cul = 0.0
    pop_total = 0

    for t in g.tiles.values():
        if t.owner != c.id or t.ruined or t.flattened:
            continue

        if t.kind == "planet":
            ptype = PLANET_TYPES.get(t.planet_type or "")
            prod += ptype.prod if ptype else 1
            sci += ptype.sci if ptype else 1
            prod += t.pop
            sci += t.pop // 2
            cul += t.pop // 2
            pop_total += t.pop
        elif t.kind == "star":
            prod += 1                       # 恒星本身提供一点能源
        else:
            continue                        # 尘埃 / 虚空没有产出

        for bid in t.buildings:
            b = BUILDINGS.get(bid)
            if b is None:
                continue
            prod += float(b.mods.get("prod", 0.0))
            sci += float(b.mods.get("sci", 0.0))
            cul += float(b.mods.get("cul", 0.0))

    pace = float(g.pace or 1.0)
    prod *= (1.0 + mods.get("prod_mult", 0.0)) * c.energy_rate * pace
    sci *= (1.0 + mods.get("sci_mult", 0.0)) * pace
    cul *= (1.0 + mods.get("cul_mult", 0.0)) * pace

    return Income(prod=max(0.0, prod), sci=max(0.0, sci),
                  cul=max(0.0, cul), pop=pop_total)


# ====================================================================== 一回合
def process_civ_turn(g: Game, c: Civ) -> list[GameEvent]:
    """单文明一回合：产出 → 维护费 → 科研 → 市政 → 建造 → 人口。

    顺序不能换：先有能源才能养舰队，养完剩下的才能拿去造东西。
    """
    ev: list[GameEvent] = []
    if not c.alive:
        return ev

    inc = civ_income(g, c)
    c.income = inc
    c.energy += inc.prod

    ev += _pay_upkeep(g, c)
    ev += _advance_tech(g, c, inc)
    ev += _advance_civic(g, c, inc)
    ev += _advance_builds(g, c)
    ev += _grow_pop(g, c)

    from .diplo import tick_ceasefire

    tick_ceasefire(g, c)            # 停火倒计时：② 的流程里没有单独的"外交结算"步
    return ev


# ---------------------------------------------------------------- 维护费
def _pay_upkeep(g: Game, c: Civ) -> list[GameEvent]:
    """收舰队的工资；付不起就一艘艘拆，每拆一艘退 40 能源。"""
    ev: list[GameEvent] = []
    fleet = [u for u in g.units if u.civ_id == c.id and not u.derelict]
    upkeep = sum(UNIT_TYPES[u.type].upkeep for u in fleet if u.type in UNIT_TYPES)
    c.energy -= upkeep
    if c.energy >= 0:
        return ev

    while c.energy < 0 and fleet:
        idx = g.rng.randint(0, len(fleet) - 1) if g.rng is not None else 0
        u = fleet.pop(idx)
        if u in g.units:
            g.units.remove(u)
        c.energy += DISMANTLE_REFUND
        name = UNIT_TYPES[u.type].name if u.type in UNIT_TYPES else u.type
        ev.append(GameEvent.log(
            f"【维护费不足】{name}·{u.num} 被拆解，回收 {DISMANTLE_REFUND:.0f} 能源。",
            LOG_BAD, c.id))

    if c.energy < 0:                        # 拆光了还是负的：兜底归零，不许欠账
        c.energy = 0.0
    return ev


# ---------------------------------------------------------------- 科技
def _advance_tech(g: Game, c: Civ, inc: Income) -> list[GameEvent]:
    """吃科研、推科技、解锁后把余量存银行。

    研究目标由玩家/AI 先写进 ``c.researching``；没人指定就自动挑"最便宜且前置齐"的那个，
    这样 ``--headless`` 才有东西可跑。
    """
    ev: list[GameEvent] = []
    gain = inc.sci * c.tech_rate
    c.sci = gain

    if c.researching not in TECHS or c.researching in c.researched:
        c.researching = _pick_tech(c)

    if c.researching is None:               # 树满了：科研按 1.5 换能源
        if gain > 0:
            c.energy += gain * SCI_TO_ENERGY
            if not c.sci_conv_logged:
                ev.append(GameEvent.log(
                    "【科技树已满】科研按 1.5 倍折算为能源。", LOG_EVT, c.id))
                c.sci_conv_logged = True
        c.sci_bank = 0.0
        return ev

    tech = TECHS[c.researching]
    prog = c.tech_prog.get(tech.id, 0.0) + gain + c.sci_bank
    c.sci_bank = 0.0

    if prog >= tech.cost:
        c.researched.add(tech.id)
        c.tech_prog.pop(tech.id, None)
        c.researching = None
        left = prog - tech.cost
        if "eureka" in c.policies.values():
            left += 20.0                    # 尤里卡热潮：每次突破多存 20 点
        c.sci_bank = left
        ev.append(GameEvent.log(f"【科技突破】{tech.name} 研究完成。", LOG_GOOD, c.id))
    else:
        c.tech_prog[tech.id] = prog
    return ev


def _pick_tech(c: Civ) -> str | None:
    """挑一个前置齐、还没研究、最便宜的科技。"""
    best: tuple[int, int, str] | None = None
    for t in TECHS.values():
        if t.id in c.researched:
            continue
        if any(req not in c.researched for req in t.reqs):
            continue
        key = (t.tier, t.cost, t.id)
        if best is None or key < best:
            best = key
    return best[2] if best else None


def available_techs(c: Civ) -> list[str]:
    """当前可以开工的科技（前置都满足了）。给 UI 的科技面板用。"""
    return [t.id for t in TECHS.values()
            if t.id not in c.researched
            and all(r in c.researched for r in t.reqs)]


# ---------------------------------------------------------------- 市政
def _advance_civic(g: Game, c: Civ, inc: Income) -> list[GameEvent]:
    ev: list[GameEvent] = []
    gain = inc.cul
    c.cul = gain

    if c.civic not in CIVICS or c.civic in c.civics_done:
        c.civic = _pick_civic(c)

    if c.civic is None:
        if gain > 0:
            c.energy += gain * CUL_TO_ENERGY
            if not c.cul_conv_logged:
                ev.append(GameEvent.log("【市政树已满】文化折算为能源。", LOG_EVT, c.id))
                c.cul_conv_logged = True
        c.cul_bank = 0.0
        return ev

    civic = CIVICS[c.civic]
    prog = c.civ_prog.get(civic.id, 0.0) + gain + c.cul_bank
    c.cul_bank = 0.0

    if prog >= civic.cost:
        c.civics_done.add(civic.id)
        c.civ_prog.pop(civic.id, None)
        c.civic = None
        c.cul_bank = prog - civic.cost
        extra = ""
        if civic.policy and civic.policy in POLICIES:
            extra = f"，解锁政策「{POLICIES[civic.policy].name}」"
        ev.append(GameEvent.log(f"【市政达成】{civic.name}{extra}。", LOG_GOOD, c.id))
    else:
        c.civ_prog[civic.id] = prog
    return ev


def _pick_civic(c: Civ) -> str | None:
    best: tuple[int, int, str] | None = None
    for cv in CIVICS.values():
        if cv.id in c.civics_done:
            continue
        if any(req not in c.civics_done for req in cv.reqs):
            continue
        key = (cv.tier, cv.cost, cv.id)
        if best is None or key < best:
            best = key
    return best[2] if best else None


def available_policies(c: Civ) -> list[str]:
    """已解锁的政策（市政达成即可用）。UI 的政策面板用。"""
    out: list[str] = []
    for pid in POLICIES:
        civic = next((cv for cv in CIVICS.values() if cv.policy == pid), None)
        if civic is not None and civic.id in c.civics_done:
            out.append(pid)
    return out


def adopt_policy(g: Game, c: Civ, policy_id: str) -> list[GameEvent]:
    """挂一项政策；同槽旧的自动顶掉。"""
    pol = POLICIES.get(policy_id)
    if pol is None:
        return [GameEvent.log(f"没有叫 {policy_id} 的政策。", LOG_BAD, c.id)]
    if policy_id not in available_policies(c):
        return [GameEvent.log(f"「{pol.name}」还没解锁。", LOG_BAD, c.id)]
    old = c.policies.get(pol.slot)
    c.policies[pol.slot] = policy_id
    text = f"【政策】{c.name} 启用「{pol.name}」"
    if old and old != policy_id and old in POLICIES:
        text += f"，顶替「{POLICIES[old].name}」"
    return [GameEvent.log(text + "。", LOG_EVT, c.id)]


# ---------------------------------------------------------------- 建造 / 人口
def _advance_builds(g: Game, c: Civ) -> list[GameEvent]:
    from .build import advance_builds

    return advance_builds(g, c)


def _grow_pop(g: Game, c: Civ) -> list[GameEvent]:
    """每隔 ``POP_GROW_EVERY`` 回合，每颗有人口的行星 +1 人，直到上限。"""
    if g.turn % POP_GROW_EVERY != 0:
        return []
    ev: list[GameEvent] = []
    for t in g.tiles_of(c.id):
        if t.kind != "planet" or t.ruined or t.flattened or t.pop <= 0:
            continue
        if t.pop < pop_cap(g, t):
            t.pop += 1
            if c.is_player:
                ev.append(GameEvent.log(
                    f"【人口增长】{_tile_name(g, t)} 人口达到 {t.pop}。", LOG_GOOD, c.id))
    return ev


def tile_label(g: Game, t: Tile) -> str:
    """格子的显示名：``天狼星系 Ⅱ``。UI 和日志共用。"""
    gal = g.galaxies[t.galaxy_id] if t.galaxy_id is not None and t.galaxy_id < len(g.galaxies) else None
    base = gal.name if gal is not None else "深空"
    if t.kind == "planet" and t.p_idx:
        return f"{base} {_roman(t.p_idx)}"
    if t.kind == "star":
        return f"{base}（恒星）"
    return base


def _tile_name(g: Game, t: Tile) -> str:
    return tile_label(g, t)


def _roman(n: int) -> str:
    return {1: "Ⅰ", 2: "Ⅱ", 3: "Ⅲ", 4: "Ⅳ", 5: "Ⅴ", 6: "Ⅵ"}.get(n, str(n))
