"""One independently running Chord node, registry replica, and message receiver."""

import argparse
import json
import logging
from pathlib import Path
import signal
import socketserver
import threading
import time
import uuid

from chord import BITS, SIZE, MAX_LINE, ChordError, address, between, endpoint, identity, lookup, rpc

LOG = logging.getLogger("lab2")


def checked_peer(peer):
    if not isinstance(peer, dict):
        raise ValueError("Thông tin node phải là object.")
    if type(peer.get("id")) is not int or not 0 <= peer["id"] < SIZE:
        raise ValueError("Node ID phải từ 0 đến 15.")
    if not isinstance(peer.get("host"), str) or not peer["host"]:
        raise ValueError("Host không hợp lệ.")
    if type(peer.get("port")) is not int or not 1 <= peer["port"] <= 65535:
        raise ValueError("Port không hợp lệ.")
    if type(peer.get("epoch")) is not int or peer["epoch"] < 0:
        raise ValueError("Epoch không hợp lệ.")
    return {k: peer[k] for k in ("id", "host", "port", "epoch")}


class Node:
    def __init__(self, node_id, host, port):
        self.me = dict(id=node_id, host=host, port=port, epoch=time.monotonic_ns())
        self.lock = threading.RLock()
        self.successors = [self.me]
        self.predecessor = None
        self.fingers = [self.me] * BITS
        self.registry = {}
        self.inbox = []
        self.seen_messages = set()
        self.message_count = 0
        self.seen_moves = set()
        self.stop = threading.Event()
        self.ready = False

    def contacts(self):
        with self.lock:
            peers = self.successors + self.fingers + ([self.predecessor] if self.predecessor else [])
        return list({identity(p): p for p in peers if p["id"] != self.me["id"]}.values())

    def forget(self, peer):
        with self.lock:
            matches = lambda p: identity(p) == identity(peer)
            self.successors = [p for p in self.successors if not matches(p)] or [self.me]
            self.fingers = [self.me if matches(p) else p for p in self.fingers]
            if self.predecessor and matches(self.predecessor):
                self.predecessor = None

    def live_successor(self):
        # Keep multiple successors; fingers/predecessor are a fallback for this
        # small lab when the immediate successor has disappeared.
        candidates = self.contacts()
        candidates.sort(key=lambda p: (p["id"] - self.me["id"]) % SIZE)
        for peer in candidates:
            try:
                rpc(peer, "PING")
                with self.lock:
                    others = [p for p in self.successors if p["id"] not in (self.me["id"], peer["id"])]
                    self.successors = [peer] + others[:2]
                return peer
            except ChordError:
                LOG.warning("TIMEOUT node=%s address=%s; bỏ tham chiếu lỗi", peer["id"], address(peer))
                self.forget(peer)
        with self.lock:
            self.successors = [self.me]
        return self.me

    def join(self, bootstrap):
        # Detect an active duplicate ID. A stopped node can rejoin with a new
        # epoch and address, but two live nodes may not share one Chord ID.
        existing, _ = lookup(bootstrap, self.me["id"])
        if existing["id"] == self.me["id"]:
            try:
                rpc(existing, "PING")
            except ChordError:
                pass
            else:
                raise ChordError("ID này đã có node đang chạy. Dừng node cũ trước khi chuyển địa chỉ.")
        successor, _ = lookup(bootstrap, (self.me["id"] + 1) % SIZE)
        with self.lock:
            self.successors = [successor]
            self.fingers = [successor] * BITS
        rpc(successor, "NOTIFY", peer=self.me)
        # Address changes are explicitly announced through known routing peers.
        # This is a lab extension: classic Chord does not define stable node IDs
        # across arbitrary IP changes by itself.
        rpc(bootstrap, "MOVE", peer=self.me, token=str(uuid.uuid4()), ttl=SIZE)
        LOG.info("JOIN qua %s; successor=%s", address(bootstrap), successor["id"])

    def notify(self, peer):
        with self.lock:
            previous = self.predecessor
            if previous and previous["id"] == peer["id"] and previous["epoch"] > peer["epoch"]:
                return
            if previous is None or previous["id"] == peer["id"] or between(peer["id"], previous["id"], self.me["id"]):
                self.predecessor = peer
            if self.successors[0]["id"] == self.me["id"] and peer["id"] != self.me["id"]:
                self.successors = [peer]

    def move(self, peer, token, ttl):
        with self.lock:
            if token in self.seen_moves:
                return
            self.seen_moves.add(token)
            # Bound duplicate-suppression state for long-running demos.
            if len(self.seen_moves) > 2048:
                self.seen_moves = {token}
            contacts = self.contacts()
            def replace(old):
                return peer if old["id"] == peer["id"] and peer["epoch"] > old["epoch"] else old
            self.successors = [replace(p) for p in self.successors]
            self.fingers = [replace(p) for p in self.fingers]
            if self.predecessor:
                self.predecessor = replace(self.predecessor)
            old = self.registry.get(str(peer["id"]))
            if old and peer["epoch"] > old["epoch"]:
                self.put_record(peer)
        LOG.info("ADDRESS_UPDATE id=%s address=%s epoch=%s", peer["id"], address(peer), peer["epoch"])
        if ttl > 0:
            def propagate():
                for contact in contacts:
                    if contact["id"] in (peer["id"], self.me["id"]):
                        continue
                    try:
                        rpc(contact, "MOVE", peer=peer, token=token, ttl=ttl - 1)
                    except ChordError:
                        pass
            threading.Thread(target=propagate, daemon=True).start()

    def route(self, key):
        successor = self.live_successor()
        if key == self.me["id"] or successor["id"] == self.me["id"]:
            return dict(found=True, peer=self.me, at=self.me["id"], reason="Node hiện tại quản lý khóa")
        if between(key, self.me["id"], successor["id"], inclusive=True):
            return dict(found=True, peer=successor, at=self.me["id"], reason="Khóa thuộc (node hiện tại, successor]")
        with self.lock:
            fingers = list(self.fingers)
        # Descending fingers: closest_preceding_finger from the textbook.
        for peer in reversed(fingers):
            if peer["id"] != self.me["id"] and between(peer["id"], self.me["id"], key):
                try:
                    rpc(peer, "PING")
                    LOG.info("LOOKUP key=%s -> finger node=%s", key, peer["id"])
                    return dict(found=False, peer=peer, at=self.me["id"], reason="Closest preceding finger")
                except ChordError:
                    self.forget(peer)
        return dict(found=False, peer=successor, at=self.me["id"], reason="Fallback successor")

    def put_record(self, record):
        record = checked_peer(record)
        with self.lock:
            old = self.registry.get(str(record["id"]))
            if old is None or record["epoch"] >= old["epoch"]:
                self.registry[str(record["id"])] = record

    def publish(self, record):
        owner, _ = lookup(self.me, record["id"])
        rpc(owner, "STORE", record=record, replicate=True)

    def maintenance(self):
        finger_index = 0
        tick = 0
        while not self.stop.wait(0.5):
            try:
                successor = self.live_successor()
                if successor["id"] != self.me["id"]:
                    info = rpc(successor, "INFO")
                    candidate = info["predecessor"]
                    if candidate and candidate["id"] != self.me["id"] and between(candidate["id"], self.me["id"], successor["id"]):
                        try:
                            rpc(candidate, "PING")
                            successor = candidate
                            info = rpc(successor, "INFO")
                        except ChordError:
                            pass
                    with self.lock:
                        peers = [successor] + info["successors"]
                        unique = {p["id"]: p for p in reversed(peers) if p["id"] != self.me["id"]}
                        ordered = sorted(unique.values(), key=lambda p: (p["id"] - self.me["id"]) % SIZE)
                        self.successors = ordered[:3] or [self.me]
                    rpc(successor, "NOTIFY", peer=self.me)
                with self.lock:
                    predecessor = self.predecessor
                if predecessor and predecessor["id"] != self.me["id"]:
                    try:
                        rpc(predecessor, "PING")
                    except ChordError:
                        self.forget(predecessor)
                key = (self.me["id"] + (1 << finger_index)) % SIZE
                finger, _ = lookup(self.me, key)
                with self.lock:
                    self.fingers[finger_index] = finger
                finger_index = (finger_index + 1) % BITS
                # Re-publish registry records so ownership/replicas adapt after
                # joins and crashes. Keep last-known offline records to give a
                # useful destination-unavailable error rather than inventing IPs.
                if tick % 6 == 0:
                    self.put_record(self.me)
                    with self.lock:
                        records = list(self.registry.values())
                    for record in records:
                        try:
                            self.publish(record)
                        except ChordError:
                            pass
                tick += 1
            except (ChordError, OSError) as exc:
                LOG.warning("STABILIZE: %s", exc)

    def handle(self, data):
        if not isinstance(data, dict):
            raise ValueError("Yêu cầu phải là JSON object.")
        op = data.get("op")
        if op == "PING":
            return {"peer": self.me, "ready": self.ready}
        if op in ("INFO", "STATUS"):
            with self.lock:
                result = dict(peer=self.me, predecessor=self.predecessor, successors=list(self.successors))
                if op == "STATUS":
                    result.update(
                        fingers=[dict(index=i + 1, start=(self.me["id"] + (1 << i)) % SIZE, peer=p) for i, p in enumerate(self.fingers)],
                        registry=dict(self.registry), inbox=list(self.inbox),
                        message_count=self.message_count, ready=self.ready,
                    )
                return result
        if op == "ROUTE":
            key = data.get("key")
            if type(key) is not int or not 0 <= key < SIZE:
                raise ValueError("Khóa phải từ 0 đến 15.")
            if not self.ready:
                raise ChordError("Node đang tham gia vòng, vui lòng thử lại.")
            return self.route(key)
        if op == "NOTIFY":
            self.notify(checked_peer(data.get("peer")))
            return {}
        if op == "MOVE":
            peer = checked_peer(data.get("peer"))
            ttl, token = data.get("ttl"), data.get("token")
            if type(ttl) is not int or not 0 <= ttl <= SIZE or not isinstance(token, str) or len(token) > 100:
                raise ValueError("Thông báo địa chỉ không hợp lệ.")
            self.move(peer, token, ttl)
            return {}
        if op == "STORE":
            record = checked_peer(data.get("record"))
            self.put_record(record)
            if data.get("replicate") is True:
                with self.lock:
                    targets = [p for p in self.successors if p["id"] != self.me["id"]][:2]
                # Reply promptly; replication is best-effort and eventual.
                def replicate():
                    for peer in targets:
                        try:
                            rpc(peer, "STORE", record=record, replicate=False)
                        except ChordError:
                            pass
                threading.Thread(target=replicate, daemon=True).start()
            return {}
        if op == "GET":
            key = data.get("key")
            if type(key) is not int or not 0 <= key < SIZE:
                raise ValueError("Khóa phải từ 0 đến 15.")
            with self.lock:
                record = self.registry.get(str(key))
            return {"record": record}
        if op == "MESSAGE":
            if data.get("to") != self.me["id"]:
                raise ValueError("Tin nhắn đến sai Node ID.")
            message, message_id, sender = data.get("message"), data.get("message_id"), data.get("sender")
            if not isinstance(message, str) or not message.strip() or len(message) > 1000:
                raise ValueError("Tin nhắn phải có 1–1.000 ký tự.")
            if not isinstance(message_id, str) or len(message_id) > 100:
                raise ValueError("Message ID không hợp lệ.")
            if not isinstance(sender, str) or len(sender) > 80:
                raise ValueError("Tên người gửi không hợp lệ.")
            with self.lock:
                duplicate = message_id in self.seen_messages
                if not duplicate:
                    self.seen_messages.add(message_id)
                    self.message_count += 1
                    self.inbox.append(dict(message_id=message_id, sender=sender, message=message, received_at=time.time()))
                    self.inbox = self.inbox[-10:]
            if not duplicate:
                LOG.info("RECEIVED from=%s message=%r", sender, message)
            return {"ack": message_id, "duplicate": duplicate, "receiver": self.me}
        if op == "SEND":
            # The entry node itself performs DHT lookup and opens the outgoing
            # message socket. client.py is only a CLI controller, not a 5th node.
            from client import send_message
            target, message = data.get("to"), data.get("message")
            if type(target) is not int or not 0 <= target < SIZE:
                raise ValueError("Node đích phải từ 0 đến 15.")
            if not isinstance(message, str) or not message.strip() or len(message) > 1000:
                raise ValueError("Tin nhắn phải có 1–1.000 ký tự.")
            result = send_message(self.me, target, message, f"N{self.me['id']}")
            LOG.info("SENT to=%s address=%s ACK=%s", target, address(result["destination"]), result["ack"])
            return result
        raise ValueError("Operation không được hỗ trợ.")


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(2)
        try:
            raw = self.rfile.readline(MAX_LINE + 1)
            if len(raw) > MAX_LINE or not raw.endswith(b"\n"):
                raise ValueError("Yêu cầu thiếu newline hoặc lớn hơn 64 KiB.")
            payload = json.loads(raw)
            result = {"ok": True, **self.server.node.handle(payload)}
        except (ValueError, ChordError, OSError, KeyError, TypeError) as exc:
            result = {"ok": False, "error": str(exc)}
        try:
            self.wfile.write((json.dumps(result, ensure_ascii=False) + "\n").encode())
        except OSError:
            pass


def main():
    parser = argparse.ArgumentParser(description="Chạy một node Chord 4-bit bằng TCP socket.")
    parser.add_argument("--id", type=int, required=True, choices=range(SIZE))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--bootstrap", help="host:port của một node đang chạy; bỏ trống để tạo vòng")
    parser.add_argument("--log-dir", default="logs")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Port phải từ 1 đến 65535.")
    Path(args.log_dir).mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format=f"%(asctime)s [N{args.id}] %(message)s", datefmt="%H:%M:%S", handlers=[logging.StreamHandler(), logging.FileHandler(Path(args.log_dir) / f"node-{args.id}.log", encoding="utf-8")])
    node = Node(args.id, args.host, args.port)
    try:
        server = Server((args.host, args.port), Handler)
    except OSError as exc:
        parser.exit(1, f"Không mở được socket: {exc}\n")
    server.node = node
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        if args.bootstrap:
            node.join(endpoint(args.bootstrap))
        node.ready = True
        node.put_record(node.me)
        threading.Thread(target=node.maintenance, daemon=True).start()
        LOG.info("READY id=%s address=%s; Ctrl+C để dừng", args.id, address(node.me))
        def stop(*_):
            node.stop.set()
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        node.stop.wait()
    except (ChordError, ValueError) as exc:
        LOG.error("JOIN_FAILED: %s", exc)
        return 1
    finally:
        node.stop.set()
        server.shutdown()
        server.server_close()
        LOG.info("STOPPED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
