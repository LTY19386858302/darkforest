"""③ 外交：宣战、议和、态度值。

原版对应：``declareWar`` / ``makePeace`` / ``attitude``（HTML 第 1900–2000 行）。

一条硬规矩：**玩家和玩家之间没有外交。**
联机时两个人私下议和会破坏"房主说了算"的结构，所以 ``declare_war`` 只处理
"人 ↔ AI"，两个人之间的战争由 ⑥ 的房主逻辑统一裁决（这里不拦，但也不提供界面）。
"""

from __future__ import annotations

from .events import LOG_EVT, LOG_GOOD, LOG_WARN, GameEvent
from .rules import CEASEFIRE_TURNS
from .state import Civ, Game


def is_at_war(g: Game, a_id: int, b_id: int) -> bool:
    a = g.civ(a_id)
    return a is not None and b_id in a.war_with


def declare_war(g: Game, a: Civ, b: Civ) -> list[GameEvent]:
    """双向记录"我们在打仗"。已经打起来了就什么都不做。"""
    if a.id == b.id:
        return []
    if b.id in a.war_with and a.id in b.war_with:
        return []

    a.war_with.add(b.id)
    b.war_with.add(a.id)
    a.wars[str(b.id)] = a.wars.get(str(b.id), 0) + 1
    b.wars[str(a.id)] = b.wars.get(str(a.id), 0) + 1
    a.ceasefire.pop(str(b.id), None)
    b.ceasefire.pop(str(a.id), None)
    a.rel_p = max(-1.0, a.rel_p - 0.15)
    b.rel_p = max(-1.0, b.rel_p - 0.15)

    return [GameEvent.log(
        f"【宣战】{a.name} 与 {b.name} 进入战争状态。", LOG_WARN, a.id),
        GameEvent.log(
            f"【宣战】{b.name} 与 {a.name} 进入战争状态。", LOG_WARN, b.id)]


def make_peace(g: Game, a: Civ, b: Civ) -> list[GameEvent]:
    """解除敌对，并设一段停火期（停火期内不能立刻再宣）。"""
    if a.id == b.id:
        return []
    if b.id not in a.war_with:
        return [GameEvent.log(f"{a.name} 和 {b.name} 本来就没在打仗。", LOG_EVT, a.id)]

    a.war_with.discard(b.id)
    b.war_with.discard(a.id)
    a.ceasefire[str(b.id)] = CEASEFIRE_TURNS
    b.ceasefire[str(a.id)] = CEASEFIRE_TURNS
    a.rel_p = min(1.0, a.rel_p + 0.2)
    b.rel_p = min(1.0, b.rel_p + 0.2)

    return [GameEvent.log(
        f"【停火】{a.name} 与 {b.name} 达成停火，{CEASEFIRE_TURNS} 回合内不得开战。",
        LOG_GOOD, a.id)]


def tick_ceasefire(g: Game, c: Civ) -> None:
    """每回合把停火倒计时减一（由 ``process_civ_turn`` 之外的收尾调用）。"""
    for key in list(c.ceasefire):
        left = c.ceasefire[key] - 1
        if left <= 0:
            del c.ceasefire[key]
        else:
            c.ceasefire[key] = left


def attitude_between(g: Game, c: Civ, other: Civ) -> float:
    base = 0.5 - float(c.aggression) * 0.8
    base -= 0.25 * c.wars.get(str(other.id), 0)
    base += c.rel_p
    if str(other.id) in c.ceasefire:
        base += 0.15
    if other.id in c.war_with:
        base -= 0.2
    return max(-1.0, min(1.0, base))


def attitude_of(g: Game, c: Civ) -> float:
    """这个文明对玩家的态度值。负数 = 想打你，正数 = 还能谈。"""
    player = g.player()
    if player is None or player.id == c.id:
        return 1.0
    return attitude_between(g, c, player)


def mood_text(value: float) -> str:
    """把态度值翻成一句人话，UI 直接用。"""
    if value <= -0.5:
        return "敌视（随时可能动手）"
    if value <= -0.15:
        return "戒备"
    if value < 0.2:
        return "中立"
    if value < 0.55:
        return "友好"
    return "亲善"
