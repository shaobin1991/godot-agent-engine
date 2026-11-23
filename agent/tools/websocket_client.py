"""Local WebSocket RPC example. Install requirements-test.txt first."""

import argparse
import json
from pathlib import Path

from websockets.sync.client import connect


def connect_rpc(url):
    return connect(
        url,
        proxy=None,
        compression=None,
        origin=None,
        ping_interval=None,
        open_timeout=3,
        close_timeout=2,
        max_size=65536,
    )


class WebSocketRPC:
    def __init__(self, url):
        self.connection = connect_rpc(url)

    def send(self, value):
        self.connection.send(json.dumps(value, ensure_ascii=False))

    def read(self, timeout=3):
        return json.loads(self.connection.recv(timeout=timeout))

    def call(self, method, request_id=1, **extra):
        self.send(dict(jsonrpc="2.0", id=request_id, method=method, **extra))
        response = self.read()
        assert response["jsonrpc"] == "2.0" and response["id"] == request_id
        return response

    def close(self):
        self.connection.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="ws://127.0.0.1:9876/rpc")
    parser.add_argument("--method", default="engine.info")
    params = parser.add_mutually_exclusive_group()
    params.add_argument("--params-file", type=Path)
    params.add_argument("--task-id")
    args = parser.parse_args()
    body = (
        json.loads(args.params_file.read_text(encoding="utf-8-sig"))
        if args.params_file
        else {"task_id": args.task_id}
        if args.task_id
        else {}
    )
    client = WebSocketRPC(args.url)
    try:
        response = client.call(args.method, params=body)
        print(json.dumps(response, ensure_ascii=False, indent=2))
    finally:
        client.close()
    raise SystemExit(1 if "error" in response else 0)
