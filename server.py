import asyncio
import atexit
import json
import logging
import sys
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, WebSocket, WebSocketDisconnect, status
from fastapi.requests import HTTPConnection
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from ai import AIRequest, handle_ai_request
from audio.engine import AudioEngine
from core.arrangement import Arrangement
from core.constants import _GM_DRUM_DEFAULTS, DRUM_MAP
from core.helpers import configure_logging
from core.interface import CommandInterface, Macro, _command_registry, macro_name_error
from core.midi_output import open_midi_output
from core.pattern import Pattern, remap_drum_notes
from core.tracks import Track

configure_logging("INFO")
logger = logging.getLogger(__name__)

AUTOSAVE_PATH = Path(__file__).parent / ".autosave.json"

app = FastAPI()
chat = CommandInterface(open_midi_output())
audio_engine = AudioEngine()
chat.seq.audio = audio_engine

# Connected WebSocket clients
clients: set[WebSocket] = set()


def _autosave():
    """Persist current state so it survives reloads."""
    try:
        project_macros = {n: m.to_dict() for n, m in chat._macros.items() if m.scope == "project"}
        data = {
            "bpm": chat.seq.bpm,
            "steps_per_beat": chat.seq.steps_per_beat,
            "patterns": {name: pat.to_dict() for name, pat in chat.seq.patterns.items()},
            "tracks": {name: t.to_dict() for name, t in chat.seq.tracks.items()},
            "drum_map": dict(DRUM_MAP),
            "macros": project_macros,
            "history": chat._history,
            "next_id": chat._next_id,
            "arrangement": chat.seq.arrangement.to_dict(),
            "song_mode": chat.seq.song_mode,
        }
        AUTOSAVE_PATH.write_text(json.dumps(data))
        logger.debug("Autosaved %d patterns", len(chat.seq.patterns))
    except Exception:
        logger.error("Autosave failed", exc_info=True)


def _autoload():
    """Restore state from autosave if it exists."""
    if not AUTOSAVE_PATH.exists():
        return
    try:
        data = json.loads(AUTOSAVE_PATH.read_text())
        chat.seq.bpm = data["bpm"]
        chat.seq.steps_per_beat = data.get("steps_per_beat", 4)
        chat.seq.patterns.clear()
        for name, pat_dict in data["patterns"].items():
            chat.seq.patterns[name] = Pattern.from_dict(pat_dict)
        DRUM_MAP.clear()
        DRUM_MAP.update(_GM_DRUM_DEFAULTS)
        DRUM_MAP.update(data.get("drum_map", {}))
        remap_drum_notes(chat.seq.patterns)
        if "macros" in data:
            for name, mdata in data["macros"].items():
                macro = Macro.from_dict(mdata)
                macro.scope = "project"
                chat._macros[name] = macro
        if "history" in data:
            chat._history = [tuple(h) for h in data["history"]]
            chat._next_id = data.get("next_id", 1)
        if "tracks" in data:
            for name, track_dict in data["tracks"].items():
                chat.seq.tracks[name] = Track.from_dict(track_dict)
        if "arrangement" in data:
            chat.seq.arrangement = Arrangement.from_dict(data["arrangement"])
        if "song_mode" in data:
            chat.seq.song_mode = data["song_mode"]
        n = len(chat.seq.patterns)
        logger.info("Restored %d patterns from autosave (%s BPM)", n, chat.seq.bpm)
    except Exception:
        logger.error("Autoload failed", exc_info=True)


_autoload()
chat.replace_missing_selection()


def _shutdown():
    """Autosave state, stop audio, close MIDI port."""
    logger.info("Shutting down — autosaving, stopping audio, closing MIDI")
    _autosave()
    audio_engine.stop()
    chat.seq.close()


atexit.register(_shutdown)


async def broadcast(message: dict):
    """Send a message to all connected WebSocket clients."""
    global clients
    data = json.dumps(message)
    disconnected = set()
    # A copy, because clients can connect or disconnect while a send is waiting
    for ws in list(clients):
        try:
            await ws.send_text(data)
        except Exception:
            logger.warning("Removing disconnected WebSocket client")
            disconnected.add(ws)
    clients -= disconnected


_loop = None


@app.on_event("startup")
async def _capture_loop():
    global _loop
    _loop = asyncio.get_running_loop()
    audio_engine.start()
    chat.seq.sync_audio()  # re-register any instruments from autoloaded session
    logger.info("Audio engine started")
    logger.debug("Event loop captured")


def on_sequencer_event(event: dict):
    """Bridge sync sequencer callbacks to async broadcast."""
    if _loop is not None:
        asyncio.run_coroutine_threadsafe(broadcast(event), _loop)


chat.seq.add_listener(on_sequencer_event)


_LOOPBACK_HOSTNAMES = {"127.0.0.1", "localhost", "::1"}


def _is_origin_allowed(connection: HTTPConnection) -> bool:
    """Tell whether a WebSocket handshake or POST comes from this server's own Web UI.

    Browsers let any page open a WebSocket or send a simple POST to this server, so without
    this check any open page could change the session. Browsers always send Origin with both;
    a client without one is a local program, which could forge it anyway, so it is accepted.
    Browsers can leave Origin out of a GET, so this does not protect GET routes.
    """
    origin = connection.headers.get("origin")
    if origin is None:
        return True
    origin_parts = urlsplit(origin)
    # Matching Host alone would accept DNS rebinding, where a foreign name resolves to
    # 127.0.0.1. A loopback name alone would accept pages from other local servers.
    is_loopback = origin_parts.hostname in _LOOPBACK_HOSTNAMES
    return is_loopback and origin_parts.netloc == connection.headers.get("host")


def _require_allowed_origin(connection: HTTPConnection) -> None:
    """Answer 403 to a request from a foreign page, before the route runs."""
    if not _is_origin_allowed(connection):
        origin = connection.headers.get("origin")
        logger.warning("Rejected %s from origin %r", connection.url.path, origin)
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Origin not allowed: {origin}")


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    if not _is_origin_allowed(ws):
        logger.warning("Rejected WebSocket from origin %r", ws.headers.get("origin"))
        await ws.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    await ws.accept()
    clients.add(ws)
    logger.info("WebSocket client connected (%d total)", len(clients))
    # Send full state on connect. The view is part of the same message so that a
    # select or view event broadcast at this moment cannot arrive between the two.
    await ws.send_text(json.dumps({**chat.seq.get_state(), "view": chat.view_state()}))
    try:
        while True:
            data = await ws.receive_text()
            msg = json.loads(data)
            if msg.get("type") == "command":
                line = msg["line"]
                logger.debug("WS command: %s", line)
                cmd = line.strip().split()[0].lower() if line.strip() else ""
                cont, output = await asyncio.to_thread(chat.handle, line)
                if cmd == "load":
                    await broadcast({"type": "ui", "clear_log": True})
                for out_line in output:
                    await broadcast({"type": "output", "text": out_line})
                # Broadcast updated state after command
                await broadcast(chat.seq.get_state())
            elif msg.get("type") == "macro_save":
                name = msg["name"]
                commands = [c.strip() for c in msg["commands"] if c.strip()]
                params = chat._extract_params(commands)
                if name in chat._commands:
                    await ws.send_text(
                        json.dumps(
                            {
                                "type": "output",
                                "text": f"  '{name}' is a built-in command, choose another name",
                            }
                        )
                    )
                elif name_error := macro_name_error(name):
                    await ws.send_text(json.dumps({"type": "output", "text": f"  {name_error}"}))
                elif commands:
                    existing = chat._macros.get(name)
                    scope = existing.scope if existing else "project"
                    chat._macros[name] = Macro(
                        name=name,
                        commands=commands,
                        params=params,
                        scope=scope,
                    )
                    if scope == "global":
                        chat._save_global_macro(chat._macros[name])
                    n = len(commands)
                    await broadcast(
                        {
                            "type": "output",
                            "text": f"  ✓ Saved macro '{name}' ({n} commands)",
                        }
                    )
                    await broadcast({"type": "ui", "macro_saved": name})
                else:
                    await broadcast(
                        {"type": "output", "text": f"  Macro '{name}' has no commands, not saved"}
                    )
    except WebSocketDisconnect:
        clients.discard(ws)
        logger.info("WebSocket client disconnected (%d remaining)", len(clients))


@app.post("/api/ai", dependencies=[Depends(_require_allowed_origin)])
async def ai_translate(req: AIRequest):
    logger.info("AI request: %s", req.message[:100])
    try:
        result = handle_ai_request(chat, req)
    except ValueError as e:
        logger.error("AI request failed: %s", e)
        raise HTTPException(status_code=500, detail=str(e)) from None
    await broadcast(chat.seq.get_state())
    return result


@app.get("/api/debug")
async def debug_state():
    """Debug: return current arrangement state."""
    arr = chat.seq.arrangement
    return {
        "arrangement_id": id(arr),
        "clips_count": len(arr.clips),
        "clips_keys": list(arr.clips.keys()),
        "song_mode": chat.seq.song_mode,
    }


@app.get("/api/commands")
async def get_commands():
    """Return command registry as JSON for client tab-completion."""
    return [
        {
            "name": c.name,
            "category": c.category,
            "description": c.description,
            "usage": c.usage,
            "aliases": c.aliases,
            "hint_args": c.hint_args,
            "hidden": c.hidden,
        }
        for c in _command_registry
    ]


@app.get("/api/session")
async def get_session():
    """Download the current session as JSON."""
    project_macros = {n: m.to_dict() for n, m in chat._macros.items() if m.scope == "project"}
    return {
        "bpm": chat.seq.bpm,
        "steps_per_beat": chat.seq.steps_per_beat,
        "patterns": {name: pat.to_dict() for name, pat in chat.seq.patterns.items()},
        "drum_map": dict(DRUM_MAP),
        "macros": project_macros,
        "tracks": {name: t.to_dict() for name, t in chat.seq.tracks.items()},
    }


@app.post("/api/session", dependencies=[Depends(_require_allowed_origin)])
async def load_session(req: dict):
    """Load a session from uploaded JSON."""

    chat.seq.bpm = req["bpm"]
    chat.seq.steps_per_beat = req.get("steps_per_beat", 4)
    chat.seq.patterns.clear()
    for name, pat_dict in req["patterns"].items():
        chat.seq.patterns[name] = Pattern.from_dict(pat_dict)
    DRUM_MAP.clear()
    DRUM_MAP.update(_GM_DRUM_DEFAULTS)
    DRUM_MAP.update(req.get("drum_map", {}))
    remap_drum_notes(chat.seq.patterns)
    if "macros" in req:
        for name, mdata in req["macros"].items():
            macro = Macro.from_dict(mdata)
            macro.scope = "project"
            chat._macros[name] = macro
    if "tracks" in req:
        chat.seq.tracks.clear()
        for name, tdata in req["tracks"].items():
            chat.seq.tracks[name] = Track.from_dict(tdata)
    if "arrangement" in req:
        chat.seq.arrangement = Arrangement.from_dict(req["arrangement"])
    else:
        chat.seq.arrangement = Arrangement()
    chat.seq.song_mode = req.get("song_mode", False)
    # Before the broadcast, so that a failed delivery cannot leave a deleted pattern selected
    chat.replace_missing_selection()
    chat.forget_deleted_tracks()
    chat.seq.sync_audio()
    await broadcast(chat.seq.get_state())
    n_pat = len(chat.seq.patterns)
    return {"message": f"Loaded {n_pat} patterns, {chat.seq.bpm} BPM"}


# Serve static files — resolve path for both dev and PyInstaller bundle
_base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
static_dir = _base / "static"
app.mount("/static", StaticFiles(directory=static_dir), name="static")


@app.get("/")
async def index():
    return FileResponse(static_dir / "index.html")
