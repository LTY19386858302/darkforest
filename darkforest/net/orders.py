"""房主对远端玩家指令的白名单校验与执行。"""

from __future__ import annotations

from typing import Any

from ..core import api
from ..core.events import GameEvent
from ..core.hex import dist
from ..core.state import Game, Unit


def apply_order(g: Game, slot: int, order: dict[str, Any]) -> list[GameEvent]:
    civ = g.civ(slot)
    if civ is None or not civ.alive or not civ.human or civ.ai_managed:
        raise ValueError("这个座位当前不能接受指令")
    if not isinstance(order, dict):
        raise ValueError("指令必须是对象")
    action = str(order.get("action", ""))

    if action == "build":
        tile = _tile(g, order.get("tile"))
        if tile.owner != slot:
            raise ValueError("不能指挥其他文明的地块")
        return api.build_with(g, tile, str(order.get("kind", "")), str(order.get("key", "")))
    if action in ("move", "colonize", "fortify", "launch_ark", "dualvector"):
        unit = _unit(g, order.get("unit"), slot)
        if action == "move":
            q, r = _coord(order.get("tile"))
            return api.move_unit_to(g, unit, q, r)
        if action == "colonize":
            return api.colonize(g, unit)
        if action == "fortify":
            return api.fortify_unit(g, unit)
        if action == "launch_ark":
            return api.launch_ark(g, unit)
        return api.use_dualvector(g, unit)
    if action == "lightbullet":
        unit = _unit(g, order.get("unit"), slot)
        return api.use_lightbullet(g, unit, int(order.get("galaxy", -1)))
    if action in ("attack_unit", "attack_tile"):
        attacker = _unit(g, order.get("unit"), slot)
        if action == "attack_unit":
            target = next((u for u in g.units if u.id == int(order.get("target", -1))), None)
            if target is None:
                raise ValueError("攻击目标不存在")
            if dist(attacker.q, attacker.r, target.q, target.r) > 1:
                raise ValueError("只能攻击相邻目标")
            return api.attack_unit(g, attacker, target)
        tile = _tile(g, order.get("tile"))
        if dist(attacker.q, attacker.r, tile.q, tile.r) > 1:
            raise ValueError("只能攻击相邻目标")
        return api.attack_tile(g, attacker, tile)
    if action in ("research", "civic", "policy"):
        key = str(order.get("key", ""))
        if action == "research":
            return api.choose_research(g, civ, key)
        if action == "civic":
            return api.choose_civic(g, civ, key)
        return api.adopt_policy(g, civ, key)
    if action in ("war", "peace", "gift"):
        other = g.civ(int(order.get("civ", -1)))
        if other is None:
            raise ValueError("外交对象不存在")
        if action == "war":
            return api.declare_war(g, civ, other)
        if action == "peace":
            return api.make_peace(g, civ, other)
        return api.send_gift(g, civ, other)
    raise ValueError(f"未知指令：{action}")


def _unit(g: Game, value: Any, slot: int) -> Unit:
    unit = next((u for u in g.units if u.id == int(value)), None)
    if unit is None or unit.civ_id != slot or unit.derelict:
        raise ValueError("不能指挥这支部队")
    return unit


def _coord(value: Any) -> tuple[int, int]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError("坐标格式不正确")
    return int(value[0]), int(value[1])


def _tile(g: Game, value: Any):
    coord = _coord(value)
    tile = g.tile(*coord)
    if tile is None:
        raise ValueError("目标格子不存在")
    return tile
