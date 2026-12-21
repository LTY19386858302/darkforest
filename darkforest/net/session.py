"""把中继消息协议绑定到一局游戏。"""

from __future__ import annotations

import queue
from pathlib import Path
from typing import Any

from ..core import api
from ..core.events import GameEvent
from ..core.state import Game, MpState
from .client import RelayClient
from .orders import apply_order


class MultiplayerSession:
    def __init__(self, game: Game, client: RelayClient) -> None:
        self.game = game
        self.client = client
        self.players: list[dict[str, Any]] = []
        self.spectate = False
        self.autosave_dir: Path | None = None
        self._configure_game()

    @property
    def is_host(self) -> bool:
        return self.client.host

    def create(self) -> dict[str, Any]:
        result = self.client.create()
        self.players = list(result.get("players", []))
        self._configure_game()
        self.client.start_polling()
        return result

    def join(self, room: str) -> dict[str, Any]:
        result = self.client.join(room)
        self.players = list(result.get("players", []))
        self.spectate = bool(result.get("late"))
        self._configure_game()
        self.client.start_polling()
        self.client.send_async("imHere")
        return result

    def rejoin(self, room: str) -> dict[str, Any]:
        result = self.client.rejoin(room)
        self.players = list(result.get("players", []))
        self._configure_game()
        self.client.start_polling()
        self.client.send_async("syncReq")
        return result

    def start(self) -> None:
        if not self.is_host:
            raise ValueError("只有房主能开始游戏")
        self.players = list(self.client.room_info().get("players", self.players))
        occupied = {int(player["slot"]) for player in self.players}
        for civ in self.game.civs:
            civ.is_player = civ.id == 0
            civ.human = civ.id in occupied
            civ.ai_managed = civ.id not in occupied
        self.client.start_game()
        self.broadcast("start")

    def submit_order(self, order: dict[str, Any]) -> list[GameEvent]:
        if self.spectate:
            raise ValueError("观察者不能下达指令")
        if not self.is_host:
            self.client.send_async("order", o=order)
            return []
        events = apply_order(self.game, self.client.slot, order)
        self.broadcast("turn")
        return events

    def end_turn(self) -> list[GameEvent]:
        if self.spectate:
            return []
        if not self.is_host:
            self.client.send_async("turnReady")
            return []
        self._ready(0, True)
        return self._advance_if_ready()

    def broadcast(self, kind: str = "turn") -> None:
        if not self.is_host:
            return
        for player in self.players:
            slot = int(player["slot"])
            target = slot if slot < len(self.game.civs) else -1
            self.client.send_async(kind, to=slot, snapshot=api.snapshot_for(self.game, target),
                                   ready=dict(self.game.mp.ready if self.game.mp else {}))

    def drain(self) -> list[tuple[str, Any]]:
        output: list[tuple[str, Any]] = []
        while True:
            try:
                kind, payload = self.client.events.get_nowait()
            except queue.Empty:
                break
            if kind == "messages":
                for message in payload:
                    output += self._message(message)
            elif kind == "host":
                if self.game.mp is not None:
                    self.game.mp.host_offline = not payload
                output.append(("host", payload))
            else:
                output.append((kind, payload))
        return output

    def close(self) -> None:
        self.client.leave()

    def _message(self, message: dict[str, Any]) -> list[tuple[str, Any]]:
        kind = str(message.get("k", ""))
        sender = int(message.get("from", -1))
        if kind == "lobby":
            self.players = list(message.get("players", self.players))
            self._sync_players()
            return [("lobby", self.players)]
        if kind in ("imHere", "syncReq") and self.is_host:
            target = sender if sender < len(self.game.civs) else -1
            self.client.send_async("lateJoin" if target < 0 else "turn", to=sender,
                                   snapshot=api.snapshot_for(self.game, target))
            return []
        if kind in ("turn", "start") and not self.is_host:
            return [("snapshot", message.get("snapshot"))]
        if kind == "lateJoin" and not self.is_host:
            self.spectate = True
            return [("snapshot", message.get("snapshot")), ("spectate", True)]
        if kind == "order" and self.is_host:
            try:
                events = apply_order(self.game, sender, dict(message.get("o") or {}))
            except (ValueError, TypeError) as exc:
                self.client.send_async("orderError", to=sender, text=str(exc))
                return []
            self.broadcast("turn")
            return [("events", events)]
        if kind == "turnReady" and self.is_host:
            self._ready(sender, True)
            self.client.send_async("readyState", ready=dict(self.game.mp.ready))
            events = self._advance_if_ready()
            return [("events", events)] if events else [("ready", dict(self.game.mp.ready))]
        if kind == "readyState" and not self.is_host and self.game.mp is not None:
            self.game.mp.ready = {int(k): bool(v) for k, v in message.get("ready", {}).items()}
            return [("ready", self.game.mp.ready)]
        if kind == "bye" and self.is_host:
            civ = self.game.civ(sender)
            if civ is not None and sender != 0:
                civ.ai_managed = True
            return [("status", f"座位 {sender} 已离线，文明由 AI 代管")]
        if kind == "orderError":
            return [("error", str(message.get("text", "指令被拒绝")))]
        return []

    def _ready(self, slot: int, value: bool) -> None:
        if self.game.mp is not None:
            self.game.mp.ready[slot] = value
            self.game.mp.alive[slot] = value

    def _advance_if_ready(self) -> list[GameEvent]:
        required = [civ.id for civ in self.game.civs if civ.human and not civ.ai_managed and civ.alive]
        ready = self.game.mp.ready if self.game.mp else {}
        if any(not ready.get(slot, False) for slot in required):
            return []
        if self.game.mp is not None:
            self.game.mp.ready = {slot: False for slot in required}
            self.game.mp.alive = dict(self.game.mp.ready)
        events = api.next_turn(self.game, player_id=0, autosave_dir=self.autosave_dir)
        if not self.game.over:
            for civ in self.game.civs:
                if civ.id == 0 or not civ.human or civ.ai_managed or not civ.alive:
                    continue
                events += api.check_victory(self.game, civ.id)
                if self.game.over:
                    break
        if self.game.winner is not None:
            self.game.won = self.game.winner == 0
        self.broadcast("turn")
        return events

    def _configure_game(self) -> None:
        if self.game.mp is None:
            self.game.mp = MpState()
        self.game.mp.on = True
        self.game.mp.host = self.client.host
        self.game.mp.me = self.client.slot
        self.game.mp.room = self.client.room
        self.game.mp.players = self.players

    def _sync_players(self) -> None:
        self._configure_game()
        if not self.is_host:
            return
        occupied = {int(player["slot"]) for player in self.players if player.get("online", True)}
        for civ in self.game.civs:
            if civ.id == 0:
                continue
            if civ.id in occupied:
                civ.human = True
                civ.ai_managed = False
            elif civ.human:
                civ.ai_managed = True
