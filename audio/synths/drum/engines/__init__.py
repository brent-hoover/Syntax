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
        self._decay_samples = 1
        self._sample_idx = 0

    def p(self, name: str, default: float = 0.0) -> float:
        """Get a param value, with fallback default."""
        val = self._params.get(name, default)
        return float(val) if not isinstance(val, str) else default

    def _advance_decay(self, frames: int) -> tuple[np.ndarray, np.ndarray]:
        """Move `frames` samples through the decay, ending the sound once it is over.

        Returns, for the samples still sounding (so maybe fewer than `frames`), their
        index since note-on and the fraction of the decay left, from 1 towards 0.
        """
        count = min(frames, max(0, self._decay_samples - self._sample_idx))
        if count < frames:
            self._done = True
        indices = np.arange(self._sample_idx, self._sample_idx + count)
        self._sample_idx += count
        return indices, 1.0 - indices / self._decay_samples

    def _to_block(self, sounding: np.ndarray, frames: int) -> np.ndarray:
        """Scale by velocity and pad with silence to a float32 block."""
        out = np.zeros(frames, dtype=np.float32)
        out[: len(sounding)] = sounding * self.amplitude
        return out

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
