"""Stands in for `llama-server` in tests: same options, key check, and answers."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

parser = argparse.ArgumentParser()
for option in ("--model", "--alias", "--host", "--gpu-layers", "--cors-origins", "--reasoning",
               "--mmproj"):
    parser.add_argument(option)
for option in ("--port", "--ctx-size", "--parallel", "--cache-ram", "--image-max-tokens",
               "--batch-size", "--ubatch-size"):
    parser.add_argument(option, type=int)
for option in ("--offline", "--no-ui", "--no-slots", "--log-disable"):
    parser.add_argument(option, action="store_true")
args = parser.parse_args()
key = os.environ["LLAMA_API_KEY"]
with open(args.model, encoding="utf-8") as handle:
    behaviour = handle.read()  # The fake model file says how to behave.
if "crash" in behaviour:
    sys.exit(3)
ready_at = time.monotonic() + (0.6 if "slow" in behaviour else 0)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args: Any) -> None:
        pass

    def _allowed(self) -> bool:
        ready = time.monotonic() >= ready_at and "stuck" not in behaviour
        allowed = self.headers.get("Authorization") == f"Bearer {key}"
        self.send_response(200 if ready and allowed else 503 if allowed else 401)
        self.send_header("Connection", "close")
        self.end_headers()
        return ready and allowed

    def do_GET(self) -> None:
        if self._allowed():
            self.wfile.write(json.dumps({"data": [{"id": args.alias}]}).encode())

    def do_POST(self) -> None:
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self._allowed():
            text = f"{args.gpu_layers} {args.ctx_size} {args.reasoning} {args.offline}"
            if args.mmproj:
                kinds = [part["type"] for part in asked["messages"][-1]["content"]]
                text += f" {args.image_max_tokens} {' '.join(kinds)}"
            choice = {"delta": {"content": text}, "finish_reason": "stop"}
            self.wfile.write(b"data: " + json.dumps({"choices": [choice]}).encode() + b"\n\n")


ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()
