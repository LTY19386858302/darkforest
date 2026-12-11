# SCAFFOLD(④) —— 临时内核，仅用于验收 ai/simple_ai.py 与 tools/balance.py。
# 真实的 ②③ 实现落地后，本文件可整文件覆盖，不影响 ai/ 与 tools/。
# 若你负责 ②③：请把这行注释当作"未评审代码"的提示，按你的实现替换即可。
"""世界生成（M1 纵切版）。

职责：把 ``Game`` 从空壳变成"能开局"的状态——铺格子、造星系、放行星、撒文明。

设计取舍
--------
* **只用 ``g.rng``**：同一 seed 必须生成同一张图，否则 balance.py 的对照实验
  没有意义（见 core/rng.py 的说明）。
* **星系互不重叠**：用 ``min_d`` 做拒绝采样。地图半径 20 时最多能放十来个，
  再密就会连成一片，失去"黑暗森林"的空间感。
* **母星一定宜居**：每个文明从 terran/ocean 上起家，否则开局就缺粮，
  AI 会原地发呆，平衡数据全是噪声。

M1 不做的部分（留给 ② 的正式版）：
* 四维碎片、暗物质、超新星遗迹等地形特征；
* 星系命名池（现在用"星系 N"占位）；
* ``buildings`` 初始建筑。
"""

from __future__ import annotations

from .hex import Coord, dist, iter_map_cells, ring
from .rng import Rng
from .rules import (AI_AGGR_MULT, AI_ENERGY_RATES, INNER_POOL, MAP_SIZES,
                    OUTER_POOL, PACE_RATES, STARS, UNIT_TYPES)
from .state import Civ, Game, Galaxy, Tile, Unit

#: 文明名字池。M1 够用，正式版应该按星系主题取名。
CIV_NAMES: tuple[str, ...] = (
    "人类", "三体文明", "歌者文明", "归零者", "魔戒文明",
    "边缘文明", "青铜时代", "深渊猎手", "宇宙清理员", "量子幽灵",
)

#: 母星必选类型（保证有产能）
HOMEWORLD_POOL: tuple[str, ...] = ("terran", "terran", "ocean", "desert")

#: 名字里带颜色的文明给对应的队色，方便 UI 区分
CIV_COLORS: tuple[str, ...] = (
    "#4dd0e1", "#e05555", "#7bd88f", "#ffb74d", "#b388ff",
    "#f06292", "#4db6ac", "#ffd54f", "#9575cd", "#81c784",
)


# ============================================================ 入口
def start_game(size_key: str = "medium", ai_strength: str = "normal",
               pace: str = "normal", *, seed: int = 0) -> Game:
    """生成一局新游戏。

    参数
    ----
    size_key     : ``small`` / ``medium`` / ``large`` / ``huge``，见 ``MAP_SIZES``
    ai_strength  : AI 难度，只影响 AI 文明的 ``energy_rate`` 与侵略性
    pace         : 进度倍率，乘在能源/科技/文化产出上
    seed         : 随机种子，同种子必然生成同一张图
    """
    if size_key not in MAP_SIZES:
        raise ValueError(f"未知地图档位：{size_key!r}，可选 {sorted(MAP_SIZES)}")
    if ai_strength not in AI_ENERGY_RATES:
        raise ValueError(f"未知难度：{ai_strength!r}，可选 {sorted(AI_ENERGY_RATES)}")
    if pace not in PACE_RATES:
        raise ValueError(f"未知进度倍率：{pace!r}，可选 {sorted(PACE_RATES)}")

    cfg = MAP_SIZES[size_key]
    rng = Rng(seed)

    g = Game(
        turn=1,
        size_key=size_key,
        map_r=cfg.map_r,
        ai_strength=ai_strength,
        pace=PACE_RATES[pace],
        seed=seed,
        rng=rng,
        cfg=cfg,
    )

    # 1) 铺格子
    for q, r in iter_map_cells(cfg.map_r):
        g.tiles[(q, r)] = Tile(q=q, r=r)

    # 2) 造星系
    centers = _pick_galaxy_centers(g, cfg.gal, cfg.min_d, rng)
    for gid, center in enumerate(centers):
        _make_galaxy(g, gid, center, rng)

    # 3) 放文明
    _place_civs(g, cfg.civs, ai_strength, rng)

    # 4) 视野初始化
    for c in g.civs:
        _reveal_home(g, c.id)

    return g


# ============================================================ 星系
def _pick_galaxy_centers(g: Game, count: int, min_d: int, rng: Rng) -> list[Coord]:
    """拒绝采样：星系之间至少隔 ``min_d`` 格。

    采样次数有上限——地图小的时候放不下那么多星系，宁可少放几个也不能死循环。
    """
    cells = list(iter_map_cells(g.map_r))
    # 别贴着地图边缘放，否则行星会掉到图外
    inner = [c for c in cells if _hex_norm(*c) <= g.map_r - 2]
    rng.shuffle(inner)

    chosen: list[Coord] = []
    limit = count * 200
    for c in inner:
        if len(chosen) >= count or limit <= 0:
            break
        limit -= 1
        if all(dist(c[0], c[1], o[0], o[1]) >= min_d for o in chosen):
            chosen.append(c)
    return chosen


def _make_galaxy(g: Game, gid: int, center: Coord, rng: Rng) -> None:
    """一颗恒星 + 2~4 颗行星，行星按轨道序号排在第 1 圈。"""
    star = g.tiles[center]
    star.kind = "star"
    star.galaxy_id = gid
    star.star_type = rng.choice(tuple(STARS.values())).id

    slots = ring(center, 1)
    rng.shuffle(slots)
    n_planets = rng.randint(2, 4)
    for idx, cell in enumerate(slots[:n_planets], start=1):
        t = g.tiles[cell]
        if t.kind != "void":           # 已经被别的星系占了
            continue
        t.kind = "planet"
        t.galaxy_id = gid
        t.p_idx = idx
        # 内侧行星偏岩石，外侧偏气态/冰封
        pool = INNER_POOL if idx <= 2 else OUTER_POOL
        t.planet_type = rng.choice(pool)
        t.pop = 0

    g.galaxies.append(Galaxy(id=gid, name=f"星系 {gid}", q=center[0], r=center[1]))


# ============================================================ 文明
def _place_civs(g: Game, civ_count: int, ai_strength: str, rng: Rng) -> None:
    """每个文明占一颗宜居行星当母星，相互之间尽量远。"""
    candidates = [t for t in g.tiles.values()
                  if t.kind == "planet" and t.owner is None
                  and t.planet_type in HOMEWORLD_POOL]
    if not candidates:
        return

    # **最远点采样**：每次挑"离已有母星最远"的那颗。
    # 早先按 shuffle 顺序贪心，座位 1 常被夹在两个文明中间，
    # 30 局对照里它胜率只有 10%（座位 0/2 各 36%）——不是 AI 弱，是起点坑。
    rng.shuffle(candidates)
    homes: list[Tile] = [candidates.pop()]

    while len(homes) < civ_count and candidates:
        def clearance(t: Tile) -> int:
            return min(dist(t.q, t.r, h.q, h.r) for h in homes)

        best = max(candidates, key=clearance)
        if clearance(best) < 6:            # 地图太小，放不下更多了
            break
        homes.append(best)
        candidates.remove(best)

    # 把文明**随机分配**到这些出生点：几何位置本身有优劣（边缘位更安全），
    # 打乱之后这份优势会在不同种子里平均掉，而不是固定送给最后一个座位。
    rng.shuffle(homes)

    # 地图太小放不下那么多，就按实际能放的数量开局
    civ_count = len(homes)
    energy_rate = AI_ENERGY_RATES[ai_strength]
    aggr_mult = AI_AGGR_MULT[ai_strength]

    for idx, home in enumerate(homes):
        civ = Civ(
            id=idx,
            name=CIV_NAMES[idx % len(CIV_NAMES)],
            color=CIV_COLORS[idx % len(CIV_COLORS)],
            is_player=(idx == 0),
            human=(idx == 0),
            energy=120.0,
            aggression=min(1.5, (0.15 + 0.75 * rng.rand(0.0, 1.0)) * aggr_mult),
            tech_rate=1.0,
        )
        if idx != 0:                       # 玩家不吃难度加成
            civ.energy_rate = energy_rate
        g.civs.append(civ)

        home.owner = civ.id
        home.pop = 3
        home.buildings = ["colony_hub"]

        # 开局给一艘殖民船 + 一艘探测器
        _spawn_unit(g, civ.id, "colony", home.q, home.r)
        _spawn_unit(g, civ.id, "probe", home.q, home.r)

    # 已知星系：自己的母星星系
    for civ in g.civs:
        for t in g.tiles_of(civ.id):
            if t.galaxy_id is not None:
                g.known_gal.add(t.galaxy_id)


def _reveal_home(g: Game, civ_id: int) -> None:
    """开局视野：母星周围 2 格。只有玩家写进 ``g.explored``。"""
    civ = g.civ(civ_id)
    if civ is None or not civ.is_player:
        return
    for t in g.tiles_of(civ_id):
        for c in iter_map_cells(g.map_r):
            if dist(c[0], c[1], t.q, t.r) <= 2:
                g.explored.add(c)
                g.visible.add(c)


def _spawn_unit(g: Game, civ_id: int, type_key: str, q: int, r: int) -> Unit:
    ut = UNIT_TYPES[type_key]
    u = Unit(
        id=g.next_uid,
        civ_id=civ_id,
        type=type_key,
        q=q,
        r=r,
        hp=100,
        moves=ut.moves,
    )
    g.next_uid += 1
    g.units.append(u)
    return u


# ============================================================ 自检
def validate_world(g: Game) -> list[str]:
    """世界合法性自检，返回问题列表（空 = 合法）。

    balance.py 每局开始前会调一次：如果这里报了问题，后面的统计全都不可信。
    """
    issues: list[str] = []

    expected = 3 * g.map_r * g.map_r + 3 * g.map_r + 1
    if len(g.tiles) != expected:
        issues.append(f"格子数不对：期望 {expected}，实际 {len(g.tiles)}")

    for t in g.tiles.values():
        if t.kind == "planet" and t.planet_type is None:
            issues.append(f"({t.q},{t.r}) 是行星但没有 planet_type")
        if t.owner is not None and g.civ(t.owner) is None:
            issues.append(f"({t.q},{t.r}) 归属于不存在的文明 {t.owner}")

    if not any(t.kind == "star" for t in g.tiles.values()):
        issues.append("地图上没有恒星")

    for c in g.civs:
        if not g.tiles_of(c.id):
            issues.append(f"文明 {c.name} 没有任何地盘")

    ids = [u.id for u in g.units]
    if len(ids) != len(set(ids)):
        issues.append("单位 id 重复")

    for u in g.units:
        if (u.q, u.r) not in g.tiles:
            issues.append(f"单位 {u.id} 站在地图外 ({u.q},{u.r})")
        if g.civ(u.civ_id) is None:
            issues.append(f"单位 {u.id} 的主人是 {u.civ_id}，不存在")

    return issues


def _hex_norm(q: int, r: int) -> int:
    return (abs(q) + abs(r) + abs(q + r)) // 2
