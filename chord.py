"""Shared TCP protocol and textbook Chord lookup (Python standard library only)."""

import json
import socket

BITS = 4
SIZE = 1 << BITS
TIMEOUT = 0.8
MAX_LINE = 64 * 1024


class ChordError(Exception):
    pass


def endpoint(text):
    host, port = text.rsplit(":", 1)
    port = int(port)
    if not host or not 1 <= port <= 65535:
        raise ValueError("Địa chỉ phải có dạng host:port, port từ 1 đến 65535.")
    return {"host": host, "port": port}


def address(peer):
    return f"{peer['host']}:{peer['port']}"


def identity(peer):
    return peer["id"], peer["host"], peer["port"], peer["epoch"]


def between(value, start, end, inclusive=False):
    """Clockwise interval (start,end) or (start,end], including wraparound."""
    distance = (end - start) % SIZE
    position = (value - start) % SIZE
    if distance == 0:
        return inclusive or position != 0
    return 0 < position <= distance if inclusive else 0 < position < distance


def rpc(destination, op, *, timeout=TIMEOUT, **payload):
    try:
        with socket.create_connection((destination["host"], destination["port"]), timeout=timeout) as conn:
            conn.settimeout(timeout)
            conn.sendall((json.dumps({"op": op, **payload}, ensure_ascii=False) + "\n").encode())
            with conn.makefile("rb") as stream:
                raw = stream.readline(MAX_LINE + 1)
            if len(raw) > MAX_LINE or not raw.endswith(b"\n"):
                raise ChordError("Phản hồi TCP thiếu hoặc quá lớn.")
            response = json.loads(raw)
            if not response.get("ok"):
                raise ChordError(response.get("error", "Node trả lỗi."))
            return response
    except (OSError, ValueError) as exc:
        raise ChordError(f"Không liên lạc được {address(destination)}: {exc}") from exc


def lookup(entry, key):
    """Iterative find_successor: successor check, then closest preceding finger."""
    if type(key) is not int or not 0 <= key < SIZE:
        raise ChordError(f"Khóa phải là số nguyên từ 0 đến {SIZE - 1}.")
    current = entry
    trace = []
    visited = set()
    for _ in range(SIZE * 2):
        point = (current["host"], current["port"])
        if point in visited:
            raise ChordError("Vòng đang cập nhật, lookup gặp vòng lặp. Thử lại sau vài giây.")
        visited.add(point)
        step = rpc(current, "ROUTE", key=key)
        trace.append({"at": step["at"], "next": step["peer"], "reason": step["reason"]})
        if step["found"]:
            return step["peer"], trace
        current = step["peer"]
    raise ChordError("Lookup vượt giới hạn bước; vòng chưa ổn định.")
