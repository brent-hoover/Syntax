"""Shared fixtures for tests."""

import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).parent.parent
SERVER_STARTUP_TIMEOUT_SECONDS = 30
SERVER_SHUTDOWN_TIMEOUT_SECONDS = 5
# How a healthy server ends after Popen.terminate(): Uvicorn shuts down on SIGTERM and then
# ends with that signal. On Windows, Python ends the process at once with code 1.
STOPPED_EXIT_CODE = 1 if sys.platform == "win32" else -signal.SIGTERM
ANNOUNCED_URL = re.compile(r"Uvicorn running on (http://127\.0\.0\.1:\d+) ")


@pytest.fixture(scope="session")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """Start the uvicorn server for UI tests and return its URL."""
    output_path = tmp_path_factory.mktemp("ui-server") / "server.log"
    with run_server("server:app", output_path) as url:
        yield url


@contextmanager
def run_server(application: str, output_path: Path) -> Generator[str]:
    """Run an ASGI application on a free port until the block ends; yield its URL."""
    # Port 0 makes the system assign a free port, so suites can run at the same time.
    # A file, because a pipe that nobody reads blocks the server once it is full.
    with output_path.open("wb") as output_file:
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", application, "--port", "0", "--no-use-colors"],
            cwd=REPOSITORY_ROOT,
            env=_environment_without_uvicorn_settings(),
            stdout=output_file,
            stderr=subprocess.STDOUT,
        )
    try:
        yield wait_for_server_url(process, output_path)
        _raise_if_exited(process, output_path)
    finally:
        exit_code = _stop(process)
    # The server can also fail just before or while it is being stopped.
    if exit_code != STOPPED_EXIT_CODE:
        raise _exited_error(exit_code, output_path)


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
        _raise_if_exited(process, output_path)
        announced = ANNOUNCED_URL.search(output_path.read_text())
        if announced:
            return announced[1]
        time.sleep(0.1)
    raise RuntimeError(
        f"UI test server did not start within {timeout_seconds} s. "
        f"Output:\n{output_path.read_text()}"
    )


def _environment_without_uvicorn_settings() -> dict[str, str]:
    """Drop settings that can hide the announced URL or start several workers."""
    return {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("UVICORN_") and name != "WEB_CONCURRENCY"
    }


def _raise_if_exited(process: subprocess.Popen[bytes], output_path: Path) -> None:
    exit_code = process.poll()
    if exit_code is not None:
        raise _exited_error(exit_code, output_path)


def _exited_error(exit_code: int, output_path: Path) -> RuntimeError:
    return RuntimeError(
        f"UI test server exited with code {exit_code}. Output:\n{output_path.read_text()}"
    )


def _stop(process: subprocess.Popen[bytes]) -> int:
    """Stop the server if it is still running and return its exit code."""
    process.terminate()
    try:
        return process.wait(timeout=SERVER_SHUTDOWN_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        raise
