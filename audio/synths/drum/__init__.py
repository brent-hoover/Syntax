"""Drum kit voice — 808-style synthesis + sample playback.

DrumVoice receives the full kit as its patch dict. Each key is a drum
sound name, mapping to a sub-dict of params including an "engine" field.
On note-on, it reverse-maps the MIDI note to find the matching sound,
instantiates the appropriate engine, and wraps it with the shared
signal chain (envelope, filter, pan, volume).
"""

from __future__ import annotations

import logging
import math
from typing import Any

import numpy as np

from audio.params import Param
from audio.synths.drum.engines import ENGINE_REGISTRY, DrumEngine
from audio.voice import Voice
from core.constants import DRUM_MAP

logger = logging.getLogger(__name__)


def _slot(engine: str, **kwargs: float | str) -> dict:
    """Helper to build a kit slot dict with shared defaults."""
    defaults: dict[str, float | str] = {
        "engine": engine,
        "file": "",
        "pitch": 0.0,
        "volume": 1.0,
        "pan": 0.0,
        "attack": 0.001,
        "decay": 0.3,
        "cutoff": 20000.0,
        "resonance": 0.0,
    }
    defaults.update(kwargs)
    return defaults


# Every param a kit slot can hold. Shared ranges come from the drum synth design spec;
# engine ranges keep each engine's math finite (e.g. hp_freq 0 divides by zero).
KIT_PARAMS: dict[str, Param] = {
    # Shared by every engine
    "engine": Param(default="pitch_sweep", choices=list(ENGINE_REGISTRY)),
    "file": Param(default=""),
    "pitch": Param(default=0.0, min=-24.0, max=24.0, unit="semitones"),
    "volume": Param(default=1.0, min=0.0, max=1.0),
    "pan": Param(default=0.0, min=-1.0, max=1.0),
    "attack": Param(default=0.001, min=0.0, max=1.0, unit="s"),
    "decay": Param(default=0.3, min=0.01, max=5.0, unit="s"),
    "cutoff": Param(default=20000.0, min=20.0, max=20000.0, unit="Hz"),
    "resonance": Param(default=0.0, min=0.0, max=0.99),
    # PitchSweep (a negative range sweeps up)
    "sweep_range": Param(default=105.0, min=-20000.0, max=20000.0, unit="Hz"),
    "sweep_time": Param(default=0.08, min=0.0, max=5.0, unit="s"),
    "click": Param(default=0.5, min=0.0, max=1.0),
    # ToneNoise
    "noise_mix": Param(default=0.6, min=0.0, max=1.0),
    "tone_freq": Param(default=180.0, min=20.0, max=20000.0, unit="Hz"),
    "noise_cutoff": Param(default=5000.0, min=20.0, max=20000.0, unit="Hz"),
    # Metallic
    "num_oscs": Param(default=6.0, min=1.0, max=6.0),
    "freq_base": Param(default=400.0, min=20.0, max=20000.0, unit="Hz"),
    "freq_spread": Param(default=1.5, min=0.1, max=10.0),
    "bp_freq": Param(default=10000.0, min=20.0, max=20000.0, unit="Hz"),
    "bp_q": Param(default=1.0, min=0.1, max=20.0),
    # NoiseBurst
    "bursts": Param(default=3.0, min=1.0, max=16.0),
    "burst_gap": Param(default=0.02, min=0.0, max=1.0, unit="s"),
    "hp_freq": Param(default=1000.0, min=20.0, max=20000.0, unit="Hz"),
    # DualOsc
    "freq1": Param(default=560.0, min=20.0, max=20000.0, unit="Hz"),
    "freq2": Param(default=845.0, min=20.0, max=20000.0, unit="Hz"),
    "mix": Param(default=0.5, min=0.0, max=1.0),
    # Ping
    "click_mix": Param(default=0.3, min=0.0, max=1.0),
}


DEFAULT_808_KIT: dict[str, dict] = {
    # PitchSweep sounds
    "kick": _slot(
        "pitch_sweep", pitch=-12.0, decay=0.4, sweep_range=105.0, sweep_time=0.08, click=0.5
    ),
    "tom3": _slot(
        "pitch_sweep", pitch=-5.0, decay=0.25, sweep_range=40.0, sweep_time=0.05, click=0.2
    ),
    "tom2": _slot(
        "pitch_sweep", pitch=0.0, decay=0.2, sweep_range=40.0, sweep_time=0.05, click=0.2
    ),
    "tom1": _slot(
        "pitch_sweep", pitch=5.0, decay=0.18, sweep_range=40.0, sweep_time=0.05, click=0.2
    ),
    "loconga": _slot(
        "pitch_sweep", pitch=-3.0, decay=0.2, sweep_range=20.0, sweep_time=0.03, click=0.1
    ),
    "midconga": _slot(
        "pitch_sweep", pitch=2.0, decay=0.15, sweep_range=20.0, sweep_time=0.03, click=0.1
    ),
    "hiconga": _slot(
        "pitch_sweep", pitch=7.0, decay=0.12, sweep_range=20.0, sweep_time=0.03, click=0.1
    ),
    # ToneNoise
    "snare": _slot("tone_noise", decay=0.2, noise_mix=0.6, tone_freq=180.0, noise_cutoff=5000.0),
    # Metallic
    "hihat": _slot(
        "metallic",
        decay=0.08,
        num_oscs=6,
        freq_base=400.0,
        freq_spread=1.5,
        bp_freq=10000.0,
        bp_q=1.0,
    ),
    "ohh": _slot(
        "metallic",
        decay=0.5,
        num_oscs=6,
        freq_base=400.0,
        freq_spread=1.5,
        bp_freq=10000.0,
        bp_q=1.0,
    ),
    "crash": _slot(
        "metallic",
        decay=1.2,
        num_oscs=6,
        freq_base=300.0,
        freq_spread=1.8,
        bp_freq=8000.0,
        bp_q=0.8,
    ),
    # NoiseBurst
    "clap": _slot("noise_burst", decay=0.15, bursts=3, burst_gap=0.02, hp_freq=1000.0),
    "maracas": _slot("noise_burst", decay=0.03, bursts=1, burst_gap=0.0, hp_freq=5000.0),
    # DualOsc
    "cowbell": _slot("dual_osc", decay=0.3, freq1=560.0, freq2=845.0, mix=0.5),
    # Ping
    "rimshot": _slot("ping", pitch=12.0, decay=0.05, click_mix=0.3),
    "claves": _slot("ping", pitch=17.0, decay=0.03, click_mix=0.0),
}


def find_kit_sound(note: int, kit: dict[str, Any]) -> str | None:
    """Return the name of the kit sound that `note` plays, or None.

    Reads DRUM_MAP on every call because 'drummap' and session load edit it in place.
    When several kit sounds share a note, the last one in DRUM_MAP wins.
    """
    kit_sound = None
    # Copied because this runs on the audio thread: a command that adds a name
    # while we iterate the live dict would raise RuntimeError.
    for drum_name, drum_note in DRUM_MAP.copy().items():
        if drum_note == note and isinstance(kit.get(drum_name), dict):
            kit_sound = drum_name
    return kit_sound


class DrumVoice(Voice):
    """Drum kit voice — one instance per note-on.

    The patch dict is the full kit. On construction, the MIDI note is
    reverse-mapped to a drum name, the matching engine is instantiated,
    and the shared signal chain is set up.
    """

    SYNTH_NAME = "drum"

    # Track-level params (master controls)
    PARAMS = {
        "volume": Param(default=1.0, min=0.0, max=1.0, label="Master Volume"),
    }

    def __init__(self, note: int, velocity: int, patch: dict | None = None) -> None:
        # The patch is the whole kit: drum names map to slot dicts, and track-level
        # params (PARAMS keys) sit beside them. Any: mixed values.
        self._kit: dict[str, Any] = patch or {}
        track_params = {k: self._kit[k] for k in self.PARAMS if k in self._kit}
        super().__init__(note, velocity, track_params)

        # Look up which drum sound this note maps to
        drum_name = find_kit_sound(note, self._kit)
        if drum_name is None:
            logger.debug("DrumVoice: no kit slot for MIDI note %d", note)
            self.active = False
            self._engine: DrumEngine | None = None
            return

        slot = self._kit[drum_name]
        engine_name = slot.get("engine", "pitch_sweep")
        engine_cls = ENGINE_REGISTRY.get(engine_name)
        if engine_cls is None:
            logger.warning("DrumVoice: unknown engine '%s'", engine_name)
            self.active = False
            self._engine = None
            return

        # Set engine sample rate
        DrumEngine.SAMPLE_RATE = self.SAMPLE_RATE

        # Instantiate engine with slot params
        self._engine = engine_cls(note, velocity, slot)

        # Shared signal chain params from slot
        self._slot_volume = float(slot.get("volume", 1.0))
        self._slot_pan = float(slot.get("pan", 0.0))

        # Master volume from track-level
        self._master_volume = float(self.p("volume"))

        # Fade-in length; engines shape only the decay
        self._attack_samples = int(float(slot.get("attack", 0.001)) * self.SAMPLE_RATE)

        # Biquad LP filter state
        self._cutoff = float(slot.get("cutoff", 20000.0))
        self._resonance = float(slot.get("resonance", 0.0))
        self._filter_bypass = self._cutoff >= 19999.0
        self._x1 = self._x2 = 0.0
        self._y1 = self._y2 = 0.0

        # Pan gains (equal-power)
        pan = max(-1.0, min(1.0, self._slot_pan))
        angle = (pan + 1.0) * math.pi / 4.0  # 0 to pi/2
        self._gain_l = math.cos(angle)
        self._gain_r = math.sin(angle)

        self._sample_idx = 0

    def release(self) -> None:
        """Drums are one-shots — release is a no-op."""
        self._released = True

    @staticmethod
    def _biquad_lp(cutoff: float, resonance: float, sr: int) -> tuple:
        """Compute biquad low-pass filter coefficients."""
        cutoff = max(20.0, min(float(sr) * 0.499, cutoff))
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

    def render(self, frames: int) -> np.ndarray:
        if not self.active or self._engine is None:
            return np.zeros((frames, 2), dtype=np.float32)

        # Get raw mono from engine
        raw = self._engine.render(frames)
        sr = self.SAMPLE_RATE
        vol = self._slot_volume * self._master_volume

        # Pre-compute filter coefficients if needed
        if not self._filter_bypass:
            b0, b1, b2, a1, a2 = self._biquad_lp(self._cutoff, self._resonance, sr)

        out_l = np.empty(frames, dtype=np.float32)
        out_r = np.empty(frames, dtype=np.float32)

        for i in range(frames):
            sample = raw[i]

            if self._sample_idx < self._attack_samples:
                sample *= self._sample_idx / self._attack_samples
            self._sample_idx += 1

            # Biquad LP filter
            if not self._filter_bypass:
                x0 = sample
                y0 = b0 * x0 + b1 * self._x1 + b2 * self._x2 - a1 * self._y1 - a2 * self._y2
                self._x2, self._x1 = self._x1, x0
                self._y2, self._y1 = self._y1, y0
                sample = y0

            sample *= vol

            # Stereo pan
            out_l[i] = sample * self._gain_l
            out_r[i] = sample * self._gain_r

        # Engine controls its own envelope — mark done when it says so
        if self._engine.is_done:
            self.active = False

        return np.stack([out_l, out_r], axis=1)
