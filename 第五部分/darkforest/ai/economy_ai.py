"""基于公开规则的打分制电脑对手。"""

from __future__ import annotations

from ..core import api
from ..core.events import GameEvent
from ..core.hex import dist
from ..core.rules import AI_CLEAN_P, CIVICS, TECHS, UNIT_TYPES
from ..core.state import Civ, Game, Tile, Unit


def ai_turn(g: Game, c: Civ, *, player_id: int = 0) -> list[GameEvent]:
    if not c.alive:
        return []
    events = list(api.process_civ_turn(g, c))
    events += _research_and_policies(g, c)
    events += _diplomacy(g, c, player_id)
    events += _build(g, c)
    for unit in list(g.units_of(c.id)):
        if unit in g.units and not unit.derelict:
            events += _unit_turn(g, c, unit)
    return events


def _research_and_policies(g: Game, c: Civ) -> list[GameEvent]:
    events: list[GameEvent] = []
    available = [
        tech for tech in TECHS.values()
        if tech.id not in c.researched and all(req in c.researched for req in tech.reqs)
    ]
    if available and (c.researching not in TECHS or c.researching in c.researched):
        preferred = {
            "basics": 90, "materials": 80, "interplanetary": 85,
            "warship": 70 + 30 * c.aggression, "quantum": 75 * c.tech_rate,
            "fusion": 70, "deepspace": 55, "gravwave": 45,
            "curvature": 85, "droplet": 70 + 35 * c.aggression,
            "lightbullet": 65 + 40 * c.aggression, "dualvector": 80 * c.aggression,
            "blackdomain": 75 * (1.2 - c.aggression), "swordholder": 55,
        }
        choice = max(available, key=lambda t: (preferred.get(t.id, 50) - t.tier * 3, -t.cost, t.id))
        events += api.choose_research(g, c, choice.id)

    civic_choices = [
        civic for civic in CIVICS.values()
        if civic.id not in c.civics_done and all(req in c.civics_done for req in civic.reqs)
    ]
    if civic_choices and (c.civic not in CIVICS or c.civic in c.civics_done):
        choice = min(civic_choices, key=lambda item: (item.tier, item.cost, item.id))
        events += api.choose_civic(g, c, choice.id)
    for civic in CIVICS.values():
        if civic.id not in c.civics_done or not civic.policy:
            continue
        policy = api.policy_info(civic.policy)
        if policy and c.policies.get(policy.slot) != civic.policy:
            events += api.adopt_policy(g, c, civic.policy)
    return events


def _build(g: Game, c: Civ) -> list[GameEvent]:
    events: list[GameEvent] = []
    threat = _threat_level(g, c)
    empty_planets = [t for t in g.tiles.values() if t.kind == "planet" and t.owner is None
                     and not t.ruined and not t.flattened]
    for tile in sorted(g.tiles_of(c.id), key=lambda t: (t.kind != "planet", t.q, t.r)):
        if tile.kind != "planet" or tile.queue is not None or tile.ruined or tile.flattened:
            continue
        options = [item for item in api.buildable(g, tile, c)
                   if float(item["cost"]) <= c.energy]
        if not options:
            continue
        choice = max(options, key=lambda item: (
            _build_score(g, c, tile, item, threat, bool(empty_planets)),
            str(item["kind"]), str(item["key"]),
        ))
        events += api.begin_build(g, tile, str(choice["kind"]), str(choice["key"]))
    return events


def _build_score(g: Game, c: Civ, tile: Tile, item: dict[str, object],
                 threat: float, has_empty_planets: bool) -> float:
    kind, key = str(item["kind"]), str(item["key"])
    if kind == "building":
        scores = {
            "research": 82 + 12 * c.tech_rate, "factory": 76, "farm": 42,
            "culture": 58, "capital": 68, "mine": 72, "dock": 54,
            "defense": 30 + threat * 75, "shield": 25 + threat * 80,
            "bunker": 35 + threat * 65, "lab": 70 + 15 * c.tech_rate,
            "academy": 40 + c.aggression * 45, "antenna": 44,
            "monument": 48,
        }
        score = scores.get(key, 40)
        if any(key in other.buildings for other in g.tiles_of(c.id)):
            score -= 12
        score -= len(tile.buildings) * 2
        return score

    unit = UNIT_TYPES[key]
    military = unit.combat >= 15 and not unit.untargetable
    score = 38 + threat * 65 + c.aggression * 20 if military else 24
    if key == "colony":
        score = 92 if has_empty_planets else -100
        score += 45 if not g.tiles_of(c.id) else 0
    elif key == "probe":
        score = 64 if len([u for u in g.units_of(c.id) if u.type == "probe"]) < 2 else 12
    elif key == "sophon":
        score = 45 * c.tech_rate
    elif key == "ark":
        score = 70 if c.energy >= unit.cost * 1.5 else 20
    elif unit.one_shot:
        score = 45 + threat * 55 + c.aggression * 25
    count = len([u for u in g.units_of(c.id) if u.type == key])
    return score - count * (9 if key != "colony" else 4)


def _threat_level(g: Game, c: Civ) -> float:
    own = sum(api.power(u) for u in g.units_of(c.id))
    enemy = sum(api.power(u) for u in g.units
                if u.civ_id != c.id and not u.derelict and u.civ_id in c.war_with)
    if enemy <= 0:
        return 0.08 if g.turn < 15 else 0.2
    return max(0.0, min(1.0, enemy / max(1.0, own + enemy) + 0.2))


def _diplomacy(g: Game, c: Civ, player_id: int) -> list[GameEvent]:
    events: list[GameEvent] = []
    own_power = _civ_power(g, c.id)
    for other in g.civs:
        if other.id == c.id or not other.alive:
            continue
        other_power = _civ_power(g, other.id)
        if other.id in c.war_with:
            if own_power < other_power * 0.4 or (c.energy < 15 and own_power < other_power):
                events += api.make_peace(g, c, other)
            continue
        if str(other.id) in c.ceasefire or other.deterrence >= 50:
            continue
        cleanup = AI_CLEAN_P.get(g.ai_strength, 0.2)
        roll = g.rng.rand(0.0, 1.0) if g.rng is not None else 1.0
        attitude = api.attitude_between(g, c, other)
        provoke = roll < cleanup * (0.55 + c.aggression * 0.45)
        advantageous = attitude < -0.15 and own_power > other_power * 1.35
        if provoke or advantageous:
            events += api.declare_war(g, c, other)
    return events


def _civ_power(g: Game, civ_id: int) -> float:
    units = sum(api.power(u) for u in g.units_of(civ_id))
    planets = len([t for t in g.tiles_of(civ_id) if t.kind == "planet"])
    return units + planets * 12


def _unit_turn(g: Game, c: Civ, unit: Unit) -> list[GameEvent]:
    if unit.moves <= 0:
        return []
    if api.can_colonize(g, unit):
        return api.colonize(g, unit)
    if unit.type == "ark" and dist(0, 0, unit.q, unit.r) >= g.map_r:
        return api.launch_ark(g, unit)
    if unit.type == "lightbullet":
        target = _nearest_enemy_star(g, unit)
        if target is not None and (unit.q, unit.r) == (target.q, target.r):
            return api.use_lightbullet(g, unit, target.id)
    if unit.type == "dualvector":
        tile = g.tile(unit.q, unit.r)
        if tile is not None and tile.owner is not None and tile.owner in c.war_with:
            return api.use_dualvector(g, unit)

    events: list[GameEvent] = []
    for _ in range(max(1, unit.moves + 1)):
        if unit not in g.units or unit.moves <= 0:
            break
        target_unit = _adjacent_target(g, c, unit)
        if target_unit is not None and api.power(unit) >= api.power(target_unit) * 0.55:
            events += api.attack_unit(g, unit, target_unit)
            break
        target_tile = _adjacent_tile_target(g, c, unit)
        if target_tile is not None and api.power(unit) >= api.tile_defense(g, target_tile) * 0.45:
            events += api.attack_tile(g, unit, target_tile)
            break
        destination = _destination(g, c, unit)
        if destination is None or not _step_towards(g, unit, destination):
            break
    return events


def _destination(g: Game, c: Civ, unit: Unit) -> tuple[int, int] | None:
    if unit.type == "colony":
        candidates = [t for t in g.tiles.values() if t.kind == "planet" and t.owner is None
                      and not t.ruined and not t.flattened]
        return _nearest_coord(unit, candidates)
    if unit.type == "ark":
        edge = [t for t in g.tiles.values() if dist(0, 0, t.q, t.r) == g.map_r]
        return _nearest_coord(unit, edge)
    if unit.type == "lightbullet":
        galaxy = _nearest_enemy_star(g, unit)
        return (galaxy.q, galaxy.r) if galaxy else None
    if unit.type in ("probe", "sophon"):
        candidates = [t for t in g.tiles.values()
                      if t.kind in ("star", "planet") and t.owner != c.id]
        return _nearest_coord(unit, candidates)

    enemies = [u for u in g.units if u.civ_id in c.war_with and not u.derelict
               and not UNIT_TYPES[u.type].untargetable]
    coord = _nearest_coord(unit, enemies)
    if coord is not None:
        return coord
    tiles = [t for t in g.tiles.values() if t.owner in c.war_with and not t.ruined]
    return _nearest_coord(unit, tiles)


def _step_towards(g: Game, unit: Unit, destination: tuple[int, int]) -> bool:
    reachable = api.reach_map(g, unit)
    if not reachable:
        return False
    current = dist(unit.q, unit.r, *destination)
    best = min(reachable, key=lambda coord: (
        dist(*coord, *destination),
        1 if g.tiles[coord].kind == "dust" else 0,
        coord,
    ))
    if dist(*best, *destination) >= current:
        return False
    old = (unit.q, unit.r)
    api.move_unit_to(g, unit, *best)
    return (unit.q, unit.r) != old


def _nearest_coord(unit: Unit, items: list[object]) -> tuple[int, int] | None:
    if not items:
        return None
    item = min(items, key=lambda obj: (
        dist(unit.q, unit.r, obj.q, obj.r), obj.q, obj.r,
    ))
    return item.q, item.r


def _nearest_enemy_star(g: Game, unit: Unit):
    civ = g.civ(unit.civ_id)
    if civ is None:
        return None
    candidates = [galaxy for galaxy in g.galaxies if not galaxy.dead
                  and (g.tile(galaxy.q, galaxy.r).owner in civ.war_with
                       if g.tile(galaxy.q, galaxy.r) is not None else False)]
    if not candidates:
        return None
    return min(candidates, key=lambda gal: (dist(unit.q, unit.r, gal.q, gal.r), gal.id))


def _adjacent_target(g: Game, c: Civ, unit: Unit) -> Unit | None:
    candidates = [other for other in g.units if other.civ_id in c.war_with
                  and not other.derelict and not UNIT_TYPES[other.type].untargetable
                  and dist(unit.q, unit.r, other.q, other.r) <= 1]
    return min(candidates, key=lambda other: (api.power(other), other.id), default=None)


def _adjacent_tile_target(g: Game, c: Civ, unit: Unit) -> Tile | None:
    candidates = [tile for tile in g.tiles.values() if tile.owner in c.war_with
                  and not tile.ruined and dist(unit.q, unit.r, tile.q, tile.r) <= 1]
    return min(candidates, key=lambda tile: (api.tile_defense(g, tile), tile.q, tile.r), default=None)
