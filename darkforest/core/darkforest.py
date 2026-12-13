"""③ 黑暗森林：广播、星际打击、四维碎片、随机事件。

原版对应：``broadcast`` / ``processStrikes`` / ``spawnFractures`` /
``processFractures`` / ``randomEvent``（HTML 第 2100–2400 行）。

这个游戏的主题就在这里：**暴露即死亡**。

- 广播花 100 能源，15% 概率暴露位置；暴露后 70% 概率招来光粒。
- 光粒只能瞄准恒星，命中后整个星系报废。
- 二向箔原地投掷，半径 2 格全部压平，敌我不分。
- 判伤顺序不能反：**先看黑域 → 再看曲率逃逸 → 最后才扣血。**
  写反了就会出现"人在黑域里还能被炸死"这种荒唐事。
"""

from __future__ import annotations

from .events import LOG_BAD, LOG_EVT, LOG_GOOD, LOG_WARN, GameEvent
from .hex import dist
from .rules import (
    BROADCAST_COST,
    BROADCAST_EXPOSE_P,
    BROADCAST_STRIKE_P,
    FRACTURE_LIFE,
    FRACTURE_PER_WAVE,
    FRACTURE_SCI,
)
from .state import Civ, Game, Tile, Unit

#: 二向箔的压平半径。
FOIL_RADIUS = 2
#: 曲率逃逸的代价。
ESCAPE_DAMAGE = 30
ESCAPE_RECUPERATE = 2


# ====================================================================== 广播
def do_broadcast(g: Game, src_gid: int, tgt_gid: int) -> list[GameEvent]:
    """从 ``src_gid`` 星系向 ``tgt_gid`` 方向广播。花能源，赌命。"""
    if not (0 <= src_gid < len(g.galaxies)) or not (0 <= tgt_gid < len(g.galaxies)):
        return [GameEvent.log("广播坐标不对。", LOG_BAD, None)]

    gal = g.galaxies[src_gid]
    star = g.tile(gal.q, gal.r)
    civ = g.civ(star.owner) if star is not None else None
    if civ is None:
        return [GameEvent.log("那个星系不归任何文明，广播没有意义。", LOG_BAD, None)]
    if civ.energy < BROADCAST_COST:
        return [GameEvent.log(
            f"广播需要 {BROADCAST_COST:.0f} 能源，你只有 {civ.energy:.0f}。",
            LOG_BAD, civ.id)]

    civ.energy -= BROADCAST_COST
    if star is not None and "antenna" in star.buildings:
        star.antenna_used = True          # 末日档要“几座天线都用过”
    target = g.galaxies[tgt_gid]
    ev = [GameEvent.log(
        f"【广播】{civ.name} 向 {target.name} 方向发出了引力波信号"
        f"（−{BROADCAST_COST:.0f} 能源）。", LOG_EVT, civ.id)]

    roll = g.rng.rand(0.0, 1.0) if g.rng is not None else 1.0
    if roll >= BROADCAST_EXPOSE_P:
        ev.append(GameEvent.log("……宇宙一片寂静，没有人回应。", LOG_EVT, civ.id))
        return ev

    ev.append(GameEvent.log(
        f"【暴露】{civ.name} 的位置被锁定了。", LOG_BAD, civ.id))
    roll2 = g.rng.rand(0.0, 1.0) if g.rng is not None else 1.0
    if roll2 < BROADCAST_STRIKE_P:
        g.strikes.append({"kind": "lightbullet", "gal": src_gid, "born": g.turn})
        ev.append(GameEvent.log(
            "【警告】有什么东西正朝那个星系飞来……", LOG_BAD, civ.id))
    return ev


# ====================================================================== 打击结算
def process_strikes(g: Game) -> list[GameEvent]:
    """结算上一回合排队的星际打击。"""
    ev: list[GameEvent] = []
    for strike in list(g.strikes):
        if int(strike.get("born", 0)) >= g.turn:
            continue                        # 本回合刚发出去的，下回合才到
        g.strikes.remove(strike)
        kind = str(strike.get("kind", "lightbullet"))
        if kind == "area":
            ev += _apply_foil(g, int(strike.get("q", 0)), int(strike.get("r", 0)))
        else:
            ev += _apply_lightbullet(g, int(strike.get("gal", 0)))
    return ev


def _apply_lightbullet(g: Game, gid: int) -> list[GameEvent]:
    """光粒命中恒星：整个星系报废。黑域先挡，挡不住才扣。"""
    if not (0 <= gid < len(g.galaxies)):
        return []
    gal = g.galaxies[gid]
    star = g.tile(gal.q, gal.r)
    if star is None:
        return []

    # 第 1 步：黑域
    civ = g.civ(star.owner) if star.owner is not None else None
    if civ is not None and "blackdomain" in civ.researched:
        return [GameEvent.log(
            f"【黑域】{gal.name} 已被改造成低光速区，光粒在边界外消散。",
            LOG_GOOD, civ.id)]

    ev = [GameEvent.log(f"【光粒】一道光穿透了 {gal.name}。", LOG_BAD, None)]

    # 第 2 步：曲率逃逸
    victims = [u for u in g.units if _in_galaxy(g, u.q, u.r, gid)]
    ev += _curvature_escape(g, victims, gal.name)

    # 第 3 步：扣血
    gal.dead = True
    star.hp = 0
    star.ruined = True
    for t in g.tiles.values():
        if t.galaxy_id != gid or t.kind != "planet":
            continue
        t.ruined = True
        t.pop = 0
        t.buildings.clear()
        t.queue = None
        t.owner = None
    for u in victims:
        if u in g.units and not u.curvature:
            g.units.remove(u)
    ev.append(GameEvent.log(
        f"【星系毁灭】{gal.name} 化为尘埃，行星全部报废。", LOG_BAD, None))
    return ev


def _apply_foil(g: Game, q: int, r: int) -> list[GameEvent]:
    """二向箔：以 (q, r) 为心、半径 2 格全部压平。"""
    hit = [t for t in g.tiles.values() if dist(t.q, t.r, q, r) <= FOIL_RADIUS]
    if not hit:
        return []
    ev = [GameEvent.log(
        f"【二向箔】({q},{r}) 附近的 {len(hit)} 格被压成二维。", LOG_BAD, None)]

    victims = [u for u in g.units if dist(u.q, u.r, q, r) <= FOIL_RADIUS]
    ev += _curvature_escape(g, victims, f"({q},{r})")

    for t in hit:
        t.flattened = True
        t.pop = 0
        t.buildings.clear()
        t.queue = None
        if t.kind == "star":
            t.hp = 0
            t.ruined = True
            gal = g.galaxies[t.galaxy_id] if t.galaxy_id is not None else None
            if gal is not None:
                gal.dead = True
    for u in victims:
        if u in g.units and not u.curvature:
            g.units.remove(u)
    return ev


def _curvature_escape(g: Game, units: list[Unit], where: str) -> list[GameEvent]:
    """装了曲率引擎的船能跑掉：掉 30 血、休整 2 回合，但保住命。"""
    ev: list[GameEvent] = []
    for u in units:
        if not u.curvature or u in g.units and u.hp <= 0:
            continue
        u.hp = max(1, u.hp - ESCAPE_DAMAGE)
        u.recuperate = ESCAPE_RECUPERATE
        u.moves = 0
        ev.append(GameEvent.log(
            f"【曲率逃逸】{where} 打击到达时，一艘曲率飞船跳出了范围"
            f"（−{ESCAPE_DAMAGE} 血，休整 {ESCAPE_RECUPERATE} 回合）。",
            LOG_WARN, u.civ_id))
    return ev


def _in_galaxy(g: Game, q: int, r: int, gid: int) -> bool:
    t = g.tile(q, r)
    return t is not None and t.galaxy_id == gid


# ====================================================================== 碎片
def spawn_fractures(g: Game) -> list[GameEvent]:
    """在没人要的虚空中长出几片四维碎片。"""
    cands = [t for t in g.tiles.values()
             if t.kind == "void" and t.owner is None and not t.fracture]
    if not cands:
        return []

    picks = []
    pool = list(cands)
    for _ in range(min(FRACTURE_PER_WAVE, len(pool))):
        idx = g.rng.randint(0, len(pool) - 1) if g.rng is not None else 0
        picks.append(pool.pop(idx))

    for t in picks:
        t.fracture = True
        t.fracture_born = g.turn
        t.fracture_life = FRACTURE_LIFE
        t.fracture_used = False
    return [GameEvent.log(
        f"【四维碎片】宇宙里出现了 {len(picks)} 片碎片，派船去能捞到科研。",
        LOG_EVT, None)]


def process_fractures(g: Game) -> list[GameEvent]:
    """碎片老化消失；有船停在上面就顺走一次科研。"""
    ev: list[GameEvent] = []
    for t in g.tiles.values():
        if not t.fracture:
            continue

        if not t.fracture_used:
            for u in g.units:
                if u.q == t.q and u.r == t.r and not u.derelict:
                    civ = g.civ(u.civ_id)
                    if civ is not None:
                        civ.sci_bank += FRACTURE_SCI
                        t.fracture_used = True
                        if civ.is_player:
                            ev.append(GameEvent.log(
                                f"【四维碎片】捞到 {FRACTURE_SCI:.0f} 点科研。",
                                LOG_GOOD, civ.id))
                    break

        age = g.turn - t.fracture_born
        if t.fracture_used or age >= t.fracture_life:
            t.fracture = False
            t.fracture_used = False
            t.fracture_life = 0
    return ev


# ====================================================================== 随机事件
#: 每回合触发随机事件的概率。
EVENT_P = 0.06


def random_event(g: Game) -> list[GameEvent]:
    """每回合掷一次骰子。刻意只做"叙事 + 小扰动"，不改地图结构——
    否则 ``validate_world`` 会看到"某星系忽然少了两颗行星"这种硬伤。
    """
    if g.rng is None or g.rng.rand(0.0, 1.0) >= EVENT_P:
        return []

    roll = g.rng.randint(0, 2)
    if roll == 0:
        return _event_signal(g)
    if roll == 1:
        return _event_insight(g)
    return _event_storm(g)


def _event_signal(g: Game) -> list[GameEvent]:
    civ = g.player()
    return [GameEvent.log(
        "【随机事件】深空里传来一段重复的窄带信号，没有人能解读。", LOG_EVT,
        civ.id if civ else None)]


def _event_insight(g: Game) -> list[GameEvent]:
    civs = [c for c in g.civs if c.alive]
    if not civs:
        return []
    civ: Civ = civs[g.rng.randint(0, len(civs) - 1)] if g.rng else civs[0]
    civ.sci_bank += 8.0
    if not civ.is_player:
        return []
    return [GameEvent.log("【随机事件】一次意外观测带来了 8 点科研储备。",
                          LOG_GOOD, civ.id)]


def _event_storm(g: Game) -> list[GameEvent]:
    stars = [t for t in g.tiles.values() if t.kind == "star" and not t.ruined]
    if not stars:
        return []
    t: Tile = stars[g.rng.randint(0, len(stars) - 1)] if g.rng else stars[0]
    t.hp = max(50, t.hp - 5)
    gal = g.galaxies[t.galaxy_id] if t.galaxy_id is not None else None
    name = gal.name if gal is not None else "某颗恒星"
    return [GameEvent.log(f"【随机事件】{name} 爆发了一场太阳风暴。", LOG_WARN, None)]
