"""Shared fixtures for tests."""

import re
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).parent.parent
SERVER_STARTUP_TIMEOUT_SECONDS = 30
SERVER_SHUTDOWN_TIMEOUT_SECONDS = 5
ANNOUNCED_URL = re.compile(r"Uvicorn running on (http://127\.0\.0\.1:\d+) ")


@pytest.fixture(scope="session")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """Start the uvicorn server for UI tests and return its URL."""
    output_path = tmp_path_factory.mktemp("ui-server") / "server.log"
    # Port 0 makes the system assign a free port, so suites can run at the same time.
    # A file, because a pipe that nobody reads blocks the server once it is full.
    with output_path.open("wb") as output_file:
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "server:app", "--port", "0", "--no-use-colors"],
            cwd=REPOSITORY_ROOT,
            stdout=output_file,
            stderr=subprocess.STDOUT,
        )
    try:
        yield wait_for_server_url(process, output_path)
    finally:
        _stop(process)


def wait_for_server_url(
    process: subprocess.Popen[bytes],
    output_path: Path,
    timeout_seconds: float = SERVER_STARTUP_TIMEOUT_SECONDS,
) -> str:
    """Return the URL that the server process announces in its own output.

    Reading it there, instead of requesting a known URL, means that another server
    can never be mistaken for this one.
    """
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        exit_code = process.poll()
        output = output_path.read_text()
        if exit_code is not None:
            raise RuntimeError(f"UI test server exited with code {exit_code}. Output:\n{output}")
        announced = ANNOUNCED_URL.search(output)
        if announced:
            return announced[1]
        time.sleep(0.1)
    raise RuntimeError(
        f"UI test server did not start within {timeout_seconds} s. "
        f"Output:\n{output_path.read_text()}"
    )


def _stop(process: subprocess.Popen[bytes]) -> None:
    process.terminate()
    try:
        process.wait(timeout=SERVER_SHUTDOWN_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
