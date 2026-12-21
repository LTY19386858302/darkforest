"""玩家与 AI 共用的规则操作。"""

from __future__ import annotations

from .economy import available_policies, available_techs
from .events import LOG_BAD, LOG_EVT, LOG_GOOD, LOG_WARN, GameEvent
from .hex import dist
from .rules import CIVICS, POLICIES, TECHS, UNIT_TYPES
from .state import Civ, Game, Unit


def can_colonize(g: Game, u: Unit) -> bool:
    tile = g.tile(u.q, u.r)
    return bool(
        u.type == "colony"
        and not u.derelict
        and tile is not None
        and tile.kind == "planet"
        and tile.owner is None
        and not tile.ruined
        and not tile.flattened
    )


def choose_research(g: Game, c: Civ, tech_id: str) -> list[GameEvent]:
    tech = TECHS.get(tech_id)
    if tech is None or tech_id not in available_techs(c):
        return [GameEvent.log("这项科技尚未解锁或已经研究完成。", LOG_BAD, c.id)]
    c.researching = tech_id
    return [GameEvent.log(f"【科研】{c.name} 开始研究「{tech.name}」。", LOG_EVT, c.id)]


def choose_civic(g: Game, c: Civ, civic_id: str) -> list[GameEvent]:
    civic = CIVICS.get(civic_id)
    available = civic is not None and civic_id not in c.civics_done and all(
        req in c.civics_done for req in civic.reqs
    )
    if not available:
        return [GameEvent.log("这项市政尚未解锁或已经完成。", LOG_BAD, c.id)]
    c.civic = civic_id
    return [GameEvent.log(f"【市政】{c.name} 开始推行「{civic.name}」。", LOG_EVT, c.id)]


def adopt_policy(g: Game, c: Civ, policy_id: str) -> list[GameEvent]:
    from .economy import adopt_policy as adopt

    return adopt(g, c, policy_id)


def fortify_unit(g: Game, u: Unit) -> list[GameEvent]:
    if u.derelict or u.moves <= 0:
        return [GameEvent.log("这支部队本回合无法驻守。", LOG_BAD, u.civ_id)]
    u.fortified = True
    u.sleeping = False
    u.goto = None
    u.moves = 0
    return [GameEvent.log("舰队进入驻守状态，下回合恢复行动力。", LOG_EVT, u.civ_id)]


def launch_ark(g: Game, u: Unit) -> list[GameEvent]:
    if u.type != "ark" or u.derelict:
        return [GameEvent.log("只有星舰方舟能执行曲率航行。", LOG_BAD, u.civ_id)]
    if dist(0, 0, u.q, u.r) < g.map_r:
        return [GameEvent.log("方舟尚未抵达星图边缘。", LOG_BAD, u.civ_id)]
    if u in g.units:
        g.units.remove(u)
    g.arks_launched += 1
    g.ark_civs[u.civ_id] = g.ark_civs.get(u.civ_id, 0) + 1
    civ = g.civ(u.civ_id)
    return [GameEvent.log(
        f"【方舟启航】{civ.name if civ else '你的文明'} 的方舟越过星图边缘，驶向新的家园。",
        LOG_GOOD,
        u.civ_id,
    )]


def use_lightbullet(g: Game, u: Unit, galaxy_id: int) -> list[GameEvent]:
    if u.type != "lightbullet" or u.derelict:
        return [GameEvent.log("只有光粒能执行恒星打击。", LOG_BAD, u.civ_id)]
    if not 0 <= galaxy_id < len(g.galaxies):
        return [GameEvent.log("打击目标不存在。", LOG_BAD, u.civ_id)]
    galaxy = g.galaxies[galaxy_id]
    star = g.tile(galaxy.q, galaxy.r)
    if star is None or star.owner in (None, u.civ_id) or galaxy.dead:
        return [GameEvent.log("光粒必须瞄准敌方仍存活的恒星。", LOG_BAD, u.civ_id)]
    if (u.q, u.r) != (galaxy.q, galaxy.r):
        return [GameEvent.log("光粒尚未抵达目标恒星。", LOG_BAD, u.civ_id)]
    if u in g.units:
        g.units.remove(u)
    g.strikes.append({"kind": "lightbullet", "gal": galaxy_id, "born": g.turn})
    return [GameEvent.log(
        f"【光粒发射】{galaxy.name} 已被锁定，打击将在下回合到达。", LOG_WARN, u.civ_id
    )]


def use_dualvector(g: Game, u: Unit) -> list[GameEvent]:
    if u.type != "dualvector" or u.derelict:
        return [GameEvent.log("只有二向箔能执行降维打击。", LOG_BAD, u.civ_id)]
    tile = g.tile(u.q, u.r)
    if tile is None or tile.owner in (None, u.civ_id):
        return [GameEvent.log("二向箔必须在敌方地块上展开。", LOG_BAD, u.civ_id)]
    q, r = u.q, u.r
    if u in g.units:
        g.units.remove(u)
    g.strikes.append({"kind": "area", "q": q, "r": r, "born": g.turn})
    return [GameEvent.log(
        f"【二向箔展开】({q},{r}) 周围的时空开始坠落，敌我都无法幸免。",
        LOG_WARN,
        u.civ_id,
    )]


def send_gift(g: Game, sender: Civ, receiver: Civ, amount: float = 50.0) -> list[GameEvent]:
    if sender.id == receiver.id or not receiver.alive:
        return [GameEvent.log("无法向这个文明送礼。", LOG_BAD, sender.id)]
    if amount <= 0 or sender.energy < amount:
        return [GameEvent.log("能源不足，无法送礼。", LOG_BAD, sender.id)]
    sender.energy -= amount
    receiver.energy += amount
    receiver.rel_p = min(1.0, receiver.rel_p + amount / 250.0)
    return [GameEvent.log(
        f"【外交赠礼】{sender.name} 向 {receiver.name} 赠送 {amount:.0f} 能源，关系有所改善。",
        LOG_GOOD,
        sender.id,
    )]


def unlocked_policies(c: Civ) -> list[str]:
    return available_policies(c)


def policy_name(policy_id: str) -> str:
    policy = POLICIES.get(policy_id)
    return policy.name if policy else policy_id


def unit_action_name(u: Unit) -> str:
    info = UNIT_TYPES.get(u.type)
    return info.name if info else u.type
