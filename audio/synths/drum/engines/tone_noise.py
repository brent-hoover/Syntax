"""Tone + noise engine — body oscillator mixed with filtered noise.

Used by: snare drum. The tone component provides the body, while
filtered noise provides the snap/rattle.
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

        self._phase = 0.0
        self._phase_inc = 2.0 * math.pi * self._tone_freq / sr

        # One-pole LP filter for noise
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
                out[i + 1 :] = 0.0
                break

            t = idx / self._decay_samples
            tone_env = max(0.0, 1.0 - t) ** 2
            noise_env = max(0.0, 1.0 - t) ** 1.5

            tone = math.sin(self._phase) * tone_env
            self._phase += self._phase_inc
            if self._phase > 2.0 * math.pi:
                self._phase -= 2.0 * math.pi

            raw_noise = np.random.random() * 2.0 - 1.0
            self._noise_prev += self._noise_alpha * (raw_noise - self._noise_prev)
            noise = self._noise_prev * noise_env

            mix = self._noise_mix
            sample = ((1.0 - mix) * tone + mix * noise) * self.amplitude
            out[i] = sample
            self._sample_idx += 1

        return out.astype(np.float32)
