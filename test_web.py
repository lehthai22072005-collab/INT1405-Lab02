"""Exercise dashboard actions and volatile inboxes against real node processes."""

import tempfile
import unittest

from chord import rpc
from test_lab2 import eventually, free_port
from web import Demo, create_app


class WebDemo(unittest.TestCase):
    def test_three_scenarios_and_ram_reset(self):
        with tempfile.TemporaryDirectory(prefix="lab2-web-test-") as directory:
            ports = set()
            while len(ports) < 5:
                ports.add(free_port())
            values = sorted(ports)
            demo = Demo(directory, ports=values[:4])
            self.addCleanup(demo.close)
            client = create_app(demo).test_client()
            try:
                self.assertEqual(client.get("/").status_code, 200)
                self.assertEqual(client.post("/api/start", json={}, headers={"Origin": "https://unrelated.example"}).status_code, 403)
                self.assertEqual(client.post("/api/start", json={"node": "all"}).status_code, 200)
                state = client.get("/api/state").json
                self.assertTrue(state["stable"])
                self.assertEqual(sum(n["online"] for n in state["nodes"]), 4)
                found = client.post("/api/lookup", json={"source": 1, "key": 10})
                self.assertEqual(found.json["owner"]["id"], 12)
                self.assertEqual([s["at"] for s in found.json["trace"]], [1, 8])
                sent = client.post("/api/send", json={"source": 1, "target": 12, "message": "Tin trong RAM trước khi chuyển nhà"})
                self.assertEqual(sent.status_code, 200, sent.json)
                old_epoch = rpc(demo.peer(12), "PING")["peer"]["epoch"]
                moved = client.post("/api/move", json={"node": 12, "port": values[4]})
                self.assertEqual(moved.status_code, 200, moved.json)
                self.assertGreater(rpc(demo.peer(12), "PING")["peer"]["epoch"], old_epoch)
                self.assertEqual(rpc(demo.peer(12), "STATUS")["inbox"], [])
                sent = client.post("/api/send", json={"source": 1, "target": 12, "message": "Gửi tới port mới"})
                self.assertEqual(sent.status_code, 200, sent.json)
                self.assertEqual(sent.json["result"]["destination"]["port"], values[4])
                # The message is acknowledged in RAM, then lost on process exit.
                delivered = client.post("/api/send", json={"source": 1, "target": 8, "message": "Tin RAM của C trước khi crash"})
                self.assertEqual(delivered.status_code, 200, delivered.json)
                stopped = client.post("/api/stop", json={"node": 8})
                self.assertEqual(stopped.status_code, 200, stopped.json)
                offline = next(n for n in client.get("/api/state").json["nodes"] if n["id"] == 8)
                self.assertFalse(offline["online"])
                self.assertNotIn("saved_inbox", offline)
                self.assertEqual(client.post("/api/send", json={"source": 1, "target": 8, "message": "C còn đó không?"}).status_code, 400)
                survived = client.post("/api/send", json={"source": 1, "target": 12, "message": "Các node sống vẫn gửi được"})
                self.assertEqual(survived.status_code, 200, survived.json)
                restarted = client.post("/api/start", json={"node": 8})
                self.assertEqual(restarted.status_code, 200, restarted.json)
                self.assertEqual(rpc(demo.peer(8), "STATUS")["inbox"], [])
                self.assertEqual(client.post("/api/send", json={"source": 1, "target": 8, "message": "C đã online lại"}).status_code, 200)
                self.assertEqual(rpc(demo.peer(8), "STATUS")["inbox"][-1]["message"], "C đã online lại")
                self.assertEqual(client.get("/api/logs/8").status_code, 200)
                self.assertEqual(client.post("/api/move", json={"node": 12, "port": demo.ports[1]}).status_code, 400)
                self.assertTrue(demo.running(12))
                self.assertEqual(client.post("/api/stop-all", json={}).status_code, 200)
                self.assertFalse(any(n["online"] for n in client.get("/api/state").json["nodes"]))
                self.assertFalse(list(demo.directory.rglob("*.sqlite3")))
                print("\nPASS WEB: lookup/send, đổi port, crash/restart mất inbox cũ rồi nhận tin mới; không tạo DB.", flush=True)
            finally:
                demo.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
