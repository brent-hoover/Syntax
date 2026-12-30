"""Tests for the FastAPI server endpoints and WebSocket."""

import asyncio
import atexit
import json
from unittest.mock import MagicMock, patch

import pytest
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient

from core.interface import CommandInterface, Macro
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
            "hidden_tracks": [],
            "synth_focus": None,
        }

    @pytest.mark.parametrize("mode", ["pattern", "arranger", "rack"])
    def test_mode(self, mode):
        chat.handle(f"view {mode}")
        assert _view_sent_to_new_connection()["mode"] == mode

    def test_a_track_deleted_by_a_session_upload_is_no_longer_hidden(self):
        chat.handle("mktrack lead")
        chat.handle("view arranger")
        chat.handle("hide lead")
        TestClient(app).post("/api/session", json={"bpm": 120, "patterns": {}, "tracks": {}})
        chat.handle("mktrack lead")
        assert _view_sent_to_new_connection()["hidden_tracks"] == []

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


WEB_UI_HOSTS = ["127.0.0.1:8000", "localhost:8000", "localhost:9123", "[::1]:8000"]
FOREIGN_ORIGINS = [
    pytest.param("127.0.0.1:8000", "https://evil.example", id="foreign-site"),
    pytest.param("127.0.0.1:8000", "null", id="sandboxed-page"),
    pytest.param("127.0.0.1:8000", "http://127.0.0.1:3000", id="other-local-port"),
    pytest.param("127.0.0.1:8000", "http://127.0.0.1.evil.example:8000", id="lookalike"),
    pytest.param("evil.example:8000", "http://evil.example:8000", id="dns-rebinding"),
]


class TestWebSocketOrigin:
    @pytest.mark.parametrize("host", WEB_UI_HOSTS)
    def test_web_ui_origin_accepted(self, host):
        headers = {"host": host, "origin": f"http://{host}"}
        with TestClient(app).websocket_connect("/ws", headers=headers) as ws:
            assert json.loads(ws.receive_text())["type"] == "state"

    def test_client_without_origin_accepted(self):
        with TestClient(app).websocket_connect("/ws", headers={"host": "127.0.0.1:8000"}) as ws:
            assert json.loads(ws.receive_text())["type"] == "state"

    @pytest.mark.parametrize(("host", "origin"), FOREIGN_ORIGINS)
    def test_foreign_origin_rejected(self, host, origin):
        headers = {"host": host, "origin": origin}
        with (
            pytest.raises(WebSocketDisconnect),
            TestClient(app).websocket_connect("/ws", headers=headers),
        ):
            pass


class TestHTTPOrigin:
    """POST routes change state, and a page can POST to any site without a preflight."""

    @pytest.fixture(autouse=True)
    def ai_creates_pattern(self):
        """Stand in for the Anthropic API with a model that creates the pattern `from_ai`."""
        tool_block = MagicMock(type="tool_use", input={"args": "from_ai 16"}, id="tool_1")
        tool_block.name = "seq_new"  # `name` is reserved by the MagicMock constructor
        client = MagicMock()
        client.messages.create.return_value = MagicMock(
            content=[tool_block], stop_reason="end_turn"
        )
        with (
            patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}),
            patch("ai.anthropic.Anthropic", return_value=client),
        ):
            yield

    @staticmethod
    def post(path, headers):
        """POST a body that changes state: session sets 171 BPM, ai creates `from_ai`."""
        body = {"message": "x"} if path == "/api/ai" else {"bpm": 171, "patterns": {}}
        return TestClient(app).post(path, content=json.dumps(body), headers=headers)

    @staticmethod
    def is_state_changed():
        return chat.seq.bpm == 171 or "from_ai" in chat.seq.patterns

    @pytest.mark.parametrize("path", ["/api/session", "/api/ai"])
    @pytest.mark.parametrize("content_type", [None, "text/plain", "application/json"])
    @pytest.mark.parametrize(("host", "origin"), FOREIGN_ORIGINS)
    def test_foreign_origin_rejected(self, path, content_type, host, origin):
        headers = {"host": host, "origin": origin}
        if content_type:
            headers["content-type"] = content_type

        response = self.post(path, headers)

        assert not self.is_state_changed()
        assert response.status_code == 403

    @pytest.mark.parametrize("path", ["/api/session", "/api/ai"])
    @pytest.mark.parametrize("host", WEB_UI_HOSTS)
    def test_web_ui_origin_accepted(self, path, host):
        headers = {"host": host, "origin": f"http://{host}", "content-type": "application/json"}

        assert self.post(path, headers).status_code == 200
        assert self.is_state_changed()

    @pytest.mark.parametrize("path", ["/api/session", "/api/ai"])
    def test_client_without_origin_accepted(self, path):
        response = self.post(path, {"content-type": "application/json"})

        assert response.status_code == 200
        assert self.is_state_changed()


def save_macro_via_ws(name):
    """Send one macro_save message and return the first reply."""
    with TestClient(app).websocket_connect("/ws") as ws:
        ws.receive_text()  # initial state
        ws.send_text(json.dumps({"type": "macro_save", "name": name, "commands": ["stop"]}))
        return json.loads(ws.receive_text())


class TestMacroNames:
    @pytest.fixture(autouse=True)
    def macros_dir(self, tmp_path, monkeypatch):
        """Point MACROS_DIR into tmp_path, where `victim.json` sits just outside it."""
        macros_dir = tmp_path / "macros"
        macros_dir.mkdir()
        monkeypatch.setattr("core.interface.MACROS_DIR", macros_dir)
        monkeypatch.setattr(chat, "_macros", {})
        return macros_dir

    @pytest.fixture()
    def victim(self, tmp_path):
        victim = tmp_path / "victim.json"
        victim.write_text("original")
        return victim

    @pytest.fixture(params=["relative", "absolute"])
    def escaping_name(self, request, victim):
        return "../victim" if request.param == "relative" else str(victim.with_suffix(""))

    def test_def_cannot_write_outside(self, victim, escaping_name):
        _, output = chat.handle(f"macro def {escaping_name} stop")
        chat.handle(f"macro global {escaping_name}")

        assert victim.read_text() == "original"
        assert any("Invalid macro name" in line for line in output)

    def test_import_cannot_write_outside(self, tmp_path, victim, escaping_name):
        script = tmp_path / "script.txt"
        script.write_text("stop")

        _, output = chat.handle(f"macro import {escaping_name} {script}")
        chat.handle(f"macro global {escaping_name}")

        assert victim.read_text() == "original"
        assert any("Invalid macro name" in line for line in output)

    def test_macro_save_cannot_write_outside(self, victim, escaping_name):
        reply = save_macro_via_ws(escaping_name)
        chat.handle(f"macro global {escaping_name}")

        assert victim.read_text() == "original"
        assert "Invalid macro name" in reply["text"]

    def test_macro_from_session_file_cannot_write_outside(self, tmp_path, victim, escaping_name):
        """The key looks harmless; the name inside the macro is what builds the path."""
        macro = Macro(name=escaping_name, commands=["stop"], params=[]).to_dict()
        session = {"bpm": 120, "patterns": {}, "macros": {"harmless": macro}}
        session_file = tmp_path / "session.json"
        session_file.write_text(json.dumps(session))
        # Not the shared server instance: `load` would replace the state other tests use.
        interface = CommandInterface(FakeMidiOutput())
        interface.handle(f"load {session_file}")

        interface.handle("macro global harmless")

        assert victim.read_text() == "original"
        # Only project macros are written to sessions, so a refused macro must stay one.
        assert interface._macros["harmless"].scope == "project"

    def test_failed_write_keeps_macro_in_project(self, macros_dir):
        chat.handle("macro def beat stop")
        (macros_dir / "beat.json").mkdir()  # makes the write fail

        chat.handle("macro global beat")

        assert chat._macros["beat"].scope == "project"

    def test_edit_refuses_name_that_cannot_be_saved(self, escaping_name):
        events = []
        interface = CommandInterface(FakeMidiOutput())
        interface.seq.add_listener(events.append)

        _, output = interface.handle(f"macro edit {escaping_name}")

        assert not any("macro_edit" in event for event in events)
        assert any("Invalid macro name" in line for line in output)

    def test_delete_cannot_remove_file_outside(self, macros_dir, victim, escaping_name):
        macro = Macro(name=escaping_name, commands=["stop"], params=[])
        (macros_dir / "planted.json").write_text(json.dumps(macro.to_dict()))
        chat._load_global_macros()

        chat.handle(f"macro delete {escaping_name}")

        assert victim.read_text() == "original"

    @pytest.mark.parametrize("name", ["testmacro", "four-kick", "drop_2", "808", "café"])
    def test_safe_name_can_be_saved_and_deleted(self, macros_dir, name):
        chat.handle(f"macro def {name} stop")
        chat.handle(f"macro global {name}")
        assert (macros_dir / f"{name}.json").exists()

        chat.handle(f"macro delete {name}")
        assert not (macros_dir / f"{name}.json").exists()

    def test_import_may_read_any_path(self, tmp_path):
        """Owner decision (vwmz): the user may import from any path; only names are limited."""
        script = tmp_path / "outside" / "script.txt"
        script.parent.mkdir()
        script.write_text("stop")

        chat.handle(f"macro import mine {script}")

        assert chat._macros["mine"].commands == ["stop"]
