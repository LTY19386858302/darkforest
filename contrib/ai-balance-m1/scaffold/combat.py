# SCAFFOLD(④) —— 临时内核，仅用于验收 ai/simple_ai.py 与 tools/balance.py。
# 真实的 ②③ 实现落地后，本文件可整文件覆盖，不影响 ai/ 与 tools/。
# 若你负责 ②③：请把这行注释当作"未评审代码"的提示，按你的实现替换即可。
"""战斗层：战力、单位对拼、攻占地块。

数值口径
--------
``power = combat × (0.3 + 0.7 × hp/100)`` —— 由 api.py 的注释冻结，
不要再发明第二个公式。血量影响很大（满血是 1.0 倍，残血掉到 0.3 倍），
这条设计是为了让"打完一波要修整"成为真实的战术考虑。

随机只走 ``g.rng``：balance.py 靠固定种子做对照，不能用全局 random。
"""

from __future__ import annotations

from .events import GameEvent, LOG_BAD, LOG_GOOD, LOG_WARN
from .hex import dist
from .rules import UNIT_TYPES
from .state import Game, Tile, Unit

_CONST = {
    "dmg_base": 22.0,        # 基础伤害
    "dmg_scale": 68.0,       # 按战力比缩放的部分
    "variance": 0.18,        # ±18% 浮动
    "tile_hp": 100,
    "kill_ratio": 0.35,      # 攻方损失 = 守方损失 × 这个系数
}


def power(u: Unit) -> float:
    """单位战力。"""
    ut = UNIT_TYPES.get(u.type)
    base = float(ut.combat) if ut else 1.0
    return base * (0.3 + 0.7 * max(0, u.hp) / 100.0)


def tile_defense(t: Tile) -> float:
    """地块防御力：人口 + 建筑。没有人口的行星基本是空的。"""
    if t.kind != "planet":
        return 5.0
    return 8.0 + t.pop * 4.0 + len(t.buildings) * 6.0


def attack_unit(g: Game, a: Unit, d: Unit) -> list[GameEvent]:
    """单位对拼。只有相邻（含同格）才能打。"""
    events: list[GameEvent] = []
    if dist(a.q, a.r, d.q, d.r) > 1:
        return events

    ap, dp = power(a), power(d)
    total = max(1e-6, ap + dp)
    ratio = ap / total

    dmg_to_d = (_CONST["dmg_base"] + _CONST["dmg_scale"] * ratio) * g.rng.rand(1 - _CONST["variance"], 1 + _CONST["variance"])
    dmg_to_a = (_CONST["dmg_base"] + _CONST["dmg_scale"] * (1 - ratio)) * _CONST["kill_ratio"] * g.rng.rand(1 - _CONST["variance"], 1 + _CONST["variance"])

    d.hp -= int(round(dmg_to_d))
    a.hp -= int(round(dmg_to_a))

    if d.hp <= 0:
        _kill(g, d)
        events.append(GameEvent.log(f"{_name(g, a)} 击毁了 {_name(g, d)}", LOG_GOOD, a.civ_id))
    if a.hp <= 0:
        _kill(g, a)
        events.append(GameEvent.log(f"{_name(g, a)} 在交战中阵亡", LOG_BAD, a.civ_id))
    return events


def attack_tile(g: Game, u: Unit, t: Tile) -> list[GameEvent]:
    """攻击地块：先掉血量，归零才能占领。"""
    events: list[GameEvent] = []
    if t.kind != "planet" or t.owner == u.civ_id:
        return events
    if dist(u.q, u.r, t.q, t.r) > 1:
        return events

    # 攻坚伤害：战力 × 4 左右，防御只抵消一半——否则单舰打不动有人口的行星
    dmg = power(u) * g.rng.rand(1.6, 2.4) * 2.0 - tile_defense(t) * 0.5
    dmg = max(4.0, dmg)
    t.hp = max(0, t.hp - int(round(dmg)))

    if t.hp <= 0:
        events.extend(capture_tile(g, u.civ_id, t))
    else:
        events.append(GameEvent.log(
            f"{_name(g, u)} 削弱了 ({t.q},{t.r}) 的防御，剩余 {t.hp}",
            LOG_WARN, u.civ_id))
    return events


def capture_tile(g: Game, civ_id: int, t: Tile) -> list[GameEvent]:
    """占领：人口减半，防御重置。"""
    old = t.owner
    t.owner = civ_id
    t.pop = max(1, t.pop // 2)
    t.hp = _CONST["tile_hp"]
    t.queue = None
    t.prog.clear()

    civ = g.civ(civ_id)
    if civ is None:
        return []
    text = f"{civ.name} 占领了 ({t.q},{t.r})"
    if old is not None:
        loser = g.civ(old)
        if loser:
            text += f"，原属 {loser.name}"
    return [GameEvent.log(text, LOG_GOOD, civ_id)]


def _kill(g: Game, u: Unit) -> None:
    if u in g.units:
        g.units.remove(u)


def _name(g: Game, u: Unit) -> str:
    civ = g.civ(u.civ_id)
    ut = UNIT_TYPES.get(u.type)
    who = civ.name if civ else f"文明{u.civ_id}"
    what = ut.name if ut else u.type
    return f"{who}的{what}"
