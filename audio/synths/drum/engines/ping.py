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

    def render(self, frames: int) -> np.ndarray:
        indices, remaining = self._advance_decay(frames)
        sounding = np.sin(self._phase + self._phase_inc * np.arange(len(indices))) * remaining**3
        self._phase = (self._phase + self._phase_inc * len(indices)) % (2.0 * math.pi)

        clicks = np.count_nonzero(indices < self._click_samples) if self._click_mix > 0 else 0
        if clicks > 0:
            click_env = 1.0 - indices[:clicks] / self._click_samples
            noise = np.random.random(clicks) * 2.0 - 1.0
            sounding[:clicks] += noise * click_env * self._click_mix
        return self._to_block(sounding, frames)
