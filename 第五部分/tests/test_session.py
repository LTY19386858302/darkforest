from __future__ import annotations

import time
import unittest

from darkforest.core import api
from darkforest.core.demo import make_demo_game
from darkforest.net.client import RelayClient
from darkforest.net.session import MultiplayerSession
from darkforest.server.relay import RelayServer


class TestMultiplayerSession(unittest.TestCase):
    def setUp(self) -> None:
        self.server = RelayServer("127.0.0.1", 0)
        self.server.start()
        url = f"http://127.0.0.1:{self.server.address[1]}"
        self.host = MultiplayerSession(make_demo_game(seed=11), RelayClient(url, "房主"))
        self.guest = MultiplayerSession(make_demo_game(seed=11), RelayClient(url, "客人"))

    def tearDown(self) -> None:
        self.host.client.close()
        self.guest.client.close()
        self.server.close()

    def pump(self, session: MultiplayerSession, predicate, timeout: float = 5.0):
        deadline = time.monotonic() + timeout
        seen = []
        while time.monotonic() < deadline:
            events = session.drain()
            seen.extend(events)
            for event in events:
                if predicate(event):
                    return event
            time.sleep(0.02)
        self.fail(f"等待联机事件超时：{seen}")

    def test_start_order_ready_and_snapshot_roundtrip(self) -> None:
        self.host.create()
        room = self.host.client.room
        self.guest.join(room)
        self.host.players = list(self.host.client.room_info()["players"])
        self.host.start()
        snapshot = self.pump(self.guest, lambda event: event[0] == "snapshot")
        self.guest.game = api.from_json(snapshot[1])
        self.assertEqual(self.guest.game.player().id, 1)

        self.guest.submit_order({"action": "research", "key": "basics"})
        self.pump(self.host, lambda event: event[0] == "events")
        self.assertEqual(self.host.game.civs[1].researching, "basics")
        self.pump(self.guest, lambda event: event[0] == "snapshot"
                    and event[1]["civs"][1]["researching"] == "basics")

        self.guest.end_turn()
        self.pump(self.host, lambda event: event[0] == "ready")
        self.assertEqual(self.host.game.turn, 1)
        events = self.host.end_turn()
        self.assertTrue(events)
        self.assertEqual(self.host.game.turn, 2)
        self.pump(self.guest, lambda event: event[0] == "snapshot" and event[1]["turn"] == 2)


if __name__ == "__main__":
    unittest.main()
