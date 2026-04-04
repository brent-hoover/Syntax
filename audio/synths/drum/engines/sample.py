"""Sample playback engine — plays a loaded audio file with pitch shifting.

Used for: any kit slot where the user loads a .wav file instead of
using synthesis. One-shot playback only (no looping).
"""

from __future__ import annotations

import logging

import numpy as np

from audio.synths.drum.engines import DrumEngine
from audio.voice import Voice

logger = logging.getLogger(__name__)

_REFERENCE_NOTE = 60  # C4


class SampleEngine(DrumEngine):
    """One-shot sample playback with pitch shifting."""

    # Class-level cache shared across all SampleEngine instances
    _cache: dict[str, np.ndarray] = {}

    def __init__(self, note: int, velocity: int, params: dict) -> None:
        super().__init__(note, velocity, params)

        filepath = str(params.get("file", ""))
        self._data = self._load(filepath) if filepath else np.zeros(0, dtype=np.float32)

        if len(self._data) == 0:
            self._done = True
            self._playhead = 0.0
            self._inc = 1.0
            return

        pitch_offset = self.p("pitch", 0.0)
        semitones = (note - _REFERENCE_NOTE) + pitch_offset
        self._playhead = 0.0
        self._inc = 2.0 ** (semitones / 12.0)

    @classmethod
    def _load(cls, filepath: str) -> np.ndarray:
        """Load and cache a sample, resampled to engine sample rate."""
        if filepath in cls._cache:
            return cls._cache[filepath]
        try:
            import soundfile as sf

            data, file_sr = sf.read(filepath, dtype="float32", always_2d=False)
        except Exception as exc:
            logger.warning("SampleEngine: could not load '%s': %s", filepath, exc)
            return np.zeros(0, dtype=np.float32)

        if data.ndim > 1:
            data = data.mean(axis=1)

        engine_sr = Voice.SAMPLE_RATE
        if file_sr != engine_sr and file_sr > 0:
            ratio = engine_sr / file_sr
            new_len = max(1, int(len(data) * ratio))
            old_idx = np.linspace(0, len(data) - 1, new_len)
            data = np.interp(old_idx, np.arange(len(data)), data).astype(np.float32)

        cls._cache[filepath] = data
        return data

    def render(self, frames: int) -> np.ndarray:
        if len(self._data) == 0 or self._done:
            self._done = True
            return np.zeros(frames, dtype=np.float32)

        out = np.zeros(frames, dtype=np.float32)
        total = len(self._data)

        for i in range(frames):
            ph = self._playhead
            if ph >= total - 1:
                self._done = True
                break

            idx0 = int(ph)
            idx1 = min(idx0 + 1, total - 1)
            frac = ph - idx0
            sample = self._data[idx0] + frac * (self._data[idx1] - self._data[idx0])
            out[i] = sample * self.amplitude
            self._playhead += self._inc

        return out.astype(np.float32)
