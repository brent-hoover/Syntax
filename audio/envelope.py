"""Linear ADSR envelope, computed a block at a time."""

from __future__ import annotations

import numpy as np


class LinearAdsr:
    """Level of a linear attack, decay, sustain and release, in samples.

    Without a decay stage (a sampler's envelope), use decay_samples=1 and sustain=1.0.
    """

    def __init__(
        self, attack_samples: int, decay_samples: int, sustain: float, release_samples: int
    ) -> None:
        self._attack_samples = attack_samples
        self._decay_samples = decay_samples
        self._sustain = sustain
        self._release_samples = release_samples
        self._is_released = False
        self._release_level = 0.0
        self._level = 0.0  # last level rendered: where a release starts from
        self._position = 0  # samples since note-on, or since release
        self.is_finished = False  # the release reached zero

    @property
    def is_sustaining(self) -> bool:
        """True while every following level is the sustain level, until release()."""
        held_samples = self._attack_samples + 1 + self._decay_samples
        return not self._is_released and self._position >= held_samples

    def release(self) -> None:
        """Fade out from the current level. Call once."""
        self._is_released = True
        self._release_level = self._level
        self._position = 0

    def render(self, frames: int) -> np.ndarray:
        """Return the next `frames` levels as float64, zero once the release has ended."""
        if frames == 0:
            return np.zeros(0)
        levels = self._render_release(frames) if self._is_released else self._render_held(frames)
        self._position += frames
        self._level = float(levels[-1])
        return levels

    def _render_held(self, frames: int) -> np.ndarray:
        levels = np.full(frames, self._sustain, dtype=np.float64)
        # The attack takes attack_samples + 1 samples, to include both 0.0 and 1.0
        decay_start = self._attack_samples + 1
        if self.is_sustaining:
            return levels
        positions = np.arange(self._position, self._position + frames)
        attack_end = max(0, min(frames, decay_start - self._position))
        decay_end = min(frames, decay_start + self._decay_samples - self._position)
        levels[:attack_end] = positions[:attack_end] / self._attack_samples
        decay_progress = (positions[attack_end:decay_end] - decay_start) / self._decay_samples
        levels[attack_end:decay_end] = 1.0 - decay_progress * (1.0 - self._sustain)
        return levels

    def _render_release(self, frames: int) -> np.ndarray:
        levels = np.zeros(frames)
        remaining = max(0, self._release_samples - self._position)
        if remaining < frames:
            self.is_finished = True
        fade_end = min(frames, remaining)
        positions = np.arange(self._position, self._position + fade_end)
        levels[:fade_end] = self._release_level * (1.0 - positions / self._release_samples)
        return levels
