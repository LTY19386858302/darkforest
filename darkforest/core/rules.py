"""常量表（数据，不是逻辑）。

原版对应：HTML 第 787–966 行。

第 0 周只搬"所有人都要用到"的四张表：地图档位、行星类型、恒星类型、单位类型。
科技 / 市政 / 政策 / 建筑四张表由 ③ 在 M3 补齐（结构已留好）。

**这些表只读**：运行时不许修改，否则联机快照会出现两边不一致。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .state import MapConfig

# ---------------------------------------------------------------- 地图档位
MAP_SIZES: dict[str, MapConfig] = {
    "small":  MapConfig("小型", gal=6,  map_r=17, min_d=10, civs=3, zoom=0.50),
    "medium": MapConfig("中型", gal=9,  map_r=20, min_d=10, civs=5, zoom=0.42),
    "large":  MapConfig("大型", gal=12, map_r=25, min_d=11, civs=6, zoom=0.34),
    "huge":   MapConfig("巨型", gal=15, map_r=28, min_d=11, civs=8, zoom=0.28),
}

#: 难度倍率（乘在 AI 文明的 energy_rate 上）
AI_ENERGY_RATES: dict[str, float] = {
    "low": 0.7, "normal": 1.0, "hard": 1.25, "brutal": 1.6, "doom": 2.0,
}

#: 难度侵略倍率（乘在 aggression 上，上限 1.5）
AI_AGGR_MULT: dict[str, float] = {
    "low": 1.0, "normal": 1.0, "hard": 1.0, "brutal": 1.0, "doom": 1.25,
}

#: 难度"不宣而战清理"每回合概率
AI_CLEAN_P: dict[str, float] = {
    "low": 0.12, "normal": 0.20, "hard": 0.26, "brutal": 0.32, "doom": 0.45,
}

#: 进程倍率（只影响能源/科技/文化产出）
PACE_RATES: dict[str, float] = {
    "slow": 0.5, "slower": 0.75, "normal": 1.0, "faster": 1.3, "fast": 1.7,
}
PACE_LABEL: dict[str, str] = {
    "slow": "慢 0.5×", "slower": "较慢 0.75×", "normal": "正常 1×",
    "faster": "较快 1.3×", "fast": "快 1.7×",
}


# ---------------------------------------------------------------- 行星 / 恒星
@dataclass(frozen=True, slots=True)
class PlanetType:
    id: str
    name: str
    color: str
    prod: int
    sci: int
    cap: int


PLANET_TYPES: dict[str, PlanetType] = {p.id: p for p in (
    PlanetType("terran", "类地行星", "#5ba86f", prod=2, sci=2, cap=5),
    PlanetType("desert", "荒漠行星", "#c2a36b", prod=2, sci=1, cap=3),
    PlanetType("ice",    "冰封行星", "#a8d8e8", prod=1, sci=2, cap=3),
    PlanetType("gas",    "气态巨行星", "#d8a86b", prod=3, sci=1, cap=2),
    PlanetType("ocean",  "海洋行星", "#4f86c2", prod=1, sci=3, cap=4),
    PlanetType("lava",   "熔岩行星", "#e0663d", prod=3, sci=0, cap=2),
    PlanetType("barren", "贫瘠行星", "#8a8a8a", prod=1, sci=1, cap=2),
)}

INNER_POOL: tuple[str, ...] = (
    "terran", "terran", "ocean", "desert", "lava", "barren", "ocean", "desert",
)
OUTER_POOL: tuple[str, ...] = (
    "gas", "gas", "ice", "ice", "ocean", "terran", "barren", "ice",
)


@dataclass(frozen=True, slots=True)
class StarType:
    id: str
    name: str
    color: str


STARS: dict[str, StarType] = {s.id: s for s in (
    StarType("yellow",  "黄矮星",   "#ffd76b"),
    StarType("red",     "红矮星",   "#ff7043"),
    StarType("blue",    "蓝巨星",   "#4fc3f7"),
    StarType("white",   "白矮星",   "#e8e8f0"),
    StarType("neutron", "中子星",   "#b388ff"),
    StarType("binary",  "双星系统", "#ffca28"),
)}


# ---------------------------------------------------------------- 单位
@dataclass(frozen=True, slots=True)
class UnitType:
    id: str
    name: str
    cost: int
    turns: int
    moves: int
    combat: int
    vision: int
    upkeep: int
    tag: str
    untargetable: bool = False
    one_shot: str | None = None       # "star" | "area" | None


UNIT_TYPES: dict[str, UnitType] = {u.id: u for u in (
    UnitType("probe",      "探测器",     cost=30,  turns=2, moves=3, combat=4,   vision=3, upkeep=1, tag="侦察"),
    UnitType("colony",     "殖民船",     cost=50,  turns=3, moves=2, combat=3,   vision=2, upkeep=1, tag="殖民"),
    UnitType("sophon",     "智子",       cost=80,  turns=3, moves=6, combat=1,   vision=5, upkeep=1, tag="侦察", untargetable=True),
    UnitType("ship1",      "行星级战舰", cost=90,  turns=3, moves=3, combat=15,  vision=2, upkeep=1, tag="战斗"),
    UnitType("ship2",      "恒星级战舰", cost=260, turns=5, moves=4, combat=45,  vision=2, upkeep=3, tag="战斗"),
    UnitType("droplet",    "水滴",       cost=330, turns=5, moves=4, combat=120, vision=2, upkeep=3, tag="决战"),
    UnitType("ark",        "星舰方舟",   cost=500, turns=8, moves=6, combat=35,  vision=2, upkeep=5, tag="方舟"),
    UnitType("lightbullet","光粒",       cost=350, turns=5, moves=5, combat=5,   vision=2, upkeep=2, tag="打击", one_shot="star"),
    UnitType("dualvector", "二向箔",     cost=700, turns=8, moves=3, combat=5,   vision=2, upkeep=2, tag="降维", untargetable=True, one_shot="area"),
)}

#: 曲率引擎只允许装在这三种船上
CURV_ALLOWED: tuple[str, ...] = ("colony", "ship1", "ship2")


# ---------------------------------------------------------------- 名字与人设
#: 星系名字池（原版 HTML 第 943 行）。
#: 生成世界时洗牌取用；玩家的老家不从这里取，固定叫"太阳系"。
GALAXY_NAMES: tuple[str, ...] = (
    "天狼星系", "织女星系", "参宿四", "巴纳德星", "格利泽581", "开普勒62",
    "南门二", "天苑四", "塔比星", "比邻星系", "心宿二", "北落师门",
    "天仓五", "罗斯128", "沃尔夫359", "印第安座ε",
)

#: 电脑对手的"人设"表（原版 HTML 第 933 行）。
#:
#: 每一项就是一个可以被抽中的 AI 文明：
#:   name/color : 显示用
#:   aggression : 好战程度 0~1，生成时还要再乘一次难度倍率（AI_AGGR_MULT）
#:   tech_rate  : 科研速度，乘在产出上
#:   weight     : 抽签权重，越大越常见（"归零者"0.2 = 极罕见）
#:
#: 这张表是数据，④ 想调 AI 性格就改这里；改完记得让 ② 重新跑一遍自检，
#: 因为"抽到几个文明"会影响存档大小。
AI_POOL: tuple[dict[str, object], ...] = (
    {"name": "三体文明", "color": "#e05555", "aggression": 0.90, "tech_rate": 1.15,
     "trait": "科技至上，专制扩张", "weight": 1.2},
    {"name": "歌者文明", "color": "#9d7bd8", "aggression": 0.65, "tech_rate": 1.20,
     "trait": "漫不经心的清理者 · 高等文明（罕见）", "weight": 0.28},
    {"name": "魔戒文明", "color": "#4db6ac", "aggression": 0.50, "tech_rate": 0.90,
     "trait": "古老的观测者", "weight": 0.8},
    {"name": "边缘世界", "color": "#ffb74d", "aggression": 0.40, "tech_rate": 0.85,
     "trait": "偏居一隅的幸存者", "weight": 1.0},
    {"name": "归零者", "color": "#90a4ae", "aggression": 0.30, "tech_rate": 1.30,
     "trait": "追求宇宙重启的神秘存在 · 极端强大（极罕见）", "weight": 0.2},
    {"name": "吞食帝国", "color": "#8d6e63", "aggression": 0.80, "tech_rate": 0.95,
     "trait": "吞噬资源的巨兽", "weight": 0.9},
    {"name": "朝闻道文明", "color": "#f06292", "aggression": 0.35, "tech_rate": 1.05,
     "trait": "为真理而生的文明", "weight": 0.7},
    {"name": "蓝移舰队", "color": "#64b5f6", "aggression": 0.70, "tech_rate": 1.00,
     "trait": "流亡的星际舰队", "weight": 0.9},
)

# ---------------------------------------------------------------- ③ 的四张表
#
# 原版这四张表在 HTML 第 787–966 行，Python 版按"数据 / 逻辑分离"重写成
# frozen dataclass。**只需要改数值时，改这里，不要碰 economy.py。**
#
# ``mods`` 是这张表与规则代码之间唯一的约定，键的含义固定如下（百分比用小数）：
#
#   prod / sci / cul     固定加成（每回合 +N）
#   pop_cap              人口上限加成
#   defense              地块防御力加成
#   prod_mult / sci_mult / cul_mult / combat_mult   产出与战力倍率
#   moves                移动力加成
#   vision               视野加成
#   dock                 1 = 在这颗行星上造船少 1 回合
#   antenna              1 = 计入"执剑人"胜利条件的天线


@dataclass(frozen=True, slots=True)
class Tech:
    """一项科技。``reqs`` 全部研究完才可开工。"""

    id: str
    name: str
    tier: int
    cost: int
    reqs: tuple[str, ...] = ()
    buildings: tuple[str, ...] = ()     # 解锁的建筑 id
    units: tuple[str, ...] = ()         # 解锁的单位 id
    mods: dict[str, float] = field(default_factory=dict)
    note: str = ""


@dataclass(frozen=True, slots=True)
class Civic:
    """一项市政。解锁一项政策（``policy``）。"""

    id: str
    name: str
    tier: int
    cost: int
    reqs: tuple[str, ...] = ()
    policy: str | None = None
    mods: dict[str, float] = field(default_factory=dict)
    note: str = ""


@dataclass(frozen=True, slots=True)
class Policy:
    """一项政策。``slot`` 三选一，同槽新的顶掉旧的。"""

    id: str
    name: str
    slot: str                            # eco | mil | sci
    desc: str
    mods: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Building:
    """一座建筑。``req`` 是需要的科技 id。"""

    id: str
    name: str
    cost: int
    turns: int
    req: str | None = None
    mods: dict[str, float] = field(default_factory=dict)
    desc: str = ""


#: 17 项科技，分 4 层（3 / 5 / 5 / 4）。
#: 数值口径：一层 40–60、二层 90–120、三层 170–220、四层 300–400 科研点。
TECHS: dict[str, Tech] = {t.id: t for t in (
    # ---- 第 1 层：起飞 ----
    Tech("basics", "基础科学", 1, 40,
         buildings=("factory",),
         mods={"sci_mult": 0.05},
         note="一切的地基：先把工厂和基础科研网铺开"),
    Tech("materials", "材料工程", 1, 50,
         buildings=("defense",),
         mods={"defense": 4},
         note="装甲与结构，防御工事的前置"),
    Tech("interplanetary", "行星际航行", 1, 60,
         buildings=("mine",),
         mods={"vision": 1},
         note="第一次离开母星；尤里卡可由首战触发"),

    # ---- 第 2 层：扩张 ----
    Tech("fusion", "受控核聚变", 2, 100, reqs=("basics",),
         mods={"prod_mult": 0.15},
         note="能源产出 +15%"),
    Tech("deepspace", "深空探测", 2, 95, reqs=("interplanetary",),
         mods={"vision": 1},
         note="视野 +1，看得更远才敢走得更远"),
    Tech("quantum", "量子通信", 2, 90, reqs=("basics",),
         buildings=("lab",),
         mods={"sci_mult": 0.15},
         note="科研 +15%，解锁实验室"),
    Tech("gravwave", "引力波天线", 2, 120, reqs=("quantum",),
         buildings=("antenna",),
         note="执剑人胜利的硬件前提"),
    Tech("warship", "战舰工程", 2, 110, reqs=("materials",),
         units=("ship2",),
         mods={"combat_mult": 0.05},
         note="解锁恒星级战舰"),

    # ---- 第 3 层：质变 ----
    Tech("curvature", "曲率驱动", 3, 180, reqs=("fusion", "warship"),
         mods={"moves": 1},
         note="允许改装曲率引擎（移动力 ×1.5），并被打击时可逃逸"),
    Tech("sophon", "智子工程", 3, 200, reqs=("quantum", "deepspace"),
         units=("sophon",),
         note="智子不可被锁定，是最便宜的侦察手段"),
    Tech("droplet", "水滴工程", 3, 220, reqs=("warship", "materials"),
         units=("droplet",),
         mods={"combat_mult": 0.1},
         note="强互作用力探测器，正面几乎无敌"),
    Tech("bunker", "掩体计划", 3, 170, reqs=("materials",),
         buildings=("bunker",),
         mods={"defense": 8},
         note="把城市搬进巨行星背面"),
    Tech("thoughseal", "思想钢印", 3, 190, reqs=("quantum",),
         buildings=("academy",),
         mods={"combat_mult": 0.1},
         note="战力 +10%，解锁军事学院"),

    # ---- 第 4 层：终局 ----
    Tech("lightbullet", "光粒武器", 4, 300, reqs=("curvature", "gravwave"),
         units=("lightbullet",),
         note="一次性打击，只能瞄准恒星"),
    Tech("blackdomain", "黑域", 4, 320, reqs=("curvature", "bunker"),
         mods={"defense": 10},
         note="把星系改成低光速区，免疫一切外部打击"),
    Tech("dualvector", "二向箔", 4, 400, reqs=("lightbullet", "droplet"),
         units=("dualvector",),
         note="半径 2 格全部压平，敌我不分"),
    Tech("swordholder", "执剑人", 4, 340, reqs=("gravwave", "thoughseal"),
         note="握住开关的人；配合天线达成执剑人胜利"),
)}


#: 7 项市政，分 4 层（2 / 2 / 2 / 1）。用文化点解锁，解锁的是政策。
CIVICS: dict[str, Civic] = {c.id: c for c in (
    Civic("tribe", "部落联盟", 1, 25, policy="planned",
          note="最早的共同体，计划经济是唯一选择"),
    Civic("federation", "行星联合", 1, 30, policy="fortify",
          mods={"defense": 2},
          note="各国交出部分主权，换来统一防务"),
    Civic("academia", "科学院", 2, 65, reqs=("tribe",), policy="techboom",
          mods={"sci_mult": 0.05},
          note="科研 +5%，解锁技术爆炸"),
    Civic("empire", "恒星帝国", 2, 70, reqs=("federation",), policy="wartime",
          mods={"prod_mult": 0.05},
          note="能源 +5%，解锁战时经济"),
    Civic("bunker_age", "掩体纪元", 3, 140, reqs=("empire",), policy="nomad",
          mods={"defense": 4},
          note="整个文明学会在废墟里流动"),
    Civic("wallfacer", "面壁计划", 3, 150, reqs=("academia",), policy="blitz",
          mods={"combat_mult": 0.05},
          note="一个人对抗整个智子，解锁闪击"),
    Civic("cosmic", "宇宙社会学", 4, 280, reqs=("wallfacer", "bunker_age"),
          policy="eureka",
          note="猜疑链与黑暗森林；解锁尤里卡热潮"),
)}


#: 7 项政策，三个槽：经济 / 军事 / 科学。
#: 政策不是"解锁就能用"，要占一个槽；同槽新的顶掉旧的（旧的不返还文化）。
POLICIES: dict[str, Policy] = {p.id: p for p in (
    # 经济槽
    Policy("planned", "计划经济", "eco", "能源 +15%，科研 -5%",
           {"prod_mult": 0.15, "sci_mult": -0.05}),
    Policy("wartime", "战时经济", "eco", "能源 +20%，文化 -10%",
           {"prod_mult": 0.20, "cul_mult": -0.10}),
    Policy("nomad", "游牧", "eco", "所有单位移动力 +1",
           {"moves": 1}),
    # 军事槽
    Policy("fortify", "要塞化", "mil", "地块防御 +8",
           {"defense": 8}),
    Policy("blitz", "闪击", "mil", "战力 +15%，防御 -4",
           {"combat_mult": 0.15, "defense": -4}),
    # 科学槽
    Policy("techboom", "技术爆炸", "sci", "科研 +30%，文化 -10%",
           {"sci_mult": 0.30, "cul_mult": -0.10}),
    Policy("eureka", "尤里卡热潮", "sci", "科研 +10%，每次突破额外存 20 点",
           {"sci_mult": 0.10}),
)}


#: 14 项建筑。``turns`` 是基础建造回合数（还要过 build_turns 的修正）。
BUILDINGS: dict[str, Building] = {b.id: b for b in (
    Building("research", "研究站", 40, 2, mods={"sci": 3},
             desc="科研 +3，最划算的第一座建筑"),
    Building("factory", "工厂", 50, 2, req="basics", mods={"prod": 2},
             desc="能源 +2"),
    Building("farm", "生态农场", 45, 2, mods={"pop_cap": 2},
             desc="人口上限 +2"),
    Building("culture", "文化中心", 55, 2, mods={"cul": 2},
             desc="文化 +2"),
    Building("capital", "行政中心", 80, 3, mods={"prod": 1, "sci": 1, "cul": 1},
             desc="三样各 +1，首都专用"),
    Building("mine", "采矿站", 60, 3, req="interplanetary", mods={"prod": 3},
             desc="能源 +3"),
    Building("dock", "轨道船坞", 90, 3, mods={"dock": 1},
             desc="在这颗行星造船少 1 回合"),
    Building("defense", "防御炮台", 70, 3, req="materials", mods={"defense": 12},
             desc="防御 +12"),
    Building("shield", "行星护盾", 130, 4, req="bunker", mods={"defense": 18},
             desc="防御 +18"),
    Building("bunker", "掩体", 100, 4, req="bunker", mods={"defense": 10, "pop_cap": 1},
             desc="防御 +10，人口上限 +1"),
    Building("lab", "实验室", 120, 4, req="quantum", mods={"sci": 5},
             desc="科研 +5"),
    Building("academy", "军事学院", 110, 4, req="thoughseal", mods={"combat_mult": 0.10},
             desc="本文明战力 +10%"),
    Building("antenna", "引力波天线", 150, 5, req="gravwave", mods={"antenna": 1},
             desc="执剑人胜利的核心；末日档要 3 座"),
    Building("monument", "纪念碑", 95, 4, mods={"cul": 3},
             desc="文化 +3"),
)}


# ---------------------------------------------------------------- ③ 的数值常量
#: 广播一次花多少能源。
BROADCAST_COST = 100.0
#: 广播后暴露位置的概率。
BROADCAST_EXPOSE_P = 0.15
#: 暴露后被光粒打击的概率。
BROADCAST_STRIKE_P = 0.70
#: 养不起舰队时拆一艘退多少能源。
DISMANTLE_REFUND = 40.0
#: 快速建造的价格倍率。
RUSH_COST_MULT = 3.0
#: 曲率改造的价格倍率。
CURV_COST_MULT = 1.4
#: 单位对拼的伤害基数（战力相当 → 各掉 30）。
COMBAT_DAMAGE_BASE = 30.0
#: 攻城伤害基数（比野战低，攻城划算）。
TILE_DAMAGE_BASE = 20.0
#: 伤害随机浮动区间（±20%）。
DAMAGE_JITTER = (0.8, 1.2)
#: 尘埃带的移动力消耗。
DUST_MOVE_COST = 2
#: 能穿过敌方地盘的单位（原版：光粒与二向箔）。
PASS_THROUGH = ("lightbullet", "dualvector")
#: 每隔几回合人口涨 1。
POP_GROW_EVERY = 6
#: 四维碎片给的科研点。
FRACTURE_SCI = 15.0
#: 碎片存活回合数。
FRACTURE_LIFE = 12
#: 每次刷新几片碎片。
FRACTURE_PER_WAVE = 3
#: 执剑人胜利需要的天线数（末日档 +1）。
ANTENNA_WIN = 2
#: 停火持续回合数。
CEASEFIRE_TURNS = 8
