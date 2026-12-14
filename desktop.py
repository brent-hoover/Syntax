"""Launch py-chat-midi as a desktop app using pywebview."""

import logging
import socket
import threading
import time

import uvicorn
import webview

from core.helpers import configure_logging

logger = logging.getLogger(__name__)


def start_server():
    """Run the FastAPI server in a background thread.

    AudioEngine is started inside server.py on_event('startup').
    """
    logger.info("Starting embedded server on 127.0.0.1:8000")
    uvicorn.run("server:app", host="127.0.0.1", port=8000, log_level="warning")


def _wait_for_server(host: str = "127.0.0.1", port: int = 8000,
                     timeout: float = 10.0) -> None:
    """Block until the server TCP port is accepting connections, or raise."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.2):
                return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError(f"Server at {host}:{port} did not start within {timeout}s")


if __name__ == "__main__":
    configure_logging("WARNING")
    server_thread = threading.Thread(target=start_server, daemon=True)
    server_thread.start()

    _wait_for_server()
    logger.info("Creating desktop window")
    window = webview.create_window(
        "py-chat-midi",
        "http://127.0.0.1:8000",
        width=1024,
        height=768,
    )
    webview.start()
