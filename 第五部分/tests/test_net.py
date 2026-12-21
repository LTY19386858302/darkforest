from __future__ import annotations

import http.client
import unittest

from darkforest.core import api
from darkforest.core.demo import make_demo_game
from darkforest.net.client import RelayClient
from darkforest.net.orders import apply_order
from darkforest.server.relay import RelayServer


class TestSnapshotAndOrders(unittest.TestCase):
    def test_snapshot_hides_unseen_units_and_private_economy(self) -> None:
        game = make_demo_game()
        game.units[0].q, game.units[0].r = 0, 0
        data = api.snapshot_for(game, 0)
        view = api.from_json(data)
        self.assertEqual(view.player().id, 0)
        self.assertEqual(view.civ(1).energy, 120)
        self.assertNotIn(game.units[2].id, [unit.id for unit in view.units])
        self.assertIsNone(view.tile(4, -2).owner)

    def test_observer_receives_public_map(self) -> None:
        view = api.from_json(api.snapshot_for(make_demo_game(), -1))
        self.assertEqual(len(view.units), 3)
        self.assertTrue(all(not civ.is_player and civ.energy == 120 for civ in view.civs))

    def test_remote_winner_is_visible_to_both_seats(self) -> None:
        game = make_demo_game()
        game.over = True
        game.winner = 1
        self.assertFalse(api.from_json(api.snapshot_for(game, 0)).won)
        self.assertTrue(api.from_json(api.snapshot_for(game, 1)).won)

    def test_order_cannot_control_another_civilization(self) -> None:
        game = make_demo_game()
        game.civs[1].human = True
        with self.assertRaises(ValueError):
            apply_order(game, 1, {"action": "move", "unit": game.units[0].id, "tile": [2, 0]})
        events = apply_order(game, 1, {"action": "research", "key": "basics"})
        self.assertTrue(events)
        self.assertEqual(game.civs[1].researching, "basics")


class TestRelay(unittest.TestCase):
    def setUp(self) -> None:
        self.server = RelayServer("127.0.0.1", 0)
        self.server.start()
        self.url = f"http://127.0.0.1:{self.server.address[1]}"
        self.clients: list[RelayClient] = []

    def tearDown(self) -> None:
        for client in self.clients:
            client.close()
        self.server.close()

    def client(self, name: str) -> RelayClient:
        client = RelayClient(self.url, name)
        self.clients.append(client)
        return client

    def test_nine_endpoints_and_background_delivery(self) -> None:
        host = self.client("房主")
        guest = self.client("客人")
        self.assertTrue(host.ping()["ok"])
        created = host.create()
        self.assertEqual(created["slot"], 0)
        joined = guest.join(created["room"])
        self.assertEqual(joined["slot"], 1)
        self.assertEqual(len(host.room_info()["players"]), 2)
        host.start_polling()
        guest.start_polling()
        host.start_game()
        host.send("turn", to=1, snapshot={"turn": 2})

        deadline = 20
        while deadline:
            kind, payload = guest.events.get(timeout=5)
            if kind == "messages" and any(message.get("k") == "turn" for message in payload):
                message = next(message for message in payload if message.get("k") == "turn")
                self.assertEqual(message["snapshot"], {"turn": 2})
                break
            deadline -= 1
        else:
            self.fail("客人没有收到房主快照")

        guest.leave()
        rejoined = guest.rejoin(created["room"])
        self.assertEqual(rejoined["slot"], 1)
        guest.close()
        host.close()

    def test_cors_preflight_and_rejected_identity(self) -> None:
        connection = http.client.HTTPConnection("127.0.0.1", self.server.address[1], timeout=3)
        connection.request("OPTIONS", "/api/create")
        response = connection.getresponse()
        self.assertEqual(response.status, 204)
        self.assertEqual(response.getheader("Access-Control-Allow-Origin"), "*")
        response.read()
        connection.close()

        host = self.client("房主")
        created = host.create()
        intruder = RelayClient(self.url, "冒名者", "not-the-same-ident")
        self.clients.append(intruder)
        intruder.room = created["room"]
        intruder.slot = 0
        with self.assertRaises(ValueError):
            intruder.room_info()


if __name__ == "__main__":
    unittest.main()
