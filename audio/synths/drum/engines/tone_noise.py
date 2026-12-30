"""Tone + noise engine — body oscillator mixed with filtered noise.

Used by: snare drum. The tone component provides the body, while
filtered noise provides the snap/rattle.
"""

from __future__ import annotations

import math

import numpy as np

from audio.filters import OnePoleLowpass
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

        self._phase = 0.0
        self._phase_inc = 2.0 * math.pi * self._tone_freq / sr

        # One-pole LP filter for noise
        rc = 1.0 / (2.0 * math.pi * self._noise_cutoff)
        dt = 1.0 / sr
        self._noise_filter = OnePoleLowpass(dt / (rc + dt))

    def render(self, frames: int) -> np.ndarray:
        _, remaining = self._advance_decay(frames)
        count = len(remaining)

        tone = np.sin(self._phase + self._phase_inc * np.arange(count)) * remaining**2
        self._phase = (self._phase + self._phase_inc * count) % (2.0 * math.pi)

        noise = self._noise_filter.process(np.random.random(count) * 2.0 - 1.0) * remaining**1.5
        return self._to_block((1.0 - self._noise_mix) * tone + self._noise_mix * noise, frames)
