"""Slicer voice — ReCycle-style loop chopper.

Loads a WAV file, divides it into equal slices, and maps each slice
to a MIDI note. Slice 0 starts at root_note, mapping linearly upward.
"""

from __future__ import annotations

import logging

import numpy as np

from audio.envelope import LinearAdsr
from audio.params import Param
from audio.sample_playback import playhead_positions, read_interpolated
from audio.voice import Voice

logger = logging.getLogger(__name__)


CHOP_VALUES: dict[str, int] = {
    "4": 4,
    "8": 8,
    "16": 16,
    "32": 32,
    "64": 64,
}


class SlicerVoice(Voice):
    """ReCycle-style loop slicer."""

    SYNTH_NAME = "slicer"

    PARAMS = {
        "file": Param(default="", label="File"),
        "slices": Param(default=16.0, min=2.0, max=128.0, label="Slices"),
        "root_note": Param(default=36.0, min=0.0, max=127.0, label="Root Note"),
        "pitch": Param(
            default=0.0,
            min=-24.0,
            max=24.0,
            unit="semi",
            label="Pitch",
        ),
        "reverse": Param(default="off", choices=["off", "on"], label="Reverse"),
        "attack": Param(
            default=0.002,
            min=0.0,
            max=0.1,
            unit="s",
            label="Attack",
        ),
        "release": Param(
            default=0.01,
            min=0.0,
            max=1.0,
            unit="s",
            label="Release",
        ),
        "volume": Param(default=0.8, min=0.0, max=1.0, label="Volume"),
    }

    SEMANTIC_PARAMS: dict[str, dict] = {
        "speed": {
            "min": 0.0,
            "max": 1.0,
            "help": "Playback speed (0.5=normal, 0=slow, 1=fast)",
        },
        "chop": {
            "choices": list(CHOP_VALUES.keys()),
            "help": "Quick slice count",
        },
    }

    @staticmethod
    def apply_semantic(name: str, raw_val: str, patch: dict) -> tuple[str, list[str]]:
        """Apply a semantic param, returning (description, list of raw params set)."""
        if name == "speed":
            val = float(raw_val)
            if not 0.0 <= val <= 1.0:
                raise ValueError("must be 0.0-1.0")
            # Map 0-1 to pitch -12 to +12 semitones (0.5 = 0 = normal)
            pitch = (val - 0.5) * 24.0
            patch["pitch"] = pitch
            return f"{val:.2f} (pitch={pitch:+.1f})", ["pitch"]

        if name == "chop":
            val = raw_val.strip()
            if val not in CHOP_VALUES:
                raise ValueError(f"must be one of: {', '.join(CHOP_VALUES.keys())}")
            patch["slices"] = float(CHOP_VALUES[val])
            return f"{val} slices", ["slices"]

        raise ValueError(f"Unknown semantic param '{name}'")

    # Class-level sample cache: filepath -> mono float32 ndarray at engine rate
    _cache: dict[str, np.ndarray] = {}

    @classmethod
    def _load(cls, filepath: str) -> np.ndarray:
        """Load and cache a sample, resampled to engine sample rate."""
        if filepath in cls._cache:
            return cls._cache[filepath]
        try:
            import soundfile as sf

            data, file_sr = sf.read(filepath, dtype="float32", always_2d=False)
        except Exception as exc:
            logger.warning("SlicerVoice: could not load '%s': %s", filepath, exc)
            return np.zeros(0, dtype=np.float32)

        if data.ndim > 1:
            data = data.mean(axis=1)

        engine_sr = Voice.SAMPLE_RATE
        if len(data) > 0 and file_sr != engine_sr and file_sr > 0:
            ratio = engine_sr / file_sr
            new_len = max(1, int(len(data) * ratio))
            old_idx = np.linspace(0, len(data) - 1, new_len)
            data = np.interp(old_idx, np.arange(len(data)), data).astype(np.float32)

        cls._cache[filepath] = data
        logger.debug("SlicerVoice: loaded '%s' (%d frames at %dHz)", filepath, len(data), engine_sr)
        return data

    @classmethod
    def clear_cache(cls) -> None:
        cls._cache.clear()

    def __init__(self, note: int, velocity: int, patch: dict | None = None) -> None:
        super().__init__(note, velocity, patch)

        filepath = str(self.p("file"))
        self._data = self._load(filepath) if filepath else np.zeros(0, dtype=np.float32)

        num_slices = max(2, int(float(self.p("slices"))))
        root = int(float(self.p("root_note")))
        self._vol = float(self.p("volume"))

        # Determine which slice this note triggers
        slice_idx = note - root
        if len(self._data) == 0 or slice_idx < 0 or slice_idx >= num_slices:
            self._slice_start = 0
            self._slice_end = 0
            self.active = False
            return

        slice_len = len(self._data) / num_slices
        self._slice_start = int(slice_idx * slice_len)
        self._slice_end = int((slice_idx + 1) * slice_len)

        # Pitch shifting via playback rate
        pitch_semi = float(self.p("pitch"))
        self._inc = 2.0 ** (pitch_semi / 12.0)

        # Reverse
        if str(self.p("reverse")) == "on":
            self._inc = -self._inc
            self._playhead = float(self._slice_end - 1)
        else:
            self._playhead = float(self._slice_start)

        # Envelope
        sr = self.SAMPLE_RATE
        self._amp_envelope = LinearAdsr(
            max(1, int(float(self.p("attack")) * sr)),
            decay_samples=1,
            sustain=1.0,
            release_samples=max(1, int(float(self.p("release")) * sr)),
        )

    def release(self) -> None:
        # A voice with nothing to play is finished on arrival and has no envelope
        if self.active and not self._released:
            self._released = True
            self._amp_envelope.release()

    def render(self, frames: int) -> np.ndarray:
        if not self.active:
            return np.zeros((frames, 2), dtype=np.float32)

        positions = playhead_positions(self._playhead, self._inc, frames + 1)
        self._playhead = float(positions[-1])
        positions = positions[:-1]
        is_in_slice = (
            positions >= self._slice_start if self._inc < 0 else positions < self._slice_end
        )
        sounding = np.count_nonzero(is_in_slice)
        amp_env = self._amp_envelope.render(frames)
        self.active = sounding == frames and not self._amp_envelope.is_finished

        out = np.zeros(frames)
        out[:sounding] = read_interpolated(self._data, positions[:sounding], len(self._data) - 1)
        out *= amp_env * self.amplitude * self._vol
        return np.stack([out, out], axis=1).astype(np.float32)
