"""③ 单位：可达范围、移动、殖民、自动航行。

原版对应：``reachMap`` / ``moveUnit`` / ``autoGoto`` / ``colonize``（HTML 第 1500–1900 行）。

为什么"可达范围"必须只有一份实现
--------------------------------
UI 要拿它画高亮，AI 要拿它选目标，联机要在房主机上重算一遍。
三处各写一份，迟早出现"界面说能走、走了却报错"。
所以本文件是唯一实现，谁要都从这里调（对外只暴露 ``api.reach_map``）。
"""

from __future__ import annotations

import heapq

from .events import LOG_BAD, LOG_EVT, LOG_GOOD, LOG_WARN, GameEvent
from .hex import Coord, dist, neighbor_list
from .rules import DUST_MOVE_COST, PASS_THROUGH, UNIT_TYPES
from .state import Civ, Game, Tile, Unit


# ====================================================================== 单位工厂
def spawn_unit(g: Game, civ_id: int, type_key: str, q: int, r: int,
               *, curvature: bool = False, moves: int | None = None) -> Unit:
    """造一个单位并放进 ``g.units``。编号规则与原版一致。

    ``unit_nums["0:probe"]`` 记"玩家第几个探测器"，显示成"探测器 Ⅱ"；
    ``g.next_uid`` 是全局唯一编号，读档时一并恢复。
    """
    key = f"{civ_id}:{type_key}"
    g.unit_nums[key] = g.unit_nums.get(key, 0) + 1
    info = UNIT_TYPES.get(type_key)
    unit = Unit(
        id=g.next_uid,
        civ_id=civ_id,
        type=type_key,
        q=q,
        r=r,
        hp=100,
        moves=info.moves if moves is None and info else (moves or 0),
        num=g.unit_nums[key],
        curvature=curvature,
    )
    g.next_uid += 1
    g.units.append(unit)
    return unit


# ====================================================================== 移动开销
def step_cost(t: Tile, unit_type: str) -> int:
    """踩进这一格要花多少移动力。二向箔无视地形，永远 1。"""
    if unit_type == "dualvector":
        return 1
    return DUST_MOVE_COST if t.kind == "dust" else 1


def _blocked_by_enemy_tile(t: Tile, civ_id: int, unit_type: str) -> bool:
    """敌方地盘能不能进：光粒和二向箔可以，其它不行。"""
    if t.owner is None or t.owner == civ_id:
        return False
    return unit_type not in PASS_THROUGH


def _occupied(g: Game) -> dict[Coord, list[Unit]]:
    """一次扫出所有格子上的单位，避免在 BFS 里对每个邻居 O(n) 找。"""
    occ: dict[Coord, list[Unit]] = {}
    for u in g.units:
        occ.setdefault((u.q, u.r), []).append(u)
    return occ


def _enemy_standing(g: Game, occ: dict[Coord, list[Unit]], coord: Coord, civ_id: int) -> bool:
    """这一格站着别人的、可锁定的单位吗？（站着就得打，不能直接走过去）"""
    for u in occ.get(coord, ()):
        if u.civ_id == civ_id:
            continue
        info = UNIT_TYPES.get(u.type)
        if info is None or not info.untargetable:
            return True
    return False


# ====================================================================== 可达范围
def reach_map(g: Game, u: Unit) -> set[Coord]:
    """本单位**本回合**能走到的全部格子（不含出发格）。

    做法是"水波扩散"：从脚下出发，每扩一格扣掉进那格的移动力，扣不动就停。
    代价不同的地形用优先队列（Dijkstra），否则"先走 2 格的尘埃、再走 1 格"
    会被普通 BFS 算错。
    """
    budget = u.moves
    if budget <= 0 or u.type not in UNIT_TYPES:
        return set()

    occ = _occupied(g)
    start = (u.q, u.r)
    best: dict[Coord, int] = {start: 0}
    heap: list[tuple[int, Coord]] = [(0, start)]
    out: set[Coord] = set()

    while heap:
        spent, cur = heapq.heappop(heap)
        if spent > best.get(cur, 1 << 30):
            continue
        for nb in neighbor_list(*cur):
            t = g.tiles.get(nb)
            if t is None:
                continue
            if _blocked_by_enemy_tile(t, u.civ_id, u.type):
                continue
            if _enemy_standing(g, occ, nb, u.civ_id):
                continue
            cost = spent + step_cost(t, u.type)
            if cost > budget:
                continue
            if cost < best.get(nb, 1 << 30):
                best[nb] = cost
                heapq.heappush(heap, (cost, nb))
                out.add(nb)
    return out


def path_cost(g: Game, u: Unit, target: Coord) -> int | None:
    """走到目标格要花多少移动力（不可达返回 None）。"""
    budget = u.moves
    occ = _occupied(g)
    start = (u.q, u.r)
    best: dict[Coord, int] = {start: 0}
    heap: list[tuple[int, Coord]] = [(0, start)]
    while heap:
        spent, cur = heapq.heappop(heap)
        if cur == target:
            return spent
        if spent > best.get(cur, 1 << 30):
            continue
        for nb in neighbor_list(*cur):
            t = g.tiles.get(nb)
            if t is None or _blocked_by_enemy_tile(t, u.civ_id, u.type):
                continue
            if nb != target and _enemy_standing(g, occ, nb, u.civ_id):
                continue
            cost = spent + step_cost(t, u.type)
            if cost > budget:
                continue
            if cost < best.get(nb, 1 << 30):
                best[nb] = cost
                heapq.heappush(heap, (cost, nb))
    return None


def move_unit_to(g: Game, u: Unit, q: int, r: int) -> list[GameEvent]:
    """把单位挪到 ``(q, r)``。走不到就什么都不改，只记一条日志。"""
    ev: list[GameEvent] = []
    target: Coord = (q, r)
    if (u.q, u.r) == target:
        return ev
    t = g.tiles.get(target)
    if t is None:
        return [GameEvent.log("那里是宇宙尽头，去不了。", LOG_BAD, u.civ_id)]
    if _enemy_standing(g, _occupied(g), target, u.civ_id):
        return [GameEvent.log("目标格上有敌方舰队，得先打下来。", LOG_BAD, u.civ_id)]

    cost = path_cost(g, u, target)
    if cost is None:
        if _blocked_by_enemy_tile(t, u.civ_id, u.type):
            return [GameEvent.log("那是敌方地盘，这支部队过不去。", LOG_BAD, u.civ_id)]
        return [GameEvent.log("移动力不够，这回合到不了。", LOG_BAD, u.civ_id)]

    u.q, u.r = q, r
    u.moves = max(0, u.moves - cost)
    u.goto = None                       # 手动一动，自动航行自动取消
    u.sleeping = False
    ev.append(GameEvent.log(
        f"{_label(u)} 移动到 {t.q},{t.r}（消耗 {cost} 点移动力）。", LOG_EVT, u.civ_id))

    # 方舟开到星图最外圈 = 驶出边缘、点燃引擎 → 曲率航行胜利
    if u.type == "ark" and dist(u.q, u.r, 0, 0) >= g.map_r - 1:
        g.arks_launched += 1
        if u in g.units:
            g.units.remove(u)
        _c = g.civ(u.civ_id)
        ev.append(GameEvent.log(
            f"{_c.name if _c else '某文明'} 的星舰方舟驶出了星图边缘，引擎点火。",
            LOG_GOOD, u.civ_id))
    return ev


# ====================================================================== 殖民
def colonize(g: Game, u: Unit) -> list[GameEvent]:
    """殖民船就地殖民。行星、无主、还没被压平，三个条件缺一不可。"""
    if u.type != "colony":
        return [GameEvent.log("只有殖民船能殖民。", LOG_BAD, u.civ_id)]
    t = g.tile(u.q, u.r)
    if t is None or t.kind != "planet":
        return [GameEvent.log("脚下不是行星，没法殖民。", LOG_BAD, u.civ_id)]
    if t.owner is not None and t.owner != u.civ_id:
        return [GameEvent.log("这颗行星已经是别人的了。", LOG_BAD, u.civ_id)]
    if t.flattened or t.ruined:
        return [GameEvent.log("这颗行星已经废了，殖民船落下去也白搭。", LOG_BAD, u.civ_id)]

    civ = g.civ(u.civ_id)
    if civ is None:
        return []

    was_empty = t.owner is None
    t.owner = u.civ_id
    if t.pop <= 0:
        t.pop = 1
    if u in g.units:
        g.units.remove(u)
    if was_empty:
        g.colonized += 1

    from .economy import tile_label

    return [GameEvent.log(
        f"【殖民】{civ.name} 在 {tile_label(g, t)} 建立了殖民地。", LOG_GOOD, civ.id)]


# ====================================================================== 自动航行
def auto_goto(g: Game) -> list[GameEvent]:
    """结算所有"自动航行"指令：每回合朝目标挪，走到就停。

    这条路线上**不攻击**——碰到敌人只停下等指令，免得玩家的舰队自己送死。
    """
    ev: list[GameEvent] = []
    for u in list(g.units):
        if u.goto is None or u.derelict or u.moves <= 0:
            continue
        if (u.q, u.r) == u.goto:
            u.goto = None
            continue
        if u.type not in UNIT_TYPES:
            u.goto = None
            continue

        moved = False
        for _ in range(u.moves):
            reach = reach_map(g, u)
            if not reach:
                break
            cur_d = dist(u.q, u.r, u.goto[0], u.goto[1])
            best: Coord | None = None
            best_d = cur_d
            for nb in reach:
                d = dist(nb[0], nb[1], u.goto[0], u.goto[1])
                if d < best_d:
                    best, best_d = nb, d
            if best is None:
                break
            t = g.tiles[best]
            cost = step_cost(t, u.type)
            u.q, u.r = best
            u.moves = max(0, u.moves - cost)
            moved = True
            if (u.q, u.r) == u.goto:
                break

        if (u.q, u.r) == u.goto:
            u.goto = None
            ev.append(GameEvent.log(f"{_label(u)} 抵达目的地。", LOG_EVT, u.civ_id))
        elif not moved and u.moves > 0:
            u.goto = None
            ev.append(GameEvent.log(
                f"{_label(u)} 的航线被挡住，自动航行已取消。", LOG_WARN, u.civ_id))
    return ev


# ====================================================================== 小工具
def unit_label(u: Unit) -> str:
    """单位的显示名：``行星级战舰·Ⅱ``。建造完工、移动日志都用它。"""
    return _label(u)


def _label(u: Unit) -> str:
    info = UNIT_TYPES.get(u.type)
    name = info.name if info else u.type
    return f"{name}·{u.num}" if u.num else name


def units_of(g: Game, civ_id: int) -> list[Unit]:
    return [u for u in g.units if u.civ_id == civ_id and not u.derelict]


def civ_of_tile(g: Game, t: Tile) -> Civ | None:
    return g.civ(t.owner) if t.owner is not None else None
