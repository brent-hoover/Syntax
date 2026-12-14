"""Metallic noise engine — detuned square oscillators for hi-hats and cymbals.

Used by: closed hi-hat, open hi-hat, cymbal. Multiple square oscillators
at inharmonic frequency ratios are mixed together, then band-pass filtered.
"""

from __future__ import annotations

import math

import numpy as np

from audio.synths.drum.engines import DrumEngine

# Inharmonic frequency ratios (approximate 808 hi-hat ratios)
_HH_RATIOS = [1.0, 1.4471, 1.7409, 1.9307, 2.5377, 2.7619]


class MetallicEngine(DrumEngine):
    """Multiple detuned square oscillators with band-pass filter."""

    def __init__(self, note: int, velocity: int, params: dict) -> None:
        super().__init__(note, velocity, params)
        sr = self.SAMPLE_RATE

        pitch_offset = self.p("pitch", 0.0)
        freq_base = self.p("freq_base", 400.0) * (2.0 ** (pitch_offset / 12.0))
        freq_spread = self.p("freq_spread", 1.5)
        num_oscs = int(self.p("num_oscs", 6))

        self._decay_samples = max(1, int(self.p("decay", 0.08) * sr))

        self._num_oscs = min(num_oscs, len(_HH_RATIOS))
        self._phases = [0.0] * self._num_oscs
        self._incs = []
        for j in range(self._num_oscs):
            freq = freq_base * (_HH_RATIOS[j] * freq_spread)
            self._incs.append(2.0 * math.pi * freq / sr)

        # Biquad band-pass filter
        bp_freq = self.p("bp_freq", 10000.0)
        bp_q = self.p("bp_q", 1.0)
        w0 = 2.0 * math.pi * min(bp_freq, sr * 0.499) / sr
        alpha = math.sin(w0) / (2.0 * max(0.1, bp_q))
        cos_w0 = math.cos(w0)
        a0 = 1.0 + alpha
        self._b0 = alpha / a0
        self._b1 = 0.0
        self._b2 = -alpha / a0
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
                out[i + 1 :] = 0.0
                break

            t = idx / self._decay_samples
            env = max(0.0, 1.0 - t) ** 1.5

            raw = 0.0
            for j in range(self._num_oscs):
                raw += 1.0 if math.sin(self._phases[j]) >= 0.0 else -1.0
                self._phases[j] += self._incs[j]
                if self._phases[j] > 2.0 * math.pi:
                    self._phases[j] -= 2.0 * math.pi

            x0 = raw
            y0 = (
                self._b0 * x0
                + self._b1 * self._x1
                + self._b2 * self._x2
                - self._a1 * self._y1
                - self._a2 * self._y2
            )
            self._x2, self._x1 = self._x1, x0
            self._y2, self._y1 = self._y1, y0

            out[i] = y0 * env * self.amplitude
            self._sample_idx += 1

        return out.astype(np.float32)
