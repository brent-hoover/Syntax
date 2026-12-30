"""Voice base class — one sounding note."""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from audio.params import Param, ParamValue


class Voice:
    """Abstract base for a single sounding voice.

    Subclasses declare PARAMS: dict[str, Param] and implement render().
    The engine instantiates a new Voice per note-on, passing the track's
    current patch dict so each voice starts with the right settings.
    """

    SAMPLE_RATE: int = 48000  # set by AudioEngine at startup
    SYNTH_NAME: str = ""  # short name used in @ commands, e.g. "sine", "subtr"

    # Subclasses override this with their parameter schema
    PARAMS: dict[str, Param] = {}

    def __init__(
        self, note: int, velocity: int, patch: dict[str, ParamValue] | None = None
    ) -> None:
        self.note = note
        self.track_name = ""  # set by AudioEngine, so note-off can be scoped to a track
        self.velocity = velocity
        self.amplitude = velocity / 127.0
        self.active = True
        self._released = False
        # Merge defaults with provided patch
        self._patch: dict[str, ParamValue] = {k: p.default for k, p in self.PARAMS.items()}
        if patch:
            self._patch.update(patch)

    def p(self, name: str) -> ParamValue:
        """Get current patch value for a parameter."""
        return self._patch.get(name, self.PARAMS[name].default)

    # ── Frequency helper ─────────────────────────────────────────────────

    @staticmethod
    def midi_to_hz(note: int) -> float:
        return 440.0 * (2.0 ** ((note - 69) / 12.0))

    # ── Lifecycle ─────────────────────────────────────────────────────────

    def release(self) -> None:
        self._released = True

    @property
    def is_done(self) -> bool:
        return not self.active

    # ── Render ────────────────────────────────────────────────────────────

    def render(self, frames: int) -> np.ndarray:
        """Render `frames` samples into a (frames, 2) float32 stereo array."""
        raise NotImplementedError
