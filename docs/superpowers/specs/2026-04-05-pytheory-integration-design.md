# PyTheory Integration Design

## Overview

Integrate [pytheory](https://pytheory.kennethreitz.org/) into py-chat-midi to add chord building, scale-aware input, chord progressions, pattern identification, and AI-accessible music theory tools.

pytheory is fully coupled — no adapter abstraction. Its API is used directly in `core/theory.py`.

## Architecture

### New module: `core/theory.py`

Stateless, purely functional module. All functions accept and return MIDI integers and plain strings — no pytheory types leak into the rest of the codebase.

```python
def chord_notes(symbol: str, octave: int = 3) -> list[int]
    # "Cm7" -> [60, 63, 67, 70]

def scale_notes(root: str, scale_name: str, octave: int = 3) -> list[int]
    # "C", "dorian" -> [60, 62, 63, 65, 67, 69, 70]

def progression_chords(numerals: str, key: str) -> list[list[int]]
    # "I-IV-V-I", "Cmaj" -> [[60,64,67], [65,69,72], [67,71,74], [60,64,67]]

def identify_notes(midi_notes: list[int]) -> str | None
    # [60, 63, 67, 70] -> "C minor 7th"

def degree_to_midi(degrees: list[int], root: str, scale_name: str, octave: int = 3) -> list[int]
    # [1, 3, 5] in C major -> [60, 64, 67]

def available_scales() -> list[str]
    # All scale names pytheory supports

def snap_to_scale(note: int, root: str, scale_name: str) -> int
    # Quantize a MIDI note to the nearest in-scale pitch
```

### Global key state on Sequencer

State lives on `Sequencer`, not in theory.py:

```python
self.key_root: str | None = None      # "C", "F#", etc.
self.key_scale: str | None = None     # "major", "dorian", etc.
self.snap_enabled: bool = False
```

Included in WebSocket `state` messages. Saved/loaded with sessions.

## New Commands

### `chord` (generators)

Place chord tones on a pattern.

```
chord bass Cm7              # fill all steps with chord tones
chord bass 0,4,8,12 Cm7    # place at specific steps
chord bass Cm7/G            # inversions (if pytheory supports)
```

- Clears targeted steps first, stacks chord tones on specified steps.
- Default velocity: 100.
- Uses `chord_notes()` from `core/theory.py`.

### `key` (other)

Set or clear the global musical key.

```
key C minor
key F# dorian
key off
```

- Sets `seq.key_root` and `seq.key_scale`.
- Displayed in transport state / UI transport bar.
- Required by `degree`, `snap`, and `scale` keyword in `arp`/`euclid`.

### `degree` (generators)

Place scale degrees on a pattern. Requires key to be set.

```
degree bass 0-15 1,3,5,7   # place degrees across steps
degree bass 0,4,8,12 1     # root note on beats
```

- Degrees are 1-indexed (1 = root).
- Cycles through the degree list across steps (same pattern as `arp`).
- Uses `degree_to_midi()` from `core/theory.py`.

### `snap` (other)

Toggle scale snapping for `put`.

```
snap on
snap off
```

- When on, `put` quantizes notes to the nearest scale tone via `snap_to_scale()`.
- Requires key to be set; no-op if key is off.
- Applied at the point `_parse_notes()` returns — one-line addition.

### `identify` (other)

Analyze the notes in a pattern and name the chord.

```
identify bass              # -> "C minor 7th (Cm7)"
```

- Collects unique MIDI notes from all steps.
- Passes to `identify_notes()`.
- Reports chord name or "no chord identified."

### `progression` (generators)

Generate a chord progression across a pattern's steps.

```
progression bass I-IV-V-I Cmaj
progression bass i-iv-VII Cmin
```

- Divides pattern steps evenly among chords (e.g., 16 steps / 4 chords = 4 steps each).
- Each chord section gets its tones stacked.
- Key argument format: `<root><maj|min>`.
- Uses `progression_chords()` from `core/theory.py`.

## Existing Command Enhancements

### `arp` and `euclid` — scale keyword

When a global key is set, the keyword `scale` can replace the notes argument:

```
key C minor
euclid bass 5 scale        # uses key's scale notes across one octave
arp bass scale updown       # arpeggiate the scale
```

- `scale` in the notes position triggers `scale_notes()` using the global key.
- Existing explicit-note syntax is unchanged.

### `put` — snap integration

When `snap_enabled` is true and a key is set:

```
key C minor
snap on
put bass 0 C#3 100         # snaps to C3 (nearest in-scale tone)
```

Snap is applied after `_parse_notes()` returns, before notes are placed.

## AI Integration

### Automatic tool registration

All six new commands use the `@command` decorator, so they auto-register as AI tools via the existing `_command_registry` -> `_build_tool_definitions()` pipeline. No extra wiring needed.

### Context enrichment

In `_build_context_block()`, append the current key to the song state:

```
Current key: C minor (snap: on)
```

This lets the AI (Frank) know the musical context and use `chord`, `degree`, `progression` intelligently.

### AI-driven identification

Frank can call `identify` to analyze patterns before suggesting changes — e.g., "this pattern is a Cm7, want me to add a ii-V-I progression?"

## Dependencies

- Add `pytheory` to project dependencies via `uv add pytheory`.
- pytheory is the only new dependency.

## Testing

- Unit tests for all `core/theory.py` functions (mock-free, pytheory is fast).
- Command tests for each new command in `interface.py`.
- Integration test: set key, use degree/snap/arp-scale, verify MIDI output.
- AI tool test: verify new commands appear in `_build_tool_definitions()`.

## Implementation Order

1. Add pytheory dependency
2. `core/theory.py` — all functions with tests
3. `chord` command + tests
4. `key` command + state on Sequencer + WebSocket broadcast + save/load
5. `degree` command + tests
6. `snap` command + `put` integration + tests
7. `identify` command + tests
8. `progression` command + tests
9. `arp`/`euclid` scale keyword enhancement + tests
10. AI context enrichment (key state in `_build_context_block`)
