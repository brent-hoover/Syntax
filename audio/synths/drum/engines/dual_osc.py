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

        # HP filter to remove low-end rumble (~500Hz)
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
                out[i + 1 :] = 0.0
                break

            t = idx / self._decay_samples
            env = max(0.0, 1.0 - t) ** 1.5

            sq1 = 1.0 if math.sin(self._phase1) >= 0.0 else -1.0
            sq2 = 1.0 if math.sin(self._phase2) >= 0.0 else -1.0
            self._phase1 += self._inc1
            self._phase2 += self._inc2
            if self._phase1 > 2.0 * math.pi:
                self._phase1 -= 2.0 * math.pi
            if self._phase2 > 2.0 * math.pi:
                self._phase2 -= 2.0 * math.pi

            raw = (1.0 - self._mix) * sq1 + self._mix * sq2

            hp_out = self._hp_alpha * (self._hp_prev_out + raw - self._hp_prev_in)
            self._hp_prev_in = raw
            self._hp_prev_out = hp_out

            out[i] = hp_out * env * self.amplitude
            self._sample_idx += 1

        return out.astype(np.float32)
