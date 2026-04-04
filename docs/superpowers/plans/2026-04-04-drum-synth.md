# Drum Synth Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a drum kit voice (`"drum"`) that combines 808-style synthesis engines with sample playback, stored as a nested kit in `track.patch`.

**Architecture:** `DrumVoice` (Voice subclass) delegates to small `DrumEngine` subclasses per sound. A shared signal chain applies attack/decay envelope, biquad LP filter, pan, and volume. Kit data lives in `track.patch` as a nested dict (no Track model changes).

**Tech Stack:** Python 3.13, numpy, soundfile (for sample engine), pytest

---

### Task 1: DrumEngine Base Class + Engine Registry

**Files:**
- Create: `audio/synths/drum/__init__.py` (empty for now, placeholder)
- Create: `audio/synths/drum/engines/__init__.py`
- Create: `tests/test_drum.py`

- [ ] **Step 1: Write failing test for engine base and registry**

```python
# tests/test_drum.py
"""Tests for drum synth voice and engines."""

from __future__ import annotations

import numpy as np
import pytest

from audio.voice import Voice


@pytest.fixture(autouse=True)
def _set_sample_rate():
    Voice.SAMPLE_RATE = 48000
    yield


class TestDrumEngineBase:
    def test_engine_registry_has_all_engines(self):
        from audio.synths.drum.engines import ENGINE_REGISTRY

        expected = {"pitch_sweep", "tone_noise", "metallic", "noise_burst",
                    "dual_osc", "ping", "sample"}
        assert set(ENGINE_REGISTRY.keys()) == expected

    def test_engine_base_interface(self):
        from audio.synths.drum.engines import DrumEngine

        engine = DrumEngine(note=36, velocity=100, params={})
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert buf.dtype == np.float32
        assert engine.is_done is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_drum.py::TestDrumEngineBase -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'audio.synths.drum'`

- [ ] **Step 3: Create the engine base class and registry**

```python
# audio/synths/drum/__init__.py
"""Drum kit voice — 808-style synthesis + sample playback."""
```

```python
# audio/synths/drum/engines/__init__.py
"""Drum engine base class and engine registry."""

from __future__ import annotations

import numpy as np


class DrumEngine:
    """Base class for a drum synthesis algorithm.

    Subclasses produce mono audio. The DrumVoice wrapper handles
    envelope, filter, pan, and stereo output.
    """

    SAMPLE_RATE: int = 48000  # Set by DrumVoice from Voice.SAMPLE_RATE

    def __init__(self, note: int, velocity: int, params: dict) -> None:
        self.note = note
        self.velocity = velocity
        self.amplitude = velocity / 127.0
        self._params = params
        self._done = False

    def p(self, name: str, default: float = 0.0) -> float:
        """Get a param value, with fallback default."""
        val = self._params.get(name, default)
        return float(val) if not isinstance(val, str) else default

    def render(self, frames: int) -> np.ndarray:
        """Return mono (frames,) float32 raw sound."""
        return np.zeros(frames, dtype=np.float32)

    @property
    def is_done(self) -> bool:
        return self._done


# Engine registry — populated by imports below.
ENGINE_REGISTRY: dict[str, type[DrumEngine]] = {}


def register_engine(name: str, cls: type[DrumEngine]) -> None:
    """Register a drum engine under a user-facing name."""
    ENGINE_REGISTRY[name] = cls


def _register_engines() -> None:
    from audio.synths.drum.engines.dual_osc import DualOscEngine
    from audio.synths.drum.engines.metallic import MetallicEngine
    from audio.synths.drum.engines.noise_burst import NoiseBurstEngine
    from audio.synths.drum.engines.ping import PingEngine
    from audio.synths.drum.engines.pitch_sweep import PitchSweepEngine
    from audio.synths.drum.engines.sample import SampleEngine
    from audio.synths.drum.engines.tone_noise import ToneNoiseEngine

    register_engine("pitch_sweep", PitchSweepEngine)
    register_engine("tone_noise", ToneNoiseEngine)
    register_engine("metallic", MetallicEngine)
    register_engine("noise_burst", NoiseBurstEngine)
    register_engine("dual_osc", DualOscEngine)
    register_engine("ping", PingEngine)
    register_engine("sample", SampleEngine)
```

Note: `_register_engines()` is NOT called at import yet — it will be called after all engine files exist (end of Task 2). For now create empty engine stub files so imports don't fail:

```python
# audio/synths/drum/engines/pitch_sweep.py
"""Pitch sweep engine — kick, toms, congas."""
from audio.synths.drum.engines import DrumEngine

class PitchSweepEngine(DrumEngine):
    pass
```

```python
# audio/synths/drum/engines/tone_noise.py
"""Tone + noise engine — snare drum."""
from audio.synths.drum.engines import DrumEngine

class ToneNoiseEngine(DrumEngine):
    pass
```

```python
# audio/synths/drum/engines/metallic.py
"""Metallic noise engine — hi-hats, cymbal."""
from audio.synths.drum.engines import DrumEngine

class MetallicEngine(DrumEngine):
    pass
```

```python
# audio/synths/drum/engines/noise_burst.py
"""Noise burst engine — hand clap, maracas."""
from audio.synths.drum.engines import DrumEngine

class NoiseBurstEngine(DrumEngine):
    pass
```

```python
# audio/synths/drum/engines/dual_osc.py
"""Dual oscillator engine — cowbell."""
from audio.synths.drum.engines import DrumEngine

class DualOscEngine(DrumEngine):
    pass
```

```python
# audio/synths/drum/engines/ping.py
"""Ping engine — rim shot, claves."""
from audio.synths.drum.engines import DrumEngine

class PingEngine(DrumEngine):
    pass
```

```python
# audio/synths/drum/engines/sample.py
"""Sample playback engine — user-loaded .wav files."""
from audio.synths.drum.engines import DrumEngine

class SampleEngine(DrumEngine):
    pass
```

After creating all stubs, add the call to `_register_engines()` at the bottom of `audio/synths/drum/engines/__init__.py`:

```python
_register_engines()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_drum.py::TestDrumEngineBase -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add audio/synths/drum/ tests/test_drum.py
git commit -m "feat(drum): add engine base class, registry, and stub engines"
```

---

### Task 2: PitchSweepEngine (Kick, Toms, Congas)

**Files:**
- Modify: `audio/synths/drum/engines/pitch_sweep.py`
- Modify: `tests/test_drum.py`

- [ ] **Step 1: Write failing tests**

Add to `tests/test_drum.py`:

```python
class TestPitchSweepEngine:
    def test_render_produces_audio(self):
        from audio.synths.drum.engines.pitch_sweep import PitchSweepEngine

        engine = PitchSweepEngine(note=36, velocity=100, params={
            "pitch": -12.0,
            "decay": 0.4,
            "sweep_range": 105.0,
            "sweep_time": 0.08,
            "click": 0.5,
        })
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert buf.dtype == np.float32
        assert np.max(np.abs(buf)) > 0.01  # produces audible output

    def test_goes_silent(self):
        from audio.synths.drum.engines.pitch_sweep import PitchSweepEngine

        engine = PitchSweepEngine(note=36, velocity=100, params={
            "pitch": 0.0, "decay": 0.01, "sweep_range": 50.0,
            "sweep_time": 0.01, "click": 0.0,
        })
        # Short decay — should go silent quickly
        for _ in range(100):
            engine.render(256)
            if engine.is_done:
                break
        assert engine.is_done

    def test_pitch_affects_frequency(self):
        from audio.synths.drum.engines.pitch_sweep import PitchSweepEngine

        params_low = {"pitch": -12.0, "decay": 0.3, "sweep_range": 50.0,
                      "sweep_time": 0.05, "click": 0.0}
        params_high = {"pitch": 12.0, "decay": 0.3, "sweep_range": 50.0,
                       "sweep_time": 0.05, "click": 0.0}
        eng_low = PitchSweepEngine(note=36, velocity=100, params=params_low)
        eng_high = PitchSweepEngine(note=36, velocity=100, params=params_high)
        buf_low = eng_low.render(1024)
        buf_high = eng_high.render(1024)
        # Different pitch should produce different waveforms
        assert not np.allclose(buf_low, buf_high)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_drum.py::TestPitchSweepEngine -v`
Expected: FAIL — stub engine returns silence

- [ ] **Step 3: Implement PitchSweepEngine**

```python
# audio/synths/drum/engines/pitch_sweep.py
"""Pitch sweep engine — sine oscillator with frequency sweep + transient click.

Used by: kick, toms, congas. The sine sweeps from a high start frequency
down to a base frequency over sweep_time seconds. An optional noise click
adds a transient attack.
"""

from __future__ import annotations

import math

import numpy as np

from audio.synths.drum.engines import DrumEngine


class PitchSweepEngine(DrumEngine):
    """Sine oscillator with exponential pitch sweep and optional click transient."""

    def __init__(self, note: int, velocity: int, params: dict) -> None:
        super().__init__(note, velocity, params)
        sr = self.SAMPLE_RATE

        # Base frequency from MIDI note + pitch offset
        pitch_offset = self.p("pitch", 0.0)
        base_note = note + pitch_offset
        self._base_freq = 440.0 * (2.0 ** ((base_note - 69) / 12.0))

        # Sweep: start high, decay to base freq
        self._sweep_range = self.p("sweep_range", 105.0)
        self._sweep_samples = max(1, int(self.p("sweep_time", 0.08) * sr))

        # Click transient (noise burst at onset)
        self._click_level = self.p("click", 0.5)
        self._click_samples = max(1, int(0.003 * sr))  # 3ms click

        # Decay envelope
        self._decay_samples = max(1, int(self.p("decay", 0.3) * sr))

        # State
        self._phase = 0.0
        self._sample_idx = 0

    def render(self, frames: int) -> np.ndarray:
        out = np.empty(frames, dtype=np.float32)
        sr = self.SAMPLE_RATE

        for i in range(frames):
            idx = self._sample_idx

            if idx >= self._decay_samples:
                out[i] = 0.0
                self._done = True
                out[i + 1:] = 0.0
                break

            # Decay envelope (exponential)
            env = max(0.0, 1.0 - idx / self._decay_samples)
            env = env * env  # quadratic curve for more natural decay

            # Frequency sweep (exponential decay from start_freq to base_freq)
            sweep_t = min(1.0, idx / self._sweep_samples)
            freq = self._base_freq + self._sweep_range * (1.0 - sweep_t) ** 2

            # Sine oscillator
            self._phase += 2.0 * math.pi * freq / sr
            if self._phase > 2.0 * math.pi:
                self._phase -= 2.0 * math.pi
            sample = math.sin(self._phase) * env * self.amplitude

            # Click transient
            if idx < self._click_samples and self._click_level > 0:
                click_env = 1.0 - idx / self._click_samples
                noise = (np.random.random() * 2.0 - 1.0) * click_env * self._click_level
                sample += noise * self.amplitude

            out[i] = sample
            self._sample_idx += 1

        return out.astype(np.float32)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_drum.py::TestPitchSweepEngine -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add audio/synths/drum/engines/pitch_sweep.py tests/test_drum.py
git commit -m "feat(drum): implement PitchSweepEngine for kick/toms/congas"
```

---

### Task 3: ToneNoiseEngine (Snare)

**Files:**
- Modify: `audio/synths/drum/engines/tone_noise.py`
- Modify: `tests/test_drum.py`

- [ ] **Step 1: Write failing tests**

Add to `tests/test_drum.py`:

```python
class TestToneNoiseEngine:
    def test_render_produces_audio(self):
        from audio.synths.drum.engines.tone_noise import ToneNoiseEngine

        engine = ToneNoiseEngine(note=38, velocity=100, params={
            "pitch": 0.0, "decay": 0.2, "noise_mix": 0.6,
            "tone_freq": 180.0, "noise_cutoff": 5000.0,
        })
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert buf.dtype == np.float32
        assert np.max(np.abs(buf)) > 0.01

    def test_noise_mix_affects_output(self):
        from audio.synths.drum.engines.tone_noise import ToneNoiseEngine

        np.random.seed(42)
        eng_tone = ToneNoiseEngine(note=38, velocity=100, params={
            "pitch": 0.0, "decay": 0.2, "noise_mix": 0.0,
            "tone_freq": 180.0, "noise_cutoff": 5000.0,
        })
        np.random.seed(42)
        eng_noise = ToneNoiseEngine(note=38, velocity=100, params={
            "pitch": 0.0, "decay": 0.2, "noise_mix": 1.0,
            "tone_freq": 180.0, "noise_cutoff": 5000.0,
        })
        buf_tone = eng_tone.render(1024)
        buf_noise = eng_noise.render(1024)
        assert not np.allclose(buf_tone, buf_noise)

    def test_goes_silent(self):
        from audio.synths.drum.engines.tone_noise import ToneNoiseEngine

        engine = ToneNoiseEngine(note=38, velocity=100, params={
            "pitch": 0.0, "decay": 0.01, "noise_mix": 0.5,
            "tone_freq": 180.0, "noise_cutoff": 5000.0,
        })
        for _ in range(100):
            engine.render(256)
            if engine.is_done:
                break
        assert engine.is_done
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_drum.py::TestToneNoiseEngine -v`
Expected: FAIL

- [ ] **Step 3: Implement ToneNoiseEngine**

```python
# audio/synths/drum/engines/tone_noise.py
"""Tone + noise engine — body oscillator mixed with filtered noise.

Used by: snare drum. The tone component provides the body, while
band-pass filtered noise provides the snap/rattle.
"""

from __future__ import annotations

import math

import numpy as np

from audio.synths.drum.engines import DrumEngine


class ToneNoiseEngine(DrumEngine):
    """Sine tone body + filtered noise snap, mixed via noise_mix parameter."""

    def __init__(self, note: int, velocity: int, params: dict) -> None:
        super().__init__(note, velocity, params)
        sr = self.SAMPLE_RATE

        pitch_offset = self.p("pitch", 0.0)
        self._tone_freq = self.p("tone_freq", 180.0) * (2.0 ** (pitch_offset / 12.0))
        self._noise_mix = self.p("noise_mix", 0.6)
        self._noise_cutoff = self.p("noise_cutoff", 5000.0)
        self._decay_samples = max(1, int(self.p("decay", 0.2) * sr))

        # Tone oscillator state
        self._phase = 0.0
        self._phase_inc = 2.0 * math.pi * self._tone_freq / sr

        # Simple one-pole LP filter state for noise
        rc = 1.0 / (2.0 * math.pi * self._noise_cutoff)
        dt = 1.0 / sr
        self._noise_alpha = dt / (rc + dt)
        self._noise_prev = 0.0

        self._sample_idx = 0

    def render(self, frames: int) -> np.ndarray:
        out = np.empty(frames, dtype=np.float32)

        for i in range(frames):
            idx = self._sample_idx

            if idx >= self._decay_samples:
                out[i] = 0.0
                self._done = True
                out[i + 1:] = 0.0
                break

            # Decay envelope — tone decays faster than noise for realism
            t = idx / self._decay_samples
            tone_env = max(0.0, 1.0 - t) ** 2
            noise_env = max(0.0, 1.0 - t) ** 1.5

            # Tone: sine oscillator
            tone = math.sin(self._phase) * tone_env
            self._phase += self._phase_inc
            if self._phase > 2.0 * math.pi:
                self._phase -= 2.0 * math.pi

            # Noise: white noise through one-pole LP filter
            raw_noise = np.random.random() * 2.0 - 1.0
            self._noise_prev += self._noise_alpha * (raw_noise - self._noise_prev)
            noise = self._noise_prev * noise_env

            # Mix
            mix = self._noise_mix
            sample = ((1.0 - mix) * tone + mix * noise) * self.amplitude
            out[i] = sample
            self._sample_idx += 1

        return out.astype(np.float32)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_drum.py::TestToneNoiseEngine -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add audio/synths/drum/engines/tone_noise.py tests/test_drum.py
git commit -m "feat(drum): implement ToneNoiseEngine for snare"
```

---

### Task 4: MetallicEngine (Hi-Hats, Cymbal)

**Files:**
- Modify: `audio/synths/drum/engines/metallic.py`
- Modify: `tests/test_drum.py`

- [ ] **Step 1: Write failing tests**

Add to `tests/test_drum.py`:

```python
class TestMetallicEngine:
    def test_render_produces_audio(self):
        from audio.synths.drum.engines.metallic import MetallicEngine

        engine = MetallicEngine(note=42, velocity=100, params={
            "pitch": 0.0, "decay": 0.08, "num_oscs": 6,
            "freq_base": 400.0, "freq_spread": 1.5,
            "bp_freq": 10000.0, "bp_q": 1.0,
        })
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert buf.dtype == np.float32
        assert np.max(np.abs(buf)) > 0.01

    def test_goes_silent(self):
        from audio.synths.drum.engines.metallic import MetallicEngine

        engine = MetallicEngine(note=42, velocity=100, params={
            "pitch": 0.0, "decay": 0.01, "num_oscs": 6,
            "freq_base": 400.0, "freq_spread": 1.5,
            "bp_freq": 10000.0, "bp_q": 1.0,
        })
        for _ in range(100):
            engine.render(256)
            if engine.is_done:
                break
        assert engine.is_done

    def test_longer_decay_for_open_hat(self):
        from audio.synths.drum.engines.metallic import MetallicEngine

        eng_closed = MetallicEngine(note=42, velocity=100, params={
            "pitch": 0.0, "decay": 0.08, "num_oscs": 6,
            "freq_base": 400.0, "freq_spread": 1.5,
            "bp_freq": 10000.0, "bp_q": 1.0,
        })
        eng_open = MetallicEngine(note=46, velocity=100, params={
            "pitch": 0.0, "decay": 0.5, "num_oscs": 6,
            "freq_base": 400.0, "freq_spread": 1.5,
            "bp_freq": 10000.0, "bp_q": 1.0,
        })
        # After 200ms worth of samples, open hat should still be louder
        n_frames = int(0.2 * 48000)
        buf_closed = eng_closed.render(n_frames)
        buf_open = eng_open.render(n_frames)
        rms_closed = np.sqrt(np.mean(buf_closed[-1000:] ** 2))
        rms_open = np.sqrt(np.mean(buf_open[-1000:] ** 2))
        assert rms_open > rms_closed
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_drum.py::TestMetallicEngine -v`
Expected: FAIL

- [ ] **Step 3: Implement MetallicEngine**

```python
# audio/synths/drum/engines/metallic.py
"""Metallic noise engine — detuned square oscillators for hi-hats and cymbals.

Used by: closed hi-hat, open hi-hat, cymbal. Multiple square oscillators
at inharmonic frequency ratios are mixed together, then band-pass filtered
for a metallic, shimmering quality.
"""

from __future__ import annotations

import math

import numpy as np

from audio.synths.drum.engines import DrumEngine

# Inharmonic frequency ratios (approximate 808 hi-hat ratios)
_HH_RATIOS = [1.0, 1.4471, 1.7409, 1.9307, 2.5377, 2.7619]


class MetallicEngine(DrumEngine):
    """Multiple detuned square oscillators → band-pass filter."""

    def __init__(self, note: int, velocity: int, params: dict) -> None:
        super().__init__(note, velocity, params)
        sr = self.SAMPLE_RATE

        pitch_offset = self.p("pitch", 0.0)
        freq_base = self.p("freq_base", 400.0) * (2.0 ** (pitch_offset / 12.0))
        freq_spread = self.p("freq_spread", 1.5)
        num_oscs = int(self.p("num_oscs", 6))

        self._decay_samples = max(1, int(self.p("decay", 0.08) * sr))

        # Set up oscillator phases and increments
        self._num_oscs = min(num_oscs, len(_HH_RATIOS))
        self._phases = [0.0] * self._num_oscs
        self._incs = []
        for j in range(self._num_oscs):
            freq = freq_base * (_HH_RATIOS[j] * freq_spread)
            self._incs.append(2.0 * math.pi * freq / sr)

        # Band-pass filter state (biquad)
        bp_freq = self.p("bp_freq", 10000.0)
        bp_q = self.p("bp_q", 1.0)
        w0 = 2.0 * math.pi * min(bp_freq, sr * 0.499) / sr
        alpha = math.sin(w0) / (2.0 * max(0.1, bp_q))
        cos_w0 = math.cos(w0)
        a0 = 1.0 + alpha
        self._b0 = (alpha) / a0
        self._b1 = 0.0
        self._b2 = (-alpha) / a0
        self._a1 = (-2.0 * cos_w0) / a0
        self._a2 = (1.0 - alpha) / a0
        self._x1 = self._x2 = 0.0
        self._y1 = self._y2 = 0.0

        self._sample_idx = 0

    def render(self, frames: int) -> np.ndarray:
        out = np.empty(frames, dtype=np.float32)

        for i in range(frames):
            idx = self._sample_idx

            if idx >= self._decay_samples:
                out[i] = 0.0
                self._done = True
                out[i + 1:] = 0.0
                break

            # Decay envelope
            t = idx / self._decay_samples
            env = max(0.0, 1.0 - t) ** 1.5

            # Mix square oscillators
            raw = 0.0
            for j in range(self._num_oscs):
                raw += 1.0 if math.sin(self._phases[j]) >= 0.0 else -1.0
                self._phases[j] += self._incs[j]
                if self._phases[j] > 2.0 * math.pi:
                    self._phases[j] -= 2.0 * math.pi
            raw /= self._num_oscs

            # Band-pass filter
            x0 = raw
            y0 = (self._b0 * x0 + self._b1 * self._x1 + self._b2 * self._x2
                   - self._a1 * self._y1 - self._a2 * self._y2)
            self._x2, self._x1 = self._x1, x0
            self._y2, self._y1 = self._y1, y0

            out[i] = y0 * env * self.amplitude
            self._sample_idx += 1

        return out.astype(np.float32)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_drum.py::TestMetallicEngine -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add audio/synths/drum/engines/metallic.py tests/test_drum.py
git commit -m "feat(drum): implement MetallicEngine for hi-hats/cymbal"
```

---

### Task 5: NoiseBurstEngine (Clap, Maracas)

**Files:**
- Modify: `audio/synths/drum/engines/noise_burst.py`
- Modify: `tests/test_drum.py`

- [ ] **Step 1: Write failing tests**

Add to `tests/test_drum.py`:

```python
class TestNoiseBurstEngine:
    def test_render_produces_audio(self):
        from audio.synths.drum.engines.noise_burst import NoiseBurstEngine

        engine = NoiseBurstEngine(note=39, velocity=100, params={
            "pitch": 0.0, "decay": 0.15, "bursts": 3,
            "burst_gap": 0.02, "hp_freq": 1000.0,
        })
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert buf.dtype == np.float32
        assert np.max(np.abs(buf)) > 0.01

    def test_single_burst_for_maracas(self):
        from audio.synths.drum.engines.noise_burst import NoiseBurstEngine

        engine = NoiseBurstEngine(note=70, velocity=100, params={
            "pitch": 0.0, "decay": 0.03, "bursts": 1,
            "burst_gap": 0.0, "hp_freq": 5000.0,
        })
        for _ in range(50):
            engine.render(256)
            if engine.is_done:
                break
        assert engine.is_done

    def test_multiple_bursts_create_clap_feel(self):
        from audio.synths.drum.engines.noise_burst import NoiseBurstEngine

        engine = NoiseBurstEngine(note=39, velocity=100, params={
            "pitch": 0.0, "decay": 0.15, "bursts": 3,
            "burst_gap": 0.015, "hp_freq": 1000.0,
        })
        # Should produce audio over the burst+gap period
        gap_samples = int(3 * 0.015 * 48000)
        buf = engine.render(gap_samples + 256)
        assert np.max(np.abs(buf)) > 0.01
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_drum.py::TestNoiseBurstEngine -v`
Expected: FAIL

- [ ] **Step 3: Implement NoiseBurstEngine**

```python
# audio/synths/drum/engines/noise_burst.py
"""Noise burst engine — short filtered noise bursts with optional layering.

Used by: hand clap (multiple bursts with gaps), maracas (single short burst).
"""

from __future__ import annotations

import math

import numpy as np

from audio.synths.drum.engines import DrumEngine


class NoiseBurstEngine(DrumEngine):
    """Layered noise bursts with high-pass filtering."""

    def __init__(self, note: int, velocity: int, params: dict) -> None:
        super().__init__(note, velocity, params)
        sr = self.SAMPLE_RATE

        self._decay_samples = max(1, int(self.p("decay", 0.15) * sr))
        self._num_bursts = max(1, int(self.p("bursts", 3)))
        self._burst_gap_samples = max(0, int(self.p("burst_gap", 0.02) * sr))
        self._burst_len = max(1, int(0.008 * sr))  # 8ms per burst

        hp_freq = self.p("hp_freq", 1000.0)

        # Pre-generate burst pattern (burst on/off timeline)
        total_burst_region = self._num_bursts * self._burst_len + \
            (self._num_bursts - 1) * self._burst_gap_samples
        self._burst_mask = np.zeros(total_burst_region, dtype=np.float32)
        pos = 0
        for b in range(self._num_bursts):
            self._burst_mask[pos:pos + self._burst_len] = 1.0
            pos += self._burst_len + self._burst_gap_samples

        # High-pass filter: one-pole (simple but effective)
        rc = 1.0 / (2.0 * math.pi * hp_freq)
        dt = 1.0 / sr
        self._hp_alpha = rc / (rc + dt)
        self._hp_prev_in = 0.0
        self._hp_prev_out = 0.0

        self._sample_idx = 0

    def render(self, frames: int) -> np.ndarray:
        out = np.empty(frames, dtype=np.float32)

        for i in range(frames):
            idx = self._sample_idx

            if idx >= self._decay_samples:
                out[i] = 0.0
                self._done = True
                out[i + 1:] = 0.0
                break

            # Decay envelope
            t = idx / self._decay_samples
            env = max(0.0, 1.0 - t) ** 2

            # Burst gate
            if idx < len(self._burst_mask):
                gate = self._burst_mask[idx]
            else:
                gate = 0.0

            # Noise through HP filter
            raw = (np.random.random() * 2.0 - 1.0) * gate
            hp_out = self._hp_alpha * (self._hp_prev_out + raw - self._hp_prev_in)
            self._hp_prev_in = raw
            self._hp_prev_out = hp_out

            out[i] = hp_out * env * self.amplitude
            self._sample_idx += 1

        return out.astype(np.float32)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_drum.py::TestNoiseBurstEngine -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add audio/synths/drum/engines/noise_burst.py tests/test_drum.py
git commit -m "feat(drum): implement NoiseBurstEngine for clap/maracas"
```

---

### Task 6: DualOscEngine (Cowbell) + PingEngine (Rimshot, Claves)

**Files:**
- Modify: `audio/synths/drum/engines/dual_osc.py`
- Modify: `audio/synths/drum/engines/ping.py`
- Modify: `tests/test_drum.py`

- [ ] **Step 1: Write failing tests**

Add to `tests/test_drum.py`:

```python
class TestDualOscEngine:
    def test_render_produces_audio(self):
        from audio.synths.drum.engines.dual_osc import DualOscEngine

        engine = DualOscEngine(note=56, velocity=100, params={
            "pitch": 0.0, "decay": 0.3, "freq1": 560.0,
            "freq2": 845.0, "mix": 0.5,
        })
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert buf.dtype == np.float32
        assert np.max(np.abs(buf)) > 0.01

    def test_goes_silent(self):
        from audio.synths.drum.engines.dual_osc import DualOscEngine

        engine = DualOscEngine(note=56, velocity=100, params={
            "pitch": 0.0, "decay": 0.01, "freq1": 560.0,
            "freq2": 845.0, "mix": 0.5,
        })
        for _ in range(100):
            engine.render(256)
            if engine.is_done:
                break
        assert engine.is_done


class TestPingEngine:
    def test_render_produces_audio(self):
        from audio.synths.drum.engines.ping import PingEngine

        engine = PingEngine(note=37, velocity=100, params={
            "pitch": 12.0, "decay": 0.05, "click_mix": 0.3,
        })
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert buf.dtype == np.float32
        assert np.max(np.abs(buf)) > 0.01

    def test_very_short_claves(self):
        from audio.synths.drum.engines.ping import PingEngine

        engine = PingEngine(note=75, velocity=100, params={
            "pitch": 17.0, "decay": 0.03, "click_mix": 0.0,
        })
        for _ in range(50):
            engine.render(256)
            if engine.is_done:
                break
        assert engine.is_done
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_drum.py::TestDualOscEngine tests/test_drum.py::TestPingEngine -v`
Expected: FAIL

- [ ] **Step 3: Implement DualOscEngine**

```python
# audio/synths/drum/engines/dual_osc.py
"""Dual oscillator engine — two detuned square waves for metallic tones.

Used by: cowbell. Two square oscillators at fixed frequency ratios
produce a characteristic metallic "ding" sound.
"""

from __future__ import annotations

import math

import numpy as np

from audio.synths.drum.engines import DrumEngine


class DualOscEngine(DrumEngine):
    """Two square oscillators mixed together."""

    def __init__(self, note: int, velocity: int, params: dict) -> None:
        super().__init__(note, velocity, params)
        sr = self.SAMPLE_RATE

        pitch_offset = self.p("pitch", 0.0)
        pitch_mult = 2.0 ** (pitch_offset / 12.0)
        self._freq1 = self.p("freq1", 560.0) * pitch_mult
        self._freq2 = self.p("freq2", 845.0) * pitch_mult
        self._mix = self.p("mix", 0.5)
        self._decay_samples = max(1, int(self.p("decay", 0.3) * sr))

        self._phase1 = 0.0
        self._phase2 = 0.0
        self._inc1 = 2.0 * math.pi * self._freq1 / sr
        self._inc2 = 2.0 * math.pi * self._freq2 / sr

        # Simple band-pass to remove low end rumble (HP at ~500Hz)
        rc = 1.0 / (2.0 * math.pi * 500.0)
        dt = 1.0 / sr
        self._hp_alpha = rc / (rc + dt)
        self._hp_prev_in = 0.0
        self._hp_prev_out = 0.0

        self._sample_idx = 0

    def render(self, frames: int) -> np.ndarray:
        out = np.empty(frames, dtype=np.float32)

        for i in range(frames):
            idx = self._sample_idx

            if idx >= self._decay_samples:
                out[i] = 0.0
                self._done = True
                out[i + 1:] = 0.0
                break

            # Decay envelope
            t = idx / self._decay_samples
            env = max(0.0, 1.0 - t) ** 1.5

            # Two square oscillators
            sq1 = 1.0 if math.sin(self._phase1) >= 0.0 else -1.0
            sq2 = 1.0 if math.sin(self._phase2) >= 0.0 else -1.0
            self._phase1 += self._inc1
            self._phase2 += self._inc2
            if self._phase1 > 2.0 * math.pi:
                self._phase1 -= 2.0 * math.pi
            if self._phase2 > 2.0 * math.pi:
                self._phase2 -= 2.0 * math.pi

            raw = (1.0 - self._mix) * sq1 + self._mix * sq2

            # HP filter to clean up
            hp_out = self._hp_alpha * (self._hp_prev_out + raw - self._hp_prev_in)
            self._hp_prev_in = raw
            self._hp_prev_out = hp_out

            out[i] = hp_out * env * self.amplitude
            self._sample_idx += 1

        return out.astype(np.float32)
```

- [ ] **Step 4: Implement PingEngine**

```python
# audio/synths/drum/engines/ping.py
"""Ping engine — very short sine burst with optional click.

Used by: rim shot, claves. Produces a sharp percussive "tick" sound
from a short sine oscillator, optionally mixed with a noise click.
"""

from __future__ import annotations

import math

import numpy as np

from audio.synths.drum.engines import DrumEngine


class PingEngine(DrumEngine):
    """Short sine ping with optional click transient."""

    def __init__(self, note: int, velocity: int, params: dict) -> None:
        super().__init__(note, velocity, params)
        sr = self.SAMPLE_RATE

        pitch_offset = self.p("pitch", 0.0)
        base_note = note + pitch_offset
        self._freq = 440.0 * (2.0 ** ((base_note - 69) / 12.0))
        self._click_mix = self.p("click_mix", 0.3)
        self._decay_samples = max(1, int(self.p("decay", 0.05) * sr))
        self._click_samples = max(1, int(0.002 * sr))  # 2ms click

        self._phase = 0.0
        self._phase_inc = 2.0 * math.pi * self._freq / sr
        self._sample_idx = 0

    def render(self, frames: int) -> np.ndarray:
        out = np.empty(frames, dtype=np.float32)

        for i in range(frames):
            idx = self._sample_idx

            if idx >= self._decay_samples:
                out[i] = 0.0
                self._done = True
                out[i + 1:] = 0.0
                break

            # Sharp exponential decay
            t = idx / self._decay_samples
            env = max(0.0, 1.0 - t) ** 3

            # Sine tone
            tone = math.sin(self._phase) * env
            self._phase += self._phase_inc
            if self._phase > 2.0 * math.pi:
                self._phase -= 2.0 * math.pi

            # Optional click
            sample = tone
            if idx < self._click_samples and self._click_mix > 0:
                click_env = 1.0 - idx / self._click_samples
                noise = (np.random.random() * 2.0 - 1.0) * click_env * self._click_mix
                sample += noise

            out[i] = sample * self.amplitude
            self._sample_idx += 1

        return out.astype(np.float32)
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/test_drum.py::TestDualOscEngine tests/test_drum.py::TestPingEngine -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add audio/synths/drum/engines/dual_osc.py audio/synths/drum/engines/ping.py tests/test_drum.py
git commit -m "feat(drum): implement DualOscEngine and PingEngine for cowbell/rimshot/claves"
```

---

### Task 7: SampleEngine

**Files:**
- Modify: `audio/synths/drum/engines/sample.py`
- Modify: `tests/test_drum.py`

- [ ] **Step 1: Write failing tests**

Add to `tests/test_drum.py`:

```python
class TestSampleEngine:
    def test_empty_file_produces_silence(self):
        from audio.synths.drum.engines.sample import SampleEngine

        engine = SampleEngine(note=36, velocity=100, params={
            "file": "", "pitch": 0.0,
        })
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert np.allclose(buf, 0.0)
        assert engine.is_done

    def test_nonexistent_file_produces_silence(self):
        from audio.synths.drum.engines.sample import SampleEngine

        engine = SampleEngine(note=36, velocity=100, params={
            "file": "/nonexistent/path.wav", "pitch": 0.0,
        })
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert np.allclose(buf, 0.0)
        assert engine.is_done

    def test_render_shape(self):
        """Even with no file, shape is correct."""
        from audio.synths.drum.engines.sample import SampleEngine

        engine = SampleEngine(note=36, velocity=100, params={
            "file": "", "pitch": 0.0,
        })
        buf = engine.render(512)
        assert buf.shape == (512,)
        assert buf.dtype == np.float32
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_drum.py::TestSampleEngine -v`
Expected: FAIL

- [ ] **Step 3: Implement SampleEngine**

```python
# audio/synths/drum/engines/sample.py
"""Sample playback engine — plays a loaded audio file with pitch shifting.

Used for: any kit slot where the user loads a .wav file instead of
using synthesis. Reuses the caching pattern from SamplerVoice.
One-shot playback only (no looping).
"""

from __future__ import annotations

import logging
import math

import numpy as np

from audio.synths.drum.engines import DrumEngine
from audio.voice import Voice

logger = logging.getLogger(__name__)

_REFERENCE_NOTE = 60  # C4


class SampleEngine(DrumEngine):
    """One-shot sample playback with pitch shifting."""

    # Class-level cache shared across all SampleEngine instances
    _cache: dict[str, np.ndarray] = {}

    def __init__(self, note: int, velocity: int, params: dict) -> None:
        super().__init__(note, velocity, params)

        filepath = str(params.get("file", ""))
        self._data = self._load(filepath) if filepath else np.zeros(0, dtype=np.float32)

        if len(self._data) == 0:
            self._done = True
            self._playhead = 0.0
            self._inc = 1.0
            return

        # Pitch shift: note relative to C4 + manual offset
        pitch_offset = self.p("pitch", 0.0)
        semitones = (note - _REFERENCE_NOTE) + pitch_offset
        self._playhead = 0.0
        self._inc = 2.0 ** (semitones / 12.0)

    @classmethod
    def _load(cls, filepath: str) -> np.ndarray:
        """Load and cache a sample, resampled to engine sample rate."""
        if filepath in cls._cache:
            return cls._cache[filepath]
        try:
            import soundfile as sf
            data, file_sr = sf.read(filepath, dtype="float32", always_2d=False)
        except Exception as exc:
            logger.warning("SampleEngine: could not load '%s': %s", filepath, exc)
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
        return data

    def render(self, frames: int) -> np.ndarray:
        if len(self._data) == 0 or self._done:
            self._done = True
            return np.zeros(frames, dtype=np.float32)

        out = np.zeros(frames, dtype=np.float32)
        total = len(self._data)

        for i in range(frames):
            ph = self._playhead
            if ph >= total - 1:
                self._done = True
                break

            # Linear interpolation
            idx0 = int(ph)
            idx1 = min(idx0 + 1, total - 1)
            frac = ph - idx0
            sample = self._data[idx0] + frac * (self._data[idx1] - self._data[idx0])
            out[i] = sample * self.amplitude
            self._playhead += self._inc

        return out.astype(np.float32)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_drum.py::TestSampleEngine -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add audio/synths/drum/engines/sample.py tests/test_drum.py
git commit -m "feat(drum): implement SampleEngine for .wav file playback"
```

---

### Task 8: DrumVoice + Default 808 Kit

**Files:**
- Modify: `audio/synths/drum/__init__.py`
- Modify: `tests/test_drum.py`

- [ ] **Step 1: Write failing tests**

Add to `tests/test_drum.py`:

```python
class TestDrumVoice:
    def test_render_shape(self):
        from audio.synths.drum import DrumVoice, DEFAULT_808_KIT

        voice = DrumVoice(note=36, velocity=100, patch=dict(DEFAULT_808_KIT))
        buf = voice.render(256)
        assert buf.shape == (256, 2)
        assert buf.dtype == np.float32

    def test_kick_produces_audio(self):
        from audio.synths.drum import DrumVoice, DEFAULT_808_KIT

        voice = DrumVoice(note=36, velocity=100, patch=dict(DEFAULT_808_KIT))
        buf = voice.render(256)
        assert np.max(np.abs(buf)) > 0.01

    def test_unknown_note_produces_silence(self):
        from audio.synths.drum import DrumVoice, DEFAULT_808_KIT

        voice = DrumVoice(note=1, velocity=100, patch=dict(DEFAULT_808_KIT))
        buf = voice.render(256)
        assert np.allclose(buf, 0.0)
        assert voice.is_done

    def test_goes_silent_after_decay(self):
        from audio.synths.drum import DrumVoice, DEFAULT_808_KIT

        voice = DrumVoice(note=75, velocity=100, patch=dict(DEFAULT_808_KIT))  # claves, short decay
        for _ in range(200):
            voice.render(256)
            if voice.is_done:
                break
        assert voice.is_done

    def test_pan_creates_stereo_difference(self):
        from audio.synths.drum import DrumVoice, DEFAULT_808_KIT
        import copy

        kit = copy.deepcopy(DEFAULT_808_KIT)
        kit["kick"]["pan"] = -1.0  # hard left
        voice = DrumVoice(note=36, velocity=100, patch=kit)
        buf = voice.render(1024)
        left_rms = np.sqrt(np.mean(buf[:, 0] ** 2))
        right_rms = np.sqrt(np.mean(buf[:, 1] ** 2))
        assert left_rms > right_rms * 2  # left should be much louder

    def test_filter_cutoff_affects_brightness(self):
        from audio.synths.drum import DrumVoice, DEFAULT_808_KIT
        import copy

        kit_bright = copy.deepcopy(DEFAULT_808_KIT)
        kit_bright["hihat"]["cutoff"] = 20000.0
        kit_dark = copy.deepcopy(DEFAULT_808_KIT)
        kit_dark["hihat"]["cutoff"] = 500.0

        v_bright = DrumVoice(note=42, velocity=100, patch=kit_bright)
        v_dark = DrumVoice(note=42, velocity=100, patch=kit_dark)
        buf_bright = v_bright.render(2048)
        buf_dark = v_dark.render(2048)
        # Dark version should have less high-frequency energy
        assert not np.allclose(buf_bright, buf_dark)

    def test_default_808_has_all_16_sounds(self):
        from audio.synths.drum import DEFAULT_808_KIT

        expected_slots = {"kick", "snare", "tom3", "tom2", "tom1", "rimshot",
                         "clap", "cowbell", "crash", "ohh", "hihat",
                         "hiconga", "midconga", "loconga", "maracas", "claves"}
        assert set(DEFAULT_808_KIT.keys()) == expected_slots

    def test_synth_name(self):
        from audio.synths.drum import DrumVoice

        assert DrumVoice.SYNTH_NAME == "drum"

    def test_release_is_noop_for_oneshot(self):
        """Drums are one-shots; release should not crash."""
        from audio.synths.drum import DrumVoice, DEFAULT_808_KIT

        voice = DrumVoice(note=36, velocity=100, patch=dict(DEFAULT_808_KIT))
        voice.render(256)
        voice.release()  # Should not raise
        voice.render(256)  # Should still work
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_drum.py::TestDrumVoice -v`
Expected: FAIL

- [ ] **Step 3: Implement DrumVoice and DEFAULT_808_KIT**

```python
# audio/synths/drum/__init__.py
"""Drum kit voice — 808-style synthesis + sample playback.

DrumVoice receives the full kit as its patch dict. Each key is a drum
sound name, mapping to a sub-dict of params including an "engine" field.
On note-on, it reverse-maps the MIDI note to find the matching sound,
instantiates the appropriate engine, and wraps it with the shared
signal chain (envelope, filter, pan, volume).
"""

from __future__ import annotations

import logging
import math

import numpy as np

from audio.params import Param
from audio.synths.drum.engines import ENGINE_REGISTRY, DrumEngine
from audio.voice import Voice
from core.constants import DRUM_MAP

logger = logging.getLogger(__name__)

# Reverse map: MIDI note number → drum name
_NOTE_TO_NAME: dict[int, str] = {v: k for k, v in DRUM_MAP.items()}


def _slot(engine: str, **kwargs: float | str) -> dict:
    """Helper to build a kit slot dict with shared defaults."""
    defaults = {
        "engine": engine,
        "file": "",
        "pitch": 0.0,
        "volume": 1.0,
        "pan": 0.0,
        "attack": 0.001,
        "decay": 0.3,
        "cutoff": 20000.0,
        "resonance": 0.0,
    }
    defaults.update(kwargs)
    return defaults


DEFAULT_808_KIT: dict[str, dict] = {
    # PitchSweep sounds
    "kick": _slot("pitch_sweep", pitch=-12.0, decay=0.4,
                  sweep_range=105.0, sweep_time=0.08, click=0.5),
    "tom3": _slot("pitch_sweep", pitch=-5.0, decay=0.25,
                  sweep_range=40.0, sweep_time=0.05, click=0.2),
    "tom2": _slot("pitch_sweep", pitch=0.0, decay=0.2,
                  sweep_range=40.0, sweep_time=0.05, click=0.2),
    "tom1": _slot("pitch_sweep", pitch=5.0, decay=0.18,
                  sweep_range=40.0, sweep_time=0.05, click=0.2),
    "loconga": _slot("pitch_sweep", pitch=-3.0, decay=0.2,
                     sweep_range=20.0, sweep_time=0.03, click=0.1),
    "midconga": _slot("pitch_sweep", pitch=2.0, decay=0.15,
                      sweep_range=20.0, sweep_time=0.03, click=0.1),
    "hiconga": _slot("pitch_sweep", pitch=7.0, decay=0.12,
                     sweep_range=20.0, sweep_time=0.03, click=0.1),
    # ToneNoise
    "snare": _slot("tone_noise", decay=0.2, noise_mix=0.6,
                   tone_freq=180.0, noise_cutoff=5000.0),
    # Metallic
    "hihat": _slot("metallic", decay=0.08, num_oscs=6,
                   freq_base=400.0, freq_spread=1.5,
                   bp_freq=10000.0, bp_q=1.0),
    "ohh": _slot("metallic", decay=0.5, num_oscs=6,
                 freq_base=400.0, freq_spread=1.5,
                 bp_freq=10000.0, bp_q=1.0),
    "crash": _slot("metallic", decay=1.2, num_oscs=6,
                   freq_base=300.0, freq_spread=1.8,
                   bp_freq=8000.0, bp_q=0.8),
    # NoiseBurst
    "clap": _slot("noise_burst", decay=0.15, bursts=3,
                  burst_gap=0.02, hp_freq=1000.0),
    "maracas": _slot("noise_burst", decay=0.03, bursts=1,
                     burst_gap=0.0, hp_freq=5000.0),
    # DualOsc
    "cowbell": _slot("dual_osc", decay=0.3, freq1=560.0,
                     freq2=845.0, mix=0.5),
    # Ping
    "rimshot": _slot("ping", pitch=12.0, decay=0.05, click_mix=0.3),
    "claves": _slot("ping", pitch=17.0, decay=0.03, click_mix=0.0),
}


class DrumVoice(Voice):
    """Drum kit voice — one instance per note-on.

    The patch dict is the full kit. On construction, the MIDI note is
    reverse-mapped to a drum name, the matching engine is instantiated,
    and the shared signal chain is set up.
    """

    SYNTH_NAME = "drum"

    # Track-level params (master controls)
    PARAMS = {
        "volume": Param(default=1.0, min=0.0, max=1.0, label="Master Volume"),
    }

    def __init__(self, note: int, velocity: int,
                 patch: dict | None = None) -> None:
        # Don't call super().__init__ normally — it tries to merge PARAMS
        # with patch, but our patch is a nested kit dict, not flat params.
        self.note = note
        self.velocity = velocity
        self.amplitude = velocity / 127.0
        self.active = True
        self._released = False
        self._patch = patch or {}

        # Look up which drum sound this note maps to
        drum_name = _NOTE_TO_NAME.get(note)
        if drum_name is None or drum_name not in self._patch:
            logger.debug("DrumVoice: no kit slot for MIDI note %d", note)
            self.active = False
            self._engine = None
            return

        slot = self._patch[drum_name]
        engine_name = slot.get("engine", "pitch_sweep")
        engine_cls = ENGINE_REGISTRY.get(engine_name)
        if engine_cls is None:
            logger.warning("DrumVoice: unknown engine '%s'", engine_name)
            self.active = False
            self._engine = None
            return

        # Set engine sample rate
        DrumEngine.SAMPLE_RATE = self.SAMPLE_RATE

        # Instantiate engine with slot params
        self._engine = engine_cls(note, velocity, slot)

        # Shared signal chain params from slot
        sr = self.SAMPLE_RATE
        self._slot_volume = float(slot.get("volume", 1.0))
        self._slot_pan = float(slot.get("pan", 0.0))
        self._attack_samples = max(1, int(float(slot.get("attack", 0.001)) * sr))
        self._decay_samples = max(1, int(float(slot.get("decay", 0.3)) * sr))

        # Master volume from track-level
        self._master_volume = float(self._patch.get("_master_volume", 1.0))

        # Biquad LP filter state
        self._cutoff = float(slot.get("cutoff", 20000.0))
        self._resonance = float(slot.get("resonance", 0.0))
        self._filter_bypass = self._cutoff >= 19999.0
        self._x1 = self._x2 = 0.0
        self._y1 = self._y2 = 0.0

        # Pan gains (equal-power)
        pan = max(-1.0, min(1.0, self._slot_pan))
        angle = (pan + 1.0) * math.pi / 4.0  # 0 to π/2
        self._gain_l = math.cos(angle)
        self._gain_r = math.sin(angle)

        self._sample_idx = 0

    def release(self) -> None:
        """Drums are one-shots — release is a no-op."""
        self._released = True

    @staticmethod
    def _biquad_lp(cutoff: float, resonance: float, sr: int) -> tuple:
        """Compute biquad low-pass filter coefficients."""
        cutoff = max(20.0, min(float(sr) * 0.499, cutoff))
        q = 0.5 + resonance * 9.5
        w0 = 2.0 * math.pi * cutoff / sr
        alpha = math.sin(w0) / (2.0 * q)
        cos_w0 = math.cos(w0)
        b0 = (1.0 - cos_w0) / 2.0
        b1 = 1.0 - cos_w0
        b2 = (1.0 - cos_w0) / 2.0
        a0 = 1.0 + alpha
        a1 = -2.0 * cos_w0
        a2 = 1.0 - alpha
        return b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0

    def render(self, frames: int) -> np.ndarray:
        if not self.active or self._engine is None:
            return np.zeros((frames, 2), dtype=np.float32)

        # Get raw mono from engine
        raw = self._engine.render(frames)
        sr = self.SAMPLE_RATE
        vol = self._slot_volume * self._master_volume

        # Pre-compute filter coefficients if needed
        if not self._filter_bypass:
            b0, b1, b2, a1, a2 = self._biquad_lp(
                self._cutoff, self._resonance, sr)

        out_l = np.empty(frames, dtype=np.float32)
        out_r = np.empty(frames, dtype=np.float32)

        for i in range(frames):
            idx = self._sample_idx

            # Attack/decay envelope
            if idx < self._attack_samples:
                env = idx / self._attack_samples
            elif idx < self._attack_samples + self._decay_samples:
                decay_idx = idx - self._attack_samples
                t = decay_idx / self._decay_samples
                env = max(0.0, 1.0 - t)
            else:
                env = 0.0
                self.active = False
                out_l[i:] = 0.0
                out_r[i:] = 0.0
                break

            sample = raw[i] * env

            # Biquad LP filter
            if not self._filter_bypass:
                x0 = sample
                y0 = (b0 * x0 + b1 * self._x1 + b2 * self._x2
                       - a1 * self._y1 - a2 * self._y2)
                self._x2, self._x1 = self._x1, x0
                self._y2, self._y1 = self._y1, y0
                sample = y0

            sample *= vol * self.amplitude

            # Stereo pan
            out_l[i] = sample * self._gain_l
            out_r[i] = sample * self._gain_r
            self._sample_idx += 1

        # Also check if engine is done
        if self._engine.is_done and self._sample_idx >= self._attack_samples:
            self.active = False

        return np.stack([out_l, out_r], axis=1)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_drum.py::TestDrumVoice -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add audio/synths/drum/__init__.py tests/test_drum.py
git commit -m "feat(drum): implement DrumVoice with shared signal chain and default 808 kit"
```

---

### Task 9: Voice Registration + DRUM_MAP Additions

**Files:**
- Modify: `audio/registry.py:32-42`
- Modify: `core/constants.py:15-28`
- Modify: `tests/test_drum.py`

- [ ] **Step 1: Write failing test**

Add to `tests/test_drum.py`:

```python
class TestDrumRegistration:
    def test_drum_voice_is_registered(self):
        from audio.registry import get_voice

        cls = get_voice("drum")
        assert cls is not None
        assert cls.SYNTH_NAME == "drum"

    def test_new_drum_map_entries(self):
        from core.constants import DRUM_MAP

        assert DRUM_MAP["hiconga"] == 62
        assert DRUM_MAP["midconga"] == 63
        assert DRUM_MAP["loconga"] == 64
        assert DRUM_MAP["maracas"] == 70
        assert DRUM_MAP["claves"] == 75
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_drum.py::TestDrumRegistration -v`
Expected: FAIL

- [ ] **Step 3: Add new DRUM_MAP entries**

In `core/constants.py`, add the 5 new entries to the `DRUM_MAP` dict (before the closing `}`):

```python
DRUM_MAP: dict[str, int] = {
    "kick": 36,
    "snare": 38,
    "clap": 39,
    "hihat": 42,
    "ohh": 46,
    "tom1": 48,
    "tom2": 45,
    "tom3": 43,
    "crash": 49,
    "ride": 51,
    "cowbell": 56,
    "rimshot": 37,
    "hiconga": 62,
    "midconga": 63,
    "loconga": 64,
    "maracas": 70,
    "claves": 75,
}
```

- [ ] **Step 4: Register DrumVoice**

In `audio/registry.py`, add to `_register_builtins()`:

```python
def _register_builtins() -> None:
    from audio.synths.sampler import SamplerVoice
    from audio.synths.sine import SineVoice
    from audio.synths.subtr import SubtractiveVoice

    register_voice("sine", SineVoice)
    register_voice("subtr", SubtractiveVoice)
    register_voice("sampler", SamplerVoice)

    from audio.synths.drum import DrumVoice

    register_voice("drum", DrumVoice)
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/test_drum.py::TestDrumRegistration -v`
Expected: PASS

- [ ] **Step 6: Run all drum tests**

Run: `uv run pytest tests/test_drum.py -v`
Expected: All PASS

- [ ] **Step 7: Commit**

```bash
git add audio/registry.py core/constants.py tests/test_drum.py
git commit -m "feat(drum): register DrumVoice and add new DRUM_MAP entries"
```

---

### Task 10: Kit Command in SynthDispatcher

**Files:**
- Modify: `core/synth_dispatch.py:30-52`
- Modify: `tests/test_drum.py`

- [ ] **Step 1: Write failing tests**

Add to `tests/test_drum.py`:

```python
from unittest.mock import MagicMock, patch as mock_patch


class TestKitCommands:
    @pytest.fixture()
    def chat(self):
        from sequencer import ChatInterface

        with mock_patch("mido.open_output", return_value=MagicMock()):
            ci = ChatInterface()
        # Create a drum track
        ci.handle("mktrack drums audio")
        ci.handle("instrument drums drum")
        return ci

    def test_kit_list(self, chat):
        _, output = chat.handle("@drums kit")
        text = "\n".join(output)
        assert "kick" in text
        assert "snare" in text

    def test_kit_show_sound(self, chat):
        _, output = chat.handle("@drums kit kick")
        text = "\n".join(output)
        assert "decay" in text
        assert "pitch" in text

    def test_kit_set_param(self, chat):
        _, output = chat.handle("@drums kit kick decay 0.5")
        text = "\n".join(output)
        assert "0.5" in text
        # Verify it actually changed
        assert chat.seq.tracks["drums"].patch["kick"]["decay"] == pytest.approx(0.5)

    def test_kit_set_engine(self, chat):
        _, output = chat.handle("@drums kit kick engine sample")
        text = "\n".join(output)
        assert "sample" in text
        assert chat.seq.tracks["drums"].patch["kick"]["engine"] == "sample"

    def test_kit_unknown_sound(self, chat):
        _, output = chat.handle("@drums kit bogus decay 0.5")
        text = "\n".join(output)
        assert "not found" in text.lower() or "unknown" in text.lower()

    def test_kit_synth_mode(self, chat):
        """Kit command works in synth mode without @ prefix."""
        chat.handle("synth drums")
        _, output = chat.handle("kit kick decay 0.6")
        text = "\n".join(output)
        assert "0.6" in text
        chat.handle("exit")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_drum.py::TestKitCommands -v`
Expected: FAIL — `kit` is not a recognized subcommand

- [ ] **Step 3: Add kit subcommand to SynthDispatcher**

In `core/synth_dispatch.py`, add `kit` handling to the `dispatch` method and add the `_kit` method:

Update the `dispatch` method (line 30-52) to include `kit`:

```python
    def dispatch(self, track_name: str, rest: str) -> list[str]:
        """Entry point. track_name is the part after '@', rest is the remainder."""
        output: list[str] = []
        parts = rest.split()
        if not parts:
            output.append(f"  Usage: @{track_name} <set|params|reset|preset|kit> ...")
            return output

        sub = parts[0].lower()
        args = parts[1:]

        if sub == "set":
            output.extend(self._set(track_name, args))
        elif sub == "params":
            output.extend(self._params(track_name))
        elif sub == "reset":
            output.extend(self._reset(track_name))
        elif sub == "preset":
            output.extend(self._preset(track_name, args))
        elif sub == "kit":
            output.extend(self._kit(track_name, args))
        else:
            output.append(f"  Unknown @{track_name} subcommand '{sub}'."
                          f" Use: set, params, reset, preset, kit")
        return output
```

Add the `_kit` method at the end of the class:

```python
    # ── kit ───────────────────────────────────────────────────────────────

    def _kit(self, track_name: str, args: list[str]) -> list[str]:
        """@<track> kit [<sound> [<param> <value>]]"""
        track = self._seq.tracks.get(track_name)
        if track is None:
            return [f"  Track '{track_name}' not found"]
        if track.instrument != "drum":
            return [f"  Track '{track_name}' is not a drum kit (instrument={track.instrument})"]

        kit = track.patch
        if not isinstance(kit, dict) or not kit:
            return [f"  Track '{track_name}' has no kit data"]

        # No args: list all sounds
        if not args:
            output = [f"  Kit for '{track_name}':"]
            for name, slot in sorted(kit.items()):
                if isinstance(slot, dict):
                    engine = slot.get("engine", "?")
                    output.append(f"    {name:12s} engine={engine}")
            return output

        sound_name = args[0].lower()
        if sound_name not in kit or not isinstance(kit[sound_name], dict):
            return [f"  Sound '{sound_name}' not found in kit. "
                    f"Available: {', '.join(k for k, v in kit.items() if isinstance(v, dict))}"]

        slot = kit[sound_name]

        # One arg: show params for that sound
        if len(args) == 1:
            output = [f"  {sound_name} ({slot.get('engine', '?')}):"]
            for param, value in sorted(slot.items()):
                output.append(f"    {param:16s} {value}")
            return output

        # Two+ args: set param(s)
        if len(args) < 3:
            return [f"  Usage: @{track_name} kit {sound_name} <param> <value>"]

        output: list[str] = []
        i = 1
        while i < len(args) - 1:
            param_name = args[i]
            raw_val = args[i + 1]

            # Special handling for 'engine'
            if param_name == "engine":
                from audio.synths.drum.engines import ENGINE_REGISTRY
                if raw_val not in ENGINE_REGISTRY:
                    output.append(f"  Unknown engine '{raw_val}'. "
                                  f"Available: {', '.join(sorted(ENGINE_REGISTRY.keys()))}")
                else:
                    slot["engine"] = raw_val
                    output.append(f"  ✓ {track_name}.{sound_name}.engine → {raw_val}")
                i += 2
                continue

            # Special handling for 'file'
            if param_name == "file":
                slot["file"] = raw_val
                slot["engine"] = "sample"
                output.append(f"  ✓ {track_name}.{sound_name}.file → {raw_val} (engine → sample)")
                i += 2
                continue

            # Numeric params
            try:
                value = float(raw_val)
                slot[param_name] = value
                output.append(f"  ✓ {track_name}.{sound_name}.{param_name} → {value}")
            except ValueError:
                slot[param_name] = raw_val
                output.append(f"  ✓ {track_name}.{sound_name}.{param_name} → {raw_val}")
            i += 2

        self._seq._notify({"type": "ui", "synth_patch": track_name,
                            "patch": dict(track.patch)})
        return output
```

- [ ] **Step 4: Add `kit` to synth mode shorthand**

In `core/interface.py`, find the line (around line 1651):

```python
        SYNTH_MODE_CMDS = {"set", "params", "preset", "reset"}
```

Change it to:

```python
        SYNTH_MODE_CMDS = {"set", "params", "preset", "reset", "kit"}
```

Also find the rack mode shorthand (around line 1509):

```python
        if cmd in ("set", "params", "preset", "reset"):
```

Change it to:

```python
        if cmd in ("set", "params", "preset", "reset", "kit"):
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/test_drum.py::TestKitCommands -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add core/synth_dispatch.py core/interface.py tests/test_drum.py
git commit -m "feat(drum): add kit command for per-sound param editing"
```

---

### Task 11: Auto-Populate Kit on Instrument Assignment

**Files:**
- Modify: `core/interface.py:850-869`
- Modify: `tests/test_drum.py`

- [ ] **Step 1: Write failing test**

Add to `tests/test_drum.py`:

```python
class TestDrumInstrumentAssignment:
    def test_instrument_drum_populates_kit(self):
        from sequencer import ChatInterface

        with mock_patch("mido.open_output", return_value=MagicMock()):
            ci = ChatInterface()
        ci.handle("mktrack drums audio")
        ci.handle("instrument drums drum")
        kit = ci.seq.tracks["drums"].patch
        assert "kick" in kit
        assert "snare" in kit
        assert isinstance(kit["kick"], dict)
        assert kit["kick"]["engine"] == "pitch_sweep"

    def test_instrument_drum_preserves_existing_kit(self):
        """If patch already has kit data, don't overwrite."""
        from sequencer import ChatInterface

        with mock_patch("mido.open_output", return_value=MagicMock()):
            ci = ChatInterface()
        ci.handle("mktrack drums audio")
        ci.handle("instrument drums drum")
        ci.seq.tracks["drums"].patch["kick"]["decay"] = 0.99
        # Re-assign same instrument
        ci.handle("instrument drums drum")
        assert ci.seq.tracks["drums"].patch["kick"]["decay"] == pytest.approx(0.99)

    def test_instrument_non_drum_does_not_populate_kit(self):
        from sequencer import ChatInterface

        with mock_patch("mido.open_output", return_value=MagicMock()):
            ci = ChatInterface()
        ci.handle("mktrack bass audio")
        ci.handle("instrument bass sine")
        patch = ci.seq.tracks["bass"].patch
        assert "kick" not in patch
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_drum.py::TestDrumInstrumentAssignment -v`
Expected: FAIL (first test — patch is empty after instrument assignment)

- [ ] **Step 3: Modify cmd_instrument to populate default kit**

In `core/interface.py`, modify `cmd_instrument` (around line 850-869). After the line `self.seq.tracks[track_name].instrument = voice_name`, add:

```python
        self.seq.tracks[track_name].instrument = voice_name
        # Auto-populate drum kit if assigning "drum" to a track with no kit data
        if voice_name == "drum":
            existing_patch = self.seq.tracks[track_name].patch
            # Only populate if patch is empty or doesn't look like a kit
            if not existing_patch or not any(isinstance(v, dict) for v in existing_patch.values()):
                import copy
                from audio.synths.drum import DEFAULT_808_KIT
                self.seq.tracks[track_name].patch = copy.deepcopy(DEFAULT_808_KIT)
        if self.seq.audio is not None:
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_drum.py::TestDrumInstrumentAssignment -v`
Expected: PASS

- [ ] **Step 5: Run all tests**

Run: `uv run pytest tests/ -v`
Expected: All PASS

- [ ] **Step 6: Commit**

```bash
git add core/interface.py tests/test_drum.py
git commit -m "feat(drum): auto-populate default 808 kit on instrument assignment"
```

---

### Task 12: Lint + Full Test Pass

**Files:**
- All files created/modified in this plan

- [ ] **Step 1: Run linter**

Run: `uv run ruff check audio/synths/drum/ core/synth_dispatch.py core/interface.py core/constants.py audio/registry.py tests/test_drum.py`

Fix any lint errors found.

- [ ] **Step 2: Run formatter**

Run: `uv run ruff format audio/synths/drum/ core/synth_dispatch.py core/interface.py core/constants.py audio/registry.py tests/test_drum.py`

- [ ] **Step 3: Run full test suite**

Run: `uv run pytest tests/ -v`
Expected: All PASS

- [ ] **Step 4: Fix any failures, then re-run**

- [ ] **Step 5: Commit if any lint/format changes**

```bash
git add -u
git commit -m "style: lint and format drum synth code"
```
