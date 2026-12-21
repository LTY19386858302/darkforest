"""零依赖 HTTP 长轮询中继服务器。"""

from __future__ import annotations

import argparse
import json
import secrets
import string
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

ALPHABET = string.ascii_uppercase + string.digits
MAX_BODY = 2 * 1024 * 1024


@dataclass(slots=True)
class Player:
    slot: int
    name: str
    ident: str
    online: bool = True
    last_seen: float = field(default_factory=time.monotonic)

    def public(self) -> dict[str, Any]:
        return {"slot": self.slot, "name": self.name, "online": self.online}


@dataclass(slots=True)
class Room:
    code: str
    players: dict[int, Player] = field(default_factory=dict)
    messages: list[dict[str, Any]] = field(default_factory=list)
    next_id: int = 1
    started: bool = False


class RelayState:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.condition = threading.Condition(self.lock)
        self.rooms: dict[str, Room] = {}

    def create(self, name: str, ident: str) -> dict[str, Any]:
        with self.condition:
            code = "".join(secrets.choice(ALPHABET) for _ in range(4))
            while code in self.rooms:
                code = "".join(secrets.choice(ALPHABET) for _ in range(4))
            room = Room(code)
            room.players[0] = Player(0, name, ident)
            self.rooms[code] = room
            self._broadcast(room, "lobby")
            return self._ticket(room, 0)

    def join(self, code: str, name: str, ident: str) -> dict[str, Any]:
        with self.condition:
            room = self._room(code)
            for player in room.players.values():
                if player.ident == ident:
                    player.online = True
                    player.last_seen = time.monotonic()
                    self.condition.notify_all()
                    return self._ticket(room, player.slot)
            slot = next((n for n in range(1, 9) if n not in room.players), None)
            if slot is None:
                raise RelayError(409, "房间已满")
            room.players[slot] = Player(slot, name, ident)
            self._broadcast(room, "lobby")
            self.condition.notify_all()
            result = self._ticket(room, slot)
            result["late"] = room.started
            return result

    def rejoin(self, code: str, ident: str) -> dict[str, Any]:
        with self.condition:
            room = self._room(code)
            player = self._ident(room, ident)
            player.online = True
            player.last_seen = time.monotonic()
            self._broadcast(room, "lobby")
            self.condition.notify_all()
            return self._ticket(room, player.slot)

    def room_info(self, code: str, ident: str) -> dict[str, Any]:
        with self.condition:
            room = self._room(code)
            player = self._ident(room, ident)
            player.last_seen = time.monotonic()
            return {"ok": True, "room": code, "started": room.started,
                    "players": self._players(room), "host_online": self._host_online(room)}

    def send(self, code: str, slot: int, ident: str, body: dict[str, Any]) -> dict[str, Any]:
        with self.condition:
            room = self._room(code)
            player = self._player(room, slot, ident)
            player.last_seen = time.monotonic()
            target = body.get("to")
            if target is not None:
                target = int(target)
                if target not in room.players:
                    raise RelayError(404, "收件座位不存在")
            message = {key: value for key, value in body.items()
                       if key not in ("room", "slot", "ident", "to")}
            message.update({"id": room.next_id, "from": slot, "to": target})
            room.next_id += 1
            room.messages.append(message)
            if len(room.messages) > 500:
                del room.messages[:-500]
            self.condition.notify_all()
            return {"ok": True, "id": message["id"]}

    def poll(self, code: str, slot: int, ident: str, since: int,
             wait: float = 25.0) -> dict[str, Any]:
        deadline = time.monotonic() + max(0.0, min(25.0, wait))
        with self.condition:
            room = self._room(code)
            player = self._player(room, slot, ident)
            player.online = True
            player.last_seen = time.monotonic()
            while True:
                messages = [dict(message) for message in room.messages
                            if message["id"] > since
                            and message.get("to") in (None, slot)]
                if messages:
                    return {"ok": True, "messages": messages, "next": messages[-1]["id"],
                            "host_online": self._host_online(room)}
                left = deadline - time.monotonic()
                if left <= 0:
                    return {"ok": True, "messages": [], "next": since,
                            "host_online": self._host_online(room)}
                self.condition.wait(left)
                room = self._room(code)

    def leave(self, code: str, slot: int, ident: str) -> dict[str, Any]:
        with self.condition:
            room = self._room(code)
            player = self._player(room, slot, ident)
            player.online = False
            self.send(code, slot, ident, {"k": "bye"})
            self._broadcast(room, "lobby")
            return {"ok": True}

    def started(self, code: str, slot: int, ident: str) -> dict[str, Any]:
        with self.condition:
            room = self._room(code)
            self._player(room, slot, ident)
            if slot != 0:
                raise RelayError(403, "只有房主能开始游戏")
            room.started = True
            self._broadcast(room, "lobby")
            return {"ok": True, "room": code, "started": True}

    def _ticket(self, room: Room, slot: int) -> dict[str, Any]:
        return {"ok": True, "room": room.code, "slot": slot, "host": slot == 0,
                "ident": room.players[slot].ident, "started": room.started,
                "players": self._players(room)}

    def _broadcast(self, room: Room, kind: str) -> None:
        message = {"id": room.next_id, "from": 0, "to": None, "k": kind,
                   "players": self._players(room), "started": room.started}
        room.next_id += 1
        room.messages.append(message)
        self.condition.notify_all()

    @staticmethod
    def _players(room: Room) -> list[dict[str, Any]]:
        return [room.players[slot].public() for slot in sorted(room.players)]

    @staticmethod
    def _host_online(room: Room) -> bool:
        return 0 in room.players and room.players[0].online

    def _room(self, code: str) -> Room:
        room = self.rooms.get(code.upper())
        if room is None:
            raise RelayError(404, "房间不存在")
        return room

    @staticmethod
    def _ident(room: Room, ident: str) -> Player:
        player = next((p for p in room.players.values() if p.ident == ident), None)
        if player is None:
            raise RelayError(403, "身份标识不匹配")
        return player

    @staticmethod
    def _player(room: Room, slot: int, ident: str) -> Player:
        player = room.players.get(slot)
        if player is None or player.ident != ident:
            raise RelayError(403, "座位或身份标识不匹配")
        return player


class RelayError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class RelayHandler(BaseHTTPRequestHandler):
    server: RelayHTTPServer

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/ping":
            self._json({"ok": True, "service": "darkforest-relay", "time": time.time()})
            return
        if parsed.path == "/api/poll":
            query = parse_qs(parsed.query)
            try:
                result = self.server.state.poll(
                    self._one(query, "room"), int(self._one(query, "slot")),
                    self._one(query, "ident"), int(query.get("since", ["0"])[0]),
                    float(query.get("wait", ["25"])[0]),
                )
                self._json(result)
            except (RelayError, ValueError) as exc:
                self._error(exc)
            return
        self._json({"ok": False, "error": "接口不存在"}, 404)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            body = self._body()
            state = self.server.state
            if path == "/api/create":
                result = state.create(self._name(body), self._ident(body))
            elif path == "/api/join":
                result = state.join(self._code(body), self._name(body), self._ident(body))
            elif path == "/api/rejoin":
                result = state.rejoin(self._code(body), self._ident(body))
            elif path == "/api/room":
                result = state.room_info(self._code(body), self._ident(body))
            elif path == "/api/send":
                result = state.send(self._code(body), int(body.get("slot", -1)),
                                    self._ident(body), body)
            elif path == "/api/leave":
                result = state.leave(self._code(body), int(body.get("slot", -1)),
                                     self._ident(body))
            elif path == "/api/started":
                result = state.started(self._code(body), int(body.get("slot", -1)),
                                       self._ident(body))
            else:
                raise RelayError(404, "接口不存在")
            self._json(result)
        except (RelayError, ValueError, TypeError, json.JSONDecodeError) as exc:
            self._error(exc)

    def _body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > MAX_BODY:
            raise RelayError(413, "请求体为空或过大")
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(body, dict):
            raise RelayError(400, "JSON 顶层必须是对象")
        return body

    @staticmethod
    def _name(body: dict[str, Any]) -> str:
        return str(body.get("name") or "无名文明")[:40]

    @staticmethod
    def _ident(body: dict[str, Any]) -> str:
        ident = str(body.get("ident") or "")
        if len(ident) < 8:
            raise RelayError(400, "身份标识至少需要 8 个字符")
        return ident

    @staticmethod
    def _code(body: dict[str, Any]) -> str:
        return str(body.get("room") or "").upper()

    @staticmethod
    def _one(query: dict[str, list[str]], key: str) -> str:
        value = query.get(key, [""])[0]
        if not value:
            raise RelayError(400, f"缺少参数 {key}")
        return value

    def _error(self, exc: Exception) -> None:
        if isinstance(exc, RelayError):
            self._json({"ok": False, "error": exc.message}, exc.status)
        else:
            self._json({"ok": False, "error": str(exc) or "请求格式不正确"}, 400)

    def _json(self, data: dict[str, Any], status: int = 200) -> None:
        payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self._cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def log_message(self, format: str, *args: Any) -> None:
        return


class RelayHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int]) -> None:
        super().__init__(address, RelayHandler)
        self.state = RelayState()


class RelayServer:
    def __init__(self, host: str = "0.0.0.0", port: int = 8787) -> None:
        self.httpd = RelayHTTPServer((host, port))
        self.thread: threading.Thread | None = None

    @property
    def address(self) -> tuple[str, int]:
        return str(self.httpd.server_address[0]), int(self.httpd.server_address[1])

    def start(self) -> None:
        if self.thread is not None:
            return
        self.thread = threading.Thread(target=self.httpd.serve_forever,
                                       name="darkforest-relay", daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        if self.thread is not None:
            self.thread.join(timeout=3)
            self.thread = None

    def serve_forever(self) -> None:
        self.httpd.serve_forever()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m darkforest.server.relay")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8787)
    args = parser.parse_args(argv)
    server = RelayServer(args.host, args.port)
    print(f"黑暗森林中继服务器：http://{args.host}:{server.address[1]}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
