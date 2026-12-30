"""Entrypoint to launch SHIORI — Personal Anime Library & NoSQL REST API."""

from __future__ import annotations

import argparse
from pathlib import Path

from shiori.api import ShioriService, create_server


def main() -> None:
    parser = argparse.ArgumentParser(description="SHIORI — Anime Library & NoSQL REST API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8088)
    args = parser.parse_args()

    root = Path(__file__).resolve().parent
    service = ShioriService(data_dir=root / "data", static_dir=root / "static", seed=True)
    server = create_server(args.host, args.port, service)
    print(f"[SHIORI] Running on http://{args.host}:{args.port} (NoSQL docs: {service.library.count()})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[SHIORI] Shutting down...")
        server.server_close()


if __name__ == "__main__":
    main()
