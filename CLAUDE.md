# CLAUDE.md


This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Rules

1. Avoid using `print` statements for debugging. Use logging instead.
2. Keep functions short and focused on a single responsibility.
3. Use descriptive variable and function names.
4. Follow the style guide in `STYLE.md` for naming, docstrings, and class structure.
5. Write unit tests for all new features and bug fixes.
6. Document your code with docstrings and comments where necessary.
7. Use type hints for function parameters and return values.
8. Avoid global variables and mutable default arguments.
9. Use context managers for resource management (e.g., file handling).
10. Handle exceptions gracefully and provide meaningful error messages.
11. Always fix broken tests/linting errors even if you think you didn't create them.

## Project Overview

MIDI Chat Sequencer — a step sequencer with a chat-style CLI and browser-based visualization, outputting MIDI to Plugin Hosts (Element, Reason, etc).

## Overall Design Rules:

1. Syntax is command-driven. The user can use a mouse if they like, but everything should be modifiable with a command. When thinking of new features keep command control in mind
2. Commands should be concise and easy to remember. Aim for a maximum of three words per command.
3. Commands need to have a logical and consistent structure to make them easy to remember
4. The UI should be generally read-only. Trying to combine things done via UI and commands is hard. Let's not do it
5. The UI should be mostly static in that elements stay in place as the music moves with a "window" into what's happening.
6. You should be able to manipulate the UI through logical command and macros
7. We should be constantly building built-in macros to do common things


## Running

```bash
# Web UI (recommended)
export ANTHROPIC_API_KEY=sk-ant-...  # optional, for AI input
uv run uvicorn server:app --reload
# Open http://127.0.0.1:8000

# CLI only
uv run python sequencer.py
```

Dependencies managed via uv (Python >=3.13; `.python-version` pins 3.15). `uv sync` to install.

## Linting

```bash
uv run ruff check .        # lint
uv run ruff check --fix .  # auto-fix
uv run ruff format .       # format
uv run ty check            # type check
```

Rules: E, F, W, I (isort), UP (pyupgrade), B (bugbear), SIM. Line length 100.

### Static Assets (JS/CSS/HTML)

```bash
npx eslint static/              # JS lint
npx stylelint "static/*.css"    # CSS lint
npx prettier --check static/    # formatting check
npx prettier --write static/    # auto-format
```

Dependencies managed via npm. `npm install` to set up.

On macOS/Linux, a virtual MIDI port named "Chat Sequencer" is created automatically. Point your DAW's MIDI input to it.

## Testing

```bash
uv run playwright install chromium   # one-time: browser for tests/test_ui.py
uv run pytest                        # all tests, with coverage for core/, audio/, server, ai
```

## Architecture

### Package structure

```
core/
  constants.py      — NOTE_NAMES, DRUM_MAP, OCTAVE_PRESETS, SCALE_INTERVALS, etc.
  helpers.py        — note_name_to_midi, midi_to_note_name, configure_logging, settings I/O
  pattern.py        — Pattern class (step sequence data model)
  tracks.py         — Track class (name, output, instrument, patch dict)
  midi_output.py    — open_midi_output (virtual port, or existing port fallback), MidiOutput protocol
  engine.py         — Sequencer (playback thread, _fire_notes routing)
  interface.py      — CommandInterface (all commands, @-prefix dispatch, synth mode)
  synth_dispatch.py — SynthDispatcher (handles @synth_name set/params/preset/reset)
  theory.py         — Music theory bridge (wraps pytheory → MIDI integers)

audio/
  voice.py          — Voice base class (PARAMS dict, patch support, render() interface)
  params.py         — Param dataclass (min, max, default, scale, unit, choices, validate())
  engine.py         — AudioEngine (sounddevice stream, per-track voice builder threads, voice pool)
  registry.py       — VOICE_REGISTRY dict, register_voice(), get_voice()
  synths/
    sine.py         — SineVoice (sine oscillator + ADSR)
    subtr.py        — SubtractiveVoice (oscillator → biquad filter → amp envelope)
    sampler.py      — SamplerVoice (audio file playback with pitch shifting)

sequencer.py        — CLI entry point (runs CommandInterface in the terminal)
server.py           — FastAPI + WebSocket + AudioEngine startup/shutdown
desktop.py          — pywebview wrapper
ai.py               — ChatInterface class (AI via Claude API, tool-use)
```

### Track and Pattern relationship

- **`Pattern`** — A named step sequence (notes, velocities, gates) on a MIDI channel. Patterns can be assigned to a Track via `assign <pattern> <track>`.
- **`Track`** — Named output bus. Has `output` ("midi"|"audio"|"both"), `instrument` (voice name), and `patch` (current param values). Created with `mktrack <name> [output]`.
- When a pattern fires, `_fire_notes` routes each note via the pattern's assigned track: MIDI goes to the port, audio goes to `AudioEngine.note_on()` with a copy of the track's `patch`.

### Core (`core/`)

- **`Pattern`** — A named step sequence on a single MIDI channel. Steps hold `(note, velocity, gate_steps)` tuples. Serializable to/from dict for JSON save/load.
- **`Sequencer`** — The playback engine. Plays through the MIDI output port passed to it (entry points pass `open_midi_output()`, tests pass `FakeMidiOutput`), runs a timing thread that fires note_on/note_off messages. Has an event callback system (`add_listener`/`_notify`) for real-time state pushes and `get_state()` for snapshots.
- **`CommandInterface`** (`core/interface.py`) — Command dispatcher. `handle(line)` returns `tuple[bool, list[str]]` (continue flag + output lines). Both CLI and web UI share this.

### Web UI (`server.py` + `static/`)

- **FastAPI** serves static files and provides:
  - `WebSocket /ws` — real-time bidirectional: commands in, state/playhead/output out
  - `POST /api/ai` — natural language → Claude API → sequencer commands
- **Frontend** (`static/index.html`, `app.js`, `style.css`) — Alpine.js for reactivity, custom CSS, no build step

### UI Layout Nomenclature

The web UI is a vertical stack of four full-width sections inside `<main>`:

```
┌─────────────────────────────────────────────────────────────┐
│ TRANSPORT BAR  (.transport-bar)                             │
│ Play/Stop, Save, Load, ?, Width preset, BPM                │
├─────────────────────────────────────────┬───────────────────┤
│ DETAIL VIEW  (.detail-panel)            │ OVERVIEW          │
│ Pattern grids with note rows,           │ (.overview-panel) │
│ step headers, playhead                  │ Pattern list with │
│ Inside: .detail-stack, .detail-         │ density bars      │
│ pattern-block, .grid-container          │                   │
│                                         │                   │
│ Together = PATTERN VIEW                 │                   │
│ (.split-container)                      │                   │
├─────────────────────────────────────────┴───────────────────┤
│ COMMAND VIEW  (.command-view)                                │
│ MIDI monitor, log tabs (Command Log / AI Chat),             │
│ command hint, dual input row                                │
├─────────────────────────────────────────────────────────────┤
│ SHORTCUT BAR  (.shortcut-bar)                               │
│ Keyboard shortcut hints                                     │
└─────────────────────────────────────────────────────────────┘
```

- **Transport Bar** — playback controls, session save/load, width preset, BPM
- **Pattern View** — the `.split-container` holding Detail View + Overview side-by-side
  - **Detail View** — full pattern grids (left side)
  - **Overview** — compact pattern list with density bars (right sidebar, 260px)
- **Command View** — MIDI monitor, command/AI log tabs, command hint, input fields
- **Shortcut Bar** — keyboard shortcut reference

### WebSocket Protocol

Server → Client: `state` (full patterns/bpm/playing), `playhead` (step number), `output` (command text), `transport` (play/stop/bpm)

Client → Server: `{"type": "command", "line": "..."}`

## Command System

The `handle()` method is a flat `if/elif` dispatcher. Commands: `play`, `stop`, `bpm`, `new`, `list`, `delete`, `mute`, `put`, `clear`, `show`, `euclid`, `arp`, `cc`, `pc`, `panic`, `ports`, `drums`, `save`, `load`, `help`, `quit`. Track commands: `mktrack`, `tracks`, `assign`, `output`, `instrument`. Theory commands: `chord`, `key`, `degree`, `snap`, `identify`, `progression`.

Step specifiers support: individual (`0,4,8`), ranges (`0-15`), and stride (`0-15:2`).

Key helpers: `note_name_to_midi()`, `midi_to_note_name()`, `parse_note_list()`. `DRUM_MAP` maps names like "kick"→36, "snare"→38.

### Music Theory (pytheory integration)

`core/theory.py` wraps [pytheory](https://pytheory.kennethreitz.org/) with stateless functions that accept/return MIDI integers and plain strings. No pytheory types leak into the rest of the codebase.

**Global key state** lives on `Sequencer` (`key_root`, `key_scale`, `snap_enabled`) and is included in `get_state()`, save/load, and the AI context block.

**Theory commands:**

- `chord <pat> [steps] <symbol>` — place chord tones (e.g., `chord bass Cm7`, `chord bass 0,4,8 Gmaj7`)
- `key <root> <scale> | key off` — set global musical key (e.g., `key C minor`)
- `degree <pat> <steps> <degrees>` — place 1-indexed scale degrees (requires key)
- `snap on|off` — quantize `put` notes to nearest in-scale pitch (requires key)
- `identify <pat>` — name the chord in a pattern via pytheory's chord identification
- `progression <pat> <numerals> <key>` — generate chord progressions (e.g., `progression bass I-IV-V-I Cmaj`)

**Scale-aware generators:** `arp` and `euclid` accept the keyword `scale` in place of explicit notes when a key is set (e.g., `arp bass scale updown`).

**AI integration:** All theory commands auto-register as AI tools. The current key/snap state is appended to the AI context block so Frank can use theory-aware commands intelligently.

### Audio / Synth commands

Commands prefixed with `@` are routed to `SynthDispatcher`:

```
@<synth> set <track> <param> <value> [<param> <value> ...]
@<synth> params <track>
@<synth> reset <track>
@<synth> preset <track> save|load|list [<name>]
```

Example: `@sine set bass attack 0.05 release 0.3`

`synth <track>` enters synth mode (solos the track and starts playback). While in synth mode, `set`, `params`, `preset`, and `exit` work without the `@synth` prefix.

### Adding a new Voice type

1. Create `audio/synths/<name>.py` — subclass `Voice`, set `SYNTH_NAME`, declare `PARAMS`.
2. Implement `render(frames) -> np.ndarray` — returns `(frames, 2)` float32 stereo array.
3. Override `release()` if you need custom release behaviour (call `super().release()` or set `self._released = True`).
4. Register in `audio/registry.py` inside `_register_builtins()`:
   ```python
   from audio.synths.<name> import MyVoice
   register_voice("<name>", MyVoice)
   ```

Voice lifecycle: one `Voice` instance per sounding note, built after note-on from a snapshot of the track's `patch`. Construction runs on the track's voice builder thread, not in the audio callback, so `__init__` may load files. `is_done` returning `True` removes the voice from the pool. The `render()` method must be non-blocking — no I/O, no locks, no Python allocations beyond pre-allocated buffers.
