"""Run real TCP processes to verify routing, relocation, and node failure."""

import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest

from chord import BITS, SIZE, ChordError, between, endpoint, lookup, rpc
from client import send_message

ROOT = Path(__file__).resolve().parent


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def eventually(check, timeout=20):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            result = check()
            if result:
                return result
        except (ChordError, AssertionError, KeyError) as exc:
            last = exc
        time.sleep(0.2)
    raise AssertionError(f"Điều kiện chưa đạt sau {timeout}s. Lỗi gần nhất: {last}")


class Intervals(unittest.TestCase):
    def test_clockwise_wrap_and_boundaries(self):
        self.assertTrue(between(0, 12, 1))
        self.assertTrue(between(1, 12, 1, inclusive=True))
        self.assertFalse(between(1, 12, 1))
        self.assertFalse(between(12, 12, 1, inclusive=True))
        self.assertTrue(between(10, 8, 12, inclusive=True))
        self.assertFalse(between(13, 8, 12, inclusive=True))


class FourNodeDemo(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="lab2-test-")
        self.processes = {}
        self.handles = []
        ports = set()
        while len(ports) < 5:
            ports.add(free_port())
        self.ports = dict(zip([1, 4, 8, 12, 99], sorted(ports)))
        self.peers = {node: endpoint(f"127.0.0.1:{port}") for node, port in self.ports.items()}
        self.addCleanup(self.cleanup)

    def cleanup(self):
        for proc in self.processes.values():
            if proc.poll() is None:
                proc.terminate()
        for proc in self.processes.values():
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        for handle in self.handles:
            handle.close()
        self.temp.cleanup()

    def start(self, node, bootstrap=None, port=None):
        port = port or self.ports[node]
        peer = endpoint(f"127.0.0.1:{port}")
        path = Path(self.temp.name) / f"console-{node}-{port}.log"
        handle = path.open("w")
        self.handles.append(handle)
        command = [sys.executable, str(ROOT / "node.py"), "--id", str(node), "--port", str(port), "--log-dir", self.temp.name]
        if bootstrap:
            command += ["--bootstrap", f"127.0.0.1:{self.ports[bootstrap]}"]
        proc = subprocess.Popen(command, cwd=ROOT, stdout=handle, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONUNBUFFERED": "1"})
        self.processes[node] = proc
        def ready():
            if proc.poll() is not None:
                raise AssertionError(path.read_text())
            return rpc(peer, "PING")["ready"]
        eventually(ready)
        self.peers[node] = peer

    def ring_correct(self, ids):
        for index, node in enumerate(ids):
            state = rpc(self.peers[node], "STATUS")
            if not state["predecessor"] or state["predecessor"]["id"] != ids[index - 1]:
                return False
            if state["successors"][0]["id"] != ids[(index + 1) % len(ids)]:
                return False
            for i in range(BITS):
                start = (node + (1 << i)) % SIZE
                expected = next((n for n in ids if n >= start), ids[0])
                if state["fingers"][i]["peer"]["id"] != expected:
                    return False
        return True

    def test_three_scenarios(self):
        self.start(1)
        for node in [4, 8, 12]:
            self.start(node, bootstrap=1)
        eventually(lambda: self.ring_correct([1, 4, 8, 12]))
        # Every key, from every entry point, including wraparound and exact IDs.
        for entry in [1, 4, 8, 12]:
            for key in range(SIZE):
                owner, _ = lookup(self.peers[entry], key)
                expected = next((n for n in [1, 4, 8, 12] if n >= key), 1)
                self.assertEqual(owner["id"], expected)
        owner, trace = lookup(self.peers[1], 10)
        self.assertEqual([step["at"] for step in trace], [1, 8])
        self.assertEqual(owner["id"], 12)
        first = eventually(lambda: rpc(self.peers[1], "SEND", to=12, message="Xin chào D", timeout=10))
        self.assertTrue(first["ack"])
        self.assertEqual(rpc(self.peers[12], "STATUS")["inbox"][-1]["message"], "Xin chào D")
        self.assertEqual(rpc(self.peers[12], "STATUS")["inbox"][-1]["sender"], "N1")
        print("\nPASS 1: 4 node, toàn bộ 16 khóa, finger table và gửi tin có ACK.", flush=True)
        # Relocate D while preserving its Chord ID.
        self.processes[12].terminate()
        self.processes[12].wait(timeout=5)
        new_port = self.ports[99]
        self.start(12, bootstrap=1, port=new_port)
        restored = rpc(self.peers[12], "STATUS")
        self.assertEqual(restored["inbox"], [])
        self.assertEqual(restored["message_count"], 0)
        eventually(lambda: self.ring_correct([1, 4, 8, 12]))
        def delivered_to_new_address():
            result = send_message(self.peers[1], 12, "Đã tìm thấy nhà mới", "A")
            return result if result["destination"]["port"] == new_port else None
        eventually(delivered_to_new_address)
        print("PASS 2: D giữ ID 12, đổi port; tra cứu địa chỉ mới và gửi tin thành công.", flush=True)
        # Kill C, exercise a dead destination and connectivity among survivors.
        self.processes[8].kill()
        self.processes[8].wait(timeout=5)
        eventually(lambda: self.ring_correct([1, 4, 12]))
        eventually(lambda: send_message(self.peers[1], 12, "Vòng vẫn hoạt động", "A"))
        for key in range(SIZE):
            owner, _ = lookup(self.peers[4], key)
            expected = next((n for n in [1, 4, 12] if n >= key), 1)
            self.assertEqual(owner["id"], expected)
        with self.assertRaises(ChordError):
            send_message(self.peers[1], 8, "Bạn còn online không?", "A")
        # Repeated packets with the same message ID are acknowledged once.
        payload = dict(to=12, sender="A", message="Một tin", message_id="fixed-id")
        self.assertFalse(rpc(self.peers[12], "MESSAGE", **payload)["duplicate"])
        self.assertTrue(rpc(self.peers[12], "MESSAGE", **payload)["duplicate"])
        self.assertEqual(sum(m["message_id"] == "fixed-id" for m in rpc(self.peers[12], "STATUS")["inbox"]), 1)
        print("PASS 3: C ngắt đột ngột; vòng phục hồi, node sống gửi được, node chết báo lỗi.", flush=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
