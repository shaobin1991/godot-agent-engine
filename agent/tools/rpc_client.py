"""Newline-framed TCP JSON-RPC client for the local Godot runtime."""

import argparse
import json
import socket
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9876)
    parser.add_argument("--method", default="engine.info")
    parameters = parser.add_mutually_exclusive_group()
    parameters.add_argument("--params", default="{}")
    parameters.add_argument("--params-file", type=Path)
    parameters.add_argument("--task-id")
    args = parser.parse_args()
    if args.params_file:
        params = json.loads(args.params_file.read_text(encoding="utf-8-sig"))
    elif args.task_id:
        params = {"task_id": args.task_id}
    else:
        params = json.loads(args.params)
    request = dict(jsonrpc="2.0", id=1, method=args.method, params=params)
    with socket.create_connection((args.host, args.port), timeout=5) as connection:
        connection.sendall((json.dumps(request) + "\n").encode())
        response = json.loads(connection.makefile("rb").readline(65536))
    print(json.dumps(response, ensure_ascii=False, indent=2))
    return 1 if "error" in response else 0


if __name__ == "__main__":
    raise SystemExit(main())
