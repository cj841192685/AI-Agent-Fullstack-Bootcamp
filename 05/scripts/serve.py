#!/usr/bin/env python3
"""本地静态服务器：零第三方依赖，绑定 127.0.0.1，默认提供 05/ 目录内容。"""

from __future__ import annotations

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, fmt: str, *args: object) -> None:
        print(f"[serve] {self.address_string()} - {fmt % args}")


def main() -> None:
    root_dir = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="启动对话轨迹可视化本地静态服务")
    parser.add_argument("--port", type=int, default=8765, help="监听端口，默认 8765")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址，默认 127.0.0.1")
    parser.add_argument("--root", type=Path, default=root_dir, help="静态文件根目录，默认 05/ 目录")
    args = parser.parse_args()

    handler = partial(QuietHandler, directory=str(args.root.resolve()))
    server = ThreadingHTTPServer((args.host, args.port), handler)
    print(f"轨迹可视化已启动：http://{args.host}:{args.port}/index.html （根目录 {args.root.resolve()}）", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
