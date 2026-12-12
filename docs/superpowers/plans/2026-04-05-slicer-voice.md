# Slicer Voice Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a ReCycle-style loop slicer instrument that loads a WAV, divides it into equal slices, and maps each slice to a MIDI note for chop-and-rearrange via the step sequencer.

**Architecture:** A new `SlicerVoice` subclass of `Voice`, registered as `"slicer"`. Uses the same class-level sample cache pattern as `SamplerVoice`. Slice boundaries computed at voice instantiation from cached audio data + patch params. No changes to audio engine, synth dispatcher, or command interface.

**Tech Stack:** Python, numpy, soundfile, pytest

---

## File Structure

| File | Action | Responsibility |
|------|--------|---------------|
| `audio/synths/slicer.py` | Create | `SlicerVoice` class — sample loading, slice computation, playback, semantic params |
| `audio/registry.py:33-49` | Modify | Add import and `register_voice("slicer", SlicerVoice)` |
| `tests/test_slicer.py` | Create | Unit tests for slicer voice |
| `presets/slicer/` | Create | Preset directory with default preset |
| `examples/demo_song.json` | Modify | Add slicer track and pattern |

---

### Task 1: SlicerVoice Skeleton — Loads File, Renders Silence

**Files:**
- Create: `audio/synths/slicer.py`
- Create: `tests/test_slicer.py`

- [ ] **Step 1: Write the failing tests**

```python
"""Tests for the slicer (loop chopper) voice."""

import numpy as np
import pytest

from audio.synths.slicer import SlicerVoice


class TestSlicerVoice:
    """Core slicer voice tests."""

    def test_renders_stereo(self):
        voice = SlicerVoice(60, 100)
        buf = voice.render(256)
        assert buf.shape == (256, 2)
        assert buf.dtype == np.float32

    def test_no_file_renders_silence(self):
        voice = SlicerVoice(60, 100)
        buf = voice.render(256)
        assert np.max(np.abs(buf)) == 0.0

    def test_synth_name(self):
        assert SlicerVoice.SYNTH_NAME == "slicer"
```

Save to `tests/test_slicer.py`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_slicer.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'audio.synths.slicer'`

- [ ] **Step 3: Write minimal SlicerVoice skeleton**

```python
"""Slicer voice — ReCycle-style loop chopper.

Loads a WAV file, divides it into equal slices, and maps each slice
to a MIDI note. Slice 0 starts at root_note, mapping linearly upward.
"""

from __future__ import annotations

import logging

import numpy as np

from audio.params import Param
from audio.voice import Voice

logger = logging.getLogger(__name__)


CHOP_VALUES: dict[str, int] = {
    "4": 4, "8": 8, "16": 16, "32": 32, "64": 64,
}


class SlicerVoice(Voice):
    """ReCycle-style loop slicer."""

    SYNTH_NAME = "slicer"

    PARAMS = {
        "file": Param(default="", label="File"),
        "slices": Param(default=16.0, min=2.0, max=128.0, label="Slices"),
        "root_note": Param(default=36.0, min=0.0, max=127.0, label="Root Note"),
        "pitch": Param(
            default=0.0, min=-24.0, max=24.0, unit="semi", label="Pitch",
        ),
        "reverse": Param(default="off", choices=["off", "on"], label="Reverse"),
        "attack": Param(
            default=0.002, min=0.0, max=0.1, unit="s", label="Attack",
        ),
        "release": Param(
            default=0.01, min=0.0, max=1.0, unit="s", label="Release",
        ),
        "volume": Param(default=0.8, min=0.0, max=1.0, label="Volume"),
    }

    SEMANTIC_PARAMS: dict[str, dict] = {
        "speed": {
            "min": 0.0, "max": 1.0,
            "help": "Playback speed (0.5=normal, 0=slow, 1=fast)",
        },
        "chop": {
            "choices": list(CHOP_VALUES.keys()),
            "help": "Quick slice count",
        },
    }

    @staticmethod
    def apply_semantic(name: str, raw_val: str, patch: dict) -> tuple[str, list[str]]:
        """Apply a semantic param, returning (description, list of raw params set)."""
        if name == "speed":
            val = float(raw_val)
            if not 0.0 <= val <= 1.0:
                raise ValueError("must be 0.0-1.0")
            # Map 0-1 to pitch -12 to +12 semitones (0.5 = 0 = normal)
            pitch = (val - 0.5) * 24.0
            patch["pitch"] = pitch
            return f"{val:.2f} (pitch={pitch:+.1f})", ["pitch"]

        if name == "chop":
            val = raw_val.strip()
            if val not in CHOP_VALUES:
                raise ValueError(
                    f"must be one of: {', '.join(CHOP_VALUES.keys())}"
                )
            patch["slices"] = float(CHOP_VALUES[val])
            return f"{val} slices", ["slices"]

        raise ValueError(f"Unknown semantic param '{name}'")

    # Class-level sample cache: filepath -> mono float32 ndarray at engine rate
    _cache: dict[str, np.ndarray] = {}

    @classmethod
    def _load(cls, filepath: str) -> np.ndarray:
        """Load and cache a sample, resampled to engine sample rate."""
        if filepath in cls._cache:
            return cls._cache[filepath]
        try:
            import soundfile as sf
            data, file_sr = sf.read(filepath, dtype="float32", always_2d=False)
        except Exception as exc:
            logger.warning("SlicerVoice: could not load '%s': %s", filepath, exc)
            return np.zeros(0, dtype=np.float32)

        if data.ndim > 1:
            data = data.mean(axis=1)

        engine_sr = Voice.SAMPLE_RATE
        if file_sr != engine_sr and file_sr > 0:
            ratio = engine_sr / file_sr
            new_len = max(1, int(len(data) * ratio))
            old_idx = np.linspace(0, len(data) - 1, new_len)
            data = np.interp(old_idx, np.arange(len(data)), data).astype(np.float32)

        cls._cache[filepath] = data
        logger.debug("SlicerVoice: loaded '%s' (%d frames at %dHz)",
                     filepath, len(data), engine_sr)
        return data

    @classmethod
    def clear_cache(cls) -> None:
        cls._cache.clear()

    def __init__(self, note: int, velocity: int, patch: dict | None = None) -> None:
        super().__init__(note, velocity, patch)

        filepath = str(self.p("file"))
        self._data = self._load(filepath) if filepath else np.zeros(0, dtype=np.float32)

        num_slices = max(2, int(float(self.p("slices"))))
        root = int(float(self.p("root_note")))
        self._vol = float(self.p("volume"))

        # Determine which slice this note triggers
        slice_idx = note - root
        if len(self._data) == 0 or slice_idx < 0 or slice_idx >= num_slices:
            # Out of range or no file — render silence
            self._slice_start = 0
            self._slice_end = 0
            self.active = False
            return

        slice_len = len(self._data) / num_slices
        self._slice_start = int(slice_idx * slice_len)
        self._slice_end = int((slice_idx + 1) * slice_len)

        # Pitch shifting via playback rate
        pitch_semi = float(self.p("pitch"))
        self._inc = 2.0 ** (pitch_semi / 12.0)

        # Reverse
        if str(self.p("reverse")) == "on":
            self._inc = -self._inc
            self._playhead = float(self._slice_end - 1)
        else:
            self._playhead = float(self._slice_start)

        # Envelope
        sr = self.SAMPLE_RATE
        self._attack_s = max(1, int(float(self.p("attack")) * sr))
        self._release_s = max(1, int(float(self.p("release")) * sr))
        self._env_level = 0.0
        self._env_stage = "attack"
        self._env_count = 0
        self._release_level = 0.0

    def _next_env(self) -> float:
        stage = self._env_stage
        if stage == "attack":
            self._env_level = self._env_count / self._attack_s
            if self._env_count >= self._attack_s:
                self._env_stage = "sustain"
                self._env_level = 1.0
        elif stage == "sustain":
            self._env_level = 1.0
        elif stage == "release":
            t = self._env_count / self._release_s
            self._env_level = self._release_level * (1.0 - t)
            if self._env_count >= self._release_s:
                self._env_level = 0.0
                self.active = False
                return 0.0
        self._env_count += 1
        return self._env_level

    def release(self) -> None:
        if not self._released:
            self._released = True
            self._release_level = self._env_level
            self._env_stage = "release"
            self._env_count = 0

    def render(self, frames: int) -> np.ndarray:
        if not self.active:
            return np.zeros((frames, 2), dtype=np.float32)

        out = np.zeros(frames, dtype=np.float32)
        data = self._data
        vol = self._vol
        inc = self._inc
        start = self._slice_start
        end = self._slice_end

        for i in range(frames):
            env = self._next_env()
            if not self.active:
                break

            ph = self._playhead
            # Check bounds (forward or reverse)
            if inc > 0 and ph >= end:
                self.active = False
                break
            if inc < 0 and ph < start:
                self.active = False
                break

            # Linear interpolation
            idx0 = int(ph)
            if idx0 < 0 or idx0 >= len(data):
                self.active = False
                break
            idx1 = min(idx0 + 1, len(data) - 1)
            frac = ph - idx0
            sample = data[idx0] + frac * (data[idx1] - data[idx0])
            out[i] = sample * env * self.amplitude * vol
            self._playhead += inc

        return np.stack([out, out], axis=1)
```

Save to `audio/synths/slicer.py`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_slicer.py -v`
Expected: 3 PASSED

- [ ] **Step 5: Run lint**

Run: `uv run ruff check audio/synths/slicer.py tests/test_slicer.py`
Expected: All checks passed

- [ ] **Step 6: Commit**

```bash
git add audio/synths/slicer.py tests/test_slicer.py
git commit -m "feat(synth): add SlicerVoice skeleton with sample loading"
```

---

### Task 2: Slice Playback Tests — Verify Slicing Works

**Files:**
- Modify: `tests/test_slicer.py`

This task adds tests that create a synthetic WAV-like buffer to verify slicing behavior without needing a real file on disk. We'll monkey-patch the cache to inject test data.

- [ ] **Step 1: Add slice playback tests**

Append to `tests/test_slicer.py`:

```python
class TestSlicePlayback:
    """Tests using synthetic audio data injected into the cache."""

    @pytest.fixture(autouse=True)
    def _inject_test_audio(self):
        """Inject a synthetic sample into the cache.

        Creates 4800 samples (0.1s at 48kHz) with 4 distinct slices:
        slice 0 = sine 440Hz, slice 1 = sine 880Hz,
        slice 2 = sine 220Hz, slice 3 = sine 660Hz.
        """
        sr = 48000
        slice_len = 1200  # 4800 / 4
        t0 = np.arange(slice_len) / sr
        t1 = np.arange(slice_len) / sr
        t2 = np.arange(slice_len) / sr
        t3 = np.arange(slice_len) / sr
        data = np.concatenate([
            np.sin(2 * np.pi * 440 * t0),
            np.sin(2 * np.pi * 880 * t1),
            np.sin(2 * np.pi * 220 * t2),
            np.sin(2 * np.pi * 660 * t3),
        ]).astype(np.float32)
        SlicerVoice._cache["test_loop.wav"] = data
        yield
        SlicerVoice._cache.pop("test_loop.wav", None)

    def _make_voice(self, note: int, **overrides) -> SlicerVoice:
        patch = {"file": "test_loop.wav", "slices": 4.0, "root_note": 36.0}
        patch.update(overrides)
        return SlicerVoice(note, 100, patch)

    def test_produces_audio(self):
        voice = self._make_voice(36)  # slice 0
        buf = voice.render(512)
        assert np.max(np.abs(buf)) > 0.01

    def test_different_slices_differ(self):
        v0 = self._make_voice(36)  # slice 0 (440Hz)
        v1 = self._make_voice(37)  # slice 1 (880Hz)
        buf0 = v0.render(512)
        buf1 = v1.render(512)
        assert not np.allclose(buf0, buf1, atol=0.01)

    def test_out_of_range_note_silent(self):
        voice = self._make_voice(40)  # slice 4, only 0-3 valid
        buf = voice.render(256)
        assert np.max(np.abs(buf)) == 0.0
        assert voice.is_done

    def test_below_root_silent(self):
        voice = self._make_voice(35)  # below root_note 36
        buf = voice.render(256)
        assert np.max(np.abs(buf)) == 0.0
        assert voice.is_done

    def test_slice_ends_naturally(self):
        """Voice should deactivate after playing through the slice."""
        voice = self._make_voice(36)
        # Render more frames than the slice contains (1200 samples)
        for _ in range(20):
            voice.render(256)
        assert voice.is_done

    def test_volume_scales_output(self):
        loud = self._make_voice(36, volume=1.0)
        quiet = self._make_voice(36, volume=0.3)
        buf_loud = loud.render(512)
        buf_quiet = quiet.render(512)
        rms_loud = np.sqrt(np.mean(buf_loud[:, 0] ** 2))
        rms_quiet = np.sqrt(np.mean(buf_quiet[:, 0] ** 2))
        assert rms_loud > rms_quiet * 2

    def test_release_deactivates(self):
        voice = self._make_voice(36)
        voice.render(128)
        voice.release()
        for _ in range(20):
            voice.render(256)
        assert voice.is_done
```

- [ ] **Step 2: Run tests to verify they pass**

Run: `uv run pytest tests/test_slicer.py -v`
Expected: 10 PASSED

- [ ] **Step 3: Commit**

```bash
git add tests/test_slicer.py
git commit -m "test(slicer): add slice playback tests with synthetic audio"
```

---

### Task 3: Pitch Shift and Reverse

**Files:**
- Modify: `tests/test_slicer.py`

- [ ] **Step 1: Add pitch and reverse tests**

Append to `TestSlicePlayback` class in `tests/test_slicer.py`:

```python
    def test_pitch_up_shorter_playback(self):
        """Pitch +12 (octave up) should play at 2x speed, ending sooner."""
        normal = self._make_voice(36, pitch=0.0)
        pitched = self._make_voice(36, pitch=12.0)
        # Render enough for pitched to finish but not normal
        for _ in range(5):
            pitched.render(256)
        assert pitched.is_done
        # Normal should still be playing at the same point
        for _ in range(5):
            normal.render(256)
        assert not normal.is_done

    def test_reverse_plays_backwards(self):
        """Reverse should produce different output than forward."""
        fwd = self._make_voice(36, reverse="off")
        rev = self._make_voice(36, reverse="on")
        buf_fwd = fwd.render(512)
        buf_rev = rev.render(512)
        assert not np.allclose(buf_fwd, buf_rev, atol=0.01)

    def test_reverse_produces_audio(self):
        voice = self._make_voice(36, reverse="on")
        buf = voice.render(512)
        assert np.max(np.abs(buf)) > 0.01
```

- [ ] **Step 2: Run tests to verify they pass**

Run: `uv run pytest tests/test_slicer.py -v`
Expected: 13 PASSED

- [ ] **Step 3: Commit**

```bash
git add tests/test_slicer.py
git commit -m "test(slicer): add pitch shift and reverse tests"
```

---

### Task 4: Semantic Params Tests

**Files:**
- Modify: `tests/test_slicer.py`

- [ ] **Step 1: Add semantic param tests**

Append to `tests/test_slicer.py`:

```python
class TestSlicerSemanticParams:
    def test_speed_normal(self):
        patch = {"pitch": 0.0}
        SlicerVoice.apply_semantic("speed", "0.5", patch)
        assert patch["pitch"] == pytest.approx(0.0)

    def test_speed_fast(self):
        patch = {"pitch": 0.0}
        SlicerVoice.apply_semantic("speed", "1.0", patch)
        assert patch["pitch"] == pytest.approx(12.0)

    def test_speed_slow(self):
        patch = {"pitch": 0.0}
        SlicerVoice.apply_semantic("speed", "0.0", patch)
        assert patch["pitch"] == pytest.approx(-12.0)

    def test_speed_invalid(self):
        patch = {}
        with pytest.raises(ValueError, match="must be 0.0-1.0"):
            SlicerVoice.apply_semantic("speed", "1.5", patch)

    def test_chop_sets_slices(self):
        patch = {"slices": 16.0}
        SlicerVoice.apply_semantic("chop", "32", patch)
        assert patch["slices"] == 32.0

    def test_chop_invalid(self):
        patch = {}
        with pytest.raises(ValueError, match="must be one of"):
            SlicerVoice.apply_semantic("chop", "7", patch)

    def test_all_chop_values_valid(self):
        from audio.synths.slicer import CHOP_VALUES
        for name in CHOP_VALUES:
            patch = {}
            SlicerVoice.apply_semantic("chop", name, patch)
            assert patch["slices"] == float(CHOP_VALUES[name])

    def test_unknown_semantic_raises(self):
        with pytest.raises(ValueError, match="Unknown semantic param"):
            SlicerVoice.apply_semantic("invalid", "1", {})
```

- [ ] **Step 2: Run tests to verify they pass**

Run: `uv run pytest tests/test_slicer.py -v`
Expected: 21 PASSED

- [ ] **Step 3: Commit**

```bash
git add tests/test_slicer.py
git commit -m "test(slicer): add semantic param tests"
```

---

### Task 5: Registration and Presets

**Files:**
- Modify: `audio/registry.py:33-49`
- Create: `presets/slicer/default.json`

- [ ] **Step 1: Add registration test**

Append to `tests/test_slicer.py`:

```python
class TestSlicerRegistration:
    def test_slicer_is_registered(self):
        from audio.registry import get_voice
        assert get_voice("slicer") is SlicerVoice
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_slicer.py::TestSlicerRegistration -v`
Expected: FAIL with `AssertionError: assert None is <class ...>`

- [ ] **Step 3: Register the voice**

In `audio/registry.py`, inside `_register_builtins()`, after the line `register_voice("wave", WavetableVoice)`, add:

```python
    from audio.synths.slicer import SlicerVoice

    register_voice("slicer", SlicerVoice)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_slicer.py::TestSlicerRegistration -v`
Expected: PASS

- [ ] **Step 5: Create default preset**

Save to `presets/slicer/default.json`:

```json
{
  "file": "",
  "slices": 16,
  "root_note": 36,
  "pitch": 0.0,
  "reverse": "off",
  "attack": 0.002,
  "release": 0.01,
  "volume": 0.8
}
```

- [ ] **Step 6: Run full test suite and lint**

Run: `uv run pytest tests/test_slicer.py -v && uv run ruff check audio/synths/slicer.py audio/registry.py tests/test_slicer.py`
Expected: 22 PASSED, All checks passed

- [ ] **Step 7: Commit**

```bash
git add audio/registry.py presets/slicer/default.json tests/test_slicer.py
git commit -m "feat(slicer): register voice and add default preset"
```

---

### Task 6: Demo Song Integration

**Files:**
- Modify: `examples/demo_song.json`

- [ ] **Step 1: Add slicer track and pattern to demo song**

Add a `"break"` track to the `"tracks"` section of `examples/demo_song.json`, after the `"synth"` track:

```json
    "break": {
      "name": "break",
      "output": "audio",
      "instrument": "slicer",
      "patch": {
        "file": "samples/150-bpm-raw-acoustic-breakbeat-loop-punchy-kick-crisp-snare/150-bpm-raw-acoustic-breakbeat-loop-punchy-kick-crisp-snare.wav",
        "slices": 16,
        "root_note": 36,
        "pitch": 0.0,
        "reverse": "off",
        "attack": 0.002,
        "release": 0.01,
        "volume": 0.65
      },
      "color": null
    }
```

Add a `"break_chop"` pattern to the `"patterns"` section, after `"synth_pad"`. Notes 36-51 map to slices 0-15. This pattern replays the break in a rearranged order:

```json
    "break_chop": {
      "name": "break_chop",
      "steps": 16,
      "channel": 7,
      "muted": false,
      "muted_notes": [],
      "swing": 0,
      "swing_notes": {},
      "cc_auto": {},
      "cc_interp": {},
      "track": "break",
      "data": {
        "0":  [[36, 110, 1]],
        "2":  [[40, 85, 1]],
        "4":  [[38, 105, 1]],
        "6":  [[36, 90, 1]],
        "8":  [[37, 100, 1]],
        "10": [[41, 80, 1]],
        "12": [[39, 108, 1]],
        "13": [[42, 72, 1]],
        "14": [[36, 95, 1]],
        "15": [[43, 68, 1]]
      }
    }
```

Add `"break"` clips to bars 4-7 in the arrangement:

Bar 4 and 5: `"break": {"pattern": "break_chop", "start": 0, "end": null, "volume": 1.0, "pan": 0.0, "time_sig": "4/4", "muted": false}`

Bar 6 and 7: same clip.

- [ ] **Step 2: Validate JSON**

Run: `python -c "import json; json.load(open('examples/demo_song.json')); print('Valid JSON')"`
Expected: `Valid JSON`

- [ ] **Step 3: Commit**

```bash
git add examples/demo_song.json
git commit -m "feat(slicer): add breakbeat slicer track to demo song"
```

---

### Task 7: Final Lint and Full Test Run

**Files:** None — verification only.

- [ ] **Step 1: Run full project lint**

Run: `uv run ruff check audio/synths/slicer.py audio/registry.py tests/test_slicer.py`
Expected: All checks passed

- [ ] **Step 2: Run all slicer tests**

Run: `uv run pytest tests/test_slicer.py -v`
Expected: 22 PASSED

- [ ] **Step 3: Run full test suite to check for regressions**

Run: `uv run pytest tests/ -v`
Expected: All tests pass (existing + 22 new slicer tests)

---

## Self-Review Checklist

**Spec coverage:**
- Sample loading & caching: Task 1 (skeleton with `_load`)
- Slice computation: Task 1 (`__init__` computes boundaries)
- Note mapping with root_note: Task 1 (`slice_idx = note - root`)
- One-shot playback: Task 1 (`render()`)
- Attack/release envelope: Task 1 (`_next_env`)
- Pitch shifting: Task 1 (implementation), Task 3 (tests)
- Reverse: Task 1 (implementation), Task 3 (tests)
- Volume: Task 2 (test)
- Semantic params (speed, chop): Task 1 (implementation), Task 4 (tests)
- Registration: Task 5
- Presets: Task 5
- Demo song: Task 6
- Out-of-range notes produce silence: Task 2 (tests)

**No gaps found.** All spec requirements have a corresponding task.

**Placeholder scan:** No TBDs, TODOs, or vague instructions. All code is complete.

**Type consistency:** `SlicerVoice`, `CHOP_VALUES`, `apply_semantic`, `_load`, `_cache`, `clear_cache` — consistent across all tasks.
