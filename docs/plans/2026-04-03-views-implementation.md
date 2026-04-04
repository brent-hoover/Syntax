# Views Implementation Plan

**Goal:** Implement the three-view UI (Pattern / Arranger / Rack) with a modal command system, replacing the current single-view layout.

**Reference:** `wireframes/views.html` — visual spec · `docs/COMMANDS.md` — command reference

**Guiding principles:**
- UI is read-only. All changes come through commands.
- View = mode. The active view determines command context.
- Track-first addressing: `@<track>` not `@<synth>`.

---

## Phase 1 — `@<track>` Command Redesign

**Why first:** Every Rack command uses track-first syntax. Fixing the dispatcher before building the UI means the UI never needs to know about synth types.

**Current behaviour:** `SynthDispatcher.dispatch(synth_name, rest)` — the prefix is the synth type (`@sine`), and track name is the first positional arg.

**New behaviour:** The `@` prefix is the track name. The dispatcher looks up the track's instrument internally.

### Changes

**`core/synth_dispatch.py`**
- `dispatch(track_name, rest)` — rename parameter, remove the synth-name-matches-track-instrument validation gate
- `_resolve(track_name)` — look up track, then derive `synth_name = track.instrument`; return error if track has no instrument
- All four subcommands (`set`, `params`, `reset`, `preset`) inherit the fix via `_resolve`
- Error messages update to say `@<track>` not `@<synth>`

**`core/interface.py`** — `handle()` `@`-prefix dispatch
- Currently: `synth_name, _, rest = line[1:].partition(" ")` → passes `synth_name` to dispatcher
- After: same parse, but `synth_name` is now interpreted as `track_name`; no other change needed at the call site

**`docs/COMMANDS.md`** — mark `@<track>` syntax as ✅, remove ⚠️ redesign note

### Migration note
Existing save files and macros using `@sine set bass ...` will break. Since this is a personal project with no external users, we do a clean cut: update `examples/audio_demo.json` and any macros to use `@bass set ...`.

---

## Phase 2 — Modal Command System

**Why second:** Both Rack and Arranger need mode-aware dispatch. Building it before either view means we only write it once.

### `CommandInterface._mode`

Add `self._mode: str = "pattern"` to `__init__`. Valid values: `"pattern"`, `"arranger"`, `"rack"`.

```python
# core/interface.py
self._mode: str = "pattern"
```

### `view` command

```python
@command("view", "other", "switch active view",
         usage="view pattern|arranger|rack")
def cmd_view(self, args: str) -> None:
    mode = args.strip().lower()
    if mode not in ("pattern", "arranger", "rack"):
        self._emit("  Usage: view pattern|arranger|rack")
        return
    self._mode = mode
    self.seq._notify({"type": "mode", "mode": mode})
    self._emit(f"  ✓ View → {mode}")
```

### WebSocket protocol addition

New server → client message:
```json
{"type": "mode", "mode": "pattern|arranger|rack"}
```

Frontend receives this and switches the active view tab + updates the mode badge. The frontend can also trigger it by clicking a tab, sending:
```json
{"type": "command", "line": "view arranger"}
```

### Modal dispatch in `handle()`

Commands with mode-dependent behaviour are dispatched through a mode check before the normal flat `if/elif` chain. Initial set:

| Command | Pattern | Arranger | Rack |
|---------|---------|----------|------|
| `put` | place notes in pattern | place pattern in clip slot | → `set` (param) |
| `clear` | clear pattern steps | remove clips from bars | → `reset` (param) |
| `mute` | toggle mute on pattern | mute clips at bars | — |
| `show` | show pattern in HCW | show track in arranger | show track in rack |
| `hide` | hide pattern from HCW | hide track from arranger | hide track from rack |
| `set` | — | — | set synth param (Rack mode shorthand) |
| `params` | — | — | list synth params |
| `preset` | — | — | save/load/list presets |
| `reset` | — | — | reset params to defaults |
| `focus` | scroll to pattern | scroll to track/bar | select track in sidebar |

Implementation: at the top of `handle()`, before the main dispatch, check `self._mode` and re-route if the command has modal behaviour. Keep pattern-mode behaviour as the default/fallback for commands not yet implemented in other modes.

### Code sketch — modal routing in `handle()`

```python
# core/interface.py  —  handle() method, inserted BEFORE the main if/elif chain

def handle(self, line: str) -> tuple[bool, list[str]]:
    self._output.clear()
    line = line.strip()
    if not line:
        return True, []

    # ── @<track> prefix ─────────────────────────────────────────────────
    if line.startswith("@"):
        track_name, _, rest = line[1:].partition(" ")
        return True, self.synth_dispatch.dispatch(track_name, rest)

    cmd, _, args = line.partition(" ")
    cmd = cmd.lower()

    # ── Modal re-routing ─────────────────────────────────────────────────
    # Commands whose meaning depends on self._mode.
    # Each branch either handles the command fully and returns, or falls
    # through to the shared implementation below.
    _MODAL = {"put", "clear", "mute", "show", "hide", "set",
              "params", "preset", "reset", "focus"}

    if cmd in _MODAL:
        if self._mode == "arranger":
            handled = self._handle_arranger(cmd, args)
            if handled:
                return True, list(self._output)
            # fall through to pattern behaviour if arranger handler returns False
        elif self._mode == "rack":
            handled = self._handle_rack(cmd, args)
            if handled:
                return True, list(self._output)
            # fall through for unimplemented rack commands

    # ── Pattern-mode (default) dispatch ──────────────────────────────────
    if cmd == "put":
        ...  # existing put implementation
    elif cmd == "clear":
        ...  # existing clear implementation
    # ... rest of existing if/elif chain unchanged ...
```

`_handle_arranger(cmd, args)` and `_handle_rack(cmd, args)` are private methods that return `True` if they consumed the command, `False` to fall through. This keeps the main dispatch uncluttered and makes each mode's overrides independently testable.

```python
def _handle_rack(self, cmd: str, args: str) -> bool:
    """Handle commands that have Rack-mode overrides.
    Returns True if the command was consumed, False to fall through."""
    if self._rack_track is None:
        # No track selected — only 'focus' makes sense without context
        if cmd == "focus":
            self._rack_track = args.strip()
            self._emit(f"  ✓ Rack focus → {self._rack_track}")
            self.seq._notify({"type": "rack_focus", "track": self._rack_track})
            return True
        return False  # fall through to pattern-mode for unselected rack

    track = self._rack_track

    if cmd in ("set", "params", "preset", "reset"):
        # Shorthand: prepend @<track> and re-dispatch
        self.synth_dispatch.dispatch(track, f"{cmd} {args}".strip())
        return True
    if cmd == "focus":
        self._rack_track = args.strip()
        self._emit(f"  ✓ Rack focus → {self._rack_track}")
        self.seq._notify({"type": "rack_focus", "track": self._rack_track})
        return True
    if cmd == "show":
        self.seq._notify({"type": "ui", "rack_show": args.strip()})
        return True
    if cmd == "hide":
        self.seq._notify({"type": "ui", "rack_hide": args.strip()})
        return True
    return False


def _handle_arranger(self, cmd: str, args: str) -> bool:
    """Handle commands that have Arranger-mode overrides.
    Returns True if the command was consumed, False to fall through.
    Stub — filled in during Phase 5."""
    # Phase 4/5 work — not yet implemented.
    # Returning False for all commands passes through to pattern behaviour.
    _ = cmd, args
    return False
```

**`_rack_track`** — add `self._rack_track: str | None = None` to `__init__` alongside `_mode`. This is the currently selected track in Rack mode. `exit` in Rack mode sets it to `None` (deselects) rather than stopping playback.

### Synth mode relationship

`synth <track>` currently enters a transient `_synth_context`. In Rack mode this becomes permanent context (the selected track in the sidebar). `exit` in Rack mode deselects the track rather than stopping playback. When Rack mode is fully implemented, `synth` command becomes an alias for `view rack` + `focus <track>`.

---

## Phase 3 — Rack View

The Rack view is primarily a display of existing data — track list + synth params. The heavy lifting is already done (AudioEngine, Voice classes, SynthDispatcher). The work is:

1. Wiring the frontend tab to send `view rack`
2. Rendering the rack sidebar from track state
3. Rendering the param panel from the selected track's patch
4. Updating the panel live when `@<track> set` commands change patch values (the `synth_patch` UI event already exists)

### Data flow

```
User types: set cutoff 1200
→ CommandInterface.handle() sees mode=rack, selected track=lead
→ routes to @lead set cutoff 1200
→ SynthDispatcher updates track.patch
→ seq._notify({"type":"ui","synth_patch":"lead","patch":{...}})
→ WebSocket pushes to frontend
→ Rack panel re-renders knob positions + value displays
```

### Frontend changes (`static/app.js`, `static/index.html`)

- Add `view-rack` div (based on wireframe)
- Rack sidebar: render from `state.tracks` — track name, instrument, output
- Param panel: render from `state.tracks[selected].patch` — knob SVG positions calculated from normalised param value
- Handle `{"type":"ui","synth_patch":name,"patch":{...}}` to update panel
- Selected track stored as client-side state (`rackTrack`)
- `focus <track>` command sets `rackTrack` and scrolls sidebar

### New commands (Rack mode)

These are the `@<track>` shorthand forms — only active in Rack mode with a track selected:

| Command | Rack behaviour |
|---------|---------------|
| `set <param> <value> ...` | `@<rackTrack> set <param> <value>` |
| `params` | `@<rackTrack> params` |
| `reset` | `@<rackTrack> reset` |
| `preset save\|load\|list [name]` | `@<rackTrack> preset ...` |
| `focus <track>` | Select track in rack sidebar |

### Knob rendering

Knobs are SVG arcs. A normalised value `t ∈ [0,1]` maps to an arc from −135° to +135° (270° total sweep). The indicator line rotates from −135° (min) to +135° (max).

```
angle = -135 + t * 270  (degrees)
```

The arc endpoint for a given angle at radius 15, centre (22,22):
```
x = 22 + 15 * sin(angle_rad)
y = 22 - 15 * cos(angle_rad)
```

Use `large-arc-flag = 1` when the arc sweep > 180°.

---

## Phase 4 — Arranger Data Model

**Design before building.** The Arranger view needs a stable data model before any UI work begins.

### Core types

```python
# core/arrangement.py  (new file)

from dataclasses import dataclass, field

@dataclass
class Clip:
    pattern: str          # pattern name (reference, not copy)
    start: int = 0        # first step to play (0-indexed within pattern)
    end: int | None = None  # last step (None = pattern length - 1)
    volume: float = 1.0
    pan: float = 0.0
    time_sig: str = "4/4"
    muted: bool = False

    def to_dict(self) -> dict: ...
    @classmethod
    def from_dict(cls, d: dict) -> "Clip": ...


@dataclass
class Arrangement:
    """
    clips[measure][track] = Clip | None
    measure is 0-indexed bar number.
    """
    measure_steps: int = 16           # global — same width for all tracks
    clips: dict[int, dict[str, Clip]] = field(default_factory=dict)

    def set_clip(self, measure: int, track: str, clip: Clip) -> None: ...
    def clear_clip(self, measure: int, track: str) -> None: ...
    def to_dict(self) -> dict: ...
    @classmethod
    def from_dict(cls, d: dict) -> "Arrangement": ...
```

### Automation tracks

An automation track targets a specific track + param. It lives alongside pattern clips but renders as a curve rather than a block.

```python
@dataclass
class AutomationPoint:
    measure: int
    step: int       # step within measure (0 to measure_steps-1)
    value: float    # normalised 0.0–1.0

@dataclass  
class AutomationTrack:
    name: str           # e.g. "~cutoff"
    target_track: str   # track name
    target_param: str   # param name
    points: list[AutomationPoint] = field(default_factory=list)
```

### Integration with `Sequencer`

- `Sequencer` gets an `arrangement: Arrangement` field
- `Sequencer` gets a `song_mode: bool` flag
- In song mode, the playback thread advances through measures, fires clips from `arrangement.clips` instead of looping all patterns
- `save`/`load` serialize `arrangement` alongside `patterns` and `tracks`

### Key design decisions captured

1. **Global `measure_steps`** — all tracks share the same bar width. A pattern with fewer steps loops within the measure; one with more steps is truncated to `end`.
2. **Reference not copy** — clips point to pattern names. Changing the pattern changes all clips that reference it. Use `fork` to diverge.
3. **Step-based not time-based** — positions are in steps, not seconds. BPM changes affect playback speed uniformly.
4. **Automation is separate** from pattern `cc_auto`. `cc_auto` is per-pattern; `AutomationTrack` spans measures independently of which pattern is playing.

---

## Phase 5 — Arranger View

Deferred until Phase 4 (data model) is complete and stable.

High-level scope:
- Add `view-arranger` div to frontend (based on wireframe)
- Track header column rendered from `state.tracks` + `state.arrangement.automation_tracks`
- Timeline rendered from `state.arrangement.clips` — clip blocks positioned by measure index
- Playhead advances in song mode via existing `playhead` WebSocket events (measure + step)
- Clip detail strip shows on clip `focus`
- Loop bracket reflects `state.arrangement.loop_start` / `loop_end`

New commands (Arranger mode):

| Command | Syntax | Notes |
|---------|--------|-------|
| `put` | `put <track> <bars> <pattern>` | bars: single, range, or list |
| `clear` | `clear <track> <bars>` | remove clips |
| `mute` | `mute <track> <bars>` | mute clips |
| `clip` | `clip <track> <bar> <prop> <value>` | vol, pan, start, end, sig |
| `loop` | `loop <start> <end>` | set loop bracket (bar numbers) |
| `goto` | `goto <bar>` | scroll viewport to bar |
| `fork` | `fork <pattern> as <name>` | duplicate pattern, assign new name |

---

## Implementation Order

```
Phase 1  @<track> redesign          — small, no UI, unblocks everything
Phase 2  Modal system               — command routing, view command, WS protocol
Phase 3  Rack view                  — frontend + command shorthand in Rack mode
Phase 4  Arranger data model        — Python only, no UI
Phase 5  Arranger view              — frontend + arranger commands
```

Phases 1–3 are tightly coupled and should be done in one pass. Phases 4–5 are independent and can be a separate pass.

---

## Files Touched

| File | Phase | Change |
|------|-------|--------|
| `core/synth_dispatch.py` | 1 | Track-first dispatch |
| `core/interface.py` | 1, 2 | `@` routing fix, `_mode`, `view` cmd, modal dispatch |
| `core/arrangement.py` | 4 | New file — `Clip`, `Arrangement`, `AutomationTrack` |
| `core/engine.py` | 4 | Add `arrangement` field, song-mode playback |
| `server.py` | 2, 3, 5 | Mode message in WS protocol, state includes arrangement |
| `static/index.html` | 3, 5 | Rack + Arranger view divs |
| `static/app.js` | 2, 3, 5 | Tab switching, rack panel, arranger timeline, mode badge |
| `static/style.css` | 3, 5 | Rack + Arranger styles (from wireframe) |
| `docs/COMMANDS.md` | 1 | Mark `@<track>` as ✅ |
| `examples/audio_demo.json` | 1 | Update `@bass set` syntax in any macros |
