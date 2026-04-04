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

        # Pre-generate burst pattern
        total_burst_region = (self._num_bursts * self._burst_len
                              + (self._num_bursts - 1) * self._burst_gap_samples)
        self._burst_mask = np.zeros(total_burst_region, dtype=np.float32)
        pos = 0
        for _b in range(self._num_bursts):
            self._burst_mask[pos:pos + self._burst_len] = 1.0
            pos += self._burst_len + self._burst_gap_samples

        # High-pass filter (one-pole)
        hp_freq = self.p("hp_freq", 1000.0)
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

            t = idx / self._decay_samples
            env = max(0.0, 1.0 - t) ** 2

            if idx < len(self._burst_mask):
                gate = self._burst_mask[idx]
            else:
                gate = 0.0

            raw = (np.random.random() * 2.0 - 1.0) * gate
            hp_out = self._hp_alpha * (self._hp_prev_out + raw - self._hp_prev_in)
            self._hp_prev_in = raw
            self._hp_prev_out = hp_out

            out[i] = hp_out * env * self.amplitude
            self._sample_idx += 1

        return out.astype(np.float32)
