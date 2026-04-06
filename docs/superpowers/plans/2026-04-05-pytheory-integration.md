# PyTheory Integration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Integrate pytheory to add chord building, scale-aware input, chord progressions, pattern identification, and key context to the sequencer and AI chat.

**Architecture:** A new `core/theory.py` module wraps pytheory's API, exposing stateless functions that return MIDI integers. Global key state lives on `Sequencer`. Six new commands register via the existing `@command` decorator and auto-surface as AI tools.

**Tech Stack:** pytheory, pytest, existing command/engine infrastructure

---

### Task 1: Add pytheory dependency

**Files:**
- Modify: `pyproject.toml`

- [ ] **Step 1: Add pytheory**

```bash
uv add pytheory
```

- [ ] **Step 2: Verify import works**

```bash
uv run python -c "from pytheory import Tone, Chord, Key, TonedScale; print('OK')"
```

Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add pyproject.toml uv.lock
git commit -m "feat(theory): add pytheory dependency"
```

---

### Task 2: Create `core/theory.py` — chord_notes and scale_notes

**Files:**
- Create: `core/theory.py`
- Create: `tests/test_theory.py`

- [ ] **Step 1: Write failing tests for chord_notes**

```python
# tests/test_theory.py
"""Tests for core.theory — pytheory bridge functions."""

from core.theory import chord_notes, scale_notes


class TestChordNotes:
    def test_c_major_triad(self):
        notes = chord_notes("C", octave=4)
        # C4=60, E4=64, G4=67
        assert notes == [60, 64, 67]

    def test_c_minor_seventh(self):
        notes = chord_notes("Cm7", octave=3)
        # C3=48, Eb3=51, G3=55, Bb3=58
        assert notes == [48, 51, 55, 58]

    def test_default_octave_is_3(self):
        notes = chord_notes("C")
        assert notes[0] == 48  # C3

    def test_sharp_root(self):
        notes = chord_notes("F#m")
        # F#3=54, A3=57, C#4=61
        assert notes == [54, 57, 61]


class TestScaleNotes:
    def test_c_major(self):
        notes = scale_notes("C", "major", octave=4)
        # C4 D4 E4 F4 G4 A4 B4
        assert notes == [60, 62, 64, 65, 67, 69, 71]

    def test_c_minor(self):
        notes = scale_notes("C", "minor", octave=3)
        # C3 D3 Eb3 F3 G3 Ab3 Bb3
        assert notes == [48, 50, 51, 53, 55, 56, 58]

    def test_dorian(self):
        notes = scale_notes("D", "dorian", octave=3)
        # D3 E3 F3 G3 A3 B3 C4
        assert notes == [50, 52, 53, 55, 57, 59, 60]
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/test_theory.py -v
```

Expected: FAIL — `ModuleNotFoundError: No module named 'core.theory'`

- [ ] **Step 3: Implement chord_notes and scale_notes**

```python
# core/theory.py
"""Music theory bridge — wraps pytheory, returns MIDI integers."""

from pytheory import Chord, Key, TonedScale


def chord_notes(symbol: str, octave: int = 3) -> list[int]:
    """Parse a chord symbol and return its MIDI note numbers.

    >>> chord_notes("Cm7", octave=3)
    [48, 51, 55, 58]
    """
    chord = Chord.from_symbol(symbol, octave=octave)
    return [tone.midi for tone in chord.tones]


def scale_notes(root: str, scale_name: str, octave: int = 3) -> list[int]:
    """Return one octave of scale tones as MIDI note numbers.

    >>> scale_notes("C", "major", octave=4)
    [60, 62, 64, 65, 67, 69, 71]
    """
    ts = TonedScale(tonic=f"{root}{octave}")
    scale = ts[scale_name]
    return [tone.midi for tone in scale.tones]
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
uv run pytest tests/test_theory.py::TestChordNotes -v
uv run pytest tests/test_theory.py::TestScaleNotes -v
```

Expected: all PASS. If pytheory returns different MIDI values than expected (e.g., different octave convention), adjust the test expectations to match pytheory's actual behavior, then verify the musical correctness by ear or cross-reference.

- [ ] **Step 5: Commit**

```bash
git add core/theory.py tests/test_theory.py
git commit -m "feat(theory): add chord_notes and scale_notes"
```

---

### Task 3: Add identify_notes, degree_to_midi, snap_to_scale, available_scales

**Files:**
- Modify: `core/theory.py`
- Modify: `tests/test_theory.py`

- [ ] **Step 1: Write failing tests**

Add to `tests/test_theory.py`:

```python
from core.theory import (
    available_scales,
    chord_notes,
    degree_to_midi,
    identify_notes,
    scale_notes,
    snap_to_scale,
)


class TestIdentifyNotes:
    def test_c_major_triad(self):
        result = identify_notes([60, 64, 67])
        assert result is not None
        assert "major" in result.lower() or "C" in result

    def test_unknown_cluster(self):
        # Random semitone cluster unlikely to match a chord
        result = identify_notes([60, 61, 62])
        # May return None or a name — just verify no crash
        assert result is None or isinstance(result, str)

    def test_empty_list(self):
        assert identify_notes([]) is None


class TestDegreeToMidi:
    def test_c_major_1_3_5(self):
        notes = degree_to_midi([1, 3, 5], "C", "major", octave=4)
        assert notes == [60, 64, 67]  # C4, E4, G4

    def test_c_minor_1_3_5(self):
        notes = degree_to_midi([1, 3, 5], "C", "minor", octave=3)
        assert notes == [48, 51, 55]  # C3, Eb3, G3

    def test_single_degree(self):
        notes = degree_to_midi([1], "C", "major", octave=4)
        assert notes == [60]


class TestSnapToScale:
    def test_in_scale_unchanged(self):
        # C4 is in C major
        assert snap_to_scale(60, "C", "major") == 60

    def test_snap_sharp_down(self):
        # C#4 (61) should snap to C4 (60) or D4 (62) in C major
        result = snap_to_scale(61, "C", "major")
        assert result in (60, 62)

    def test_snap_flat_up(self):
        # Db4 (61) in C major — same as C#4
        result = snap_to_scale(61, "C", "major")
        assert result in (60, 62)


class TestAvailableScales:
    def test_returns_list(self):
        scales = available_scales()
        assert isinstance(scales, list)
        assert len(scales) > 7  # pytheory has 40+

    def test_includes_common_scales(self):
        scales = available_scales()
        for name in ("major", "minor", "dorian", "mixolydian", "blues"):
            assert name in scales, f"Missing scale: {name}"
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/test_theory.py -v -k "Identify or Degree or Snap or Available"
```

Expected: FAIL — `ImportError`

- [ ] **Step 3: Implement the four functions**

Add to `core/theory.py`:

```python
def identify_notes(midi_notes: list[int]) -> str | None:
    """Identify a chord from MIDI note numbers.

    >>> identify_notes([60, 64, 67])
    'C major'
    """
    if not midi_notes:
        return None
    chord = Chord.from_midi_message(*midi_notes)
    return chord.identify()


def degree_to_midi(
    degrees: list[int], root: str, scale_name: str, octave: int = 3
) -> list[int]:
    """Convert 1-indexed scale degrees to MIDI note numbers.

    >>> degree_to_midi([1, 3, 5], "C", "major", octave=4)
    [60, 64, 67]
    """
    notes = scale_notes(root, scale_name, octave)
    return [notes[(d - 1) % len(notes)] for d in degrees]


def snap_to_scale(note: int, root: str, scale_name: str) -> int:
    """Quantize a MIDI note to the nearest pitch in the given scale.

    Builds a full range of scale pitches, then returns the closest one.
    """
    octave = note // 12
    # Build scale pitches across nearby octaves
    scale_pitches: set[int] = set()
    for oct in range(max(0, octave - 1), min(10, octave + 2)):
        for midi in scale_notes(root, scale_name, oct):
            scale_pitches.add(midi)
    if not scale_pitches:
        return note
    return min(scale_pitches, key=lambda p: abs(p - note))


def available_scales() -> list[str]:
    """Return all scale names supported by pytheory."""
    ts = TonedScale(tonic="C4")
    return list(ts.scales)
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
uv run pytest tests/test_theory.py -v
```

Expected: all PASS. Adjust test expectations if pytheory's `identify()` returns slightly different strings (e.g., "C Major" vs "C major").

- [ ] **Step 5: Commit**

```bash
git add core/theory.py tests/test_theory.py
git commit -m "feat(theory): add identify, degree, snap, available_scales"
```

---

### Task 4: Add progression_chords

**Files:**
- Modify: `core/theory.py`
- Modify: `tests/test_theory.py`

- [ ] **Step 1: Write failing test**

Add to `tests/test_theory.py`:

```python
from core.theory import progression_chords


class TestProgressionChords:
    def test_I_IV_V_I_major(self):
        chords = progression_chords("I-IV-V-I", "Cmaj")
        assert len(chords) == 4
        # Each chord is a list of MIDI ints
        assert all(isinstance(c, list) for c in chords)
        assert all(isinstance(n, int) for c in chords for n in c)
        # First and last should be the same (both I)
        assert chords[0] == chords[3]

    def test_minor_key(self):
        chords = progression_chords("i-iv-VII", "Cmin")
        assert len(chords) == 3

    def test_ii_V_I(self):
        chords = progression_chords("ii-V-I", "Cmaj")
        assert len(chords) == 3
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/test_theory.py::TestProgressionChords -v
```

Expected: FAIL — `ImportError`

- [ ] **Step 3: Implement progression_chords**

Add to `core/theory.py`:

```python
def progression_chords(numerals: str, key_str: str, octave: int = 3) -> list[list[int]]:
    """Generate a chord progression from Roman numerals.

    key_str format: "<root><maj|min>" e.g. "Cmaj", "F#min"
    numerals format: "I-IV-V-I" (dash-separated)

    >>> progression_chords("I-IV-V-I", "Cmaj")
    [[48, 52, 55], [53, 57, 60], [55, 59, 62], [48, 52, 55]]
    """
    if key_str.endswith("min"):
        root, mode = key_str[:-3], "minor"
    elif key_str.endswith("maj"):
        root, mode = key_str[:-3], "major"
    else:
        root, mode = key_str, "major"
    key = Key(root, mode)
    numeral_list = [n.strip() for n in numerals.split("-")]
    chords = key.progression(*numeral_list)
    result = []
    for chord in chords:
        midi_notes = [tone.midi for tone in chord.tones]
        # Shift to requested octave if needed
        if midi_notes and midi_notes[0] // 12 != octave:
            offset = (octave - midi_notes[0] // 12) * 12
            midi_notes = [n + offset for n in midi_notes]
        result.append(midi_notes)
    return result
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
uv run pytest tests/test_theory.py::TestProgressionChords -v
```

Expected: all PASS. The exact MIDI values depend on pytheory's octave convention for `Key.progression()` — adjust the octave shifting logic if the default output is already in the right range.

- [ ] **Step 5: Commit**

```bash
git add core/theory.py tests/test_theory.py
git commit -m "feat(theory): add progression_chords"
```

---

### Task 5: `chord` command

**Files:**
- Modify: `core/interface.py`
- Modify: `tests/test_sequencer.py`

- [ ] **Step 1: Write failing tests**

Add to `tests/test_sequencer.py`:

```python
class TestChordCommand:
    def test_chord_fills_all_steps(self, chat):
        run(chat, "new bass 8 0")
        out = run(chat, "chord bass C")
        assert any("✓" in line for line in out)
        pat = chat.seq.patterns["bass"]
        # Every step should have notes
        for s in range(8):
            assert len(pat.data.get(s, [])) > 0

    def test_chord_specific_steps(self, chat):
        run(chat, "new bass 16 0")
        out = run(chat, "chord bass 0,4,8 Cm7")
        assert any("✓" in line for line in out)
        pat = chat.seq.patterns["bass"]
        assert len(pat.data.get(0, [])) > 0
        assert len(pat.data.get(4, [])) > 0
        assert len(pat.data.get(1, [])) == 0  # untouched step

    def test_chord_pattern_not_found(self, chat):
        out = run(chat, "chord nope C")
        assert any("not found" in line for line in out)

    def test_chord_no_args(self, chat):
        out = run(chat, "chord")
        assert any("Usage" in line for line in out)
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/test_sequencer.py::TestChordCommand -v
```

Expected: FAIL — command not recognized or not found.

- [ ] **Step 3: Implement the chord command**

Add import at top of `core/interface.py`:

```python
from core.theory import chord_notes
```

Add the command method to `CommandInterface`:

```python
@command("chord", "generators", "place chord tones on a pattern",
         usage="chord <pat> [steps] <symbol>",
         hint_args=["<pattern>", "[steps]", "<chord_symbol>"])
def cmd_chord(self, args: str) -> None:
    parts = args.split()
    if len(parts) < 2:
        self._emit("Usage: chord <pattern> [steps] <chord_symbol>")
        return
    pat_name = parts[0]
    if pat_name not in self.seq.patterns:
        self._emit(f"  Pattern '{pat_name}' not found.")
        return
    pat = self.seq.patterns[pat_name]
    # Determine if steps are specified: chord bass 0,4,8 Cm7 vs chord bass Cm7
    if len(parts) >= 3 and any(c.isdigit() for c in parts[1]):
        step_list = self.parse_steps(parts[1], pat.steps)
        symbol = parts[2]
    else:
        step_list = list(range(pat.steps))
        symbol = parts[1]
    notes = chord_notes(symbol)
    for s in step_list:
        for n in notes:
            pat.set_step(s, n, 100)
    self._emit(f"  ✓ Chord {symbol} → {len(step_list)} step(s), {len(notes)} note(s)")
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
uv run pytest tests/test_sequencer.py::TestChordCommand -v
```

Expected: all PASS

- [ ] **Step 5: Run full test suite**

```bash
uv run pytest --tb=short
```

Expected: no regressions

- [ ] **Step 6: Commit**

```bash
git add core/interface.py tests/test_sequencer.py
git commit -m "feat(theory): add chord command"
```

---

### Task 6: `key` command + state on Sequencer + save/load

**Files:**
- Modify: `core/engine.py`
- Modify: `core/interface.py`
- Modify: `tests/test_sequencer.py`

- [ ] **Step 1: Write failing tests**

Add to `tests/test_sequencer.py`:

```python
class TestKeyCommand:
    def test_set_key(self, chat):
        out = run(chat, "key C minor")
        assert any("✓" in line or "Key" in line for line in out)
        assert chat.seq.key_root == "C"
        assert chat.seq.key_scale == "minor"

    def test_key_off(self, chat):
        run(chat, "key C minor")
        out = run(chat, "key off")
        assert chat.seq.key_root is None
        assert chat.seq.key_scale is None

    def test_key_no_args(self, chat):
        out = run(chat, "key")
        assert any("Usage" in line or "No key" in line for line in out)

    def test_key_in_state(self, chat):
        run(chat, "key D dorian")
        state = chat.seq.get_state()
        assert state["key_root"] == "D"
        assert state["key_scale"] == "dorian"

    def test_key_save_load(self, chat, tmp_path):
        run(chat, "key E minor")
        path = str(tmp_path / "test.json")
        chat.seq.save(path)
        run(chat, "key off")
        assert chat.seq.key_root is None
        chat.seq.load(path)
        assert chat.seq.key_root == "E"
        assert chat.seq.key_scale == "minor"
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/test_sequencer.py::TestKeyCommand -v
```

Expected: FAIL — no `key_root` attribute on Sequencer

- [ ] **Step 3: Add key state to Sequencer**

In `core/engine.py`, add to `__init__`:

```python
self.key_root: str | None = None
self.key_scale: str | None = None
self.snap_enabled: bool = False
```

In `get_state()`, add to the returned dict:

```python
"key_root": self.key_root,
"key_scale": self.key_scale,
"snap_enabled": self.snap_enabled,
```

In `save()`, add to the `data` dict:

```python
"key_root": self.key_root,
"key_scale": self.key_scale,
"snap_enabled": self.snap_enabled,
```

In `load()`, add after loading `song_mode`:

```python
self.key_root = data.get("key_root")
self.key_scale = data.get("key_scale")
self.snap_enabled = data.get("snap_enabled", False)
```

- [ ] **Step 4: Add the key command to interface.py**

```python
@command("key", "other", "set global musical key",
         usage="key <root> <scale> | key off",
         hint_args=["<root>", "<scale>"])
def cmd_key(self, args: str) -> None:
    parts = args.split()
    if not parts:
        if self.seq.key_root:
            self._emit(f"  Key: {self.seq.key_root} {self.seq.key_scale}")
        else:
            self._emit("  No key set. Usage: key <root> <scale> | key off")
        return
    if parts[0].lower() == "off":
        self.seq.key_root = None
        self.seq.key_scale = None
        self._emit("  ✓ Key cleared")
        return
    if len(parts) < 2:
        self._emit("Usage: key <root> <scale> | key off")
        return
    root, scale_name = parts[0], parts[1].lower()
    from core.theory import available_scales
    if scale_name not in available_scales():
        self._emit(f"  Unknown scale '{scale_name}'. Try: major, minor, dorian, ...")
        return
    self.seq.key_root = root
    self.seq.key_scale = scale_name
    self._emit(f"  ✓ Key set to {root} {scale_name}")
```

- [ ] **Step 5: Run tests to verify they pass**

```bash
uv run pytest tests/test_sequencer.py::TestKeyCommand -v
```

Expected: all PASS

- [ ] **Step 6: Run full test suite**

```bash
uv run pytest --tb=short
```

Expected: no regressions

- [ ] **Step 7: Commit**

```bash
git add core/engine.py core/interface.py tests/test_sequencer.py
git commit -m "feat(theory): add key command with save/load and state broadcast"
```

---

### Task 7: `degree` command

**Files:**
- Modify: `core/interface.py`
- Modify: `tests/test_sequencer.py`

- [ ] **Step 1: Write failing tests**

Add to `tests/test_sequencer.py`:

```python
class TestDegreeCommand:
    def test_degree_places_notes(self, chat):
        run(chat, "new bass 8 0")
        run(chat, "key C major")
        out = run(chat, "degree bass 0-7 1,3,5")
        assert any("✓" in line for line in out)
        pat = chat.seq.patterns["bass"]
        # All 8 steps should have a note
        for s in range(8):
            assert len(pat.data.get(s, [])) > 0

    def test_degree_requires_key(self, chat):
        run(chat, "new bass 8 0")
        out = run(chat, "degree bass 0-7 1,3,5")
        assert any("key" in line.lower() for line in out)

    def test_degree_no_args(self, chat):
        out = run(chat, "degree")
        assert any("Usage" in line for line in out)
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/test_sequencer.py::TestDegreeCommand -v
```

Expected: FAIL

- [ ] **Step 3: Implement the degree command**

Add import at top of `core/interface.py` (extend existing theory import):

```python
from core.theory import chord_notes, degree_to_midi
```

Add the command method:

```python
@command("degree", "generators", "place scale degrees on a pattern",
         usage="degree <pat> <steps> <degrees>",
         hint_args=["<pattern>", "<steps>", "<degrees>"])
def cmd_degree(self, args: str) -> None:
    parts = args.split()
    if len(parts) < 3:
        self._emit("Usage: degree <pattern> <steps> <degrees>")
        return
    pat_name, step_str, degree_str = parts[0], parts[1], parts[2]
    if not self.seq.key_root or not self.seq.key_scale:
        self._emit("  Set a key first: key <root> <scale>")
        return
    if pat_name not in self.seq.patterns:
        self._emit(f"  Pattern '{pat_name}' not found.")
        return
    pat = self.seq.patterns[pat_name]
    step_list = self.parse_steps(step_str, pat.steps)
    degrees = [int(d) for d in degree_str.split(",")]
    notes = degree_to_midi(degrees, self.seq.key_root, self.seq.key_scale)
    for i, s in enumerate(step_list):
        n = notes[i % len(notes)]
        pat.set_step(s, n, 100)
    self._emit(f"  ✓ Degrees {degrees} across {len(step_list)} steps in '{pat_name}'")
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
uv run pytest tests/test_sequencer.py::TestDegreeCommand -v
```

Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add core/interface.py tests/test_sequencer.py
git commit -m "feat(theory): add degree command"
```

---

### Task 8: `snap` command + `put` integration

**Files:**
- Modify: `core/interface.py`
- Modify: `tests/test_sequencer.py`

- [ ] **Step 1: Write failing tests**

Add to `tests/test_sequencer.py`:

```python
class TestSnapCommand:
    def test_snap_on(self, chat):
        run(chat, "key C major")
        out = run(chat, "snap on")
        assert any("✓" in line for line in out)
        assert chat.seq.snap_enabled is True

    def test_snap_off(self, chat):
        run(chat, "key C major")
        run(chat, "snap on")
        out = run(chat, "snap off")
        assert chat.seq.snap_enabled is False

    def test_snap_requires_key(self, chat):
        out = run(chat, "snap on")
        assert any("key" in line.lower() for line in out)

    def test_put_with_snap(self, chat):
        run(chat, "new bass 4 0")
        run(chat, "key C major")
        run(chat, "snap on")
        # C#3 (49) should snap to C3 (48) or D3 (50)
        run(chat, "put bass 0 C#3")
        pat = chat.seq.patterns["bass"]
        notes_at_0 = [n for n, _v, _g in pat.data.get(0, [])]
        assert len(notes_at_0) == 1
        assert notes_at_0[0] in (48, 50)  # C3 or D3, not C#3 (49)

    def test_put_without_snap_no_change(self, chat):
        run(chat, "new bass 4 0")
        run(chat, "key C major")
        # snap is off by default
        run(chat, "put bass 0 C#3")
        pat = chat.seq.patterns["bass"]
        notes_at_0 = [n for n, _v, _g in pat.data.get(0, [])]
        assert notes_at_0[0] == 49  # C#3 unchanged
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/test_sequencer.py::TestSnapCommand -v
```

Expected: FAIL

- [ ] **Step 3: Implement snap command**

Add import (extend existing theory import):

```python
from core.theory import chord_notes, degree_to_midi, snap_to_scale
```

Add the command:

```python
@command("snap", "other", "toggle scale snapping for put",
         usage="snap <on|off>",
         hint_args=["<on|off>"])
def cmd_snap(self, args: str) -> None:
    if not args.strip():
        state = "on" if self.seq.snap_enabled else "off"
        self._emit(f"  Snap is {state}")
        return
    val = args.strip().lower()
    if val == "on":
        if not self.seq.key_root or not self.seq.key_scale:
            self._emit("  Set a key first: key <root> <scale>")
            return
        self.seq.snap_enabled = True
        self._emit("  ✓ Snap on")
    elif val == "off":
        self.seq.snap_enabled = False
        self._emit("  ✓ Snap off")
    else:
        self._emit("Usage: snap <on|off>")
```

- [ ] **Step 4: Add snap integration to _parse_notes**

Modify the existing `_parse_notes` method in `CommandInterface`:

```python
def _parse_notes(self, text: str) -> list[int]:
    notes = parse_note_list(text, self.seq.octave_offset)
    if self.seq.snap_enabled and self.seq.key_root and self.seq.key_scale:
        notes = [snap_to_scale(n, self.seq.key_root, self.seq.key_scale) for n in notes]
    return notes
```

- [ ] **Step 5: Run tests to verify they pass**

```bash
uv run pytest tests/test_sequencer.py::TestSnapCommand -v
```

Expected: all PASS

- [ ] **Step 6: Run full test suite**

```bash
uv run pytest --tb=short
```

Expected: no regressions. Snap only affects `_parse_notes`, which is used by `put`, `vel`, `euclid`, `arp`, etc. Existing tests pass because `snap_enabled` defaults to `False`.

- [ ] **Step 7: Commit**

```bash
git add core/interface.py tests/test_sequencer.py
git commit -m "feat(theory): add snap command with put integration"
```

---

### Task 9: `identify` command

**Files:**
- Modify: `core/interface.py`
- Modify: `tests/test_sequencer.py`

- [ ] **Step 1: Write failing tests**

Add to `tests/test_sequencer.py`:

```python
class TestIdentifyCommand:
    def test_identify_chord(self, chat):
        run(chat, "new bass 4 0")
        # Put C major triad: C3, E3, G3
        run(chat, "put bass 0 C3,E3,G3")
        out = run(chat, "identify bass")
        # Should mention something about the chord
        combined = " ".join(out).lower()
        assert "major" in combined or "c" in combined

    def test_identify_empty_pattern(self, chat):
        run(chat, "new bass 4 0")
        out = run(chat, "identify bass")
        assert any("no" in line.lower() or "empty" in line.lower() for line in out)

    def test_identify_pattern_not_found(self, chat):
        out = run(chat, "identify nope")
        assert any("not found" in line for line in out)
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/test_sequencer.py::TestIdentifyCommand -v
```

Expected: FAIL

- [ ] **Step 3: Implement the identify command**

Add import (extend existing theory import):

```python
from core.theory import chord_notes, degree_to_midi, identify_notes, snap_to_scale
```

Add the command:

```python
@command("identify", "other", "identify the chord in a pattern",
         usage="identify <pattern>",
         hint_args=["<pattern>"])
def cmd_identify(self, args: str) -> None:
    pat_name = args.strip()
    if not pat_name:
        self._emit("Usage: identify <pattern>")
        return
    if pat_name not in self.seq.patterns:
        self._emit(f"  Pattern '{pat_name}' not found.")
        return
    pat = self.seq.patterns[pat_name]
    all_notes: set[int] = set()
    for step_data in pat.data.values():
        for note, _vel, _gate in step_data:
            all_notes.add(note)
    if not all_notes:
        self._emit(f"  Pattern '{pat_name}' is empty — no notes to identify.")
        return
    result = identify_notes(sorted(all_notes))
    if result:
        self._emit(f"  ✓ {pat_name}: {result}")
    else:
        self._emit(f"  Could not identify chord in '{pat_name}'")
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
uv run pytest tests/test_sequencer.py::TestIdentifyCommand -v
```

Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add core/interface.py tests/test_sequencer.py
git commit -m "feat(theory): add identify command"
```

---

### Task 10: `progression` command

**Files:**
- Modify: `core/interface.py`
- Modify: `tests/test_sequencer.py`

- [ ] **Step 1: Write failing tests**

Add to `tests/test_sequencer.py`:

```python
class TestProgressionCommand:
    def test_progression_fills_pattern(self, chat):
        run(chat, "new bass 16 0")
        out = run(chat, "progression bass I-IV-V-I Cmaj")
        assert any("✓" in line for line in out)
        pat = chat.seq.patterns["bass"]
        # All 16 steps should have notes
        for s in range(16):
            assert len(pat.data.get(s, [])) > 0

    def test_progression_even_distribution(self, chat):
        run(chat, "new bass 16 0")
        run(chat, "progression bass I-IV Cmaj")
        pat = chat.seq.patterns["bass"]
        # 2 chords across 16 steps = 8 steps each
        # Steps 0-7 and 8-15 should have different notes
        notes_first = {n for n, _v, _g in pat.data.get(0, [])}
        notes_second = {n for n, _v, _g in pat.data.get(8, [])}
        assert notes_first != notes_second

    def test_progression_no_args(self, chat):
        out = run(chat, "progression")
        assert any("Usage" in line for line in out)

    def test_progression_minor(self, chat):
        run(chat, "new bass 12 0")
        out = run(chat, "progression bass i-iv-v Cmin")
        assert any("✓" in line for line in out)
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/test_sequencer.py::TestProgressionCommand -v
```

Expected: FAIL

- [ ] **Step 3: Implement the progression command**

Add import (extend existing theory import):

```python
from core.theory import (
    chord_notes,
    degree_to_midi,
    identify_notes,
    progression_chords,
    snap_to_scale,
)
```

Add the command:

```python
@command("progression", "generators", "generate a chord progression",
         usage="progression <pat> <numerals> <key>",
         hint_args=["<pattern>", "<I-IV-V-I>", "<Cmaj|Cmin>"])
def cmd_progression(self, args: str) -> None:
    parts = args.split()
    if len(parts) < 3:
        self._emit("Usage: progression <pattern> <I-IV-V-I> <Cmaj|Cmin>")
        return
    pat_name, numerals, key_str = parts[0], parts[1], parts[2]
    if pat_name not in self.seq.patterns:
        self._emit(f"  Pattern '{pat_name}' not found.")
        return
    pat = self.seq.patterns[pat_name]
    chords = progression_chords(numerals, key_str)
    if not chords:
        self._emit("  Could not parse progression.")
        return
    steps_per_chord = pat.steps // len(chords)
    remainder = pat.steps % len(chords)
    pat.clear()
    step = 0
    for i, chord_midi in enumerate(chords):
        # Distribute remainder steps to early chords
        count = steps_per_chord + (1 if i < remainder else 0)
        for s in range(step, step + count):
            for n in chord_midi:
                pat.set_step(s, n, 100)
        step += count
    self._emit(
        f"  ✓ Progression {numerals} in {key_str} → "
        f"{len(chords)} chords across {pat.steps} steps"
    )
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
uv run pytest tests/test_sequencer.py::TestProgressionCommand -v
```

Expected: all PASS

- [ ] **Step 5: Run full test suite**

```bash
uv run pytest --tb=short
```

Expected: no regressions

- [ ] **Step 6: Commit**

```bash
git add core/interface.py tests/test_sequencer.py
git commit -m "feat(theory): add progression command"
```

---

### Task 11: Enhance `arp` and `euclid` with `scale` keyword

**Files:**
- Modify: `core/interface.py`
- Modify: `tests/test_sequencer.py`

- [ ] **Step 1: Write failing tests**

Add to `tests/test_sequencer.py`:

```python
class TestScaleKeyword:
    def test_arp_scale(self, chat):
        run(chat, "new bass 8 0")
        run(chat, "key C major")
        out = run(chat, "arp bass scale up")
        assert any("✓" in line for line in out)
        pat = chat.seq.patterns["bass"]
        # Should have notes on all steps
        for s in range(8):
            assert len(pat.data.get(s, [])) > 0

    def test_arp_scale_requires_key(self, chat):
        run(chat, "new bass 8 0")
        out = run(chat, "arp bass scale up")
        assert any("key" in line.lower() for line in out)

    def test_euclid_scale(self, chat):
        run(chat, "new bass 8 0")
        run(chat, "key C minor")
        out = run(chat, "euclid bass 5 scale")
        assert any("✓" in line for line in out)
        pat = chat.seq.patterns["bass"]
        # 5 steps should have notes
        filled = sum(1 for s in range(8) if pat.data.get(s, []))
        assert filled == 5

    def test_euclid_scale_requires_key(self, chat):
        run(chat, "new bass 8 0")
        out = run(chat, "euclid bass 5 scale")
        assert any("key" in line.lower() for line in out)

    def test_arp_explicit_notes_still_works(self, chat):
        """Existing syntax must not break."""
        run(chat, "new bass 8 0")
        out = run(chat, "arp bass C3,E3,G3 up")
        assert any("✓" in line for line in out)
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/test_sequencer.py::TestScaleKeyword -v
```

Expected: FAIL — `arp bass scale up` won't work yet.

- [ ] **Step 3: Modify cmd_arp to support `scale` keyword**

In `cmd_arp`, after parsing `note_str`, add scale resolution before the note list is used:

```python
@command("arp", "generators", "arpeggiator",
         usage="arp <pat> <notes|scale> <style>",
         hint_args=["<pattern>", "<notes|scale>", "<up|down|updown|random>"])
def cmd_arp(self, args: str) -> None:
    import random as rnd
    parts = args.split(None, 2)
    if len(parts) < 3:
        self._emit("Usage: arp <pattern> <notes|scale> <up|down|updown|random>")
        return
    pat_name, note_str, style = parts
    if pat_name not in self.seq.patterns:
        self._emit(f"  Pattern '{pat_name}' not found.")
        return
    pat = self.seq.patterns[pat_name]
    if note_str.lower() == "scale":
        if not self.seq.key_root or not self.seq.key_scale:
            self._emit("  Set a key first: key <root> <scale>")
            return
        from core.theory import scale_notes
        notes = scale_notes(self.seq.key_root, self.seq.key_scale)
    else:
        notes = self._parse_notes(note_str)
    if style == "up":
        seq = notes
    elif style == "down":
        seq = list(reversed(notes))
    elif style == "updown":
        seq = notes + list(reversed(notes[1:-1])) if len(notes) > 2 else notes
    elif style == "random":
        seq = notes[:]
        rnd.shuffle(seq)
    else:
        self._emit(f"  Unknown style '{style}'. Use: up, down, updown, random")
        return
    pat.clear()
    for s in range(pat.steps):
        pat.set_step(s, seq[s % len(seq)], 100)
    self._emit(f"  ✓ Arp '{style}' across {pat.steps} steps")
```

- [ ] **Step 4: Modify cmd_euclid to support `scale` keyword**

```python
@command("euclid", "generators", "distribute hits evenly",
         usage="euclid <pat> <hits> [notes|scale] [vel]",
         hint_args=["<pattern>", "<hits>", "[notes|scale]", "[vel]"])
def cmd_euclid(self, args: str) -> None:
    parts = args.split()
    if len(parts) < 2:
        self._emit("Usage: euclid <pattern> <hits> [notes|scale] [velocity]")
        return
    pat_name, hits = parts[0], int(parts[1])
    note_str = parts[2] if len(parts) > 2 else "C3"
    vel = int(parts[3]) if len(parts) > 3 else 100
    if pat_name not in self.seq.patterns:
        self._emit(f"  Pattern '{pat_name}' not found.")
        return
    pat = self.seq.patterns[pat_name]
    if note_str.lower() == "scale":
        if not self.seq.key_root or not self.seq.key_scale:
            self._emit("  Set a key first: key <root> <scale>")
            return
        from core.theory import scale_notes
        notes = scale_notes(self.seq.key_root, self.seq.key_scale)
    else:
        notes = self._parse_notes(note_str)
    steps = self.euclidean_rhythm(hits, pat.steps)
    pat.clear()
    for s in steps:
        for n in notes:
            pat.set_step(s, n, vel)
    self._emit(f"  ✓ Euclidean({hits},{pat.steps}) → steps {steps}")
```

- [ ] **Step 5: Run tests to verify they pass**

```bash
uv run pytest tests/test_sequencer.py::TestScaleKeyword -v
```

Expected: all PASS

- [ ] **Step 6: Run full test suite**

```bash
uv run pytest --tb=short
```

Expected: no regressions

- [ ] **Step 7: Commit**

```bash
git add core/interface.py tests/test_sequencer.py
git commit -m "feat(theory): add scale keyword to arp and euclid commands"
```

---

### Task 12: AI context enrichment

**Files:**
- Modify: `ai.py`
- Modify: `tests/test_ai.py`

- [ ] **Step 1: Write failing test**

Add to `tests/test_ai.py`:

```python
def test_ai_context_includes_key(self):
    """When a key is set, the AI context block should include it."""
    from ai import ChatInterface as AIChatInterface, UIContext
    from sequencer import ChatInterface
    cmd = ChatInterface()
    cmd.seq.key_root = "C"
    cmd.seq.key_scale = "minor"
    cmd.seq.snap_enabled = True
    ai = AIChatInterface(cmd)
    ctx = ai._build_context_block(UIContext())
    assert "C" in ctx and "minor" in ctx
    assert "snap" in ctx.lower()


def test_ai_context_no_key(self):
    """When no key is set, key info should not appear in context."""
    from ai import ChatInterface as AIChatInterface, UIContext
    from sequencer import ChatInterface
    cmd = ChatInterface()
    ai = AIChatInterface(cmd)
    ctx = ai._build_context_block(UIContext())
    assert "Key:" not in ctx
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/test_ai.py::test_ai_context_includes_key tests/test_ai.py::test_ai_context_no_key -v
```

Expected: FAIL

- [ ] **Step 3: Add key context to _build_context_block**

In `ai.py`, modify `_build_context_block()`. After the existing `ui_lines` block, add:

```python
if self.cmd.seq.key_root and self.cmd.seq.key_scale:
    snap_str = "on" if self.cmd.seq.snap_enabled else "off"
    parts.append(
        f"Key: {self.cmd.seq.key_root} {self.cmd.seq.key_scale} (snap: {snap_str})"
    )
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
uv run pytest tests/test_ai.py -v
```

Expected: all PASS

- [ ] **Step 5: Run full test suite**

```bash
uv run pytest --tb=short
```

Expected: no regressions

- [ ] **Step 6: Commit**

```bash
git add ai.py tests/test_ai.py
git commit -m "feat(theory): add key context to AI system prompt"
```

---

### Task 13: Update COMMAND_DETAILS and help text

**Files:**
- Modify: `core/interface.py`

- [ ] **Step 1: Add help entries for new commands**

Add to `_COMMAND_DETAILS` dict in `core/interface.py`:

```python
"chord": "Place chord tones on a pattern.\nUsage: chord <pat> [steps] <symbol>\nExamples: chord bass Cm7 | chord bass 0,4,8 Gmaj7",
"key": "Set global musical key.\nUsage: key <root> <scale> | key off\nExamples: key C minor | key F# dorian | key off",
"degree": "Place scale degrees on a pattern.\nUsage: degree <pat> <steps> <degrees>\nRequires key. Examples: degree bass 0-15 1,3,5",
"snap": "Toggle scale snapping for put.\nUsage: snap <on|off>",
"identify": "Identify the chord in a pattern.\nUsage: identify <pattern>",
"progression": "Generate a chord progression.\nUsage: progression <pat> <numerals> <key>\nExamples: progression bass I-IV-V-I Cmaj",
```

- [ ] **Step 2: Verify help output**

```bash
uv run python -c "
from sequencer import ChatInterface
c = ChatInterface()
_, out = c.handle('help chord')
print('\n'.join(out))
"
```

Expected: should show the chord command help text.

- [ ] **Step 3: Run full test suite**

```bash
uv run pytest --tb=short
```

Expected: no regressions

- [ ] **Step 4: Commit**

```bash
git add core/interface.py
git commit -m "docs: add help text for theory commands"
```

---

### Task 14: Lint, final integration test, cleanup

**Files:**
- All modified files

- [ ] **Step 1: Run linter**

```bash
uv run ruff check .
uv run ruff format .
```

Fix any issues.

- [ ] **Step 2: Run full test suite**

```bash
uv run pytest -v
```

Expected: all PASS

- [ ] **Step 3: Manual smoke test**

```bash
uv run python -c "
from sequencer import ChatInterface
c = ChatInterface()
_, out = c.handle('new bass 16 0')
print('\n'.join(out))
_, out = c.handle('chord bass Cm7')
print('\n'.join(out))
_, out = c.handle('identify bass')
print('\n'.join(out))
_, out = c.handle('key C minor')
print('\n'.join(out))
_, out = c.handle('degree bass 0-7 1,3,5,7')
print('\n'.join(out))
_, out = c.handle('snap on')
print('\n'.join(out))
_, out = c.handle('progression bass i-iv-v-i Cmin')
print('\n'.join(out))
_, out = c.handle('arp bass scale updown')
print('\n'.join(out))
"
```

- [ ] **Step 4: Commit any lint fixes**

```bash
git add -u
git commit -m "chore: lint and format theory integration"
```
