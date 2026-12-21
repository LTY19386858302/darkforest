"""规则层唯一门面（facade）。

**除 ``core`` 内部，任何人只许从这里 import。** UI、AI、net、server 都不直接
摸 ``economy`` / ``combat`` 这些实现模块——这样 ③ 重写内部实现时不会波及其他人的代码。

③ 落地后这里的形态（第一批签名是 ② 的，其余是 ③ 的）::

    from .economy import civ_income as _civ_income
    def civ_income(g, c): return _civ_income(g, c)

转发一律写成"函数内 import"，好处是 import 图保持扁平：
谁也不用为了拿一个 ``power()`` 而把整条经济链拉起来。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .events import GameEvent
from .hex import Coord
from .state import Civ, Game, Income, Tile, Unit

__all__ = [
    # ② 内核
    "start_game", "next_turn", "to_json", "from_json", "validate_world",
    # ③ 规则
    "civ_income", "process_civ_turn", "build_turns", "begin_build", "build_with",
    "complete_build", "reach_map", "move_unit_to", "colonize", "power",
    "attack_unit", "attack_tile", "tile_defense", "capture_tile",
    "declare_war", "make_peace", "attitude_of", "attitude_between",
    "do_broadcast", "process_strikes", "compute_fog",
    "check_elimination", "check_victory", "victory_progress",
    "spawn_fractures", "process_fractures", "random_event", "auto_goto",
    "buildable", "queue_info", "can_colonize", "choose_research", "choose_civic",
    "adopt_policy", "unlocked_policies", "policy_info", "fortify_unit", "launch_ark",
    "use_lightbullet", "use_dualvector", "send_gift", "tile_label", "mood_text",
    # ④ AI
    "ai_turn", "steward_turn",
    # ⑥ 联机
    "snapshot_for",
]

_HINT = "第 0 周契约占位。实现后请把 raise 换成对真实模块的转发（见 docs/01 第 6 节）。"


def _todo(owner: str, module: str) -> NotImplementedError:
    return NotImplementedError(f"[{owner}] 尚未实现：{module}。{_HINT}")


# ============================================================ ② 内核
# ② 已经交付：这里不再是占位，而是往 core/worldgen.py、core/turn.py、
# core/save.py 转发一行。调用方（UI / AI / 测试）的代码一行都不用改。
def start_game(size_key: str = "medium", ai_strength: str = "normal",
               pace: str = "normal", *, seed: int = 0) -> Game:
    """生成一局新游戏。owner: ② / core.worldgen.py"""
    from .worldgen import start_game as _start_game

    return _start_game(size_key, ai_strength, pace, seed=seed)


def next_turn(g: Game, *, player_id: int = 0,
              autosave_dir: str | Path | None = None) -> list[GameEvent]:
    """推进一个回合，返回期间产生的事件。owner: ② / core/turn.py"""
    from .turn import next_turn as _next_turn

    return _next_turn(g, player_id=player_id, autosave_dir=autosave_dir)


def to_json(g: Game) -> dict[str, Any]:
    """序列化。owner: ② / core/save.to_json"""
    from .save import to_json as _to_json

    return _to_json(g)


def from_json(d: dict[str, Any]) -> Game:
    """反序列化。owner: ② / core/save.from_json"""
    from .save import from_json as _from_json

    return _from_json(d)


def validate_world(g: Game) -> list[str]:
    """世界合法性自检，返回问题列表（空 = 合法）。owner: ②"""
    from .worldgen import validate_world as _validate_world

    return _validate_world(g)


# ============================================================ ③ 规则
# ③ 已交付：26 个函数全部转发到 core/ 下的实现模块。
# 每个模块只管自己那一摊，谁想重写内部实现，改模块即可，调用方零改动。
def civ_income(g: Game, c: Civ) -> Income:
    """某文明的每回合产出（纯函数，不改状态）。owner: ③ / core/economy.py"""
    from .economy import civ_income as _f

    return _f(g, c)


def process_civ_turn(g: Game, c: Civ) -> list[GameEvent]:
    """单文明结算：产出、维护费、科研、建造、人口。owner: ③ / core/economy.py"""
    from .economy import process_civ_turn as _f

    return _f(g, c)


def build_turns(g: Game, t: Tile, kind: str, base: int, key: str) -> int:
    """建造所需回合数（含船坞/快速/曲率修正）。owner: ③ / core/build.py"""
    from .build import build_turns as _f

    return _f(g, t, kind, base, key)


def begin_build(g: Game, t: Tile, kind: str, key: str) -> list[GameEvent]:
    """开始建造（普通速度）。owner: ③ / core/build.py"""
    from .build import begin_build as _f

    return _f(g, t, kind, key)


def build_with(g: Game, t: Tile, kind: str, key: str,
               rush: bool = False, curv: bool = False) -> list[GameEvent]:
    """开始建造（可快速/可曲率）。owner: ③ / core/build.py"""
    from .build import build_with as _f

    return _f(g, t, kind, key, rush=rush, curv=curv)


def complete_build(g: Game, t: Tile) -> list[GameEvent]:
    """结算一个已完工的建造项。owner: ③ / core/build.py"""
    from .build import complete_build as _f

    return _f(g, t)


def reach_map(g: Game, u: Unit) -> set[Coord]:
    """本单位本回合可达的格子集合。owner: ③ / core/units.py"""
    from .units import reach_map as _f

    return _f(g, u)


def move_unit_to(g: Game, u: Unit, q: int, r: int) -> list[GameEvent]:
    """移动单位。owner: ③ / core/units.py"""
    from .units import move_unit_to as _f

    return _f(g, u, q, r)


def colonize(g: Game, u: Unit) -> list[GameEvent]:
    """殖民。owner: ③ / core/units.py"""
    from .units import colonize as _f

    return _f(g, u)


def power(u: Unit) -> float:
    """单位战力 = combat * (0.3 + 0.7 * hp/100)。owner: ③ / core/combat.py"""
    from .combat import power as _f

    return _f(u)


def attack_unit(g: Game, a: Unit, d: Unit) -> list[GameEvent]:
    """单位对拼（双方同时掉血）。owner: ③ / core/combat.py"""
    from .combat import attack_unit as _f

    return _f(g, a, d)


def attack_tile(g: Game, u: Unit, t: Tile) -> list[GameEvent]:
    """攻击地块。owner: ③ / core/combat.py"""
    from .combat import attack_tile as _f

    return _f(g, u, t)


def tile_defense(g: Game, t: Tile) -> float:
    """地块防御力。owner: ③ / core/combat.py"""
    from .combat import tile_defense as _f

    return _f(g, t)


def capture_tile(g: Game, civ_id: int, t: Tile) -> list[GameEvent]:
    """占领地块。owner: ③ / core/combat.py"""
    from .combat import capture_tile as _f

    return _f(g, civ_id, t)


def declare_war(g: Game, a: Civ, b: Civ) -> list[GameEvent]:
    """宣战。owner: ③ / core/diplo.py"""
    from .diplo import declare_war as _f

    return _f(g, a, b)


def make_peace(g: Game, a: Civ, b: Civ) -> list[GameEvent]:
    """议和。owner: ③ / core/diplo.py"""
    from .diplo import make_peace as _f

    return _f(g, a, b)


def attitude_of(g: Game, c: Civ) -> float:
    """AI 对玩家的态度值（负数 = 想打你）。owner: ③ / core/diplo.py"""
    from .diplo import attitude_of as _f

    return _f(g, c)


def do_broadcast(g: Game, src_gid: int, tgt_gid: int) -> list[GameEvent]:
    """引力波广播。owner: ③ / core/darkforest.py"""
    from .darkforest import do_broadcast as _f

    return _f(g, src_gid, tgt_gid)


def process_strikes(g: Game) -> list[GameEvent]:
    """结算待处理的黑暗森林打击。owner: ③ / core/darkforest.py"""
    from .darkforest import process_strikes as _f

    return _f(g)


def compute_fog(g: Game, civ_id: int = 0) -> None:
    """重算视野（写 g.visible / g.explored）。owner: ③ / core/fog.py"""
    from .fog import compute_fog as _f

    _f(g, civ_id)


def check_elimination(g: Game) -> list[GameEvent]:
    """灭亡判定。owner: ③ / core/victory.py"""
    from .victory import check_elimination as _f

    return _f(g)


def check_victory(g: Game, player_id: int = 0) -> list[GameEvent]:
    """胜负判定。owner: ③ / core/victory.py"""
    from .victory import check_victory as _f

    return _f(g, player_id)


# ---- 下面 4 个是 ② 做回合流程时发现契约漏掉的，由 ② 补进契约 ----
# 原版 nextTurn 里会调 spawnFractures / processFractures / randomEvent / autoGoto，
# 但第 0 周的 30 个函数表里没有它们。补在这里，③ 按原版同名函数实现即可。
def spawn_fractures(g: Game) -> list[GameEvent]:
    """宇宙里长出一批新的四维碎片。owner: ③ / core/darkforest.py"""
    from .darkforest import spawn_fractures as _f

    return _f(g)


def process_fractures(g: Game) -> list[GameEvent]:
    """碎片老化、过期消失。owner: ③ / core/darkforest.py"""
    from .darkforest import process_fractures as _f

    return _f(g)


def random_event(g: Game) -> list[GameEvent]:
    """每回合的随机事件。owner: ③ / core/darkforest.py"""
    from .darkforest import random_event as _f

    return _f(g)


def auto_goto(g: Game) -> list[GameEvent]:
    """结算所有"自动航行"指令。owner: ③ / core/units.py"""
    from .units import auto_goto as _f

    return _f(g)


def victory_progress(g: Game, player_id: int = 0) -> dict[str, object]:
    from .victory import victory_progress as _f

    return _f(g, player_id)


def buildable(g: Game, t: Tile, civ: Civ | None = None) -> list[dict[str, object]]:
    from .build import buildable as _f

    return _f(g, t, civ)


def queue_info(g: Game, t: Tile) -> dict[str, object] | None:
    from .build import queue_info as _f

    return _f(g, t)


def can_colonize(g: Game, u: Unit) -> bool:
    from .actions import can_colonize as _f

    return _f(g, u)


def choose_research(g: Game, c: Civ, tech_id: str) -> list[GameEvent]:
    from .actions import choose_research as _f

    return _f(g, c, tech_id)


def choose_civic(g: Game, c: Civ, civic_id: str) -> list[GameEvent]:
    from .actions import choose_civic as _f

    return _f(g, c, civic_id)


def adopt_policy(g: Game, c: Civ, policy_id: str) -> list[GameEvent]:
    from .actions import adopt_policy as _f

    return _f(g, c, policy_id)


def unlocked_policies(c: Civ) -> list[str]:
    from .actions import unlocked_policies as _f

    return _f(c)


def policy_info(policy_id: str) -> Any:
    from .rules import POLICIES

    return POLICIES.get(policy_id)


def fortify_unit(g: Game, u: Unit) -> list[GameEvent]:
    from .actions import fortify_unit as _f

    return _f(g, u)


def launch_ark(g: Game, u: Unit) -> list[GameEvent]:
    from .actions import launch_ark as _f

    return _f(g, u)


def use_lightbullet(g: Game, u: Unit, galaxy_id: int) -> list[GameEvent]:
    from .actions import use_lightbullet as _f

    return _f(g, u, galaxy_id)


def use_dualvector(g: Game, u: Unit) -> list[GameEvent]:
    from .actions import use_dualvector as _f

    return _f(g, u)


def send_gift(g: Game, sender: Civ, receiver: Civ, amount: float = 50.0) -> list[GameEvent]:
    from .actions import send_gift as _f

    return _f(g, sender, receiver, amount)


def attitude_between(g: Game, c: Civ, other: Civ) -> float:
    from .diplo import attitude_between as _f

    return _f(g, c, other)


def tile_label(g: Game, t: Tile) -> str:
    from .economy import tile_label as _f

    return _f(g, t)


def mood_text(value: float) -> str:
    from .diplo import mood_text as _f

    return _f(value)


# ============================================================ ④ AI
def ai_turn(g: Game, c: Civ, *, player_id: int = 0) -> list[GameEvent]:
    """一个 AI 文明的完整回合。owner: ④ / ai/economy_ai.py"""
    from ..ai.economy_ai import ai_turn as _f

    return _f(g, c, player_id=player_id)


def steward_turn(g: Game, c: Civ) -> list[GameEvent]:
    """联机时代管离线玩家。owner: ④ / ai/steward.py"""
    from ..ai.steward import steward_turn as _f

    return _f(g, c)


# ============================================================ ⑥ 联机
def snapshot_for(g: Game, slot: int) -> dict[str, Any]:
    """生成发给某个 slot 的裁剪快照。owner: ⑥ / net/snapshot.py"""
    from ..net.snapshot import snapshot_for as _f

    return _f(g, slot)
