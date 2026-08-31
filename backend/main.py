from __future__ import annotations

import argparse
import threading
import webbrowser

import uvicorn

from app.config import load_settings
from app.logging_config import configure_logging
from app.routes import create_app


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="启动本地 AI 简历工作台")
    parser.add_argument("--port", type=int, help="覆盖 config.yaml 中的本地端口")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    settings = load_settings()
    if args.port is not None:
        if not 1024 <= args.port <= 65535:
            raise SystemExit("端口必须在 1024 到 65535 之间。")
        settings.server.port = args.port
    if args.no_browser:
        settings.server.open_browser = False
    configure_logging(settings.log_file, settings.logging.level)
    url = f"http://127.0.0.1:{settings.server.port}"
    if settings.server.open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    print(f"本地 AI 简历工作台已启动：{url}")
    print("按 Ctrl+C 停止服务。")
    uvicorn.run(
        create_app(settings),
        host=settings.server.host,
        port=settings.server.port,
        log_level=settings.logging.level.lower(),
        access_log=False,
    )


if __name__ == "__main__":
    main()
