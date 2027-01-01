"""CLI frontend for the four independent TCP nodes."""

import argparse
import json
import time
import uuid

from chord import SIZE, ChordError, address, endpoint, lookup, rpc


def resolve(entry, target):
    owner, trace = lookup(entry, target)
    result = rpc(owner, "GET", key=target)
    record = result["record"]
    if record is None:
        raise ChordError(f"Chưa có bản ghi địa chỉ cho node {target}; đợi vòng đồng bộ rồi thử lại.")
    return record, owner, trace


def send_message(entry, target, message, sender="client"):
    record, owner, trace = resolve(entry, target)
    message_id = str(uuid.uuid4())
    try:
        result = rpc(record, "MESSAGE", to=target, sender=sender, message=message, message_id=message_id)
    except ChordError as exc:
        raise ChordError(f"Node đích {target} không phản hồi tại {address(record)}. Tin chưa được xác nhận. {exc}") from exc
    return dict(destination=record, owner=owner, trace=trace, ack=result["ack"])


def show_trace(trace):
    for step in trace:
        peer = step["next"]
        print(f"  N{step['at']} → N{peer['id']} ({address(peer)}) | {step['reason']}")


def main():
    parser = argparse.ArgumentParser(description="Tra cứu Chord, xem finger table và gửi tin TCP.")
    parser.add_argument("--entry", default="127.0.0.1:5001", help="Node vào vòng (mặc định A)")
    parser.add_argument("--json", action="store_true", help="In kết quả JSON")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="Xem predecessor, successors, finger table và registry")
    commands.add_parser("inbox", help="Xem tin đã nhận của entry node")
    find = commands.add_parser("lookup", help="Tìm node quản lý một khóa")
    find.add_argument("key", type=int, choices=range(SIZE))
    locate = commands.add_parser("find", help="Tìm địa chỉ đăng ký của một node")
    locate.add_argument("target", type=int, choices=range(SIZE))
    send = commands.add_parser("send", help="Tra cứu địa chỉ rồi gửi tin và chờ ACK")
    send.add_argument("--to", type=int, required=True, choices=range(SIZE))
    send.add_argument("--message", required=True)
    args = parser.parse_args()
    started = time.perf_counter()
    try:
        entry = endpoint(args.entry)
        if args.command in ("status", "inbox"):
            result = rpc(entry, "STATUS")
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0
            if args.command == "inbox":
                for item in result["inbox"]:
                    print(f"{item['sender']}: {item['message']}")
                if not result["inbox"]:
                    print("Chưa có tin nhắn.")
                return 0
            me = result["peer"]
            print(f"NODE {me['id']} | {address(me)}")
            pred = result["predecessor"]
            print(f"Predecessor: {pred['id'] if pred else 'chưa xác định'}")
            print("Successor list: " + " → ".join(str(p["id"]) for p in result["successors"]))
            print("Finger table (start → successor(start)):")
            for finger in result["fingers"]:
                peer = finger["peer"]
                print(f"  +{1 << (finger['index'] - 1):2} | start={finger['start']:2} → N{peer['id']} {address(peer)}")
            print("Registry đang giữ (gồm bản sao):")
            for key, value in sorted(result["registry"].items(), key=lambda item: int(item[0])):
                print(f"  key={key} → {address(value)} | epoch={value['epoch']}")
            return 0
        if args.command == "lookup":
            owner, trace = lookup(entry, args.key)
            result = dict(key=args.key, owner=owner, trace=trace)
        elif args.command == "find":
            record, owner, trace = resolve(entry, args.target)
            result = dict(destination=record, owner=owner, trace=trace)
        else:
            result = rpc(entry, "SEND", to=args.to, message=args.message, timeout=10)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print("ĐƯỜNG ĐI LOOKUP:")
            show_trace(result["trace"])
            if "destination" in result:
                print(f"Địa chỉ đích: {address(result['destination'])} (Node {result['destination']['id']})")
            else:
                print(f"Khóa {args.key} do node {result['owner']['id']} quản lý.")
            if "ack" in result:
                print(f"ĐÃ NHẬN ACK: {result['ack']}")
            print(f"Thời gian: {(time.perf_counter() - started) * 1000:.1f} ms")
    except (ChordError, ValueError) as exc:
        print(f"LỖI: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
