"""造星图 + 世界自检（② 的内核）。

原版对应：HTML 第 1346–1469 行（``genDustFor`` / ``startGame``）。

这个文件只干一件事：从零变出一局能玩的 ``Game``。
它**不算产出、不算战斗**——那是 ③ 的活。它只负责"舞台"。

生成顺序（和原版一致，换顺序地图就走样）
----------------------------------------
1. 铺满虚空格子：一个半径 ``map_r`` 的六边形大盘
2. 撒星系中心：彼此至少隔 ``min_d`` 格；撒不下就慢慢缩小间距
3. 每个星系：1 颗恒星 + 4~6 颗行星（内圈 + 外圈）+ 1~3 条尘埃带
4. 放文明：玩家随机挑一个星系当家，AI 各占一个空星系
5. 给玩家初始视野，并把"存在星系"的位置公开（⑤ 画星系名要用）

随机性
------
所有随机都走 ``g.rng``。同一个 seed 必然生成同一张星图，
所以"生成 200 次都合法"这件事本身是可复现的。
**本文件不许 import random**（项目规矩，见 ``core/rng.py``）。

怎么验证
--------
``python -m darkforest --selfcheck 200``  ← 生成 200 次，每次跑一遍 ``validate_world``
"""

from __future__ import annotations

import math

from .events import LOG_EVT, LOG_WARN, GameEvent
from .hex import DIRS, Coord, dist, iter_map_cells, neighbor_list, ring
from .rng import Rng
from .rules import (
    AI_AGGR_MULT,
    AI_ENERGY_RATES,
    AI_POOL,
    GALAXY_NAMES,
    INNER_POOL,
    MAP_SIZES,
    OUTER_POOL,
    PACE_RATES,
    STARS,
    UNIT_TYPES,
)
from .state import Civ, Galaxy, Game, MapConfig, Tile, Unit

# ====================================================================== 常量
# 下面几个数字是从原版抄来的"魔法数字"，特意起了名字：
# 以后想调星图疏密，改这里就行，不用去翻函数体。

CANDIDATES_PER_TRY = 14
"""每轮先试 14 个随机位置，挑"离已有星系最远"的那个。（原版 14）"""

MAX_TRIES = 9000
"""撒点最多试这么多次，还不成就认输，免得死循环。（原版 9000）"""

SHRINK_EVERY = 700
"""连续失败 700 轮，就把"最小间距"降 1 格再试。（原版 700）"""

MIN_SPACING_FLOOR = 9
"""最小间距的底线：再挤就不像星图了，宁可少几个星系。（原版 9）"""

PLANETS_MIN, PLANETS_MAX = 4, 6
"""每个星系的行星数量范围（含两端）。"""

HABITABLE = ("terran", "ocean")
"""能住人的行星类型。必须保证每个星系至少有一颗，否则开局没法殖民。"""

PLAYER_NAME = "人类"
PLAYER_COLOR = "#4dd0e1"

START_UNITS: tuple[tuple[str, int], ...] = (("probe", 1), ("colony", 1), ("ship1", 1))
"""所有文明的起始部队：探测器 1 + 殖民船 1 + 行星级战舰 1。

原版注释强调"玩家与 AI 完全一致"——这是公平性的前提，别给 AI 偷偷加船。
"""


# ====================================================================== 入口
def start_game(size_key: str = "medium", ai_strength: str = "normal",
               pace: str = "normal", *, seed: int = 0) -> Game:
    """生成一局新游戏。

    参数
    ----
    size_key     : 地图档位 ``small`` / ``medium`` / ``large`` / ``huge``
    ai_strength  : 难度 ``low`` / ``normal`` / ``hard`` / ``brutal`` / ``doom``
    pace         : 进程 ``slow`` / ``slower`` / ``normal`` / ``faster`` / ``fast``
    seed         : 随机种子。同一个种子 = 同一张星图。

    为什么这里要自己再校验一遍参数
    ------------------------------
    ``api.start_game`` 是给 UI/服务端调的，那些人不会读我们的常量表，
    传个 ``"glactic"`` 拼写错误进来很正常。早报错比后面莫名其妙的地图好查。
    """
    if size_key not in MAP_SIZES:
        raise ValueError(f"未知地图档位：{size_key!r}（可选 {list(MAP_SIZES)}）")
    if ai_strength not in AI_ENERGY_RATES:
        raise ValueError(f"未知难度：{ai_strength!r}（可选 {list(AI_ENERGY_RATES)}）")

    base = MAP_SIZES[size_key]
    pace_rate = PACE_RATES.get(pace, 1.0)

    # ---- 先算出"这一局到底多大" ----
    # 星系数量至少是文明数的 3 倍，否则一圈人挤在一起，开局就互相看见。
    gal_target = max(base.civs * 3, base.gal)
    # 星系变多就得拉大间距，不然撒不开；原版把间距放大 1.3 倍。
    min_d = max(MIN_SPACING_FLOOR, round(base.min_d * 1.3))
    # 间距和数量都变大了，地图也得跟着放大。
    # 面积正比于 数量 × 间距²，所以半径乘 sqrt(...)。
    grow = (gal_target / base.gal) * (min_d / base.min_d) ** 2
    map_r = max(base.map_r, math.ceil(base.map_r * math.sqrt(grow)))

    cfg = MapConfig(label=base.label, gal=gal_target, map_r=map_r,
                    min_d=min_d, civs=base.civs, zoom=base.zoom)

    g = Game(
        turn=1,
        size_key=size_key,
        map_r=map_r,
        ai_strength=ai_strength,
        doom=(ai_strength == "doom"),
        pace=pace_rate,
        seed=seed,
        rng=Rng(seed),
        cfg=cfg,
    )

    # ---- 按顺序搭世界 ----
    _fill_void_tiles(g)
    centers = _pick_galaxy_centers(g, gal_target, min_d)
    player_gal = _build_galaxies(g, centers)
    _spawn_dust(g)
    _spawn_civs(g, player_gal, ai_strength)
    _initial_sight(g, player_gal)

    # ---- 开局的两句播报（原版固定这两句，很有味道，留着）----
    g.logs.append(GameEvent.log(
        f"你进入了{cfg.label}星域：{len(g.galaxies)} 个星系散布在黑暗中。", LOG_EVT))
    g.logs.append(GameEvent.log(
        "危机纪元元年。你的文明仰望星空，第一次意识到：不要回答。", LOG_EVT))
    if pace_rate != 1.0:
        g.logs.append(GameEvent.log(
            f"进程速度：能源/科技/文化产出 ×{pace_rate}。", LOG_EVT))
    if len(centers) < gal_target:
        # 地图装不下目标星系数，不报错，但要告诉玩家（原版也是警告）
        g.logs.append(GameEvent.log(
            f"星域空间所限，实际生成 {len(centers)} 个星系（目标 {gal_target}）。",
            LOG_WARN))
    return g


# ====================================================================== 第 1 步
def _fill_void_tiles(g: Game) -> None:
    """铺满虚空格子。

    ``iter_map_cells`` 会按 (q, r) 递增顺序吐格子，所以 ``g.tiles`` 的插入顺序
    是稳定的——存档时再按坐标排序一次，两边就完全对齐了。
    """
    for q, r in iter_map_cells(g.map_r):
        g.tiles[(q, r)] = Tile(q=q, r=r)


# ====================================================================== 第 2 步
def _pick_galaxy_centers(g: Game, want: int, min_d: int) -> list[Coord]:
    """撒星系中心点，返回坐标列表。

    原版的土办法（看着笨，效果很自然）：
      1. 第一个点放在地图正中附近；
      2. 之后每一轮随机试 14 个位置，只留下"离所有已有星系最远"的那个；
      3. 这个最远距离够 ``min_d`` 就收下，不够就丢弃这一轮；
      4. 连续 700 轮都收不下，说明地方太挤，把 ``min_d`` 降 1 格再试；
      5. 试满 9000 次就认输（地图小、要求高的时候会真的认输）。

    为什么不做成"随机撒点然后推挤"？因为推挤会让星系排成一条线，很难看。
    """
    rng = g.rng
    # 第一个中心固定在地图正中附近（原版是 -1..1 的随机偏移，防止每次都完全一样）
    centers: list[Coord] = [(rng.randint(-1, 1), rng.randint(-1, 1))]

    spacing = min_d
    tries = 0
    while len(centers) < want and tries < MAX_TRIES:
        tries += 1

        best: Coord | None = None
        best_score = -1
        for _ in range(CANDIDATES_PER_TRY):
            # 注意留 2 格边距：行星要铺到星系外一圈，太靠边会被切掉
            q = rng.randint(-g.map_r + 2, g.map_r - 2)
            r_lo = max(-g.map_r + 2, -q - g.map_r + 2)
            r_hi = min(g.map_r - 2, -q + g.map_r - 2)
            r = rng.randint(r_lo, r_hi)

            # 这个候选点离"最近的已有星系"有多远
            nearest = min(dist(q, r, cq, cr) for cq, cr in centers)
            if nearest > best_score:
                best_score = nearest
                best = (q, r)

        if best is not None and best_score >= spacing:
            centers.append(best)
        elif tries % SHRINK_EVERY == 0 and spacing > MIN_SPACING_FLOOR:
            spacing -= 1

    return centers


# ====================================================================== 第 3 步
def _build_galaxies(g: Game, centers: list[Coord]) -> int:
    """给每个中心点配恒星 + 行星，返回玩家老家的星系 id。

    玩家的老家是**随机挑的**（不是固定地图中心）——原版专门改过这一点，
    否则每局开局位置一样，玩两次就腻。
    """
    rng = g.rng

    # 玩家老家：把所有星系的编号洗牌，取第一个
    order = list(range(len(centers)))
    rng.shuffle(order)
    player_gal = order[0]

    # 星系名：洗牌后依次取用；玩家老家不取名，固定叫"太阳系"
    names = list(GALAXY_NAMES)
    rng.shuffle(names)
    name_ptr = 0

    for gid, (cq, cr) in enumerate(centers):
        if gid == player_gal:
            name = "太阳系"
        else:
            name = names[name_ptr % len(names)]
            name_ptr += 1
        _make_one_galaxy(g, gid, name, cq, cr)

    # 所有恒星的位置一开始就公开：黑暗森林里，星星是看得见的
    for gal in g.galaxies:
        g.revealed.add((gal.q, gal.r))

    return player_gal


def _make_one_galaxy(g: Game, gid: int, name: str, cq: int, cr: int) -> None:
    """造一个星系：1 颗恒星 + 4~6 颗行星。

    内圈 = 紧贴恒星的 6 个邻居里挑 1~4 个；
    外圈 = 隔一圈的 12 个位置里补满剩下的。
    为什么分内外圈？因为内圈抽"类地/海洋/荒漠/熔岩"，外圈抽"气态/冰封"，
    这样每个星系的行星组合看起来才像真的恒星系。
    """
    rng = g.rng
    g.galaxies.append(Galaxy(id=gid, name=name, q=cq, r=cr))

    # ---- 恒星 ----
    star = g.tiles[(cq, cr)]
    star.kind = "star"
    star.galaxy_id = gid
    star.star_type = rng.choice(list(STARS))

    # ---- 内圈候选：6 个邻居，洗牌 ----
    inner = [p for p in neighbor_list(cq, cr) if p in g.tiles]
    rng.shuffle(inner)

    # ---- 外圈候选：距离恰好 2 的那一圈，洗牌 ----
    outer = [p for p in ring((cq, cr), 2) if p in g.tiles]
    rng.shuffle(outer)

    # ---- 决定几颗行星、内圈占几颗 ----
    total = rng.randint(PLANETS_MIN, PLANETS_MAX)
    n_inner = rng.randint(min(2, total), min(4, total))
    slots: list[tuple[Coord, int]] = [(p, 1) for p in inner[:n_inner]]
    slots += [(p, 2) for p in outer[:total - n_inner]]

    # ---- 抽行星类型 ----
    types: list[str] = []
    for _pos, orbit in slots:
        pool = INNER_POOL if orbit == 1 else OUTER_POOL
        types.append(rng.choice(pool))

    # 兜底：一个星系一颗能住人的都没有，玩家就没法殖民，直接卡死。
    # 原版是随便挑一颗改成类地行星，我们也一样。
    if not any(t in HABITABLE for t in types):
        types[rng.randint(0, len(types) - 1)] = "terran"

    # ---- 落到格子上 ----
    # 格子可能已经被别的星系占了（间距够大时不会发生，但代码要老实）
    for idx, (pos, _orbit) in enumerate(slots, start=1):
        tile = g.tiles.get(pos)
        if tile is None or tile.kind != "void":
            continue
        tile.kind = "planet"
        tile.galaxy_id = gid
        tile.planet_type = types[idx - 1]
        tile.p_idx = idx          # 轨道序号，UI 显示成 Ⅰ/Ⅱ/Ⅲ


# ====================================================================== 第 3.5 步
def _spawn_dust(g: Game) -> None:
    """给每个星系铺尘埃带。"""
    for gal in g.galaxies:
        _gen_dust_for(g, gal.q, gal.r)


def _gen_dust_for(g: Game, cq: int, cr: int) -> None:
    """从一个星系往外铺 1~3 条尘埃带。

    尘埃带是战术设计：单位走进去要花 2 点移动力，而且看不清里面（侦察变得重要）。

    形状：随机方向、长 4~9 格、宽 1~3 格的一个"长方形"（六边形意义上的）。
    为什么从距离 4 开始铺？因为要给星系自己留出位置，压到行星上就不好看了。
    """
    rng = g.rng

    # 六个方向洗牌，取前 1~3 个（顺序和数量都随机）
    directions = [0, 1, 2, 3, 4, 5]
    rng.shuffle(directions)
    count = rng.randint(1, 3)

    for di in directions[:count]:
        dq, dr = DIRS[di]
        # 宽度方向：和主干方向隔一格的那个方向（原版取 di+2，视觉上最自然）
        pq, pr = DIRS[(di + 2) % 6]

        length = rng.randint(4, 9)
        width = rng.randint(1, 3)
        offsets = {1: [0], 2: [0, 1], 3: [-1, 0, 1]}[width]

        for k in range(length):
            for off in offsets:
                q = cq + dq * (4 + k) + pq * off
                r = cr + dr * (4 + k) + pr * off
                if dist(q, r, cq, cr) < 4:
                    continue          # 太靠近星系，跳过
                tile = g.tiles.get((q, r))
                if tile is not None and tile.kind == "void" and not tile.fracture:
                    tile.kind = "dust"


# ====================================================================== 第 4 步
def _spawn_civs(g: Game, player_gal: int, ai_strength: str) -> None:
    """放文明：1 个玩家 + N 个 AI。"""
    # ---- 玩家 ----
    player = Civ(id=0, name=PLAYER_NAME, color=PLAYER_COLOR,
                 is_player=True, human=True, aggression=0.0, tech_rate=1.0)
    g.civs.append(player)
    _setup_civ_at(g, player, player_gal)
    g.known_gal.add(player_gal)

    # ---- AI ----
    # 星系不够时宁可少几个 AI，也不要两个文明挤在同一个星系出生
    want = min(g.cfg.civs - 1, len(g.galaxies) - 1)
    if want <= 0:
        return

    ai_specs = g.rng.weighted_sample(list(AI_POOL), want)
    free_gals = [i for i in range(len(g.galaxies)) if i != player_gal]
    g.rng.shuffle(free_gals)

    aggr_mult = AI_AGGR_MULT.get(ai_strength, 1.0)
    energy_rate = AI_ENERGY_RATES.get(ai_strength, 1.0)

    for i, spec in enumerate(ai_specs):
        civ = Civ(
            id=i + 1,
            name=str(spec["name"]),
            color=str(spec["color"]),
            aggression=float(spec.get("aggression", 0.5)),
            tech_rate=float(spec.get("tech_rate", 1.0)),
            trait=str(spec.get("trait", "")),
        )
        # 难度只影响 AI：能源倍率 + 侵略性倍率（上限 1.5，防止末日档杀疯了）
        civ.energy_rate = energy_rate
        civ.aggression = min(1.5, civ.aggression * aggr_mult)
        g.civs.append(civ)
        _setup_civ_at(g, civ, free_gals[i])

    # TODO(③)：原版这里还会给每个文明白送一个"第 1 阶段"科技。
    #          现在 rules.TECHS 还是空表，等 ③ 填完再加：
    #          for civ in g.civs: civ.researched.add(rng.choice(tier1_techs))


def _setup_civ_at(g: Game, civ: Civ, gid: int) -> None:
    """把一个文明放到指定星系：占恒星、占两颗行星、发初始部队。"""
    gal = g.galaxies[gid]

    # 恒星先归它（谁控制恒星，谁才谈得上控制星系）
    star = g.tiles[(gal.q, gal.r)]
    star.owner = civ.id

    # 该星系里还没被毁掉的行星，按轨道序号排好
    planets = planets_of(g, gid)
    planets.sort(key=lambda t: t.p_idx)

    habitable = [t for t in planets if t.planet_type in HABITABLE]
    home = habitable[0] if habitable else (planets[0] if planets else star)
    home.owner = civ.id
    home.pop = 3                    # 首都 3 人口

    # 第二颗：优先再挑一颗能住人的，没有就随便找一颗
    second: Tile | None = None
    for t in habitable[1:] + planets:
        if t is not home:
            second = t
            break
    if second is not None:
        second.owner = civ.id
        second.pop = 1

    # 部队放在首都（没有行星就放恒星上）
    base = home
    for type_key, count in START_UNITS:
        for _ in range(count):
            _spawn_unit(g, civ.id, type_key, base.q, base.r)

    civ.home_gal = gid


def planets_of(g: Game, gid: int) -> list[Tile]:
    """某个星系里所有完好的行星（不含恒星、尘埃、虚空）。"""
    return [t for t in g.tiles.values()
            if t.galaxy_id == gid and t.kind == "planet" and not t.ruined]


def _spawn_unit(g: Game, civ_id: int, type_key: str, q: int, r: int):
    """造一个单位，返回它。

    编号规则和原版一致：``unit_nums["0:probe"]`` 记"玩家第几个探测器"，
    显示成"探测器 Ⅱ"这种。``g.next_uid`` 是全局唯一编号。
    """
    key = f"{civ_id}:{type_key}"
    g.unit_nums[key] = g.unit_nums.get(key, 0) + 1

    unit = Unit(
        id=g.next_uid,
        civ_id=civ_id,
        type=type_key,
        q=q,
        r=r,
        hp=100,
        moves=UNIT_TYPES[type_key].moves,
        num=g.unit_nums[key],
    )
    g.next_uid += 1
    g.units.append(unit)
    return unit


# ====================================================================== 第 5 步
def _initial_sight(g: Game, player_gal: int) -> None:
    """给玩家一圈初始视野。

    原版这里调用 ``computeFog``，那是 ③ 的活。在 ③ 落地之前我们给一个
    保守的兜底：老家周围 2 格算"已探索 + 可见"，够 ⑤ 画出开局画面。
    ③ 的 ``compute_fog`` 一旦实现，``next_turn`` 会把它重算掉。
    """
    home = g.galaxies[player_gal]
    for q, r in g.tiles:
        if dist(q, r, home.q, home.r) <= 2:
            g.explored.add((q, r))
    g.visible = set(g.explored)
    g.known_gal.add(player_gal)


# ====================================================================== 自检
def validate_world(g: Game) -> list[str]:
    """检查一局游戏的结构是否自洽，返回问题列表（空列表 = 没问题）。

    这不是"好不好玩"的检查，是"会不会在 200 回合后崩掉"的检查。
    ``--selfcheck`` 会拿它跑 200 次，全空才算合格。

    为什么返回字符串而不是抛异常
    ----------------------------
    一次想知道所有问题，不想改一个跑一次。UI 也可以拿它做"存档损坏"提示。
    """
    problems: list[str] = []
    if not g.tiles:
        return ["地图是空的：一个格子都没有"]

    # ---- 地图形状 ----
    expected = 3 * g.map_r * g.map_r + 3 * g.map_r + 1
    if len(g.tiles) != expected:
        problems.append(
            f"格子数不对：半径 {g.map_r} 应该是 {expected} 格，实际 {len(g.tiles)} 格")
    for t in g.tiles.values():
        if (t.q, t.r) not in g.tiles or g.tiles[(t.q, t.r)] is not t:
            problems.append(f"格子 ({t.q},{t.r}) 的坐标和它在字典里的键对不上")
            break

    # ---- 星系 ----
    if len(g.galaxies) < 1:
        problems.append("一个星系都没有")
    stars = [t for t in g.tiles.values() if t.kind == "star"]
    if not stars:
        problems.append("没有恒星：地图上没有 kind='star' 的格子")

    gal_ids = [gal.id for gal in g.galaxies]
    if len(set(gal_ids)) != len(gal_ids):
        problems.append("星系 id 有重复")

    for gal in g.galaxies:
        star = g.tiles.get((gal.q, gal.r))
        if star is None:
            problems.append(f"星系 {gal.id}（{gal.name}）的中心 ({gal.q},{gal.r}) 不在图上")
            continue
        if star.kind != "star":
            problems.append(f"星系 {gal.id}（{gal.name}）的中心不是恒星，而是 {star.kind!r}")
        if star.galaxy_id != gal.id:
            problems.append(f"星系 {gal.id} 的恒星 galaxy_id 是 {star.galaxy_id}")

        planets = planets_of(g, gal.id)
        # 打过的局里行星会被摧毁（ruined），这时不能拿「开局标准」去要求它。
        # 所以这里只对「一颗都没毁」的全新世界做数量与宜居性检查。
        all_planets = [t for t in g.tiles.values()
                       if t.galaxy_id == gal.id and t.kind == "planet"]
        played = any(t.ruined for t in all_planets)
        if not played:
            # 只有世界生成器造的图才按 4~6 颗要求；demo 那种小图不套这条
            if g.size_key in MAP_SIZES and not (
                    PLANETS_MIN <= len(planets) <= PLANETS_MAX):
                problems.append(
                    f"星系 {gal.id}（{gal.name}）有 {len(planets)} 颗行星，"
                    f"应该在 {PLANETS_MIN}~{PLANETS_MAX} 之间")
            if not any(p.planet_type in HABITABLE for p in planets):
                problems.append(f"星系 {gal.id}（{gal.name}）没有能住人的行星，开局会卡死")

    # ---- 文明 ----
    civ_ids = [c.id for c in g.civs]
    if len(set(civ_ids)) != len(civ_ids):
        problems.append("文明 id 有重复")
    players = [c for c in g.civs if c.is_player]
    if len(players) != 1:
        problems.append(f"应该恰好有 1 个玩家文明，实际 {len(players)} 个")
    if len(g.civs) > len(g.galaxies):
        problems.append(
            f"{len(g.civs)} 个文明但只有 {len(g.galaxies)} 个星系，有人没地方出生")

    for civ in g.civs:
        if civ.home_gal not in gal_ids:
            problems.append(f"文明 {civ.id}（{civ.name}）的老家 {civ.home_gal} 不存在")
        # 打过的局里可能丢光地块，只要还有舰队就还活着（原版：靠殖民船续命）
        if civ.alive and not g.tiles_of(civ.id) and not g.units_of(civ.id):
            problems.append(f"文明 {civ.id}（{civ.name}）既没地块也没舰队，状态不一致")

    # ---- 单位 ----
    unit_ids = [u.id for u in g.units]
    if len(set(unit_ids)) != len(unit_ids):
        problems.append("单位 id 有重复")
    for u in g.units:
        if (u.q, u.r) not in g.tiles:
            problems.append(f"单位 {u.id}（{u.type}）站在图外的 ({u.q},{u.r})")
        if g.civ(u.civ_id) is None:
            problems.append(f"单位 {u.id} 的主人 {u.civ_id} 不存在")
        if not 0 <= u.hp <= 100:
            problems.append(f"单位 {u.id} 的血量 {u.hp} 超出了 0~100")
    if g.units and g.next_uid <= max(u.id for u in g.units):
        problems.append(
            f"next_uid={g.next_uid} 不大于最大单位编号 {max(u.id for u in g.units)}，"
            f"下次新建单位会撞号")

    # ---- 视野 ----
    stray = [c for c in g.explored if c not in g.tiles]
    if stray:
        problems.append(f"已探索集合里有 {len(stray)} 个图外坐标，例如 {stray[0]}")
    stray = [c for c in g.visible if c not in g.tiles]
    if stray:
        problems.append(f"可见集合里有 {len(stray)} 个图外坐标，例如 {stray[0]}")

    # ---- 档位参数 ----
    if g.cfg is not None and g.cfg.map_r != g.map_r:
        problems.append(f"cfg.map_r={g.cfg.map_r} 和 g.map_r={g.map_r} 不一致")

    return problems
