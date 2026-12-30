"""Tests for the UI test server startup in conftest."""

import contextlib
import os
import signal
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen

import pytest

from tests.conftest import run_server, wait_for_server_url

ANNOUNCE_URL = (
    "print('INFO: Uvicorn running on http://127.0.0.1:54321 (Press CTRL+C to quit)', flush=True)"
)


@pytest.fixture
def start_script(tmp_path):
    """Run Python code in place of the server; return its process and output file."""
    processes = []

    def start(code):
        output_path = tmp_path / "server.log"
        with output_path.open("wb") as output_file:
            process = subprocess.Popen(
                [sys.executable, "-c", code], stdout=output_file, stderr=subprocess.STDOUT
            )
        processes.append(process)
        return process, output_path

    yield start
    for process in processes:
        process.kill()
        process.wait()


def test_returns_the_url_the_server_announces(start_script):
    process, output_path = start_script(f"{ANNOUNCE_URL}; import time; time.sleep(60)")
    assert wait_for_server_url(process, output_path) == "http://127.0.0.1:54321"


def test_exited_server_fails_with_its_output(start_script):
    process, output_path = start_script("raise SystemExit('no MIDI port')")
    with pytest.raises(RuntimeError, match=r"exited with code 1(.|\n)*no MIDI port"):
        wait_for_server_url(process, output_path)


def test_server_that_never_starts_fails_with_its_output(start_script):
    process, output_path = start_script(
        "print('still loading', flush=True); import time; time.sleep(60)"
    )
    with pytest.raises(RuntimeError, match=r"did not start within 2 s(.|\n)*still loading"):
        wait_for_server_url(process, output_path, timeout_seconds=2)


async def responding_app(scope, receive, send):
    """Answer every request; stands in for the real server, which needs MIDI and audio."""
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


async def crashing_app(scope, receive, send):
    """Kill the server process on the first request."""
    if scope["type"] == "http":
        print("crashed on request", flush=True)
        os._exit(3)


async def self_terminating_app(scope, receive, send):
    """End the server on the first request, as an outside `kill` would."""
    if scope["type"] == "http":
        print("terminated on request", flush=True)
        os.kill(os.getpid(), signal.SIGTERM)


async def app_crashing_on_shutdown(scope, receive, send):
    """Start normally, then kill the server process when it is asked to stop."""
    await receive()
    await send({"type": "lifespan.startup.complete"})
    await receive()
    print("crashed on shutdown", flush=True)
    os._exit(3)


def test_servers_running_at_the_same_time_have_their_own_urls(tmp_path):
    application = "tests.test_conftest:responding_app"
    with (
        run_server(application, tmp_path / "first.log") as first_url,
        run_server(application, tmp_path / "second.log") as second_url,
    ):
        assert first_url != second_url
        for url in (first_url, second_url):
            with urlopen(url, timeout=5) as response:
                assert response.read() == b"ok"


def test_server_that_exits_after_startup_fails_with_its_output(tmp_path):
    with (
        pytest.raises(RuntimeError, match=r"exited with code 3(.|\n)*crashed on request"),
        run_server("tests.test_conftest:crashing_app", tmp_path / "server.log") as url,
        pytest.raises((URLError, ConnectionError)),
    ):
        urlopen(url, timeout=5)


def test_server_terminated_by_something_else_fails(tmp_path):
    with (
        pytest.raises(RuntimeError, match=r"exited with code (.|\n)*terminated on request"),
        run_server("tests.test_conftest:self_terminating_app", tmp_path / "server.log") as url,
    ):
        with contextlib.suppress(URLError, ConnectionError):
            urlopen(url, timeout=5)
        # The connection can close before the exit status is available.
        time.sleep(1)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows stops a process without notice")
def test_server_that_fails_while_stopping_fails_with_its_output(tmp_path):
    with (
        pytest.raises(RuntimeError, match=r"exited with code 3(.|\n)*crashed on shutdown"),
        run_server("tests.test_conftest:app_crashing_on_shutdown", tmp_path / "server.log"),
    ):
        pass


def test_uvicorn_settings_in_the_environment_are_ignored(tmp_path, monkeypatch):
    monkeypatch.setenv("UVICORN_LOG_LEVEL", "warning")
    monkeypatch.setenv("WEB_CONCURRENCY", "2")
    output_path = tmp_path / "server.log"

    with run_server("tests.test_conftest:responding_app", output_path) as url:
        with urlopen(url, timeout=5) as response:
            assert response.read() == b"ok"
        assert "parent process" not in output_path.read_text()
