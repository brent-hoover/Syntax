"""Sine oscillator voice with ADSR envelope."""

from __future__ import annotations

import numpy as np

from audio.envelope import LinearAdsr
from audio.params import Param
from audio.voice import Voice


class SineVoice(Voice):
    """Simple sine wave with linear ADSR envelope."""

    SYNTH_NAME = "sine"

    PARAMS = {
        "attack": Param(default=0.01, min=0.001, max=10.0, scale="log", unit="s", label="Attack"),
        "decay": Param(default=0.05, min=0.001, max=10.0, scale="log", unit="s", label="Decay"),
        "sustain": Param(default=0.8, min=0.0, max=1.0, scale="lin", label="Sustain"),
        "release": Param(default=0.15, min=0.001, max=10.0, scale="log", unit="s", label="Release"),
        "volume": Param(default=1.0, min=0.0, max=1.0, scale="lin", label="Volume"),
    }

    def __init__(self, note: int, velocity: int, patch: dict | None = None) -> None:
        super().__init__(note, velocity, patch)
        self._freq = self.midi_to_hz(note)
        self._phase = 0.0
        self._phase_inc = 2.0 * np.pi * self._freq / self.SAMPLE_RATE

        sr = self.SAMPLE_RATE
        self._amp_envelope = LinearAdsr(
            max(1, int(float(self.p("attack")) * sr)),
            max(1, int(float(self.p("decay")) * sr)),
            float(self.p("sustain")),
            max(1, int(float(self.p("release")) * sr)),
        )

    def release(self) -> None:
        if not self._released:
            self._released = True
            self._amp_envelope.release()

    def render(self, frames: int) -> np.ndarray:
        """Render `frames` samples as a (frames, 2) float32 stereo array."""
        phases = self._phase + self._phase_inc * np.arange(frames)
        self._phase = (self._phase + self._phase_inc * frames) % (2.0 * np.pi)
        amp_env = self._amp_envelope.render(frames)
        self.active = not self._amp_envelope.is_finished

        out = np.sin(phases) * amp_env * self.amplitude * float(self.p("volume"))
        return np.stack([out, out], axis=1).astype(np.float32)
