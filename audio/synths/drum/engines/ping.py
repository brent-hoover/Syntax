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
                out[i + 1 :] = 0.0
                break

            t = idx / self._decay_samples
            env = max(0.0, 1.0 - t) ** 3

            tone = math.sin(self._phase) * env
            self._phase += self._phase_inc
            if self._phase > 2.0 * math.pi:
                self._phase -= 2.0 * math.pi

            sample = tone
            if idx < self._click_samples and self._click_mix > 0:
                click_env = 1.0 - idx / self._click_samples
                noise = (np.random.random() * 2.0 - 1.0) * click_env * self._click_mix
                sample += noise

            out[i] = sample * self.amplitude
            self._sample_idx += 1

        return out.astype(np.float32)
