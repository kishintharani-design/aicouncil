"""Entry point: `python -m aicouncil`."""

from __future__ import annotations

import argparse
import webbrowser

import uvicorn

from .server import app


def main() -> None:
    parser = argparse.ArgumentParser(description="AI Council — local web app")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=4747)
    parser.add_argument("--no-browser", action="store_true",
                        help="Skip opening a browser tab on launch")
    args = parser.parse_args()

    url = f"http://{args.host}:{args.port}/"
    print(f"AI Council starting at {url}")
    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
