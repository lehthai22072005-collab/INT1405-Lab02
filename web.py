"""Local dashboard: supervise real child processes, never simulate Chord state."""

import argparse
import atexit
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from functools import wraps
from pathlib import Path
import signal
import socket
import subprocess
import sys
import threading
import time

from flask import Flask, jsonify, render_template, request

from chord import BITS, SIZE, ChordError, lookup, rpc

ROOT = Path(__file__).resolve().parent
IDS = [1, 4, 8, 12]
NAMES = {1: "A", 4: "B", 8: "C", 12: "D"}


class Demo:
    def __init__(self, directory=ROOT, ports=None, web_port=5050):
        self.directory = Path(directory)
        self.logs = self.directory / "logs"
        self.logs.mkdir(parents=True, exist_ok=True)
        self.ports = dict(zip(IDS, ports or [5001, 5002, 5003, 5004]))
        self.web_port = web_port
        self.processes = {}
        self.lock = threading.RLock()
        self.operation_lock = threading.Lock()
        self.events = deque(maxlen=100)
        self.event_index = 0
        self.operation = None
        self.closed = False

    def event(self, kind, message):
        with self.lock:
            self.event_index += 1
            self.events.append(dict(id=self.event_index, kind=kind, message=message, timestamp=time.time()))

    def peer(self, node):
        return dict(host="127.0.0.1", port=self.ports[node])

    def running(self, node):
        proc = self.processes.get(node)
        return bool(proc and proc.poll() is None)

    def check_port(self, node, port):
        if type(port) is not int or not 1024 <= port <= 65535:
            raise ValueError("Chọn port từ 1024 đến 65535.")
        if port == self.web_port or any(self.ports[n] == port for n in IDS if n != node):
            raise ValueError("Port đang được dành cho dashboard hoặc node khác.")
        try:
            with socket.socket() as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("127.0.0.1", port))
        except OSError as exc:
            raise ValueError(f"Port {port} đang được dùng. Dừng node CLI cũ hoặc chọn port khác.") from exc

    def launch(self, node):
        if self.running(node):
            return
        self.check_port(node, self.ports[node])
        bootstrap = next((self.peer(n) for n in IDS if n != node and self.running(n)), None)
        args = [sys.executable, str(ROOT / "node.py"), "--id", str(node), "--port", str(self.ports[node]), "--log-dir", str(self.logs)]
        if bootstrap:
            args += ["--bootstrap", f"127.0.0.1:{bootstrap['port']}"]
        console = self.logs / f"console-{node}.log"
        with console.open("ab") as output:
            proc = subprocess.Popen(args, cwd=ROOT, stdout=output, stderr=subprocess.STDOUT)
        with self.lock:
            self.processes[node] = proc
        self.event("start", f"Khởi động {NAMES[node]} · ID {node} · port {self.ports[node]}")
        until = time.monotonic() + 12
        while time.monotonic() < until:
            if proc.poll() is not None:
                raise ChordError(f"Node {NAMES[node]} khởi động lỗi. " + console.read_text(errors="replace")[-700:])
            try:
                if rpc(self.peer(node), "PING")["ready"]:
                    return
            except ChordError:
                pass
            time.sleep(0.15)
        proc.terminate()
        proc.wait(timeout=4)
        raise ChordError(f"Node {node} chưa READY sau 12 giây.")

    def stop(self, node, crash=False):
        proc = self.processes.get(node)
        if proc and proc.poll() is None:
            proc.kill() if crash else proc.terminate()
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)
            self.event("crash" if crash else "stop", f"{'Ngắt đột ngột' if crash else 'Dừng'} {NAMES[node]} · ID {node}. Dữ liệu RAM của node đã mất.")

    def snapshots(self):
        def get(node):
            base = dict(id=node, name=NAMES[node], port=self.ports[node], online=False, state=None)
            if self.running(node):
                try:
                    state = rpc(self.peer(node), "STATUS", timeout=1.5)
                    return dict(base, online=state["ready"], state=state)
                except ChordError:
                    pass
            return base
        with ThreadPoolExecutor(max_workers=4) as pool:
            return list(pool.map(get, IDS))

    @staticmethod
    def stable(nodes):
        live = [n for n in nodes if n["online"]]
        ids = [n["id"] for n in live]
        if not live:
            return False
        for i, n in enumerate(live):
            state = n["state"]
            if state["successors"][0]["id"] != ids[(i + 1) % len(ids)]:
                return False
            if len(ids) > 1 and (not state["predecessor"] or state["predecessor"]["id"] != ids[i - 1]):
                return False
            for finger in state["fingers"]:
                target = next((node for node in ids if node >= finger["start"]), ids[0])
                if finger["peer"]["id"] != target:
                    return False
        return True

    def settle(self):
        until = time.monotonic() + 15
        while time.monotonic() < until:
            nodes = self.snapshots()
            if not any(self.running(n) for n in IDS) or self.stable(nodes):
                return True
            time.sleep(0.3)
        return False

    def state(self):
        nodes = self.snapshots()
        with self.lock:
            return dict(nodes=nodes, stable=self.stable(nodes), events=list(self.events), operation=self.operation)

    def close(self):
        if self.closed:
            return
        self.closed = True
        for node in IDS:
            self.stop(node)


def create_app(demo=None):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024
    demo = demo or Demo()
    app.demo = demo

    def action(label):
        def decorate(fn):
            @wraps(fn)
            def wrapped(*args, **kwargs):
                if not request.is_json:
                    return jsonify(error="Yêu cầu phải là JSON."), 400
                origin = request.headers.get("Origin")
                if origin and origin.rstrip("/") != request.host_url.rstrip("/"):
                    return jsonify(error="Nguồn yêu cầu không hợp lệ."), 403
                if not demo.operation_lock.acquire(blocking=False):
                    return jsonify(error="Đang thực hiện thao tác khác, vui lòng chờ."), 409
                with demo.lock:
                    demo.operation = label
                try:
                    body = request.get_json(silent=True)
                    if not isinstance(body, dict):
                        raise ValueError("Dữ liệu phải là JSON object.")
                    return jsonify(ok=True, **fn(body, *args, **kwargs))
                except (ValueError, ChordError, OSError) as exc:
                    demo.event("error", str(exc))
                    return jsonify(ok=False, error=str(exc)), 400
                finally:
                    with demo.lock:
                        demo.operation = None
                    demo.operation_lock.release()
            return wrapped
        return decorate

    def node_id(body, key="node"):
        value = body.get(key)
        if type(value) is not int or value not in IDS:
            raise ValueError("Chọn node ID 1, 4, 8 hoặc 12.")
        return value

    @app.get("/")
    def index():
        return render_template("dashboard.html")

    @app.get("/api/state")
    def state():
        return jsonify(demo.state())

    @app.get("/api/logs/<int:node>")
    def logs(node):
        if node not in IDS:
            return jsonify(error="Node không hợp lệ."), 404
        path = demo.logs / f"node-{node}.log"
        lines = []
        if path.exists():
            with path.open("rb") as stream:
                stream.seek(0, 2)
                stream.seek(max(0, stream.tell() - 24000))
                lines = stream.read().decode("utf-8", errors="replace").splitlines()[-60:]
        return jsonify(lines=lines)

    @app.post("/api/start")
    @action("Đang khởi động và ổn định vòng")
    def start(body):
        target = body.get("node", "all")
        ids = IDS if target == "all" else [node_id(body)]
        for node in ids:
            demo.launch(node)
        stable = demo.settle()
        demo.event("ready", "Các node đã khởi động. " + ("Vòng và finger table đã ổn định." if stable else "Vòng đang tiếp tục cập nhật."))
        return dict(stable=stable, message="Đã khởi động node.")

    @app.post("/api/stop")
    @action("Đang dừng node và chờ vòng phục hồi")
    def stop(body):
        node = node_id(body)
        demo.stop(node, crash=True)
        stable = demo.settle()
        return dict(stable=stable, message=f"Đã ngắt node {NAMES[node]}; các node còn lại {'đã ổn định' if stable else 'đang phục hồi'}.")

    @app.post("/api/stop-all")
    @action("Đang dừng các node")
    def stop_all(body):
        for node in reversed(IDS):
            demo.stop(node)
        return dict(message="Đã dừng 4 node. Hộp thư và registry trong RAM đã được xóa.")

    @app.post("/api/move")
    @action("Đang chuyển địa chỉ và cập nhật vòng")
    def move(body):
        node = node_id(body)
        port = body.get("port")
        if not demo.running(node):
            raise ValueError("Khởi động node trước khi chuyển địa chỉ.")
        if port == demo.ports[node]:
            raise ValueError("Port mới phải khác port hiện tại.")
        demo.check_port(node, port)
        old_port = demo.ports[node]
        demo.stop(node)
        demo.ports[node] = port
        try:
            demo.launch(node)
        except (ChordError, OSError, ValueError):
            demo.ports[node] = old_port
            demo.launch(node)
            raise
        stable = demo.settle()
        demo.event("move", f"{NAMES[node]} giữ ID {node}: {old_port} → {port}. Hộp thư bắt đầu lại; địa chỉ và định tuyến được cập nhật qua các node còn sống.")
        return dict(stable=stable, message=f"Đã chuyển {NAMES[node]} sang port {port}.")

    @app.post("/api/lookup")
    @action("Đang tra cứu Chord")
    def find(body):
        source = node_id(body, "source")
        if not demo.running(source):
            raise ValueError("Node nguồn đang tắt.")
        started = time.perf_counter()
        owner, trace = lookup(demo.peer(source), body.get("key"))
        demo.event("lookup", f"Node {source} tìm khóa {body['key']} → owner {owner['id']}.")
        return dict(owner=owner, trace=trace, elapsed_ms=round((time.perf_counter() - started) * 1000, 1))

    @app.post("/api/send")
    @action("Đang tìm địa chỉ và gửi tin")
    def send(body):
        source, target = node_id(body, "source"), node_id(body, "target")
        if not demo.running(source):
            raise ValueError("Node nguồn đang tắt.")
        started = time.perf_counter()
        result = rpc(demo.peer(source), "SEND", to=target, message=body.get("message"), timeout=12)
        demo.event("message", f"{NAMES[source]} → {NAMES[target]}: đã nhận ACK từ port {result['destination']['port']}; tin nằm trong RAM của node nhận.")
        return dict(result=result, elapsed_ms=round((time.perf_counter() - started) * 1000, 1))

    return app


def main():
    parser = argparse.ArgumentParser(description="Web demo Lab 2 trên máy cục bộ")
    parser.add_argument("--port", type=int, default=5050)
    args = parser.parse_args()
    demo = Demo(web_port=args.port)
    atexit.register(demo.close)
    def terminate(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, terminate)
    try:
        create_app(demo).run(host="127.0.0.1", port=args.port, threaded=True, use_reloader=False)
    finally:
        demo.close()


if __name__ == "__main__":
    main()
