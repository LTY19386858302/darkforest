"""HTTP 客户端、后台长轮询与重连信息。"""

from __future__ import annotations

import contextlib
import json
import queue
import secrets
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib import error, request


@dataclass(slots=True)
class ConnectionInfo:
    server: str
    room: str
    slot: int
    ident: str
    name: str
    host: bool = False


class RelayClient:
    def __init__(self, server: str, name: str = "人类", ident: str | None = None) -> None:
        self.server = server.rstrip("/")
        self.name = name
        self.ident = ident or secrets.token_hex(16)
        self.room = ""
        self.slot = -1
        self.host = False
        self.since = 0
        self.events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._stop = threading.Event()
        self._poll_thread: threading.Thread | None = None
        self._send_thread: threading.Thread | None = None
        self._outbox: queue.Queue[dict[str, Any] | None] = queue.Queue()

    def ping(self) -> dict[str, Any]:
        return self._request("GET", "/api/ping", timeout=5)

    def create(self) -> dict[str, Any]:
        result = self._request("POST", "/api/create", {"name": self.name, "ident": self.ident})
        self._accept_ticket(result)
        return result

    def join(self, room: str) -> dict[str, Any]:
        result = self._request("POST", "/api/join",
                               {"room": room.upper(), "name": self.name, "ident": self.ident})
        self._accept_ticket(result)
        return result

    def rejoin(self, room: str, slot: int | None = None) -> dict[str, Any]:
        result = self._request("POST", "/api/rejoin", {"room": room.upper(), "ident": self.ident})
        self._accept_ticket(result)
        return result

    def room_info(self) -> dict[str, Any]:
        return self._request("POST", "/api/room", {"room": self.room, "ident": self.ident})

    def start_game(self) -> dict[str, Any]:
        return self._request("POST", "/api/started", self._auth())

    def send(self, kind: str, *, to: int | None = None, **payload: Any) -> dict[str, Any]:
        body = self._auth()
        body.update(payload)
        body.update({"k": kind, "to": to})
        return self._request("POST", "/api/send", body)

    def send_async(self, kind: str, *, to: int | None = None, **payload: Any) -> None:
        body = self._auth()
        body.update(payload)
        body.update({"k": kind, "to": to})
        self._outbox.put(body)
        if self._send_thread is None or not self._send_thread.is_alive():
            self._send_thread = threading.Thread(target=self._send_loop,
                                                 name="darkforest-send", daemon=True)
            self._send_thread.start()

    def start_polling(self) -> None:
        if self._poll_thread is not None and self._poll_thread.is_alive():
            return
        self._stop.clear()
        self._poll_thread = threading.Thread(target=self._poll_loop,
                                             name="darkforest-poll", daemon=True)
        self._poll_thread.start()

    def leave(self) -> None:
        if self.room and self.slot >= 0:
            with contextlib.suppress(OSError, ValueError):
                self._request("POST", "/api/leave", self._auth(), timeout=3)
        self.close()

    def close(self) -> None:
        self._stop.set()
        self._outbox.put(None)

    def info(self) -> ConnectionInfo:
        return ConnectionInfo(self.server, self.room, self.slot, self.ident, self.name, self.host)

    def _accept_ticket(self, result: dict[str, Any]) -> None:
        self.room = str(result["room"])
        self.slot = int(result["slot"])
        self.host = bool(result.get("host", self.slot == 0))
        self.since = 0

    def _auth(self) -> dict[str, Any]:
        return {"room": self.room, "slot": self.slot, "ident": self.ident}

    def _poll_loop(self) -> None:
        failures = 0
        while not self._stop.is_set() and self.room:
            query = (f"room={self.room}&slot={self.slot}&ident={self.ident}"
                     f"&since={self.since}&wait=25")
            try:
                result = self._request("GET", f"/api/poll?{query}", timeout=30)
                self.since = max(self.since, int(result.get("next", self.since)))
                failures = 0
                self.events.put(("messages", result.get("messages", [])))
                self.events.put(("host", bool(result.get("host_online", True))))
            except (OSError, ValueError) as exc:
                failures += 1
                self.events.put(("error", f"连接中断，正在重试：{exc}"))
                if self._stop.wait(min(8.0, 2.0 ** failures)):
                    break
        self.events.put(("status", "连接已关闭"))

    def _send_loop(self) -> None:
        while not self._stop.is_set():
            body = self._outbox.get()
            if body is None:
                break
            try:
                self._request("POST", "/api/send", body, timeout=8)
            except (OSError, ValueError) as exc:
                self.events.put(("error", f"消息发送失败：{exc}"))

    def _request(self, method: str, path: str, body: dict[str, Any] | None = None,
                 timeout: float = 10) -> dict[str, Any]:
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = request.Request(self.server + path, data=data, method=method,
                              headers={"Content-Type": "application/json"})
        try:
            with request.urlopen(req, timeout=timeout) as response:
                result = json.loads(response.read().decode("utf-8"))
        except error.HTTPError as exc:
            try:
                detail = json.loads(exc.read().decode("utf-8")).get("error", str(exc))
            except (json.JSONDecodeError, UnicodeDecodeError):
                detail = str(exc)
            raise ValueError(detail) from exc
        except error.URLError as exc:
            raise OSError(str(exc.reason)) from exc
        if not isinstance(result, dict) or not result.get("ok"):
            raise ValueError(str(result.get("error", "服务器返回异常")))
        return result


def save_connection(info: ConnectionInfo, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(info.__dict__ if hasattr(info, "__dict__") else {
        "server": info.server, "room": info.room, "slot": info.slot,
        "ident": info.ident, "name": info.name, "host": info.host,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def load_connection(path: Path) -> ConnectionInfo | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return ConnectionInfo(str(data["server"]), str(data["room"]), int(data["slot"]),
                              str(data["ident"]), str(data["name"]), bool(data.get("host")))
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None
