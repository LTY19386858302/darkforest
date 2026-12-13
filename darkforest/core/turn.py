"""回合推进：``next_turn``（② 的内核）。

原版对应：HTML 第 2910–2975 行（``nextTurn``）。

这一步为什么归 ② 而不是 ③
--------------------------
"先结算谁、后结算谁"是**流程**，不是**数值**。
把它写在 ② 里，③ 就只负责"一个文明的产出是多少"这种局部问题，
④ 只负责"这个 AI 想干什么"。三拨人可以同时改自己那段，不会互相踩。

11 步的顺序不能随便换
---------------------
最典型的坑在第 ⑨ 步和第 ⑩ 步之间（文档"活儿 5"专门提过）：
第 ⑨ 步给"活着的单位"回血，第 ⑩ 步让"无主残骸"每回合掉血、掉光就删除。
如果先跑 ⑩ 再跑 ⑨，一支残骸会在同一回合里被删掉、又被回血逻辑摸到尸体 → 崩。
顺序是：**先照顾活人，再清理死人。**

③/④ 还没写好怎么办
-------------------
本文件调用的规则函数（产出入、视野、胜负、AI 行动……）现在都还是
``api.py`` 里的占位函数，一调就 ``NotImplementedError``。
``_call`` 会把这个异常**当成"这一步先跳过"**记一笔，然后继续往下走——
这就是 02 号文档"活儿 5：用空函数占位连跑 200 回合不崩"的实现。
等 ③ 把函数填上，同一份代码自动开始真的结算，这里一个字都不用改。
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import api
from .events import LOG_BAD, LOG_EVT, LOG_GOOD, LOG_WARN, EventBus, GameEvent
from .rules import UNIT_TYPES
from .state import Civ, Game, Unit

#: 原版 ``MAX_FRACTURE_PERIOD``：每隔这么多回合，宇宙里新长出一批四维碎片。
MAX_FRACTURE_PERIOD = 10

#: 每这么多回合自动存档一次。
AUTO_SAVE_EVERY = 5

#: 日志列表最多留多少条（原版也有上限，不然跑一万回合内存会涨）。
LOG_CAP = 300

#: 每个"还没实现的钩子"被跳过了多少次。给 ``--smoke`` 和调试用。
SKIPPED: dict[str, int] = {}


# ====================================================================== 对外
def next_turn(g: Game, *, player_id: int = 0,
              autosave_dir: str | Path | None = None) -> list[GameEvent]:
    """把一个回合往前推一格，返回这一回合里发生的全部事件。

    调用方（UI / 无头压测 / 服务器）拿到事件列表后自己决定怎么显示。
    ``autosave_dir`` 给了就在第 5、10、15…… 回合往那个目录存一份档。
    """
    bus = EventBus()
    if g.over:
        return []                      # 已经结束的局，再推也没意义

    player = g.civ(player_id) or g.player()
    if player is None:
        return []

    # ---- ① 清理上回合的临时状态 ----
    # 原版这里清的是"选中单位 / 移动模式 / 待确认结束"这些界面状态。
    # Python 版把它们放在 Session 里（不进 Game、不进存档），
    # 所以规则层这一步什么都不用做——保留注释是为了让你知道它原来在哪。
    _clear_temp(g)

    # ---- ② 玩家自己的文明先结算 ----
    _absorb(bus, g, _call("第2步 process_civ_turn", api.process_civ_turn, g, player))

    # ---- ③ 灭亡判定：可能这一步玩家就没了 ----
    _absorb(bus, g, _call("第3步 check_elimination", api.check_elimination, g))
    if g.over:
        return bus.drain()

    # ---- ④ 所有 AI 文明行动 ----
    # 条件翻译一下：不是玩家本人，活着的，而且是"真 AI"或"掉线后交给 AI 代管的人"。
    for c in g.civs:
        if c.is_player or not c.alive:
            continue
        if c.human and not c.ai_managed:
            continue
        # AI 也要先结算经济（产出 / 建造 / 科研），否则它们永远不发育
        _absorb(bus, g, _call("第4步 process_civ_turn(AI)", api.process_civ_turn, g, c))
        _absorb(bus, g, _call("第4步 ai_turn", api.ai_turn, g, c, player_id=player_id))

    # ---- ⑤ 联机里的远端真人：这回合不动部队，但经济照算 ----
    for c in g.civs:
        if c.id == player.id or not c.alive or not c.human or c.ai_managed:
            continue
        _absorb(bus, g, _call("第5步 process_civ_turn(远端)", api.process_civ_turn, g, c))

    if g.over:
        return bus.drain()

    # ---- ⑥ 结算之前排队的黑暗森林打击 ----
    _absorb(bus, g, _call("第6步 process_strikes", api.process_strikes, g))

    # ---- ⑦ 随机事件 ----
    _absorb(bus, g, _call("第7步 random_event", api.random_event, g))

    # ---- ⑧ 行星 / 恒星每回合恢复一点血 ----
    for t in g.tiles.values():
        if t.kind in ("planet", "star") and not t.ruined and t.hp < 100:
            t.hp = min(100, t.hp + 10)

    # ---- ⑨ 活着的单位：休整 / 改装 / 恢复行动力 / 被敌人叫醒 ----
    for u in g.units:
        if u.derelict or _is_derelict(g, u):
            continue                   # 残骸留给第 ⑩ 步，这里一根手指都别碰
        _refresh_one_unit(g, bus, u, player)
        if u.sleeping and u.civ_id == player.id and adjacent_enemy(g, u):
            u.sleeping = False
            _log(bus, g, f"⚠ {unit_label(u)} 被唤醒：附近出现敌对目标！",
                 LOG_WARN, player.id)

    # ---- ⑩ 无主残骸：每回合解体一点，掉光就删掉 ----
    # 用 list(...) 复制一份再遍历：循环里会删元素，直接遍历原列表会漏项。
    for u in list(g.units):
        if not (u.derelict or _is_derelict(g, u)):
            continue
        u.derelict = True
        u.moves = 0
        u.hp -= 20
        if u.hp <= 0:
            if u.civ_id in g.met:
                _log(bus, g, "【残骸】一支无主舰队在黑暗中断裂、解体，归于尘埃。")
            g.units.remove(u)

    # ---- ⑪ 收尾：自动航行 → 威慑计时 → 回合 +1 → 碎片 → 视野 → 胜负 ----
    _absorb(bus, g, _call("第11步 auto_goto", api.auto_goto, g))

    for c in g.civs:
        if c.deter_turns > 0:
            c.deter_turns -= 1

    g.turn += 1

    _absorb(bus, g, _call("第11步 process_fractures", api.process_fractures, g))
    _absorb(bus, g, _call("第11步 compute_fog", api.compute_fog, g, player_id))
    _absorb(bus, g, _call("第11步 check_victory", api.check_victory, g, player_id))

    if not g.over:
        if g.turn % MAX_FRACTURE_PERIOD == 0:
            _absorb(bus, g, _call("第11步 spawn_fractures", api.spawn_fractures, g))
        if autosave_dir is not None and g.turn % AUTO_SAVE_EVERY == 0:
            _auto_save(g, autosave_dir, bus)

    bus.emit(GameEvent.refresh())      # 回合结束，让 UI 重画一次
    return bus.drain()


# ====================================================================== 小工具（③ 也可以复用）
def unit_moves(g: Game, u: Unit) -> int:
    """这个单位本回合能走几格。

    基础值查 ``UNIT_TYPES``；游牧政策 +1；装了曲率引擎 ×1.5 向上取整。
    """
    base = UNIT_TYPES[u.type].moves
    civ = g.civ(u.civ_id)
    if civ is not None and "nomad" in [p for p in civ.policies.values() if p]:
        base += 1
    if u.curvature:
        base = math.ceil(base * 1.5)
    return base


def unit_label(u: Unit) -> str:
    """单位的显示名，例如 "殖民船·3"。"""
    name = UNIT_TYPES[u.type].name if u.type in UNIT_TYPES else u.type
    return f"{name}·{u.num}" if u.num else name


def adjacent_enemy(g: Game, u: Unit) -> bool:
    """相邻 6 格里有敌人吗？

    "敌人"有两种：别人的舰队（不可锁定的除外），和别人的地盘（废墟不算）。
    """
    from .hex import neighbor_list

    for q, r in neighbor_list(u.q, u.r):
        here = g.tile(q, r)
        if here is None:
            continue
        for other in g.units:
            if other.q == q and other.r == r and other.civ_id != u.civ_id:
                info = UNIT_TYPES.get(other.type)
                if info is None or not info.untargetable:
                    return True
        if here.owner is not None and here.owner != u.civ_id and not here.ruined:
            return True
    return False


def skipped_hooks() -> dict[str, int]:
    """哪些 ③/④ 的钩子还没实现、被跳过了多少次。"""
    return dict(SKIPPED)


def reset_skipped() -> None:
    SKIPPED.clear()


# ====================================================================== 内部
def _clear_temp(g: Game) -> None:
    """清回合级临时状态。

    Python 版这里只做一件事：**把超长的日志裁回上限**。
    原版还会清"选中单位 / 移动模式 / 待确认结束"这些界面状态，
    Python 版把它们放在 Session 里（不进 Game、不进存档），规则层不用管。
    """
    _trim_logs(g)


def _trim_logs(g: Game) -> None:
    """日志超过 ``LOG_CAP`` 就丢掉最老的几条。"""
    if len(g.logs) > LOG_CAP:
        del g.logs[: len(g.logs) - LOG_CAP]
    for mine in g.plogs.values():
        if len(mine) > LOG_CAP:
            del mine[: len(mine) - LOG_CAP]


def _call(step: str, func: Callable[..., Any], *args: Any,
          **kwargs: Any) -> list[GameEvent]:
    """调用一个 ③/④ 的函数；对方还没实现就记一笔，然后当作"这步没发生"。

    这就是"空函数占位也能跑"的秘密：``NotImplementedError`` 不往上抛，
    只记进 ``SKIPPED``。等真实现了，这个 try 自然不会再命中 except。
    """
    try:
        result = func(*args, **kwargs)
    except NotImplementedError:
        SKIPPED[step] = SKIPPED.get(step, 0) + 1
        return []
    return list(result or [])


def _absorb(bus: EventBus, g: Game, events: list[GameEvent]) -> None:
    """把一批事件送进总线，同时把"日志类"事件记进 ``g.logs``。"""
    for ev in events:
        bus.emit(ev)
        if ev.kind == "log":
            _append_log(g, ev)


def _log(bus: EventBus, g: Game, text: str, cls: str = LOG_EVT,
         civ_id: int | None = None) -> None:
    """记一条日志：既发给 UI，也存进 ``g.logs``。"""
    ev = GameEvent.log(text, cls, civ_id)
    bus.emit(ev)
    _append_log(g, ev)


def _append_log(g: Game, ev: GameEvent) -> None:
    """日志入档，超过 ``LOG_CAP`` 就丢最老的。"""
    g.logs.append(ev)
    if len(g.logs) > LOG_CAP:
        del g.logs[: len(g.logs) - LOG_CAP]
    if ev.civ_id is not None:
        mine = g.plogs.setdefault(ev.civ_id, [])
        mine.append(ev)
        if len(mine) > LOG_CAP:
            del mine[: len(mine) - LOG_CAP]


def _refresh_one_unit(g: Game, bus: EventBus, u: Unit, player: Civ) -> None:
    """给一个"活着的"单位恢复状态：休整中 → 改装中 → 正常行动力。"""
    if u.recuperate > 0:
        # 休整：这回合什么都不能做，但会倒计时
        u.recuperate -= 1
        u.moves = 0
        if u.recuperate <= 0 and u.civ_id == player.id:
            _log(bus, g, f"【休整结束】{unit_label(u)} 曲率引擎修复完毕，恢复行动。",
                 LOG_GOOD, player.id)
        return

    u.hp = min(100, u.hp + 10)         # 活着的单位每回合回 10 点血

    if u.refit_turns > 0:
        # 正在装曲率引擎：装完这回合也不能动
        u.refit_turns -= 1
        if u.refit_turns <= 0:
            u.refit_turns = 0
            u.curvature = True
            if u.civ_id == player.id:
                _log(bus, g, f"【改造完成】{unit_label(u)} 安装曲率引擎完毕。",
                     LOG_GOOD, player.id)
        u.moves = 0
    else:
        u.moves = unit_moves(g, u)


def _is_derelict(g: Game, u: Unit) -> bool:
    """这个单位是不是"无主残骸"：主人已经灭亡（或者压根找不到主人）。"""
    if u.derelict:
        return True
    civ = g.civ(u.civ_id)
    return civ is None or not civ.alive


def _auto_save(g: Game, folder: str | Path, bus: EventBus) -> None:
    """自动存档。存失败不能让整局崩掉，所以包一层 try。"""
    from .save import save_file

    try:
        path = save_file(g, Path(folder) / f"turn_{g.turn:04d}.json")
    except OSError as exc:
        _log(bus, g, f"⚠ 自动存档失败：{exc}", LOG_BAD)
        return
    _log(bus, g, f"【自动存档】已保存到 {path.name}", LOG_EVT)
