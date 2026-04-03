"""Sine oscillator voice with ADSR envelope."""

from __future__ import annotations

import numpy as np

from audio.params import Param
from audio.voice import Voice


class SineVoice(Voice):
    """Simple sine wave with linear ADSR envelope."""

    SYNTH_NAME = "sine"

    PARAMS = {
        "attack":  Param(default=0.01, min=0.001, max=10.0,  scale="log", unit="s",  label="Attack"),
        "decay":   Param(default=0.05, min=0.001, max=10.0,  scale="log", unit="s",  label="Decay"),
        "sustain": Param(default=0.8,  min=0.0,   max=1.0,   scale="lin",            label="Sustain"),
        "release": Param(default=0.15, min=0.001, max=10.0,  scale="log", unit="s",  label="Release"),
        "volume":  Param(default=1.0,  min=0.0,   max=1.0,   scale="lin",            label="Volume"),
    }

    def __init__(self, note: int, velocity: int,
                 patch: dict | None = None) -> None:
        super().__init__(note, velocity, patch)
        self._freq = self.midi_to_hz(note)
        self._phase = 0.0
        self._phase_inc = 2.0 * np.pi * self._freq / self.SAMPLE_RATE

        sr = self.SAMPLE_RATE
        self._attack_samples  = max(1, int(float(self.p("attack"))  * sr))
        self._decay_samples   = max(1, int(float(self.p("decay"))   * sr))
        self._release_samples = max(1, int(float(self.p("release")) * sr))

        self._env_level     = 0.0
        self._env_stage     = "attack"
        self._release_level = 0.0
        self._sample_count  = 0

    def _next_envelope(self) -> float:
        """Advance envelope by one sample, return current level."""
        if self._env_stage == "attack":
            self._env_level = self._sample_count / self._attack_samples
            if self._sample_count >= self._attack_samples:
                self._env_stage = "decay"
                self._sample_count = 0
                return 1.0
        elif self._env_stage == "decay":
            sustain = float(self.p("sustain"))
            t = self._sample_count / self._decay_samples
            self._env_level = 1.0 - t * (1.0 - sustain)
            if self._sample_count >= self._decay_samples:
                self._env_stage = "sustain"
                self._env_level = sustain
        elif self._env_stage == "sustain":
            self._env_level = float(self.p("sustain"))
        elif self._env_stage == "release":
            t = self._sample_count / self._release_samples
            self._env_level = self._release_level * (1.0 - t)
            if self._sample_count >= self._release_samples:
                self._env_level = 0.0
                self.active = False
                return 0.0

        self._sample_count += 1
        return self._env_level

    def release(self) -> None:
        if not self._released:
            self._released = True
            self._release_level = self._env_level
            self._env_stage = "release"
            self._sample_count = 0

    def render(self, frames: int) -> np.ndarray:
        """Render `frames` samples as a (frames, 2) float32 stereo array."""
        vol = float(self.p("volume"))
        out = np.empty(frames, dtype=np.float32)
        for i in range(frames):
            env = self._next_envelope()
            out[i] = np.sin(self._phase) * env * self.amplitude * vol
            self._phase += self._phase_inc
            if self._phase > 2.0 * np.pi:
                self._phase -= 2.0 * np.pi
        return np.stack([out, out], axis=1)
