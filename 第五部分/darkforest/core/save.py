"""存档：``Game`` ⇄ JSON 文本（② 的内核）。

原版对应：HTML 第 1033–1066 行（``serializeGame``）和第 1159–1215 行（``restoreGame``）。

三条铁律（02 号文档"活儿 6"，一条都不能漏）
--------------------------------------------
1. **集合先排序再存。**
   ``set`` 是无序的，``{1,2,3}`` 和 ``{3,2,1}`` 内容一样但存出来顺序可能不同。
   排好序之后，"同一个状态存两次"文本才会一模一样，测试才比对得了。

2. **读档先给默认值，再让存档覆盖。**
   老存档一定缺字段（我们后来新加的）。所以 ``_xxx_from_dict`` 全是
   ``d.get("字段", 默认值)``，绝不 ``d["字段"]``，否则老存档一读就 KeyError。

3. **读档清理孤儿。**
   存进去的时候主人在，读出来主人可能已经被删了。孤儿的部队要丢掉或标成残骸，
   否则下一次回合结算会去 ``civ(u.civ_id).xxx`` 直接崩。

关于随机数（为什么只存种子）
----------------------------
存档里只存 ``seed``，读档时 ``Rng(seed)`` 重开一条序列。
好处是存档里的数字人能看懂、文件小；代价是"读档那一刻的随机数"不能无缝衔接
（原版更糟——它压根没种子，读档后每次结果都不同）。
真要做到逐次衔接，得存 ``random.getstate()`` 那 625 个内部整数，对初学者完全不可读，
所以这里刻意选了简单的那条路。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .events import LOG_EVT, EventKind, GameEvent
from .hex import Coord, iter_map_cells
from .rng import Rng
from .rules import MAP_SIZES
from .state import (
    Civ,
    Galaxy,
    Game,
    Income,
    MapConfig,
    MpState,
    QueueItem,
    Tile,
    Unit,
)

#: 存档格式版本。改了字段含义就 +1，读老存档会给出人话错误而不是崩栈。
SAVE_VERSION = 1


# ====================================================================== 对外
def to_json(g: Game) -> dict[str, Any]:
    """``Game`` → 可以直接 ``json.dumps`` 的普通字典。"""
    return {
        "v": SAVE_VERSION,
        # ---- 局信息 ----
        "turn": g.turn,
        "over": g.over,
        "won": g.won,
        "winner": g.winner,
        "arks_launched": g.arks_launched,
        "ark_civs": {str(k): v for k, v in sorted(g.ark_civs.items())},
        "size_key": g.size_key,
        "map_r": g.map_r,
        "ai_strength": g.ai_strength,
        "doom": g.doom,
        "pace": g.pace,
        "player_immune": g.player_immune,
        "colonized": g.colonized,
        "next_uid": g.next_uid,
        "seed": g.seed,
        "cfg": _cfg_to_dict(g.cfg),
        "unit_nums": dict(sorted(g.unit_nums.items())),
        # ---- 内容 ----
        "galaxies": [_galaxy_to_dict(x) for x in g.galaxies],
        # 只存"不是出厂设置"的格子：空地占绝大多数，全存进去文件会大一倍
        "tiles": [_tile_to_dict(t) for t in sorted(g.tiles.values(), key=_tile_sort_key)
                  if not _is_pristine_void(t)],
        "civs": [_civ_to_dict(c) for c in g.civs],
        "units": [_unit_to_dict(u) for u in sorted(g.units, key=lambda u: u.id)],
        "strikes": [dict(s) for s in g.strikes],
        # ---- 集合（已排序）----
        "explored": _coords_to_json(g.explored),
        "visible": _coords_to_json(g.visible),
        "met": sorted(g.met),
        "known_gal": sorted(g.known_gal),
        "revealed": _coords_to_json(g.revealed),
        # ---- 日志 ----
        "logs": [_event_to_json(e) for e in g.logs],
        "plogs": {str(k): [_event_to_json(e) for e in v]
                  for k, v in sorted(g.plogs.items())},
        "mp": _mp_to_dict(g.mp),
    }


def from_json(d: dict[str, Any]) -> Game:
    """普通字典 → ``Game``。字典通常来自 ``json.loads``。

    读档顺序很重要：**先建空地图，再覆盖存档里的格子**。
    反过来（只建存档里有的格子）会让地图破洞，单位走出去就掉进虚空。
    """
    version = d.get("v")
    if version is None:
        raise ValueError("这不像本游戏的存档：缺少版本号字段 v")
    if version != SAVE_VERSION:
        raise ValueError(f"存档版本不兼容：需要 v{SAVE_VERSION}，该文件是 v{version}")

    g = Game()
    g.map_r = int(d.get("map_r", 20))
    g.size_key = str(d.get("size_key", "medium"))
    g.ai_strength = str(d.get("ai_strength", "normal"))
    g.doom = bool(d.get("doom", False))
    g.pace = float(d.get("pace", 1.0))
    g.turn = int(d.get("turn", 1))
    g.over = bool(d.get("over", False))
    g.won = bool(d.get("won", False))
    g.winner = int(d["winner"]) if d.get("winner") is not None else None
    g.arks_launched = int(d.get("arks_launched", 0))
    g.ark_civs = {int(k): int(v) for k, v in (d.get("ark_civs") or {}).items()}
    g.player_immune = bool(d.get("player_immune", False))
    g.colonized = int(d.get("colonized", 0))
    g.next_uid = int(d.get("next_uid", 1))
    g.seed = int(d.get("seed", 0))
    g.rng = Rng(g.seed)
    g.cfg = _cfg_from_dict(d.get("cfg"), g.size_key)
    g.unit_nums = {str(k): int(v) for k, v in (d.get("unit_nums") or {}).items()}

    # ---- 地图：先铺满虚空，再贴存档里的格子 ----
    for q, r in iter_map_cells(g.map_r):
        g.tiles[(q, r)] = Tile(q=q, r=r)
    for row in d.get("tiles") or []:
        tile = _tile_from_dict(row)
        g.tiles[(tile.q, tile.r)] = tile

    # ---- 星系 / 文明 / 单位 ----
    g.galaxies = [_galaxy_from_dict(x) for x in (d.get("galaxies") or [])]
    g.civs = [_civ_from_dict(x) for x in (d.get("civs") or [])]
    if g.arks_launched and not g.ark_civs and g.player() is not None:
        g.ark_civs = {g.player().id: g.arks_launched}
    g.units = [_unit_from_dict(x) for x in (d.get("units") or [])]
    g.strikes = [dict(s) for s in (d.get("strikes") or [])]

    # ---- 集合 ----
    g.explored = _coords_from_json(d.get("explored"))
    g.visible = _coords_from_json(d.get("visible"))
    g.revealed = _coords_from_json(d.get("revealed"))
    g.met = {int(x) for x in (d.get("met") or [])}
    g.known_gal = {int(x) for x in (d.get("known_gal") or [])}

    # ---- 日志 ----
    g.logs = [_event_from_json(x) for x in (d.get("logs") or [])]
    g.plogs = {int(k): [_event_from_json(x) for x in v]
               for k, v in (d.get("plogs") or {}).items()}
    g.mp = _mp_from_dict(d.get("mp"))

    # ---- 铁律 3：清理孤儿 ----
    g.units = _drop_orphan_units(g)

    # ---- 兜底：编号必须领先于所有单位，否则下一支新部队会撞号 ----
    if g.units:
        g.next_uid = max(g.next_uid, max(u.id for u in g.units) + 1)
    return g


def dumps(g: Game) -> str:
    """``Game`` → JSON 文本。

    ``sort_keys=True`` 让"键的顺序"也固定下来——否则同一个状态两次导出
    可能因为字典顺序不同而文本不同，往返测试就没法做了。
    """
    return json.dumps(to_json(g), ensure_ascii=False, sort_keys=True, indent=2)


def loads(text: str) -> Game:
    """JSON 文本 → ``Game``。"""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"存档不是合法的 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("存档顶层应该是一个 JSON 对象（{...}）")
    return from_json(data)


def save_file(g: Game, path: str | Path) -> Path:
    """存档写到文件。

    先写 ``.tmp`` 再 ``replace``：写到一半断电时，旧存档还是完整的
    （直接覆盖原文件会留下半截 JSON，读都读不回来）。
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(dumps(g), encoding="utf-8")
    tmp.replace(target)
    return target


def load_file(path: str | Path) -> Game:
    """从文件读存档。"""
    return loads(Path(path).read_text(encoding="utf-8"))


# ====================================================================== 内部：工具
def _tile_sort_key(t: Tile) -> tuple[int, int]:
    return (t.q, t.r)


def _is_pristine_void(t: Tile) -> bool:
    """这个格子是不是"什么都没发生过的空地"。

    是的话就不用存——读档时会重新铺一遍虚空。
    判断标准：类型是 void，而且没有任何一件"有人动过"的痕迹。
    """
    if t.kind != "void":
        return False
    return not (t.owner is not None or t.pop or t.buildings or t.queue
                or t.prog or t.paid or t.rushed or t.fracture or t.ruined
                or t.flattened or t.galaxy_id is not None
                or t.hp != 100 or t.activity is not None)


def _coords_to_json(items: Any) -> list[list[int]]:
    """坐标集合 → 排好序的 ``[[q, r], ...]``。"""
    return [[q, r] for q, r in sorted(items)]


def _coords_from_json(rows: Any) -> set[Coord]:
    """``[[q, r], ...]`` → 坐标集合。"""
    return {(int(row[0]), int(row[1])) for row in (rows or [])}


def _drop_orphan_units(g: Game) -> list[Unit]:
    """丢掉主人已经不存在的单位；主人灭亡的标成"无主残骸"。"""
    kept: list[Unit] = []
    for u in g.units:
        civ = g.civ(u.civ_id)
        if civ is None:
            continue                      # 孤儿：直接丢，否则回合结算会崩
        if not civ.alive:
            u.derelict = True             # 残骸：留着当路障，但不再归任何人指挥
            u.moves = 0
            u.goto = None
        kept.append(u)
    return kept


# ====================================================================== 内部：各张表
def _income_to_dict(income: Income) -> dict[str, Any]:
    return {"prod": income.prod, "sci": income.sci,
            "cul": income.cul, "pop": income.pop}


def _income_from_dict(d: Any) -> Income:
    if not isinstance(d, dict):
        return Income()
    return Income(prod=float(d.get("prod", 0.0)),
                  sci=float(d.get("sci", 0.0)),
                  cul=float(d.get("cul", 0.0)),
                  pop=int(d.get("pop", 0)))


def _queue_to_dict(q: QueueItem | None) -> dict[str, Any] | None:
    if q is None:
        return None
    return {"kind": q.kind, "key": q.key, "curvature": q.curvature}


def _queue_from_dict(d: Any) -> QueueItem | None:
    if not isinstance(d, dict) or not d.get("key"):
        return None
    return QueueItem(kind=str(d.get("kind", "building")),
                     key=str(d["key"]),
                     curvature=bool(d.get("curvature", False)))


def _cfg_to_dict(cfg: MapConfig | None) -> dict[str, Any] | None:
    if cfg is None:
        return None
    return {"label": cfg.label, "gal": cfg.gal, "map_r": cfg.map_r,
            "min_d": cfg.min_d, "civs": cfg.civs, "zoom": cfg.zoom}


def _cfg_from_dict(d: Any, size_key: str) -> MapConfig | None:
    if not isinstance(d, dict):
        return MAP_SIZES.get(size_key)      # 老存档没存 cfg，按档位表兜一个
    base = MAP_SIZES.get(size_key)
    return MapConfig(
        label=str(d.get("label", base.label if base else "")),
        gal=int(d.get("gal", base.gal if base else 0)),
        map_r=int(d.get("map_r", base.map_r if base else 20)),
        min_d=int(d.get("min_d", base.min_d if base else 10)),
        civs=int(d.get("civs", base.civs if base else 1)),
        zoom=float(d.get("zoom", base.zoom if base else 0.42)),
    )


def _galaxy_to_dict(gal: Galaxy) -> dict[str, Any]:
    return {"id": gal.id, "name": gal.name, "q": gal.q, "r": gal.r, "dead": gal.dead}


def _galaxy_from_dict(d: dict[str, Any]) -> Galaxy:
    return Galaxy(id=int(d.get("id", 0)), name=str(d.get("name", "")),
                  q=int(d.get("q", 0)), r=int(d.get("r", 0)),
                  dead=bool(d.get("dead", False)))


def _tile_to_dict(t: Tile) -> dict[str, Any]:
    """一个格子 → 字典。

    **加字段时这里和 ``_tile_from_dict`` 都要加一行**，否则存档会悄悄丢字段
    （不报错，读出来是默认值——最难查的那种 bug）。
    """
    return {
        "q": t.q, "r": t.r, "kind": t.kind, "galaxy_id": t.galaxy_id,
        "owner": t.owner, "pop": t.pop, "buildings": list(t.buildings),
        "queue": _queue_to_dict(t.queue), "hp": t.hp,
        "planet_type": t.planet_type, "star_type": t.star_type,
        "ruined": t.ruined, "p_idx": t.p_idx, "activity": t.activity,
        "fracture": t.fracture, "fracture_born": t.fracture_born,
        "fracture_life": t.fracture_life, "fracture_used": t.fracture_used,
        "prog": dict(t.prog), "paid": dict(t.paid), "rushed": dict(t.rushed),
        "flattened": t.flattened,
    }


def _tile_from_dict(d: dict[str, Any]) -> Tile:
    t = Tile(q=int(d["q"]), r=int(d["r"]))
    t.kind = str(d.get("kind", "void"))
    t.galaxy_id = d.get("galaxy_id")
    t.owner = d.get("owner")
    t.pop = int(d.get("pop", 0))
    t.buildings = [str(x) for x in (d.get("buildings") or [])]
    t.queue = _queue_from_dict(d.get("queue"))
    t.hp = int(d.get("hp", 100))
    t.planet_type = d.get("planet_type")
    t.star_type = d.get("star_type")
    t.ruined = bool(d.get("ruined", False))
    t.p_idx = int(d.get("p_idx", 0))
    t.activity = d.get("activity")
    t.fracture = bool(d.get("fracture", False))
    t.fracture_born = int(d.get("fracture_born", 0))
    t.fracture_life = int(d.get("fracture_life", 0))
    t.fracture_used = bool(d.get("fracture_used", False))
    t.prog = {str(k): int(v) for k, v in (d.get("prog") or {}).items()}
    t.paid = {str(k): bool(v) for k, v in (d.get("paid") or {}).items()}
    t.rushed = {str(k): bool(v) for k, v in (d.get("rushed") or {}).items()}
    t.flattened = bool(d.get("flattened", False))
    return t


def _civ_to_dict(c: Civ) -> dict[str, Any]:
    """一个文明 → 字典。加字段时两处都要改（见 ``_tile_to_dict`` 的提醒）。"""
    return {
        "id": c.id, "name": c.name, "color": c.color,
        "is_player": c.is_player, "alive": c.alive,
        "aggression": c.aggression, "tech_rate": c.tech_rate,
        "trait": c.trait, "home_gal": c.home_gal,
        "energy": c.energy, "sci": c.sci, "cul": c.cul,
        "energy_rate": c.energy_rate, "income": _income_to_dict(c.income),
        "researched": sorted(c.researched), "researching": c.researching,
        "tech_prog": dict(c.tech_prog), "sci_bank": c.sci_bank,
        "civic": c.civic, "civ_prog": dict(c.civ_prog), "cul_bank": c.cul_bank,
        "civics_done": sorted(c.civics_done), "policies": dict(c.policies),
        "deterrence": c.deterrence, "deter_turns": c.deter_turns,
        "war_with": sorted(c.war_with), "wars": dict(c.wars),
        "ceasefire": dict(c.ceasefire), "rel_p": c.rel_p,
        "peace_asked": c.peace_asked, "hunt_boost": c.hunt_boost,
        "eureka_fired": sorted(c.eureka_fired),
        "eureka_pending": sorted(c.eureka_pending),
        "human": c.human, "ai_managed": c.ai_managed,
        "sci_conv_logged": c.sci_conv_logged, "cul_conv_logged": c.cul_conv_logged,
    }


def _civ_from_dict(d: dict[str, Any]) -> Civ:
    c = Civ(id=int(d.get("id", 0)), name=str(d.get("name", "")))
    c.color = str(d.get("color", "#4dd0e1"))
    c.is_player = bool(d.get("is_player", False))
    c.alive = bool(d.get("alive", True))
    c.aggression = float(d.get("aggression", 0.5))
    c.tech_rate = float(d.get("tech_rate", 1.0))
    c.trait = str(d.get("trait", ""))
    c.home_gal = int(d.get("home_gal", 0))
    c.energy = float(d.get("energy", 120.0))
    c.sci = float(d.get("sci", 0.0))
    c.cul = float(d.get("cul", 0.0))
    c.energy_rate = float(d.get("energy_rate", 1.0))
    c.income = _income_from_dict(d.get("income"))
    c.researched = {str(x) for x in (d.get("researched") or [])}
    c.researching = d.get("researching")
    c.tech_prog = {str(k): float(v) for k, v in (d.get("tech_prog") or {}).items()}
    c.sci_bank = float(d.get("sci_bank", 0.0))
    c.civic = d.get("civic")
    c.civ_prog = {str(k): float(v) for k, v in (d.get("civ_prog") or {}).items()}
    c.cul_bank = float(d.get("cul_bank", 0.0))
    c.civics_done = {str(x) for x in (d.get("civics_done") or [])}
    policies = {str(k): (None if v is None else str(v))
                for k, v in (d.get("policies") or {}).items()}
    c.policies = {"eco": policies.get("eco"), "mil": policies.get("mil"),
                  "sci": policies.get("sci")}
    c.deterrence = float(d.get("deterrence", 0.0))
    c.deter_turns = int(d.get("deter_turns", 0))
    c.war_with = {int(x) for x in (d.get("war_with") or [])}
    c.wars = {str(k): int(v) for k, v in (d.get("wars") or {}).items()}
    c.ceasefire = {str(k): int(v) for k, v in (d.get("ceasefire") or {}).items()}
    c.rel_p = float(d.get("rel_p", 0.0))
    c.peace_asked = int(d.get("peace_asked", 0))
    c.hunt_boost = float(d.get("hunt_boost", 0.0))
    c.eureka_fired = {str(x) for x in (d.get("eureka_fired") or [])}
    c.eureka_pending = {str(x) for x in (d.get("eureka_pending") or [])}
    c.human = bool(d.get("human", False))
    c.ai_managed = bool(d.get("ai_managed", False))
    c.sci_conv_logged = bool(d.get("sci_conv_logged", False))
    c.cul_conv_logged = bool(d.get("cul_conv_logged", False))
    return c


def _unit_to_dict(u: Unit) -> dict[str, Any]:
    return {
        "id": u.id, "civ_id": u.civ_id, "type": u.type, "q": u.q, "r": u.r,
        "hp": u.hp, "moves": u.moves, "num": u.num,
        "goto": None if u.goto is None else [u.goto[0], u.goto[1]],
        "fortified": u.fortified, "sleeping": u.sleeping,
        "curvature": u.curvature, "refit_turns": u.refit_turns,
        "recuperate": u.recuperate, "derelict": u.derelict,
        "fracture_power": u.fracture_power,
    }


def _unit_from_dict(d: dict[str, Any]) -> Unit:
    dest = d.get("goto")
    u = Unit(
        id=int(d.get("id", 0)),
        civ_id=int(d.get("civ_id", 0)),
        type=str(d.get("type", "probe")),
        q=int(d.get("q", 0)),
        r=int(d.get("r", 0)),
    )
    u.hp = int(d.get("hp", 100))
    u.moves = int(d.get("moves", 0))
    u.num = int(d.get("num", 1))
    u.goto = (int(dest[0]), int(dest[1])) if dest else None
    u.fortified = bool(d.get("fortified", False))
    u.sleeping = bool(d.get("sleeping", False))
    u.curvature = bool(d.get("curvature", False))
    u.refit_turns = int(d.get("refit_turns", 0))
    u.recuperate = int(d.get("recuperate", 0))
    u.derelict = bool(d.get("derelict", False))
    u.fracture_power = bool(d.get("fracture_power", False))
    return u


def _mp_to_dict(mp: MpState | None) -> dict[str, Any] | None:
    if mp is None:
        return None
    return {
        "on": mp.on, "host": mp.host, "me": mp.me, "room": mp.room,
        "players": [dict(p) for p in mp.players],
        "alive": {str(k): bool(v) for k, v in sorted(mp.alive.items())},
        "ready": {str(k): bool(v) for k, v in sorted(mp.ready.items())},
        "host_offline": mp.host_offline,
    }


def _mp_from_dict(d: Any) -> MpState | None:
    if not isinstance(d, dict):
        return None
    mp = MpState()
    mp.on = bool(d.get("on", False))
    mp.host = bool(d.get("host", False))
    mp.me = int(d.get("me", -1))
    mp.room = str(d.get("room", ""))
    mp.players = [dict(x) for x in (d.get("players") or [])]
    mp.alive = {int(k): bool(v) for k, v in (d.get("alive") or {}).items()}
    mp.ready = {int(k): bool(v) for k, v in (d.get("ready") or {}).items()}
    mp.host_offline = bool(d.get("host_offline", False))
    return mp


def _event_to_json(ev: Any) -> dict[str, Any]:
    """日志项 → 字典。

    ``g.logs`` 允许放 ``GameEvent`` 也允许放纯字符串（原版两种都有），
    所以这里分开处理；读回来时按有没有 ``kind`` 字段决定还原成哪一种。
    """
    if isinstance(ev, GameEvent):
        return {"kind": str(ev.kind), "text": ev.text, "cls": ev.cls,
                "civ_id": ev.civ_id, "payload": dict(ev.payload)}
    if isinstance(ev, str):
        return {"text": ev}
    return {"text": str(ev)}


def _event_from_json(d: Any) -> Any:
    if not isinstance(d, dict):
        return str(d)
    if "kind" not in d:
        return str(d.get("text", ""))
    try:
        kind = EventKind(str(d["kind"]))
    except ValueError:
        kind = EventKind.LOG
    return GameEvent(kind=kind, text=str(d.get("text", "")),
                     cls=str(d.get("cls", LOG_EVT)),
                     civ_id=d.get("civ_id"),
                     payload=dict(d.get("payload") or {}))
