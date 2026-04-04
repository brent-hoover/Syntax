"""Drum engine base class and engine registry."""

from __future__ import annotations

import numpy as np


class DrumEngine:
    """Base class for a drum synthesis algorithm.

    Subclasses produce mono audio. The DrumVoice wrapper handles
    envelope, filter, pan, and stereo output.
    """

    SAMPLE_RATE: int = 48000  # Set by DrumVoice from Voice.SAMPLE_RATE

    def __init__(self, note: int, velocity: int, params: dict) -> None:
        self.note = note
        self.velocity = velocity
        self.amplitude = velocity / 127.0
        self._params = params
        self._done = False

    def p(self, name: str, default: float = 0.0) -> float:
        """Get a param value, with fallback default."""
        val = self._params.get(name, default)
        return float(val) if not isinstance(val, str) else default

    def render(self, frames: int) -> np.ndarray:
        """Return mono (frames,) float32 raw sound."""
        return np.zeros(frames, dtype=np.float32)

    @property
    def is_done(self) -> bool:
        return self._done


# Engine registry — populated by imports below.
ENGINE_REGISTRY: dict[str, type[DrumEngine]] = {}


def register_engine(name: str, cls: type[DrumEngine]) -> None:
    """Register a drum engine under a user-facing name."""
    ENGINE_REGISTRY[name] = cls


def _register_engines() -> None:
    from audio.synths.drum.engines.dual_osc import DualOscEngine
    from audio.synths.drum.engines.metallic import MetallicEngine
    from audio.synths.drum.engines.noise_burst import NoiseBurstEngine
    from audio.synths.drum.engines.ping import PingEngine
    from audio.synths.drum.engines.pitch_sweep import PitchSweepEngine
    from audio.synths.drum.engines.sample import SampleEngine
    from audio.synths.drum.engines.tone_noise import ToneNoiseEngine

    register_engine("pitch_sweep", PitchSweepEngine)
    register_engine("tone_noise", ToneNoiseEngine)
    register_engine("metallic", MetallicEngine)
    register_engine("noise_burst", NoiseBurstEngine)
    register_engine("dual_osc", DualOscEngine)
    register_engine("ping", PingEngine)
    register_engine("sample", SampleEngine)


_register_engines()
