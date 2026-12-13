"""AI 决策（④）—— 打分选最优，全程不作弊。

硬规矩（``docs/04`` 第七节"怎么验证自己没做错"）
------------------------------------------------
1. **只通过 ``core.api`` 行动**：建成走 ``api.begin_build``、走路走
   ``api.move_unit_to``、打仗走 ``api.attack_*``。本文件不出现
   ``c.energy -= ...``、``g.units.append(...)`` 这类直接改状态的写法。
2. **建造走回合制队列**：下单后由 ③ 的 ``process_civ_turn`` 每回合推进，
   完工自动出货。AI 不能"付钱立刻刷出来"。
3. **随机只走 ``g.rng``**：同一个种子，AI 行为完全可复现。
4. **一回合一个决策**：每个空闲行星最多下一单，避免一口气把能源花光。

四档难度
--------
``_POLICY`` 给每档调三件事：建造频率、进攻门槛、舰队规模上限。
世界生成已经把 ``energy_rate`` 按难度设好了（0.7 ~ 2.0），这里只补行为差异，
而不是靠改数字。
"""

from __future__ import annotations

from ..core import api
from ..core.events import GameEvent
from ..core.hex import DIRS, dist
from ..core.rules import BUILDINGS, TECHS, UNIT_TYPES
from ..core.state import Civ, Game, Unit

#: 战舰类单位（能攻城的那种）
WARSHIPS = ("ship1", "ship2", "droplet")
#: 侦察类
SCOUTS = ("probe", "sophon")

#: 每档难度的行为参数。改这里就等于调难度，不用碰数字表。
_POLICY: dict[str, dict[str, float]] = {
    "low":    {"build_p": 0.55, "attack_ratio": 2.00, "fleet_cap": 1},
    "normal": {"build_p": 0.80, "attack_ratio": 1.40, "fleet_cap": 2},
    "hard":   {"build_p": 0.95, "attack_ratio": 1.15, "fleet_cap": 3},
    "brutal": {"build_p": 1.00, "attack_ratio": 1.00, "fleet_cap": 4},
    "doom":   {"build_p": 1.00, "attack_ratio": 0.85, "fleet_cap": 5},
}

#: 建筑的基础价值分（后面按局势加减）
_BUILD_VALUE = {
    "industry": 6, "forge": 6, "fusion": 7, "massdriver": 7, "elevator": 5,
    "lab": 6, "computronium": 6, "monument": 3, "museum": 4, "genebank": 4,
    "orbitdock": 4, "bunker": 4, "antenna": 3, "dyson": 9,
}


# ====================================================================== 入口
def ai_turn(g: Game, c: Civ, *, player_id: int = 0) -> list[GameEvent]:
    """一个 AI 文明的完整回合：研究 → 建造 → 行动。

    经济已由 ``turn.next_turn`` 调 ``process_civ_turn`` 结算过，
    这里**不再重复结算**，否则 AI 会双倍收钱。
    """
    if not c.alive or g.over:
        return []

    policy = _POLICY.get(g.ai_strength, _POLICY["normal"])
    ev: list[GameEvent] = []
    ev += _pick_research(g, c)
    ev += _plan_builds(g, c, policy)
    ev += _act_units(g, c, policy)
    _ = player_id
    return ev


# ====================================================================== 科研
def _available_techs(c: Civ) -> list[str]:
    return [t.id for t in TECHS.values()
            if t.id not in c.researched
            and all(req in c.researched for req in t.reqs)]


def _pick_research(g: Game, c: Civ) -> list[GameEvent]:
    """缺地盘就先铺路，其余按层数推进。只设 ``c.researching``。

    真正的进度由 ③ 的 process_civ_turn 推（它会在 None 时自己挑最便宜的）。
    """
    if c.researching is not None:
        return []
    avail = _available_techs(c)
    if not avail:
        return []

    want_territory = len(g.tiles_of(c.id)) < 3

    def key(tid: str) -> tuple[int, int]:
        t = TECHS[tid]
        bias = 0
        if want_territory and tid in ("probe", "ship1"):
            bias = -2                       # 想扩张就先点这条路
        return (t.tier + bias, t.cost)

    avail.sort(key=key)
    c.researching = avail[0]
    return []


# ====================================================================== 建造
def _plan_builds(g: Game, c: Civ, policy: dict[str, float]) -> list[GameEvent]:
    """给每个空闲行星挑一单最划算的建造。"""
    ev: list[GameEvent] = []
    idle = [t for t in g.tiles_of(c.id)
            if t.kind == "planet" and t.queue is None
            and not t.ruined and not t.flattened]
    for t in idle:
        if g.rng.rand(0.0, 1.0) > policy["build_p"]:
            continue                        # 低难度会"懒得造"
        best = _best_order(g, c, t, policy)
        if best is None:
            continue
        kind, unit_key, _score = best
        ev += api.begin_build(g, t, kind, unit_key)
    return ev


def _best_order(g: Game, c: Civ, t, policy: dict[str, float]):
    """在当前行星上打分挑一个建造项，返回 (kind, key, score)。"""
    options: list[tuple[float, str, str]] = []

    for key, b in BUILDINGS.items():
        if key in t.buildings:
            continue
        if b.req and b.req not in c.researched:
            continue
        if bool(getattr(b, "on_star", False)) != (t.kind == "star"):
            continue
        if c.energy < b.cost:
            continue
        s = _score_building(g, c, key)
        if s > 0:
            options.append((s, "building", key))

    for key, ut in UNIT_TYPES.items():
        if c.energy < ut.cost:
            continue
        if not _unit_unlocked(c, key):
            continue
        s = _score_unit(g, c, t, key, policy)
        if s > 0:
            options.append((s, "unit", key))

    if not options:
        return None
    options.sort(key=lambda x: (-x[0], x[2]))
    s, kind, key = options[0]
    return kind, key, s


def _score_building(g: Game, c: Civ, key: str) -> float:
    b = BUILDINGS[key]
    score = float(_BUILD_VALUE.get(key, 2))

    # 同类建筑堆多了要扣分（docs/04 的"别堆太多"）
    same = sum(1 for x in g.tiles_of(c.id) if key in x.buildings)
    score -= same * 4.0

    # 花掉大半身家要扣分（但买不买得起在外面已经筛过）
    if c.energy < b.cost * 1.3:
        score -= 3.0

    # 缺什么补什么
    if key in ("industry", "forge", "fusion", "massdriver") and c.income.prod < 8:
        score += 4.0
    if key in ("lab", "computronium") and c.income.sci < 5:
        score += 4.0
    if key == "bunker" and _threat_level(g, c) > 0:
        score += 5.0
    if key == "orbitdock" and len(g.units_of(c.id)) >= 2:
        score += 3.0

    return score


def _score_unit(g: Game, c: Civ, t, key: str, policy: dict[str, float]) -> float:
    mine = g.units_of(c.id)
    warships = [u for u in mine if u.type in WARSHIPS]
    colonies = [u for u in mine if u.type == "colony"]

    if key == "colony":
        free = _free_planets(g)
        if not free or len(colonies) >= 2:
            return 0.0
        score = 6.0 - len(colonies) * 3.0
        if min(dist(t.q, t.r, p.q, p.r) for p in free) <= 8:
            score += 1.0                    # 门口就有空地，造得快
        return score

    if key in SCOUTS:
        # 侦察兵最多 2 个：地图早探完了还要造，就是纯烧维护费
        scouts = [u for u in mine if u.type in SCOUTS]
        unexplored = 1.0 - len(g.explored) / max(1, len(g.tiles))
        if len(scouts) >= 2 or unexplored <= 0.02:
            return 0.0
        return 5.0 * unexplored

    if key in WARSHIPS:
        if len(warships) >= policy["fleet_cap"]:
            return 0.0
        # 有仗打就更高；没仗打也要保证"舰队按上限补满"
        return 7.0 + _threat_level(g, c) * 4.0 + c.aggression * 3.0

    return 0.0


# ====================================================================== 行动
def _act_units(g: Game, c: Civ, policy: dict[str, float]) -> list[GameEvent]:
    """移动阶段。每个单位只算一次 reach_map——这是全流程里最贵的一步。"""
    ev: list[GameEvent] = []
    # 每回合只扫一次敌方目标，别在每个单位里重算
    enemy_tiles = [t for t in g.tiles.values()
                   if t.owner is not None and t.owner != c.id and t.kind == "planet"]
    enemy_units = [u for u in g.units if u.civ_id != c.id and not u.derelict]

    for u in list(g.units):
        if u.civ_id != c.id or u.derelict or u.moves <= 0:
            continue
        reach = api.reach_map(g, u)
        reach.discard((u.q, u.r))
        if not reach:
            continue
        if u.type == "colony":
            ev += _do_colony(g, u, reach)
        elif u.type in WARSHIPS:
            ev += _do_warship(g, c, u, policy, reach, enemy_tiles, enemy_units)
        elif u.type in SCOUTS:
            ev += _do_scout(g, u, reach, enemy_tiles)
    return ev


def _do_colony(g: Game, u: Unit, reach) -> list[GameEvent]:
    tile = g.tile(u.q, u.r)
    if tile is not None and tile.kind == "planet" and tile.owner is None:
        return api.colonize(g, u)

    target = _nearest(u, _free_planets(g))
    if target is None:
        return []
    step = _step_to(reach, (target.q, target.r))
    return api.move_unit_to(g, u, step[0], step[1]) if step else []


def _do_warship(g: Game, c: Civ, u: Unit, policy: dict[str, float], reach, enemy_tiles, enemy_units) -> list[GameEvent]:
    ratio = policy["attack_ratio"]

    # 1) 贴脸先打弱船，否则会被白打
    for other in enemy_units:
        if dist(u.q, u.r, other.q, other.r) <= 1:
            if api.power(u) >= api.power(other) * ratio:
                return api.attack_unit(g, u, other)

    # 2) 旁边有敌方行星就攻坚，但要算一下划不划算
    #    单个残血舰去撞满防星球 = 白送；等队友到齐或者血磨薄了再上
    for dq, dr in DIRS:
        t = g.tile(u.q + dq, u.r + dr)
        if t is None or t.kind != "planet":
            continue
        if t.owner is None or t.owner == c.id:
            continue
        df = api.tile_defense(g, t)
        enough = (api.power(u) * 2.2 >= df) or (t.hp <= 40)
        if enough or u.hp >= 70:
            return api.attack_tile(g, u, t)
        return []                       # 打不动，先别送

    # 3) 没仗打就往敌人门口走
    enemy_tiles = [t for t in g.tiles.values()
                   if t.owner is not None and t.owner != c.id and t.kind == "planet"]
    target = _nearest(u, enemy_tiles)
    if target is None:
        return []
    step = _step_to(reach, (target.q, target.r))
    return api.move_unit_to(g, u, step[0], step[1]) if step else []


def _do_scout(g: Game, u: Unit, reach, enemy_tiles) -> list[GameEvent]:
    fresh = sorted(p for p in reach if p not in g.explored)
    if fresh:
        target = g.rng.choice(fresh)
        return api.move_unit_to(g, u, target[0], target[1])

    enemy_tiles = [t for t in g.tiles.values()
                   if t.owner is not None and t.owner != u.civ_id]
    target = _nearest(u, enemy_tiles)
    if target is None:
        return []
    step = _step_to(reach, (target.q, target.r))
    return api.move_unit_to(g, u, step[0], step[1]) if step else []


# ====================================================================== 工具
def _step_to(reach, target: tuple[int, int]):
    """在可达集合里挑一个离目标最近的点。"""
    if not reach:
        return None
    return min(reach, key=lambda p: dist(p[0], p[1], target[0], target[1]))


def _nearest(u: Unit, tiles):
    best = None
    best_d = 10 ** 9
    for t in tiles:
        d = dist(u.q, u.r, t.q, t.r)
        if d < best_d:
            best, best_d = t, d
    return best


def _free_planets(g: Game) -> list:
    return [t for t in g.tiles.values()
            if t.kind == "planet" and t.owner is None
            and not t.ruined and not t.flattened]


def _unit_unlocked(c: Civ, key: str) -> bool:
    """这个单位需要的科技都研究了吗（和 build.tech_gate_missing 同一判据）。"""
    for tech in TECHS.values():
        if key in tech.units and tech.id not in c.researched:
            return False
    return True


def _threat_level(g: Game, c: Civ) -> float:
    """威胁度：敌方舰队离我方行星有多近（0 = 安全，1 = 贴脸）。"""
    my_tiles = [t for t in g.tiles_of(c.id) if t.kind == "planet"]
    if not my_tiles:
        return 1.0
    worst = 0.0
    for u in g.units:
        if u.civ_id == c.id or u.derelict:
            continue
        d = min(dist(u.q, u.r, t.q, t.r) for t in my_tiles)
        if d <= 6:
            worst = max(worst, (7 - d) / 6.0)
    return worst
