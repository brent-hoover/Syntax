"""Sampler voice — plays a loaded audio file with pitch-shifting and amp envelope."""

from __future__ import annotations

import logging

import numpy as np

from audio.envelope import LinearAdsr
from audio.params import Param
from audio.sample_playback import playhead_positions, read_interpolated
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
        "file": Param(default="", label="File"),
        "pitch": Param(default=0.0, min=-24.0, max=24.0, unit="semitones", label="Pitch"),
        "start": Param(default=0.0, min=0.0, max=1.0, label="Start"),
        "end": Param(default=1.0, min=0.0, max=1.0, label="End"),
        "loop": Param(default="off", choices=["off", "on"], label="Loop"),
        "attack": Param(default=0.005, min=0.0, max=1.0, unit="s", label="Attack"),
        "release": Param(default=0.1, min=0.0, max=5.0, unit="s", label="Release"),
        "volume": Param(default=1.0, min=0.0, max=1.0, label="Volume"),
    }

    # Class-level sample cache: filepath → mono float32 ndarray at engine sample rate
    _cache: dict[str, np.ndarray] = {}

    def __init__(self, note: int, velocity: int, patch: dict | None = None) -> None:
        super().__init__(note, velocity, patch)

        filepath = str(self.p("file"))
        self._data = self._load(filepath) if filepath else np.zeros(0, dtype=np.float32)

        if len(self._data) > 0:
            start_norm = float(self.p("start"))
            end_norm = float(self.p("end"))
            total = len(self._data)
            self._start_frame = max(0, int(start_norm * total))
            self._end_frame = min(total, max(self._start_frame + 1, int(end_norm * total)))
        else:
            self._start_frame = 0
            self._end_frame = 0
            self.active = False

        # Pitch increment: semitone offset from reference note + manual pitch param
        semitones = (note - _REFERENCE_NOTE) + float(self.p("pitch"))
        self._playhead = float(self._start_frame)
        self._inc = 2.0 ** (semitones / 12.0)
        self._loop = str(self.p("loop")) == "on"

        sr = self.SAMPLE_RATE
        self._amp_envelope = LinearAdsr(
            max(1, int(float(self.p("attack")) * sr)),
            decay_samples=1,
            sustain=1.0,
            release_samples=max(1, int(float(self.p("release")) * sr)),
        )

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
        if len(data) > 0 and file_sr != engine_sr and file_sr > 0:
            ratio = engine_sr / file_sr
            new_len = max(1, int(len(data) * ratio))
            old_idx = np.linspace(0, len(data) - 1, new_len)
            data = np.interp(old_idx, np.arange(len(data)), data).astype(np.float32)

        cls._cache[filepath] = data
        logger.debug(
            "SamplerVoice: loaded '%s' (%d frames at %dHz)", filepath, len(data), engine_sr
        )
        return data

    @classmethod
    def prime(cls, filepath: str) -> None:
        """Pre-warm the sample cache without triggering a note."""
        cls._load(filepath)

    @classmethod
    def clear_cache(cls) -> None:
        cls._cache.clear()

    # ── Lifecycle ─────────────────────────────────────────────────────────

    def release(self) -> None:
        if not self._released:
            self._released = True
            self._amp_envelope.release()

    # ── Render ────────────────────────────────────────────────────────────

    def render(self, frames: int) -> np.ndarray:
        """Render `frames` samples as a (frames, 2) float32 stereo array."""
        if not self.active:
            return np.zeros((frames, 2), dtype=np.float32)

        if self._end_frame <= self._start_frame:
            # Degenerate patch (start >= end) — nothing to play
            self.active = False
            return np.zeros((frames, 2), dtype=np.float32)

        if self._loop:
            positions = self._looped_positions(frames + 1)
        else:
            positions = playhead_positions(self._playhead, self._inc, frames + 1)
        self._playhead = float(positions[-1])
        positions = positions[:-1]
        sounding = np.count_nonzero(positions < self._end_frame)
        amp_env = self._amp_envelope.render(frames)
        self.active = sounding == frames and not self._amp_envelope.is_finished

        out = np.zeros(frames)
        out[:sounding] = read_interpolated(self._data, positions[:sounding], self._end_frame - 1)
        out *= amp_env * self.amplitude * float(self.p("volume"))
        return np.stack([out, out], axis=1).astype(np.float32)

    def _looped_positions(self, count: int) -> np.ndarray:
        """Return `count` positions from the playhead on, going around the loop.

        One at a time on purpose: wrapping a whole block at once rounds differently, which
        in a short loop can pick another sample.
        """
        span = self._end_frame - self._start_frame
        position = self._playhead
        positions = []
        for _ in range(count):
            if position >= self._end_frame:
                position = self._start_frame + (position - self._start_frame) % span
            positions.append(position)
            position += self._inc
        return np.array(positions)
