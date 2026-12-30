"""Tests for the UI test server startup in conftest."""

import subprocess
import sys

import pytest

from tests.conftest import wait_for_server_url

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
