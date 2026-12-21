"""按座位裁剪游戏快照。"""

from __future__ import annotations

from typing import Any

from ..core.fog import compute_fog
from ..core.save import from_json, to_json
from ..core.state import Civ, Game, MpState, Tile


def snapshot_for(g: Game, slot: int) -> dict[str, Any]:
    civ = g.civ(slot)
    if civ is None and slot >= 0:
        raise ValueError(f"座位 {slot} 不存在")
    observer = slot < 0
    view = from_json(to_json(g))
    if observer:
        view.visible = set(view.tiles)
        view.explored = set(view.tiles)
        view.known_gal = {galaxy.id for galaxy in view.galaxies}
    else:
        compute_fog(view, slot)

    known = view.explored | view.revealed
    for coord in list(view.tiles):
        if coord not in known:
            view.tiles[coord] = Tile(q=coord[0], r=coord[1])
            continue
        tile = view.tiles[coord]
        if coord not in view.visible and tile.owner != slot:
            tile.owner = None
            tile.pop = 0
            tile.buildings.clear()
            tile.queue = None
            tile.prog.clear()
            tile.paid.clear()
            tile.rushed.clear()
    view.units = [
        unit for unit in view.units
        if unit.civ_id == slot or (unit.q, unit.r) in view.visible
    ]

    public_civs: list[Civ] = []
    for source in view.civs:
        if source.id == slot:
            source.is_player = True
            public_civs.append(source)
            continue
        public = Civ(
            id=source.id,
            name=source.name,
            color=source.color,
            is_player=False,
            alive=source.alive,
            human=source.human,
            ai_managed=source.ai_managed,
            home_gal=source.home_gal,
        )
        public.war_with = {slot} if slot in source.war_with and slot >= 0 else set()
        public_civs.append(public)
    view.civs = public_civs
    view.met = {slot} if slot >= 0 else set()
    view.logs = [
        event for event in view.logs
        if getattr(event, "civ_id", None) in (None, slot)
    ]
    view.plogs = {slot: view.plogs.get(slot, [])} if slot >= 0 else {}
    view.strikes = [
        strike for strike in view.strikes
        if _strike_visible(view, strike, slot)
    ]
    if view.mp is None:
        view.mp = MpState()
    view.mp.me = slot
    view.mp.host = slot == 0
    if g.over and slot >= 0:
        host = g.player()
        own = g.civ(slot)
        view.won = g.winner == slot if g.winner is not None else bool(
            own and own.alive and host and not host.alive and sum(c.alive for c in g.civs) == 1
        )
    return to_json(view)


def _strike_visible(g: Game, strike: dict[str, Any], slot: int) -> bool:
    if slot < 0:
        return True
    if strike.get("kind") == "area":
        return (int(strike.get("q", 0)), int(strike.get("r", 0))) in g.visible
    galaxy_id = int(strike.get("gal", -1))
    if not 0 <= galaxy_id < len(g.galaxies):
        return False
    galaxy = g.galaxies[galaxy_id]
    star = g.tile(galaxy.q, galaxy.r)
    return bool(star and (star.owner == slot or star.coord in g.visible))
