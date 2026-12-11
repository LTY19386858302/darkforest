# SCAFFOLD(④) —— 临时内核，仅用于验收 ai/simple_ai.py 与 tools/balance.py。
# 真实的 ②③ 实现落地后，本文件可整文件覆盖，不影响 ai/ 与 tools/。
# 若你负责 ②③：请把这行注释当作"未评审代码"的提示，按你的实现替换即可。
"""经济层：一个文明的每回合产出与结算。

M1 的口径
----------
产出 = 行星基础值 × 人口系数 + 建筑加成 + 星球活动加成，再乘进度倍率，
最后减去舰队维护费。所有数字都集中在下面的 ``_CONST`` 里，3 号改平衡时
只需要动一处——balance.py 跑的就是这套数。

尚未接进来的部分（③ 在 M3 补）：
* ``rules.TECHS`` / ``CIVICS`` / ``BUILDINGS`` 目前是空表，
  所以科研只做"累积 + 记录"，不做解锁；
* 建造队列（``Tile.queue``）留空，AI 直接"付钱出货"，M2 再接回合制建造。
"""

from __future__ import annotations

from .events import GameEvent, LOG_GOOD
from .rules import PLANET_TYPES
from .state import Civ, Game, Income, Tile

#: 调平参数。改这里就等于改整个平衡。
_CONST = {
    "pop_growth_cost": 8.0,        # 人口 +1 消耗的能源
    "pop_bonus_per": 0.15,         # 每多 1 人口的产出加成
    "pop_bonus_cap": 2.0,          # 人口加成上限（倍）
    "planet_flat_prod": 3.0,       # 每颗行星的基础产能（保底收入）
    "hub_prod": 3.0,               # 殖民中心额外产能
    "culture_cul": 2.0,            # 文化星球额外文化
    "science_sci": 2.0,            # 科研星球额外科技
    "unit_upkeep_scale": 0.5,      # 维护费系数
    "min_energy": 0.0,             # 能源下限（不会变成负数）
}


def civ_income(g: Game, c: Civ) -> Income:
    """某文明的每回合产出（不含维护费，维护费在 process_civ_turn 里扣）。

    拆成两步是为了让 UI 能单独显示"收入"和"支出"两项。
    """
    inc = Income()
    for t in g.tiles_of(c.id):
        if t.kind != "planet" or t.planet_type is None:
            continue
        pt = PLANET_TYPES[t.planet_type]
        pop = max(0, t.pop)
        mult = min(_CONST["pop_bonus_cap"], 1.0 + _CONST["pop_bonus_per"] * max(0, pop - 1))
        inc.prod += _CONST["planet_flat_prod"] + pt.prod * mult
        inc.sci += pt.sci * mult

        if "colony_hub" in t.buildings:
            inc.prod += _CONST["hub_prod"]
        if t.activity == "culture":
            inc.cul += _CONST["culture_cul"]
        elif t.activity == "science":
            inc.sci += _CONST["science_sci"]

    inc.prod *= g.pace * c.energy_rate
    inc.sci *= g.pace * c.tech_rate
    inc.cul *= g.pace

    # 舰队维护
    upkeep = sum_units_upkeep(g, c)
    inc.prod -= upkeep * _CONST["unit_upkeep_scale"]

    inc.pop = sum(t.pop for t in g.tiles_of(c.id))
    return inc


def sum_units_upkeep(g: Game, c: Civ) -> float:
    from .rules import UNIT_TYPES

    total = 0.0
    for u in g.units_of(c.id):
        ut = UNIT_TYPES.get(u.type)
        if ut:
            total += ut.upkeep
    return total


def process_civ_turn(g: Game, c: Civ) -> list[GameEvent]:
    """单文明结算：产出入账、科研累积、人口增长。

    注意顺序：**先算收入，再扣钱，最后长人口**——反过来会出现
    "收入 -10 但人口还在长"的诡异状态。
    """
    events: list[GameEvent] = []
    inc = civ_income(g, c)
    c.income = inc

    c.energy = max(_CONST["min_energy"], c.energy + inc.prod)
    c.sci_bank += max(0.0, inc.sci)
    c.cul_bank += max(0.0, inc.cul)
    c.sci += max(0.0, inc.sci)

    # ---- 科研：表还没填时只累积，不报错 ----
    _advance_research(g, c, events)

    # ---- 人口增长 ----
    for t in g.tiles_of(c.id):
        if t.kind != "planet" or t.planet_type is None:
            continue
        cap = PLANET_TYPES[t.planet_type].cap
        if t.pop < cap and c.energy >= _CONST["pop_growth_cost"]:
            c.energy -= _CONST["pop_growth_cost"]
            t.pop += 1
            if t.pop == cap:
                events.append(GameEvent.log(
                    f"{c.name}：{_tile_label(t)} 人口已满（{cap}）", LOG_GOOD, c.id))

    return events


def _advance_research(g: Game, c: Civ, events: list[GameEvent]) -> None:
    """最简科研：有钱就推进当前研究，研究完解锁。

    ``rules.TECHS`` 还是空表，所以这里只做防御性处理：
    有表就按表走，没表就把科技点记进 ``tech_prog``，不抛异常。
    """
    from .rules import TECHS

    if not TECHS:
        return

    if c.researching is None:
        candidates = [k for k in TECHS if k not in c.researched]
        if not candidates:
            return
        c.researching = candidates[0]

    key = c.researching
    if key is None:
        return
    cost = float(getattr(TECHS[key], "cost", 100.0))
    c.tech_prog[key] = c.tech_prog.get(key, 0.0) + c.sci_bank
    c.sci_bank = 0.0
    if c.tech_prog[key] >= cost:
        c.researched.add(key)
        c.tech_prog.pop(key, None)
        c.researching = None
        events.append(GameEvent.log(f"{c.name} 完成研究：{key}", LOG_GOOD, c.id))


def _tile_label(t: Tile) -> str:
    pt = PLANET_TYPES.get(t.planet_type or "")
    return f"{pt.name if pt else '行星'} ⅰ{t.p_idx}"[:24]


def total_planets(g: Game, civ_id: int) -> int:
    return sum(1 for t in g.tiles_of(civ_id) if t.kind == "planet")
