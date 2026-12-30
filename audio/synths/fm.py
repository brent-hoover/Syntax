"""FM synthesis voice — 2-operator (carrier + modulator) with semantic params.

The modulator oscillator frequency-modulates the carrier. The modulation
index controls harmonic richness, and the modulator envelope shapes how
the timbre evolves over time.

Semantic params (brightness, character, shimmer, body) map to the raw FM
params for an intuitive editing experience. Raw params still work directly.
"""

from __future__ import annotations

import math

import numpy as np

from audio.envelope import LinearAdsr
from audio.params import Param
from audio.voice import Voice

# Named frequency ratios for the `character` semantic param.
CHARACTER_RATIOS: dict[str, float] = {
    "harmonic": 1.0,
    "octave": 2.0,
    "fifth": 1.5,
    "third": 1.25,
    "bell": 3.5,
    "glass": 7.0,
    "metallic": 1.4142,
    "deep": 0.5,
}


class FMVoice(Voice):
    """2-operator FM synth with carrier + modulator."""

    SYNTH_NAME = "fm"

    PARAMS = {
        # Carrier
        "ratio": Param(default=1.0, min=0.1, max=16.0, label="Mod Ratio"),
        "mod_index": Param(default=2.0, min=0.0, max=15.0, label="Mod Index"),
        "feedback": Param(default=0.0, min=0.0, max=1.0, label="Feedback"),
        # Mod envelope
        "mod_attack": Param(
            default=0.001, min=0.001, max=5.0, scale="log", unit="s", label="Mod Attack"
        ),
        "mod_decay": Param(
            default=0.3, min=0.001, max=10.0, scale="log", unit="s", label="Mod Decay"
        ),
        "mod_sustain": Param(default=0.3, min=0.0, max=1.0, label="Mod Sustain"),
        "mod_release": Param(
            default=0.1, min=0.001, max=10.0, scale="log", unit="s", label="Mod Release"
        ),
        # Amp envelope
        "attack": Param(default=0.01, min=0.001, max=10.0, scale="log", unit="s", label="Attack"),
        "decay": Param(default=0.3, min=0.001, max=10.0, scale="log", unit="s", label="Decay"),
        "sustain": Param(default=0.6, min=0.0, max=1.0, label="Sustain"),
        "release": Param(default=0.3, min=0.001, max=10.0, scale="log", unit="s", label="Release"),
        "volume": Param(default=0.7, min=0.0, max=1.0, label="Volume"),
    }

    # Semantic param definitions — each maps to a callable that sets raw params
    SEMANTIC_PARAMS: dict[str, dict] = {
        "character": {
            "choices": list(CHARACTER_RATIOS.keys()),
            "help": "Frequency character preset",
        },
        "brightness": {
            "min": 0.0,
            "max": 1.0,
            "help": "Modulation depth (0=mellow, 1=bright)",
        },
        "shimmer": {
            "min": 0.0,
            "max": 1.0,
            "help": "How fast brightness fades (0=instant, 1=sustained)",
        },
        "body": {
            "min": 0.0,
            "max": 1.0,
            "help": "Sustained modulation level",
        },
    }

    @staticmethod
    def apply_semantic(name: str, raw_val: str, patch: dict) -> tuple[str, list[str]]:
        """Apply a semantic param, returning (description, list of raw params set)."""
        if name == "character":
            val = raw_val.lower()
            if val not in CHARACTER_RATIOS:
                raise ValueError(f"must be one of: {', '.join(CHARACTER_RATIOS.keys())}")
            ratio = CHARACTER_RATIOS[val]
            patch["ratio"] = ratio
            # Bell/glass/metallic benefit from zero feedback
            if val in ("bell", "glass", "metallic"):
                patch["feedback"] = 0.0
                return f"{val} (ratio={ratio})", ["ratio", "feedback"]
            return f"{val} (ratio={ratio})", ["ratio"]

        if name == "brightness":
            val = float(raw_val)
            if not 0.0 <= val <= 1.0:
                raise ValueError("must be 0.0–1.0")
            # Map 0–1 to mod_index 0–12
            patch["mod_index"] = val * 12.0
            return f"{val:.2f} (mod_index={val * 12.0:.1f})", ["mod_index"]

        if name == "shimmer":
            val = float(raw_val)
            if not 0.0 <= val <= 1.0:
                raise ValueError("must be 0.0–1.0")
            # Map 0–1 to mod_decay: 0.01s (instant) to 5.0s (sustained)
            mod_decay = 0.01 + val * 4.99
            patch["mod_decay"] = mod_decay
            return f"{val:.2f} (mod_decay={mod_decay:.2f}s)", ["mod_decay"]

        if name == "body":
            val = float(raw_val)
            if not 0.0 <= val <= 1.0:
                raise ValueError("must be 0.0–1.0")
            patch["mod_sustain"] = val
            return f"{val:.2f} (mod_sustain={val:.2f})", ["mod_sustain"]

        raise ValueError(f"Unknown semantic param '{name}'")

    def __init__(self, note: int, velocity: int, patch: dict | None = None) -> None:
        super().__init__(note, velocity, patch)
        sr = self.SAMPLE_RATE

        # Carrier frequency
        self._carrier_freq = self.midi_to_hz(note)

        # Modulator
        self._ratio = float(self.p("ratio"))
        self._mod_freq = self._carrier_freq * self._ratio
        self._mod_index = float(self.p("mod_index"))
        self._feedback = float(self.p("feedback"))

        # Phase accumulators
        self._carrier_phase = 0.0
        self._mod_phase = 0.0
        self._carrier_inc = 2.0 * math.pi * self._carrier_freq / sr
        self._mod_inc = 2.0 * math.pi * self._mod_freq / sr
        self._prev_mod_out = 0.0  # for feedback

        self._amp_envelope = LinearAdsr(
            max(1, int(float(self.p("attack")) * sr)),
            max(1, int(float(self.p("decay")) * sr)),
            float(self.p("sustain")),
            max(1, int(float(self.p("release")) * sr)),
        )
        self._mod_envelope = LinearAdsr(
            max(1, int(float(self.p("mod_attack")) * sr)),
            max(1, int(float(self.p("mod_decay")) * sr)),
            float(self.p("mod_sustain")),
            max(1, int(float(self.p("mod_release")) * sr)),
        )

        self._vol = float(self.p("volume"))

    # ── Lifecycle ─────────────────────────────────────────────────────────

    def release(self) -> None:
        if not self._released:
            self._released = True
            self._amp_envelope.release()
            self._mod_envelope.release()

    # ── Render ────────────────────────────────────────────────────────────

    def render(self, frames: int) -> np.ndarray:
        steps = np.arange(frames)
        carrier_phases = self._carrier_phase + self._carrier_inc * steps
        self._carrier_phase = (self._carrier_phase + self._carrier_inc * frames) % (2.0 * math.pi)

        # Carrier modulated by modulator * index * mod_envelope
        mod_amount = self._render_modulator(steps) * self._mod_index
        mod_amount *= self._mod_envelope.render(frames)
        amp_env = self._amp_envelope.render(frames)
        self.active = not self._amp_envelope.is_finished

        out = np.sin(carrier_phases + mod_amount) * amp_env * self.amplitude * self._vol
        return np.stack([out, out], axis=1).astype(np.float32)

    def _render_modulator(self, steps: np.ndarray) -> np.ndarray:
        phases = self._mod_phase + self._mod_inc * steps
        self._mod_phase = (self._mod_phase + self._mod_inc * len(steps)) % (2.0 * math.pi)
        if self._feedback == 0.0:
            return np.sin(phases)

        # With feedback each sample needs the one before it, so this cannot be vectorised
        previous = self._prev_mod_out
        modulator = []
        for phase in phases.tolist():
            previous = math.sin(phase + self._feedback * previous)
            modulator.append(previous)
        self._prev_mod_out = previous
        return np.array(modulator)
