# Syntax (py-chat-midi) — Claude Code Handoff

## What this project is

A pattern-based MIDI step sequencer called "Syntax" with a command-driven CLI,
a browser-based read-only visual display, and an AI chat interface. It now also
has a real-time audio engine built on sounddevice + numpy, with a voice/synth
architecture that can route patterns through internal synthesis OR external MIDI.

The rule: everything is controlled by commands. The UI is read-only.

## Current state (as of this handoff)

All tests pass: `uv run pytest tests/ -q --ignore=tests/test_ui.py` → 138 passed.

### Architecture

```
core/
  constants.py      — NOTE_NAMES, DRUM_MAP, OCTAVE_PRESETS, SCALE_INTERVALS, etc.
  helpers.py        — note_name_to_midi, midi_to_note_name, configure_logging, settings I/O
  pattern.py        — Pattern class (step sequence data model)
  tracks.py         — Track class (name, output, instrument, patch dict)
  engine.py         — Sequencer (MIDI port, playback thread, _fire_notes routing)
  interface.py      — CommandInterface (all commands, @-prefix dispatch, synth mode)
  synth_dispatch.py — SynthDispatcher (handles @synth_name set/params/preset/reset)
  __init__.py       — re-exports

audio/
  voice.py          — Voice base class (PARAMS dict, patch support, render() interface)
  params.py         — Param dataclass (min, max, default, scale, unit, choices, validate())
  engine.py         — AudioEngine (sounddevice stream, per-track voice builder threads, voice pool)
  registry.py       — VOICE_REGISTRY dict, register_voice(), get_voice()
  synths/
    sine.py         — SineVoice (sine oscillator + ADSR, declares PARAMS)
    __init__.py

sequencer.py        — shim: re-exports core.* + ChatInterface alias + CLI entry
server.py           — FastAPI + WebSocket + AudioEngine startup/shutdown
desktop.py          — pywebview wrapper
ai.py               — ChatInterface class (AI via Claude API, tool-use)
```

### Key design decisions already made

**Track model:** `Track(name, output, instrument, patch, color)` — `output` is
"midi"|"audio"|"both". `patch` is a `dict[str, ParamValue]` that gets snapshot-
copied and passed to each Voice at note-on time.

**Voice lifecycle:** Voices are ephemeral — one per sounding note. The patch on
the Track is the "current patch". When a new note fires, it gets a copy of the
track patch. Changing params mid-phrase affects the next note, not the current one.

**Synth commands:**
- `@sine set bass cutoff 80` — namespaced, works any time
- `synth bass` — enters synth mode (solos track, starts playback)
- In synth mode: `set cutoff 80`, `params`, `preset save warm`, `preset load warm`, `exit`

**SineVoice PARAMS:**
```python
PARAMS = {
    "attack":  Param(default=0.01, min=0.001, max=10.0, scale="log", unit="s"),
    "decay":   Param(default=0.05, min=0.001, max=10.0, scale="log", unit="s"),
    "sustain": Param(default=0.8,  min=0.0,   max=1.0,  scale="lin"),
    "release": Param(default=0.15, min=0.001, max=10.0, scale="log", unit="s"),
    "volume":  Param(default=1.0,  min=0.0,   max=1.0,  scale="lin"),
}
```

## Known bugs to fix first

### 1. Audio note-off not being sent (critical)

In `core/engine.py`, `_fire_notes` calls `self.audio.note_on(...)` but there is
no corresponding `self.audio.note_off(...)` call when the gate expires.

The MIDI note-off path: `_run()` polls `self.active_notes` each step and sends
MIDI note_off when `now >= off_time`. The audio engine needs the same treatment.

Fix: when `send_audio`, also append `(note, track.instrument, off_time)` to a
separate `self.audio_active_notes` list on the Sequencer. Then in `_run()`,
alongside the MIDI note-off loop, check `audio_active_notes` and call
`self.audio.note_off(note, track_name)` when expired.

`AudioEngine.note_off()` already exists — it queues a NoteEvent with velocity=0 on
the track's voice builder thread, behind any note-ons still being built. The builder
passes it to the callback, which calls `voice.release()` on every voice with that
note on that track. The same note on other tracks keeps sounding.

### 2. `_resolve()` in SynthDispatcher returns wrong type on error

`_resolve()` currently returns `(None, [error_msg])` on failure and
`((track, voice_cls, params), [])` on success. The caller does:
```python
result, err = self._resolve(...)
if err: return err
track, voice_cls, params = result
```
This works but the type is awkward. Not a runtime bug, just a code smell.
Low priority — fix if touching that file anyway.

## Remaining work

### Priority 1: Subtractive synth voice

Create `audio/synths/subtr.py` — `SubtractiveVoice`.

**Signal chain:** oscillator → filter → amp envelope

**PARAMS to expose:**
```python
PARAMS = {
    # Oscillator
    "wave":     Param(default="saw", choices=["saw", "square", "tri", "sine"]),
    "detune":   Param(default=0.0, min=-100.0, max=100.0, unit="cents"),
    # Filter
    "cutoff":   Param(default=2000.0, min=20.0, max=20000.0, scale="log", unit="Hz"),
    "resonance":Param(default=0.3,  min=0.0,  max=0.99),
    "env_amt":  Param(default=0.5,  min=0.0,  max=1.0),   # filter env depth
    # Amp envelope
    "attack":   Param(default=0.01, min=0.001, max=10.0, scale="log", unit="s"),
    "decay":    Param(default=0.1,  min=0.001, max=10.0, scale="log", unit="s"),
    "sustain":  Param(default=0.7,  min=0.0,  max=1.0),
    "release":  Param(default=0.2,  min=0.001, max=10.0, scale="log", unit="s"),
    # Filter envelope (separate ADSR)
    "f_attack": Param(default=0.05, min=0.001, max=10.0, scale="log", unit="s"),
    "f_decay":  Param(default=0.3,  min=0.001, max=10.0, scale="log", unit="s"),
    "f_sustain":Param(default=0.2,  min=0.0,  max=1.0),
    "volume":   Param(default=0.8,  min=0.0,  max=1.0),
}
```

**Oscillator implementation:**
Generate a full buffer of samples at once using numpy (not sample-by-sample loop).
Use band-limited waveforms to avoid aliasing:
- `saw`: `2 * (phase/2π - floor(phase/2π + 0.5))` — naive, or use PolyBLEP for quality
- `square`: sign of sin(phase) — naive is fine for a first pass
- `tri`: `2 * abs(saw) - 1`
- `sine`: `sin(phase)`

Phase accumulation: `phase += 2π * freq / sr` per sample (vectorized with cumsum).

**Filter implementation:**
Use a biquad low-pass filter with state variables. The coefficients change each
render call based on current cutoff/resonance values. Store filter state
(`x1, x2, y1, y2`) on the voice instance.

Biquad LP coefficients (use Audio EQ Cookbook formulas):
```
w0 = 2π * cutoff / sr
alpha = sin(w0) / (2 * Q)   # Q = resonance mapped to 0.5–10 range
b0 = (1 - cos(w0)) / 2
b1 = 1 - cos(w0)
b2 = (1 - cos(w0)) / 2
a0 = 1 + alpha
a1 = -2 * cos(w0)
a2 = 1 - alpha
```
Apply per-sample in a loop (filter state prevents vectorization).

For the filter envelope: compute a separate ADSR that modulates the cutoff
multiplicatively: `effective_cutoff = cutoff * (1 + env_amt * filter_env_level)`,
clamped to [20, 20000].

**Register in `audio/registry.py`:**
```python
from audio.synths.subtr import SubtractiveVoice
register_voice("subtr", SubtractiveVoice)
```

SYNTH_NAME = "subtr" on the class.

### Priority 2: Sampler voice

Create `audio/synths/sampler.py` — `SamplerVoice`.

Unlike synthesis voices, the sampler needs to load a sample file before it can
play. The design:

**PARAMS:**
```python
PARAMS = {
    "file":    Param(default="", choices=None),  # path to audio file
    "pitch":   Param(default=0.0, min=-24.0, max=24.0, unit="semitones"),
    "start":   Param(default=0.0, min=0.0, max=1.0),   # normalized start position
    "end":     Param(default=1.0, min=0.0, max=1.0),   # normalized end position
    "loop":    Param(default="off", choices=["off", "on"]),
    "attack":  Param(default=0.005, min=0.0, max=1.0, unit="s"),
    "release": Param(default=0.1,   min=0.0, max=5.0, unit="s"),
    "volume":  Param(default=1.0,   min=0.0, max=1.0),
}
```

**Sample cache:** A class-level `dict[str, np.ndarray]` that caches loaded files
so the same file isn't read from disk on every note-on. Use `soundfile.read()`
to load (already available via sounddevice's dependency, or add `soundfile` to deps).

**Pitch shifting:** To play a sample at a different pitch, adjust the playhead
increment: `inc = (sr_sample / sr_engine) * 2^(semitones/12)`. Use linear
interpolation for the fractional playhead position.

**Note-triggered pitch:** The sampler maps MIDI note 60 (C4) to the sample's
natural pitch. Playing note 72 transposes up 12 semitones, etc.

**`load` command (new):** Add to `SynthDispatcher` or as a standalone command:
`@sampler load <track> <filepath>` — sets `track.patch["file"] = filepath` and
pre-warms the sample cache. Or handle this automatically in `SamplerVoice.__init__`
on first instantiation.

### Priority 3: Fix audio note-off (see bugs section above)

### Priority 4: Tests

Add `tests/test_audio.py`:

```python
# Test Voice base class
def test_voice_patch_defaults():
    # SineVoice with no patch uses PARAMS defaults

def test_voice_patch_override():
    # SineVoice with patch overrides specific params

# Test SineVoice
def test_sine_renders_nonzero():
    # render(256) returns (256, 2) float32 array with non-zero values

def test_sine_goes_silent_after_release():
    # after release() + enough render() calls, voice.is_done == True

def test_sine_attack_applied():
    # with attack=0.5s, first frame is near zero (still in attack)

# Test AudioEngine
def test_engine_start_stop():
    # starts and stops without error

def test_engine_note_on_spawns_voice():
    # after note_on, the track's builder thread builds the voice,
    # then the next callback adds it to _voices

# Test SynthDispatcher
def test_set_valid_param():
    # @sine set track attack 0.1 updates track.patch

def test_set_invalid_param():
    # @sine set track bogus 1.0 returns error message

def test_set_out_of_range():
    # @sine set track attack 99 returns range error

def test_params_shows_current():
    # @sine params track lists all params

def test_preset_save_load(tmp_path, monkeypatch):
    # save a preset, modify patch, load preset, verify restored
```

### Priority 5: CLAUDE.md update

Update `/Users/brent/Projects/personal/py-chat-midi/CLAUDE.md` to document:
- The `core/`, `audio/` package structure
- The Track/Pattern relationship
- How to add a new Voice type (4 steps: subclass Voice, declare PARAMS, add to registry.py)
- The `@synth_name` command namespace
- The synth mode (`synth <track>`) workflow

### Priority 6: UI synth panel

The web UI (in `static/`) currently doesn't render the `synth_focus` event that
is emitted when entering synth mode. The event payload is:
```json
{"type": "ui", "synth_focus": "track_name", "patch": {"attack": 0.01, ...}}
```
And on exit: `{"type": "ui", "synth_focus": null}`

The UI should display a parameter panel when in synth mode showing current param
values, updating live as `set` commands are executed (which emit `synth_patch` events):
```json
{"type": "ui", "synth_patch": "track_name", "patch": {...}}
```

The panel should be read-only (consistent with the overall design), styled to
match the existing dark aesthetic in `static/style.css`.

## Development workflow

```bash
# Run tests
uv run pytest tests/ -q --ignore=tests/test_ui.py

# Lint
uv run ruff check .
uv run ruff format .

# Run the app
uv run uvicorn server:app --reload
# Open http://127.0.0.1:8000
```

## Style guidelines (from CLAUDE.md)

- No print statements for debugging — use logging
- Type hints on all function signatures
- Short focused functions
- PEP 8 / ruff-compatible (line length 100)
- Write tests for all new features

## Constraints

- Do NOT touch `static/` files unless working on Priority 6
- Do NOT change the command syntax established above
- Keep audio callback (`AudioEngine._callback`) non-blocking — no Python allocations,
  no I/O, no locks, no voice construction inside the callback. Voices are built on one
  thread per track and reach the callback through a SimpleQueue, which is lock-free.
- The `Voice.render()` method must also be non-blocking for the same reason.
  Pre-allocate all buffers in `__init__`.
