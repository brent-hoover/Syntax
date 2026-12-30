"""Noise burst engine — short filtered noise bursts with optional layering.

Used by: hand clap (multiple bursts with gaps), maracas (single short burst).
"""

from __future__ import annotations

import numpy as np

from audio.filters import OnePoleHighpass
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
        total_burst_region = (
            self._num_bursts * self._burst_len + (self._num_bursts - 1) * self._burst_gap_samples
        )
        self._burst_mask = np.zeros(total_burst_region, dtype=np.float32)
        pos = 0
        for _b in range(self._num_bursts):
            self._burst_mask[pos : pos + self._burst_len] = 1.0
            pos += self._burst_len + self._burst_gap_samples

        self._highpass = OnePoleHighpass(self.p("hp_freq", 1000.0), sr)

    def render(self, frames: int) -> np.ndarray:
        indices, remaining = self._advance_decay(frames)
        noise = np.random.random(len(indices)) * 2.0 - 1.0
        gate = np.zeros(len(indices))
        in_burst_region = np.count_nonzero(indices < len(self._burst_mask))
        gate[:in_burst_region] = self._burst_mask[indices[:in_burst_region]]
        return self._to_block(self._highpass.process(noise * gate) * remaining**2, frames)
