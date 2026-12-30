"""Tests for the FastAPI server endpoints and WebSocket."""

import asyncio
import atexit
import json
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from tests.fake_midi_output import FakeMidiOutput

# server opens its MIDI output on import, so the fake must be in place first.
with patch("core.midi_output.open_midi_output", return_value=FakeMidiOutput()):
    import server
    from server import _autosave, _shutdown, app, chat

# At exit the server autosaves to the checkout's .autosave.json, which would replace the
# developer's own session with test state.
atexit.unregister(_shutdown)


@pytest.fixture(autouse=True)
def _reset_state():
    """Reset server state between tests."""
    chat.seq.patterns.clear()
    chat.seq.bpm = 120
    chat._history.clear()
    chat._undo_stack.clear()
    chat._redo_stack.clear()
    chat._next_id = 1
    yield


class TestHTTPEndpoints:
    def test_index(self):
        client = TestClient(app)
        resp = client.get("/")
        assert resp.status_code == 200
        assert "text/html" in resp.headers["content-type"]

    def test_get_commands(self):
        client = TestClient(app)
        resp = client.get("/api/commands")
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data, list)
        names = [c["name"] for c in data]
        assert "play" in names
        assert "put" in names

    def test_get_session_empty(self):
        client = TestClient(app)
        resp = client.get("/api/session")
        assert resp.status_code == 200
        data = resp.json()
        assert data["bpm"] == 120
        assert data["patterns"] == {}

    def test_load_session(self):
        client = TestClient(app)
        session = {
            "bpm": 140,
            "steps_per_beat": 4,
            "patterns": {
                "test": {
                    "name": "test",
                    "steps": 16,
                    "channel": 0,
                    "muted": False,
                    "data": {"0": [[60, 100, 1]]},
                }
            },
            "drum_map": {"kick": 36, "snare": 38},
        }
        resp = client.post("/api/session", json=session)
        assert resp.status_code == 200
        assert "1 patterns" in resp.json()["message"]
        assert chat.seq.bpm == 140
        assert "test" in chat.seq.patterns

    def test_get_session_roundtrip(self):
        client = TestClient(app)
        # Create a pattern via command
        chat.handle("new drums 16 9")
        chat.handle("put drums 0 kick 100")
        resp = client.get("/api/session")
        data = resp.json()
        assert "drums" in data["patterns"]
        assert data["bpm"] == 120


class TestWebSocket:
    def test_connect_receives_state(self):
        client = TestClient(app)
        with client.websocket_connect("/ws") as ws:
            data = json.loads(ws.receive_text())
            assert data["type"] == "state"
            assert "bpm" in data
            assert "patterns" in data

    def test_command_via_ws(self):
        client = TestClient(app)
        with client.websocket_connect("/ws") as ws:
            # Consume initial state
            ws.receive_text()
            # Send a command
            ws.send_text(json.dumps({"type": "command", "line": "new beat 16 9"}))
            # Collect messages until we get the state update
            messages = []
            for _ in range(10):
                msg = json.loads(ws.receive_text())
                messages.append(msg)
                if msg.get("type") == "state":
                    break
            types = [m["type"] for m in messages]
            assert "output" in types
            assert "state" in types
            state = next(m for m in messages if m["type"] == "state")
            assert "beat" in state["patterns"]

    def test_command_output(self):
        client = TestClient(app)
        with client.websocket_connect("/ws") as ws:
            ws.receive_text()
            ws.send_text(json.dumps({"type": "command", "line": "list"}))
            messages = []
            for _ in range(10):
                msg = json.loads(ws.receive_text())
                messages.append(msg)
                if msg.get("type") == "state":
                    break
            output_msgs = [m for m in messages if m["type"] == "output"]
            assert any("No patterns" in m["text"] for m in output_msgs)

    def test_macro_save_via_ws(self):
        client = TestClient(app)
        with client.websocket_connect("/ws") as ws:
            ws.receive_text()
            ws.send_text(
                json.dumps(
                    {
                        "type": "macro_save",
                        "name": "testmacro",
                        "commands": ["new foo 16 0", "put foo 0 C4"],
                    }
                )
            )
            messages = []
            for _ in range(10):
                msg = json.loads(ws.receive_text())
                messages.append(msg)
                if msg.get("type") == "ui" and msg.get("macro_saved"):
                    break
            assert "testmacro" in chat._macros

    def test_macro_save_builtin_rejected(self):
        client = TestClient(app)
        with client.websocket_connect("/ws") as ws:
            ws.receive_text()
            ws.send_text(
                json.dumps(
                    {
                        "type": "macro_save",
                        "name": "play",
                        "commands": ["stop"],
                    }
                )
            )
            msg = json.loads(ws.receive_text())
            assert "built-in" in msg["text"]
            assert "play" not in chat._macros or chat._macros["play"].commands != ["stop"]


@pytest.fixture
def empty_session():
    """Start in pattern view with no tracks, synth context, or rack focus."""
    _empty_session()
    yield
    _empty_session()


def _empty_session():
    # Synth context and rack focus re-route `reset`, so they are left first.
    for command_line in ("exit", "view pattern", "reset"):
        chat.handle(command_line)


@pytest.fixture
def sequencer_events():
    """Collect the events that the server broadcasts to open tabs."""
    events: list[dict] = []
    chat.seq.add_listener(events.append)
    yield events
    chat.seq.remove_listener(events.append)


@pytest.mark.usefixtures("empty_session")
class TestResetEvents:
    def test_reset_announces_pattern_view(self, sequencer_events):
        chat.handle("view rack")
        sequencer_events.clear()

        chat.handle("reset")

        assert {"type": "mode", "mode": "pattern"} in sequencer_events

    def test_reset_announces_cleared_rack_focus(self, sequencer_events):
        chat.handle("mktrack lead")
        chat.handle("select lead")
        chat.handle("view pattern")
        sequencer_events.clear()

        chat.handle("reset")

        assert {"type": "rack_focus", "track": None, "sound": None} in sequencer_events


def _view_sent_to_new_connection() -> dict:
    with TestClient(app).websocket_connect("/ws") as ws:
        return json.loads(ws.receive_text())["view"]


@pytest.mark.usefixtures("empty_session")
class TestViewStateOnConnect:
    def test_default_view(self):
        assert _view_sent_to_new_connection() == {
            "mode": "pattern",
            "selected_pattern": None,
            "rack_track": None,
            "rack_sound": None,
            "synth_focus": None,
        }

    @pytest.mark.parametrize("mode", ["pattern", "arranger", "rack"])
    def test_mode(self, mode):
        chat.handle(f"view {mode}")
        assert _view_sent_to_new_connection()["mode"] == mode

    @pytest.mark.parametrize("command_line", ["select bass", "put bass 0 C3", "new bass 8 0"])
    def test_commands_that_select_a_pattern(self, command_line):
        chat.handle("new bass 16 0")
        chat.handle("new drums 16 9")
        chat.handle(command_line)
        assert _view_sent_to_new_connection()["selected_pattern"] == "bass"

    def test_deleting_selected_pattern_selects_first_remaining(self):
        chat.handle("new drums 16 9")
        chat.handle("new bass 16 0")
        chat.handle("delete bass")
        assert _view_sent_to_new_connection()["selected_pattern"] == "drums"

    def test_replacement_selection_is_announced(self, sequencer_events):
        chat.handle("new drums 16 9")
        chat.handle("new bass 16 0")
        sequencer_events.clear()

        chat.handle("delete bass")

        assert {"type": "ui", "select": "drums"} in sequencer_events

    def test_undone_delete_keeps_the_replacement_selection(self):
        # Open tabs moved to "drums" on delete, and undo does not move them back.
        chat.handle("new drums 16 9")
        chat.handle("new bass 16 0")
        chat.handle("delete bass")
        chat.handle("undo")
        assert "bass" in chat.seq.patterns
        assert _view_sent_to_new_connection()["selected_pattern"] == "drums"

    def test_uploaded_session_replaces_missing_selection(self):
        chat.handle("new bass 16 0")
        lead = {"name": "lead", "steps": 16, "channel": 0, "muted": False, "data": {}}
        TestClient(app).post("/api/session", json={"bpm": 120, "patterns": {"lead": lead}})
        assert _view_sent_to_new_connection()["selected_pattern"] == "lead"

    def test_uploaded_session_replaces_selection_when_broadcast_fails(
        self, sequencer_events, monkeypatch
    ):
        async def failing_broadcast(message):
            raise RuntimeError("Set changed size during iteration")

        chat.handle("new bass 16 0")
        sequencer_events.clear()
        monkeypatch.setattr(server, "broadcast", failing_broadcast)
        lead = {"name": "lead", "steps": 16, "channel": 0, "muted": False, "data": {}}

        TestClient(app, raise_server_exceptions=False).post(
            "/api/session", json={"bpm": 120, "patterns": {"lead": lead}}
        )

        assert _view_sent_to_new_connection()["selected_pattern"] == "lead"
        assert {"type": "ui", "select": "lead"} in sequencer_events

    def test_rack_focus(self):
        chat.handle("mktrack beat")
        chat.handle("instrument beat drum")
        chat.handle("select beat")
        chat.handle("focus kick")
        view = _view_sent_to_new_connection()
        assert (view["mode"], view["rack_track"], view["rack_sound"]) == ("rack", "beat", "kick")

    def test_synth_focus(self):
        chat.handle("mktrack lead")
        chat.handle("instrument lead subtr")
        chat.handle("synth lead")
        assert _view_sent_to_new_connection()["synth_focus"] == "lead"

        chat.handle("exit")
        assert _view_sent_to_new_connection()["synth_focus"] is None


@pytest.mark.usefixtures("empty_session")
class TestViewStateIsNotSaved:
    def test_absent_from_saved_state(self, tmp_path, monkeypatch):
        monkeypatch.setattr("server.AUTOSAVE_PATH", tmp_path / "autosave.json")
        chat.handle("new bass 16 0")
        chat.handle("view arranger")

        _autosave()
        autosaved = json.loads((tmp_path / "autosave.json").read_text())
        chat.handle(f"save {tmp_path / 'saved.json'}")
        saved = json.loads((tmp_path / "saved.json").read_text())
        downloaded = TestClient(app).get("/api/session").json()
        _, undo_snapshot = chat._undo_stack[-1]

        for persisted in (autosaved, saved, downloaded, undo_snapshot):
            assert "view" not in persisted


class _RecordingClient:
    """A connected client that lets other tasks run during each send, as a slow one does."""

    def __init__(self, on_send=lambda: None):
        self.received: list[dict] = []
        self._on_send = on_send

    async def send_text(self, text: str) -> None:
        self._on_send()
        await asyncio.sleep(0)
        self.received.append(json.loads(text))


class TestBroadcast:
    def test_client_connecting_during_broadcast_does_not_abort_it(self, monkeypatch):
        connected_clients = set()
        late_client = _RecordingClient()
        early_clients = [
            _RecordingClient(on_send=lambda: connected_clients.add(late_client)) for _ in range(2)
        ]
        connected_clients.update(early_clients)
        monkeypatch.setattr(server, "clients", connected_clients)

        asyncio.run(server.broadcast({"type": "output", "text": "hello"}))

        for client in early_clients:
            assert client.received == [{"type": "output", "text": "hello"}]
        assert late_client in connected_clients
