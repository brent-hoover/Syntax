"""Subtractive synthesizer voice — oscillator → biquad filter → amp envelope."""

from __future__ import annotations

import math

import numpy as np

from audio.envelope import LinearAdsr
from audio.filters import Biquad, lowpass_coefficients
from audio.params import Param
from audio.sample_grid import GRID_SAMPLES, split_at_grid
from audio.voice import Voice

# Range of the filter's cutoff in Hz, however far the envelope opens it
MIN_CUTOFF = 20.0
MAX_CUTOFF = 20000.0


class SubtractiveVoice(Voice):
    """Oscillator with biquad low-pass filter and dual ADSR (amp + filter)."""

    SYNTH_NAME = "subtr"

    PARAMS = {
        # Oscillator
        "wave": Param(default="saw", choices=["saw", "square", "tri", "sine"], label="Waveform"),
        "detune": Param(default=0.0, min=-100.0, max=100.0, unit="cents", label="Detune"),
        # Filter
        "cutoff": Param(
            default=2000.0, min=20.0, max=20000.0, scale="log", unit="Hz", label="Cutoff"
        ),
        "resonance": Param(default=0.3, min=0.0, max=0.99, label="Resonance"),
        "env_amt": Param(default=0.5, min=0.0, max=1.0, label="Filter Env Amt"),
        # Amp envelope
        "attack": Param(default=0.01, min=0.001, max=10.0, scale="log", unit="s", label="Attack"),
        "decay": Param(default=0.1, min=0.001, max=10.0, scale="log", unit="s", label="Decay"),
        "sustain": Param(default=0.7, min=0.0, max=1.0, label="Sustain"),
        "release": Param(default=0.2, min=0.001, max=10.0, scale="log", unit="s", label="Release"),
        # Filter envelope
        "f_attack": Param(
            default=0.05, min=0.001, max=10.0, scale="log", unit="s", label="Filter Attack"
        ),
        "f_decay": Param(
            default=0.3, min=0.001, max=10.0, scale="log", unit="s", label="Filter Decay"
        ),
        "f_sustain": Param(default=0.2, min=0.0, max=1.0, label="Filter Sustain"),
        "volume": Param(default=0.8, min=0.0, max=1.0, label="Volume"),
    }

    def __init__(self, note: int, velocity: int, patch: dict | None = None) -> None:
        super().__init__(note, velocity, patch)

        # Detune: shift frequency by cents
        detune_cents = float(self.p("detune"))
        self._freq = self.midi_to_hz(note) * (2.0 ** (detune_cents / 1200.0))
        self._grid_phase = 0.0  # phase at the last grid point
        self._sample_idx = 0
        self._phase_inc = 2.0 * math.pi * self._freq / self.SAMPLE_RATE

        sr = self.SAMPLE_RATE

        self._amp_envelope = LinearAdsr(
            max(1, int(float(self.p("attack")) * sr)),
            max(1, int(float(self.p("decay")) * sr)),
            float(self.p("sustain")),
            max(1, int(float(self.p("release")) * sr)),
        )
        # Snaps to zero on release: the amp envelope alone fades the voice out
        self._filter_envelope = LinearAdsr(
            max(1, int(float(self.p("f_attack")) * sr)),
            max(1, int(float(self.p("f_decay")) * sr)),
            float(self.p("f_sustain")),
            release_samples=1,
        )
        self._filter = Biquad()

    # ── Voice lifecycle ───────────────────────────────────────────────────

    def release(self) -> None:
        if not self._released:
            self._released = True
            self._amp_envelope.release()

    # ── Oscillator ────────────────────────────────────────────────────────

    def _generate_osc(self, frames: int) -> np.ndarray:
        """Generate `frames` samples of the selected waveform as float32."""
        # Wrap phase to [0, 2π)
        phases_wrapped = self._advance_phase(frames) % (2.0 * math.pi)

        wave = str(self.p("wave"))
        if wave == "sine":
            out = np.sin(phases_wrapped)
        elif wave == "square":
            out = np.where(np.sin(phases_wrapped) >= 0.0, 1.0, -1.0)
        elif wave == "tri":
            # Map [0, 2π) → [-1, 1] triangle
            norm = phases_wrapped / (2.0 * math.pi)  # [0, 1)
            out = 2.0 * np.abs(2.0 * norm - 1.0) - 1.0
        else:  # "saw"
            norm = phases_wrapped / (2.0 * math.pi)  # [0, 1)
            out = 2.0 * norm - 1.0

        return out.astype(np.float32)

    def _advance_phase(self, frames: int) -> np.ndarray:
        """Return the phase of each sample, counted from the last grid point.

        Counted from the start of the block instead, rounding would depend on the block
        sizes, and it decides the side where a saw or square jumps exactly on a sample.
        """
        phases = np.empty(frames)
        for start, stop in split_at_grid(self._sample_idx, frames):
            offset = (self._sample_idx + start) % GRID_SAMPLES
            steps = np.arange(offset, offset + stop - start)
            phases[start:stop] = self._grid_phase + self._phase_inc * steps
            if offset + stop - start == GRID_SAMPLES:
                grid_step = self._phase_inc * GRID_SAMPLES
                self._grid_phase = (self._grid_phase + grid_step) % (2.0 * math.pi)
        self._sample_idx += frames
        return phases

    # ── Render ────────────────────────────────────────────────────────────

    def render(self, frames: int) -> np.ndarray:
        """Render `frames` samples as a (frames, 2) float32 stereo array."""
        filtered = self._filter.process(
            self._generate_osc(frames),
            *lowpass_coefficients(
                self._effective_cutoff(frames), float(self.p("resonance")), self.SAMPLE_RATE
            ),
        )
        amp_env = self._amp_envelope.render(frames)
        self.active = not self._amp_envelope.is_finished

        out = filtered * amp_env * self.amplitude * float(self.p("volume"))
        return np.stack([out, out], axis=1).astype(np.float32)

    def _effective_cutoff(self, frames: int) -> float | np.ndarray:
        """Cutoff as opened by the filter envelope: one value per sample while it moves."""
        if self._released:
            filter_env = 0.0
        elif self._filter_envelope.is_sustaining:
            filter_env = float(self.p("f_sustain"))
        else:
            filter_env = self._filter_envelope.render(frames)
        cutoff = float(self.p("cutoff")) * (1.0 + float(self.p("env_amt")) * filter_env)
        # fmin turns NaN, which a saved session can hold, into MAX_CUTOFF. np.clip would keep it.
        return np.fmax(MIN_CUTOFF, np.fmin(MAX_CUTOFF, cutoff))
