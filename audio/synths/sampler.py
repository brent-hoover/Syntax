"""Sampler voice — plays a loaded audio file with pitch-shifting and amp envelope."""

from __future__ import annotations

import logging
import math

import numpy as np

from audio.params import Param
from audio.voice import Voice

logger = logging.getLogger(__name__)

# MIDI note 60 = C4, the reference pitch for sample playback at natural speed.
_REFERENCE_NOTE = 60


class SamplerVoice(Voice):
    """Plays a sample file triggered by MIDI note, with pitch and amp envelope.

    Sample loading is cached at the class level so repeated note-ons for the
    same file do not re-read from disk.

    The sample's natural pitch is assumed to be MIDI note 60 (C4). Playing note
    72 plays the sample one octave higher (2× speed), note 48 one octave lower.
    """

    SYNTH_NAME = "sampler"

    PARAMS = {
        "file":    Param(default="", label="File"),
        "pitch":   Param(default=0.0, min=-24.0, max=24.0, unit="semitones", label="Pitch"),
        "start":   Param(default=0.0, min=0.0, max=1.0, label="Start"),
        "end":     Param(default=1.0, min=0.0, max=1.0, label="End"),
        "loop":    Param(default="off", choices=["off", "on"], label="Loop"),
        "attack":  Param(default=0.005, min=0.0, max=1.0, unit="s", label="Attack"),
        "release": Param(default=0.1, min=0.0, max=5.0, unit="s", label="Release"),
        "volume":  Param(default=1.0, min=0.0, max=1.0, label="Volume"),
    }

    # Class-level sample cache: filepath → mono float32 ndarray at engine sample rate
    _cache: dict[str, np.ndarray] = {}

    def __init__(self, note: int, velocity: int,
                 patch: dict | None = None) -> None:
        super().__init__(note, velocity, patch)

        filepath = str(self.p("file"))
        self._data = self._load(filepath) if filepath else np.zeros(0, dtype=np.float32)

        if len(self._data) > 0:
            start_norm = float(self.p("start"))
            end_norm   = float(self.p("end"))
            total      = len(self._data)
            self._start_frame = max(0, int(start_norm * total))
            self._end_frame   = min(total, max(self._start_frame + 1, int(end_norm * total)))
        else:
            self._start_frame = 0
            self._end_frame   = 0

        # Pitch increment: semitone offset from reference note + manual pitch param
        semitones = (note - _REFERENCE_NOTE) + float(self.p("pitch"))
        self._playhead = float(self._start_frame)
        self._inc = 2.0 ** (semitones / 12.0)
        self._loop = str(self.p("loop")) == "on"

        sr = self.SAMPLE_RATE
        self._attack_s  = max(1, int(float(self.p("attack"))  * sr))
        self._release_s = max(1, int(float(self.p("release")) * sr))
        self._env_level     = 0.0
        self._env_stage     = "attack"
        self._release_level = 0.0
        self._env_count     = 0

    # ── Sample loading ────────────────────────────────────────────────────

    @classmethod
    def _load(cls, filepath: str) -> np.ndarray:
        """Load and cache a sample, resampled to the engine sample rate.

        The cache stores data already resampled to Voice.SAMPLE_RATE at load time.
        Voice.SAMPLE_RATE is fixed at AudioEngine startup and must not change while
        samples are cached — if it did, cached data would be at the wrong rate.
        """
        if filepath in cls._cache:
            return cls._cache[filepath]
        try:
            import soundfile as sf
            data, file_sr = sf.read(filepath, dtype="float32", always_2d=False)
        except Exception as exc:
            logger.warning("SamplerVoice: could not load '%s': %s", filepath, exc)
            return np.zeros(0, dtype=np.float32)

        # Downmix to mono if stereo
        if data.ndim > 1:
            data = data.mean(axis=1)

        # Resample to engine rate if needed
        engine_sr = Voice.SAMPLE_RATE
        if file_sr != engine_sr and file_sr > 0:
            ratio = engine_sr / file_sr
            new_len = max(1, int(len(data) * ratio))
            old_idx = np.linspace(0, len(data) - 1, new_len)
            data = np.interp(old_idx, np.arange(len(data)), data).astype(np.float32)

        cls._cache[filepath] = data
        logger.debug("SamplerVoice: loaded '%s' (%d frames at %dHz)",
                     filepath, len(data), engine_sr)
        return data

    @classmethod
    def prime(cls, filepath: str) -> None:
        """Pre-warm the sample cache without triggering a note."""
        cls._load(filepath)

    @classmethod
    def clear_cache(cls) -> None:
        cls._cache.clear()

    # ── Envelope ──────────────────────────────────────────────────────────

    def _next_env(self) -> float:
        stage = self._env_stage
        if stage == "attack":
            self._env_level = self._env_count / self._attack_s
            if self._env_count >= self._attack_s:
                self._env_stage = "sustain"
                self._env_level = 1.0
        elif stage == "sustain":
            self._env_level = 1.0
        elif stage == "release":
            t = self._env_count / self._release_s
            self._env_level = self._release_level * (1.0 - t)
            if self._env_count >= self._release_s:
                self._env_level = 0.0
                self.active = False
                return 0.0
        self._env_count += 1
        return self._env_level

    # ── Lifecycle ─────────────────────────────────────────────────────────

    def release(self) -> None:
        if not self._released:
            self._released = True
            self._release_level = self._env_level
            self._env_stage = "release"
            self._env_count = 0

    # ── Render ────────────────────────────────────────────────────────────

    def render(self, frames: int) -> np.ndarray:
        """Render `frames` samples as a (frames, 2) float32 stereo array."""
        if len(self._data) == 0 or not self.active:
            return np.zeros((frames, 2), dtype=np.float32)

        vol = float(self.p("volume"))
        out = np.zeros(frames, dtype=np.float32)
        span = self._end_frame - self._start_frame
        if span <= 0:
            # Degenerate patch (start >= end) — nothing to play
            self.active = False
            return np.zeros((frames, 2), dtype=np.float32)

        for i in range(frames):
            env = self._next_env()
            if not self.active:
                break

            ph = self._playhead
            if ph >= self._end_frame:
                if self._loop:
                    # Wrap playhead back to start
                    ph = self._start_frame + math.fmod(ph - self._start_frame, span)
                    self._playhead = ph
                else:
                    self.active = False
                    break

            # Linear interpolation between adjacent samples
            idx0 = int(ph)
            idx1 = min(idx0 + 1, self._end_frame - 1)
            frac = ph - idx0
            sample = self._data[idx0] + frac * (self._data[idx1] - self._data[idx0])
            out[i] = sample * env * self.amplitude * vol
            self._playhead += self._inc

        return np.stack([out, out], axis=1)
