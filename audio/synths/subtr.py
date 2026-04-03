"""Subtractive synthesizer voice — oscillator → biquad filter → amp envelope."""

from __future__ import annotations

import math

import numpy as np

from audio.params import Param
from audio.voice import Voice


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
        self._phase = 0.0
        self._phase_inc = 2.0 * math.pi * self._freq / self.SAMPLE_RATE

        sr = self.SAMPLE_RATE

        # Amp envelope state
        self._attack_s = max(1, int(float(self.p("attack")) * sr))
        self._decay_s = max(1, int(float(self.p("decay")) * sr))
        self._release_s = max(1, int(float(self.p("release")) * sr))
        self._env_level = 0.0
        self._env_stage = "attack"
        self._release_level = 0.0
        self._env_count = 0

        # Filter envelope state
        self._f_attack_s = max(1, int(float(self.p("f_attack")) * sr))
        self._f_decay_s = max(1, int(float(self.p("f_decay")) * sr))
        self._f_sustain = float(self.p("f_sustain"))
        self._f_env_level = 0.0
        self._f_env_stage = "attack"
        self._f_env_count = 0

        # Biquad filter state (x1, x2 = input history; y1, y2 = output history)
        self._x1 = self._x2 = 0.0
        self._y1 = self._y2 = 0.0

    # ── Envelope helpers ──────────────────────────────────────────────────

    def _next_amp_env(self) -> float:
        """Advance amp envelope by one sample, return level."""
        stage = self._env_stage
        if stage == "attack":
            self._env_level = self._env_count / self._attack_s
            if self._env_count >= self._attack_s:
                self._env_stage = "decay"
                self._env_count = 0
                return 1.0
        elif stage == "decay":
            sustain = float(self.p("sustain"))
            t = self._env_count / self._decay_s
            self._env_level = 1.0 - t * (1.0 - sustain)
            if self._env_count >= self._decay_s:
                self._env_stage = "sustain"
                self._env_level = sustain
        elif stage == "sustain":
            self._env_level = float(self.p("sustain"))
        elif stage == "release":
            t = self._env_count / self._release_s
            self._env_level = self._release_level * (1.0 - t)
            if self._env_count >= self._release_s:
                self._env_level = 0.0
                self.active = False
                return 0.0
        self._env_count += 1
        return self._env_level

    def _next_filter_env(self) -> float:
        """Advance filter envelope by one sample, return level (0–1)."""
        stage = self._f_env_stage
        if stage == "attack":
            self._f_env_level = self._f_env_count / self._f_attack_s
            if self._f_env_count >= self._f_attack_s:
                self._f_env_stage = "decay"
                self._f_env_count = 0
                return 1.0
        elif stage == "decay":
            t = self._f_env_count / self._f_decay_s
            self._f_env_level = 1.0 - t * (1.0 - self._f_sustain)
            if self._f_env_count >= self._f_decay_s:
                self._f_env_stage = "sustain"
                self._f_env_level = self._f_sustain
        elif stage == "sustain":
            self._f_env_level = self._f_sustain
        elif stage == "release":
            self._f_env_level = 0.0
        self._f_env_count += 1
        return self._f_env_level

    # ── Voice lifecycle ───────────────────────────────────────────────────

    def release(self) -> None:
        if not self._released:
            self._released = True
            self._release_level = self._env_level
            self._env_stage = "release"
            self._env_count = 0
            self._f_env_stage = "release"
            self._f_env_count = 0

    # ── Oscillator ────────────────────────────────────────────────────────

    def _generate_osc(self, frames: int) -> np.ndarray:
        """Generate `frames` samples of the selected waveform as float32."""
        # Phase array: start from current phase, increment per sample
        phases = self._phase + self._phase_inc * np.arange(frames, dtype=np.float64)
        # Wrap phase to [0, 2π)
        phases_wrapped = phases % (2.0 * math.pi)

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

        # Advance phase for next call
        self._phase = (self._phase + self._phase_inc * frames) % (2.0 * math.pi)
        return out.astype(np.float32)

    # ── Biquad filter ─────────────────────────────────────────────────────

    @staticmethod
    def _biquad_coeffs(cutoff: float, resonance: float, sr: int) -> tuple:
        """Compute biquad LP coefficients from the Audio EQ Cookbook."""
        cutoff = max(20.0, min(float(sr) * 0.499, cutoff))
        # Map resonance [0, 0.99] → Q [0.5, 10]
        q = 0.5 + resonance * 9.5
        w0 = 2.0 * math.pi * cutoff / sr
        alpha = math.sin(w0) / (2.0 * q)
        cos_w0 = math.cos(w0)
        b0 = (1.0 - cos_w0) / 2.0
        b1 = 1.0 - cos_w0
        b2 = (1.0 - cos_w0) / 2.0
        a0 = 1.0 + alpha
        a1 = -2.0 * cos_w0
        a2 = 1.0 - alpha
        return b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0

    def _apply_filter(self, samples: np.ndarray, cutoff: float, resonance: float) -> np.ndarray:
        """Apply biquad LP filter in-place, returns filtered samples."""
        b0, b1, b2, a1, a2 = self._biquad_coeffs(cutoff, resonance, self.SAMPLE_RATE)
        out = np.empty_like(samples)
        x1, x2, y1, y2 = self._x1, self._x2, self._y1, self._y2
        for i in range(len(samples)):
            x0 = float(samples[i])
            y0 = b0 * x0 + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
            out[i] = y0
            x2, x1 = x1, x0
            y2, y1 = y1, y0
        self._x1, self._x2, self._y1, self._y2 = x1, x2, y1, y2
        return out

    # ── Render ────────────────────────────────────────────────────────────

    def render(self, frames: int) -> np.ndarray:
        """Render `frames` samples as a (frames, 2) float32 stereo array."""
        osc = self._generate_osc(frames)

        # Compute effective cutoff per frame using filter envelope
        base_cutoff = float(self.p("cutoff"))
        env_amt = float(self.p("env_amt"))
        resonance = float(self.p("resonance"))
        vol = float(self.p("volume"))

        # Apply amp envelope and filter envelope sample-by-sample
        out = np.empty(frames, dtype=np.float32)
        for i in range(frames):
            amp_env = self._next_amp_env()
            f_env = self._next_filter_env()
            effective_cutoff = base_cutoff * (1.0 + env_amt * f_env)
            effective_cutoff = max(20.0, min(20000.0, effective_cutoff))
            # Reuse filter state, but cutoff changes per sample — recompute once per frame
            # (approximation: use constant cutoff for this block, update each sample)
            b0, b1, b2, a1, a2 = self._biquad_coeffs(effective_cutoff, resonance, self.SAMPLE_RATE)
            x0 = float(osc[i])
            y0 = b0 * x0 + b1 * self._x1 + b2 * self._x2 - a1 * self._y1 - a2 * self._y2
            self._x2, self._x1 = self._x1, x0
            self._y2, self._y1 = self._y1, y0
            out[i] = float(y0) * amp_env * self.amplitude * vol

        return np.stack([out, out], axis=1)
