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

        pitch_offset = self.p("pitch", 0.0)
        base_note = note + pitch_offset
        self._base_freq = 440.0 * (2.0 ** ((base_note - 69) / 12.0))

        self._sweep_range = self.p("sweep_range", 105.0)
        self._sweep_samples = max(1, int(self.p("sweep_time", 0.08) * sr))

        self._click_level = self.p("click", 0.5)
        self._click_samples = max(1, int(0.003 * sr))  # 3ms click

        self._decay_samples = max(1, int(self.p("decay", 0.3) * sr))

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
                out[i + 1 :] = 0.0
                break

            env = max(0.0, 1.0 - idx / self._decay_samples)
            env = env * env

            sweep_t = min(1.0, idx / self._sweep_samples)
            freq = self._base_freq + self._sweep_range * (1.0 - sweep_t) ** 2

            self._phase += 2.0 * math.pi * freq / sr
            if self._phase > 2.0 * math.pi:
                self._phase -= 2.0 * math.pi
            sample = math.sin(self._phase) * env * self.amplitude

            if idx < self._click_samples and self._click_level > 0:
                click_env = 1.0 - idx / self._click_samples
                noise = (np.random.random() * 2.0 - 1.0) * click_env * self._click_level
                sample += noise * self.amplitude

            out[i] = sample
            self._sample_idx += 1

        return out.astype(np.float32)
