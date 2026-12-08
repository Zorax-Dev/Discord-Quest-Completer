#!/usr/bin/env python3
"""
Host Runner for Quest Studio Web GUI.
Serves the modern themeable web UI & API directly on localhost and LAN via FastAPI/Uvicorn.
"""

import argparse
import signal
import socket
import sys

import uvicorn

from quest_studio.web_server import app as fastapi_app, game_mgr, initialize_backend


def get_lan_ip() -> str:
    """Detect primary LAN IP address."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def main():
    parser = argparse.ArgumentParser(description="Host Quest Studio Web GUI")
    parser.add_argument("--port", type=int, default=8080, help="Web port to bind (default: 8080)")
    parser.add_argument("--bind", default="0.0.0.0", help="IP address to bind to (default: 0.0.0.0)")
    args = parser.parse_args()

    def _cleanup(signum=None, frame=None):
        game_mgr.stop_all()
        sys.exit(0)

    signal.signal(signal.SIGINT, _cleanup)
    signal.signal(signal.SIGTERM, _cleanup)

    initialize_backend()

    lan_ip = get_lan_ip()
    print("=" * 64)
    print("QUEST STUDIO — HOSTED WEB GUI")
    print("=" * 64)
    print(f"  Local URL:    http://localhost:{args.port}/")
    print(f"  Network URL:  http://{lan_ip}:{args.port}/")
    print(f"  Bound:        {args.bind}:{args.port}")
    print("=" * 64)

    try:
        uvicorn.run(
            fastapi_app,
            host=args.bind,
            port=args.port,
            log_level="warning",
        )
    finally:
        game_mgr.stop_all()


if __name__ == "__main__":
    main()
