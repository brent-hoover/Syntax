"""Karplus-Strong plucked string synthesis voice.

A delay line filled with noise is fed back through a low-pass filter,
naturally producing plucked-string timbres. The delay line length sets
the pitch, damping controls decay rate and brightness, and pick position
shapes the harmonic content by nulling harmonics at specific frequencies.

Semantic params (material, size, pick) map to raw params for intuitive use.
"""

from __future__ import annotations

import numpy as np

from audio.filters import OnePoleLowpass
from audio.params import Param
from audio.sample_grid import GRID_SAMPLES, split_at_grid
from audio.voice import Voice

# Named material presets for the `material` semantic param.
MATERIAL_PRESETS: dict[str, dict[str, float]] = {
    "nylon": {"damping": 0.4, "brightness": 0.5, "stretch": 1.0},
    "steel": {"damping": 0.15, "brightness": 0.9, "stretch": 1.0},
    "glass": {"damping": 0.05, "brightness": 1.0, "stretch": 1.02},
    "muted": {"damping": 0.7, "brightness": 0.2, "stretch": 1.0},
    "bell": {"damping": 0.02, "brightness": 0.8, "stretch": 1.05},
    "rubber": {"damping": 0.6, "brightness": 0.1, "stretch": 0.98},
}


class PluckVoice(Voice):
    """Karplus-Strong plucked string synthesis."""

    SYNTH_NAME = "pluck"

    PARAMS = {
        "damping": Param(
            default=0.2,
            min=0.0,
            max=0.95,
            label="Damping",
        ),
        "brightness": Param(
            default=0.7,
            min=0.0,
            max=1.0,
            label="Brightness",
        ),
        "stretch": Param(
            default=1.0,
            min=0.9,
            max=1.1,
            label="Stretch",
        ),
        "pick_pos": Param(
            default=0.5,
            min=0.02,
            max=0.98,
            label="Pick Position",
        ),
        "body": Param(
            default=0.0,
            min=0.0,
            max=0.3,
            label="Body Resonance",
        ),
        "volume": Param(
            default=0.8,
            min=0.0,
            max=1.0,
            label="Volume",
        ),
    }

    SEMANTIC_PARAMS: dict[str, dict] = {
        "material": {
            "choices": list(MATERIAL_PRESETS.keys()),
            "help": "String material preset",
        },
        "size": {
            "min": 0.0,
            "max": 1.0,
            "help": "Instrument body size (affects stretch & resonance)",
        },
        "pick": {
            "min": 0.0,
            "max": 1.0,
            "help": "Pick position (0=bridge, 1=middle)",
        },
    }

    @staticmethod
    def apply_semantic(name: str, raw_val: str, patch: dict) -> tuple[str, list[str]]:
        """Apply a semantic param, returning (description, list of raw params set)."""
        if name == "material":
            val = raw_val.lower()
            if val not in MATERIAL_PRESETS:
                raise ValueError(f"must be one of: {', '.join(MATERIAL_PRESETS.keys())}")
            preset = MATERIAL_PRESETS[val]
            changed = []
            for k, v in preset.items():
                patch[k] = v
                changed.append(k)
            return f"{val}", changed

        if name == "size":
            val = float(raw_val)
            if not 0.0 <= val <= 1.0:
                raise ValueError("must be 0.0-1.0")
            # Map to stretch (0.95-1.08) and body resonance (0-0.25)
            patch["stretch"] = 0.95 + val * 0.13
            patch["body"] = val * 0.25
            return f"{val:.2f}", ["stretch", "body"]

        if name == "pick":
            val = float(raw_val)
            if not 0.0 <= val <= 1.0:
                raise ValueError("must be 0.0-1.0")
            # Map 0-1 to pick_pos 0.02-0.5 (bridge to middle)
            patch["pick_pos"] = 0.02 + val * 0.48
            return f"{val:.2f} (pick_pos={0.02 + val * 0.48:.2f})", ["pick_pos"]

        raise ValueError(f"Unknown semantic param '{name}'")

    def __init__(self, note: int, velocity: int, patch: dict | None = None) -> None:
        super().__init__(note, velocity, patch)
        sr = self.SAMPLE_RATE

        freq = self.midi_to_hz(note)
        stretch = float(self.p("stretch"))
        damping = float(self.p("damping"))
        brightness = float(self.p("brightness"))
        pick_pos = float(self.p("pick_pos"))
        self._body = float(self.p("body"))
        self._vol = float(self.p("volume"))

        # Delay line length — stretched tuning
        delay_len = sr / freq * stretch
        self._delay_len = int(round(delay_len))
        if self._delay_len < 2:
            self._delay_len = 2

        # Fractional delay for tuning accuracy (linear interpolation)
        self._frac = delay_len - self._delay_len

        # Delay line (circular buffer)
        self._buf = np.zeros(self._delay_len + 1, dtype=np.float64)
        self._pos = 0

        # Initialize delay line with noise burst, filtered by brightness
        rng = np.random.default_rng()
        noise = rng.uniform(-1.0, 1.0, self._delay_len + 1)

        # Apply pick position comb filter to shape initial harmonics
        # Nulls harmonics at multiples of 1/pick_pos
        pick_sample = max(1, int(pick_pos * self._delay_len))
        for i in range(len(noise)):
            j = i - pick_sample
            if 0 <= j < len(noise):
                noise[i] = noise[i] - noise[j]

        # Brightness filter: simple one-pole LP on the initial noise
        if brightness < 1.0:
            coeff = 0.1 + brightness * 0.9  # 0.1 (very dark) to 1.0 (bright)
            prev = 0.0
            for i in range(len(noise)):
                noise[i] = prev + coeff * (noise[i] - prev)
                prev = noise[i]

        # Scale by velocity
        self._buf[:] = noise * self.amplitude

        # Damping coefficient for the feedback filter
        # Higher damping = more loss per cycle = faster decay, duller tone
        self._damp_coeff = damping

        # Body resonance: simple one-pole LP on output
        self._body_filter = OnePoleLowpass(self._body)

        # Track total samples for auto-deactivation
        self._total_samples = 0
        self._peak = 0.0  # since the last grid point
        # Decay time: depends on damping and frequency
        # Rough estimate: lower damping = longer ring
        base_decay = 3.0 / (0.01 + damping)
        self._max_samples = int(min(base_decay, 30.0) * sr)
        self._release_started = False
        self._release_gain = 1.0
        self._release_dec = 0.0

    def release(self) -> None:
        if not self._released:
            self._released = True
            self._release_started = True
            sr = self.SAMPLE_RATE
            # Quick fade out over ~50ms
            fade_samples = max(1, int(0.05 * sr))
            self._release_dec = 1.0 / fade_samples

    def render(self, frames: int) -> np.ndarray:
        if frames == 0:
            return np.zeros((0, 2), dtype=np.float32)
        sample = self._render_string(frames)
        if self._body > 0.0:
            resonance = self._body_filter.process(sample)
            sample = sample * (1.0 - self._body * 0.5) + resonance * self._body * 0.5
        out = (sample * self._vol * self._render_release_gain(frames)).astype(np.float32)

        self._stop_when_spent(out)
        return np.stack([out, out], axis=1)

    def _stop_when_spent(self, out: np.ndarray) -> None:
        """End the voice, silencing the rest of `out`, once its time or energy is used up.

        Checked at grid points only: in a very short block, a ringing string can look
        silent just because it crosses zero.
        """
        position = self._total_samples
        self._total_samples += len(out)
        for start, stop in split_at_grid(position, len(out)):
            self._peak = max(self._peak, float(np.max(np.abs(out[start:stop]))))
            elapsed = position + stop
            if elapsed % GRID_SAMPLES != 0:
                return
            has_rung = elapsed > self.SAMPLE_RATE * 0.1
            is_quiet = not self._release_started and has_rung and self._peak < 0.0001
            self._peak = 0.0
            if is_quiet or elapsed > self._max_samples:
                self.active = False
                out[stop:] = 0.0
                return

    def _render_string(self, frames: int) -> np.ndarray:
        """Karplus-Strong: read the delay line, writing back each sample averaged and damped.

        A sample needs only its own cell and the next one, so everything up to the point
        where the line wraps onto cells already rewritten can be computed at once.
        """
        # loss = 1 - damp: higher damping = more energy lost per cycle
        loss = (1.0 - self._damp_coeff) * 0.5
        line = self._buf
        rendered = np.empty(frames)
        done = 0
        while done < frames:
            start = self._pos
            # The last cell averages with the first, which must have been rewritten by then
            last_cell = len(line) - 1
            stop = last_cell if start < last_cell else len(line)
            stop = min(stop, start + frames - done)
            current = line[start:stop]
            following = line[start + 1 : stop + 1] if stop < len(line) else line[:1]

            # Fractional delay for tuning accuracy (linear interpolation)
            count = stop - start
            rendered[done : done + count] = current + self._frac * (following - current)
            line[start:stop] = loss * (current + following)
            self._pos = stop % len(line)
            done += count
        return rendered

    def _render_release_gain(self, frames: int) -> np.ndarray | float:
        """Fade-out gain per sample. Ends the voice when it reaches zero."""
        if not self._release_started:
            return 1.0
        # Subtracted step by step, so the block sizes do not change which sample reaches zero
        steps = np.full(frames + 1, self._release_dec)
        steps[0] = self._release_gain
        gains = np.subtract.accumulate(steps)[1:]
        self._release_gain = float(gains[-1])
        if self._release_gain <= 0.0:
            self.active = False
        return np.maximum(gains, 0.0)
