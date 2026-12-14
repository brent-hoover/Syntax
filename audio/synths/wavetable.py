"""Wavetable synthesis voice — crossfade between stored waveforms.

A table of single-cycle waveforms is generated at init time. The
`position` parameter selects where in the table to read, crossfading
between adjacent waveforms. A sweep envelope can animate position over
time for evolving timbres.

Built-in table: sine → triangle → saw → square → pulse25 → harmonics → digital → sine
"""

from __future__ import annotations

import math

import numpy as np

from audio.params import Param
from audio.voice import Voice

# Single-cycle waveform table size (samples per cycle)
TABLE_SIZE = 2048

# Named texture presets for the `texture` semantic param.
TEXTURE_PRESETS: dict[str, dict[str, float]] = {
    "digital": {"position": 0.85, "sweep": 0.15, "sweep_time": 0.5},
    "analog": {"position": 0.35, "sweep": 0.1, "sweep_time": 1.0},
    "vocal": {"position": 0.6, "sweep": 0.3, "sweep_time": 1.5},
    "glassy": {"position": 0.75, "sweep": 0.4, "sweep_time": 2.0},
    "warm": {"position": 0.15, "sweep": 0.05, "sweep_time": 0.8},
    "harsh": {"position": 0.5, "sweep": 0.5, "sweep_time": 0.3},
}


def _build_wavetable() -> np.ndarray:
    """Build the default wavetable: 8 waveforms, each TABLE_SIZE samples.

    Returns shape (8, TABLE_SIZE) float64 array.
    """
    t = np.linspace(0.0, 2.0 * math.pi, TABLE_SIZE, endpoint=False)
    waves = np.empty((8, TABLE_SIZE), dtype=np.float64)

    # 0: Sine
    waves[0] = np.sin(t)

    # 1: Triangle
    norm = t / (2.0 * math.pi)
    waves[1] = 2.0 * np.abs(2.0 * norm - 1.0) - 1.0

    # 2: Saw
    waves[2] = 2.0 * norm - 1.0

    # 3: Square (50% duty)
    waves[3] = np.where(np.sin(t) >= 0.0, 1.0, -1.0)

    # 4: Pulse (25% duty) — narrower, more nasal
    waves[4] = np.where(norm < 0.25, 1.0, -1.0)

    # 5: Additive harmonics (odd harmonics with rolloff — hollow/reedy)
    waves[5] = np.zeros(TABLE_SIZE)
    for h in range(1, 16, 2):
        waves[5] += np.sin(h * t) / h

    # 6: Digital — hard-clipped additive (harsh, bit-crushed feel)
    raw = np.zeros(TABLE_SIZE)
    for h in range(1, 12):
        raw += np.sin(h * t) / (h * 0.7)
    waves[6] = np.clip(raw, -1.0, 1.0)

    # 7: Sine again (for smooth wraparound)
    waves[7] = np.sin(t)

    # Normalize each waveform to peak 1.0
    for i in range(8):
        peak = np.max(np.abs(waves[i]))
        if peak > 0:
            waves[i] /= peak

    return waves


# Module-level wavetable — built once, shared by all instances
_WAVETABLE = _build_wavetable()


class WavetableVoice(Voice):
    """Wavetable synth with position sweep and detune."""

    SYNTH_NAME = "wave"

    PARAMS = {
        "position": Param(
            default=0.0,
            min=0.0,
            max=1.0,
            label="Table Position",
        ),
        "sweep": Param(
            default=0.0,
            min=-1.0,
            max=1.0,
            label="Position Sweep",
        ),
        "sweep_time": Param(
            default=1.0,
            min=0.01,
            max=10.0,
            scale="log",
            unit="s",
            label="Sweep Time",
        ),
        "detune": Param(
            default=0.0,
            min=0.0,
            max=50.0,
            unit="cents",
            label="Detune",
        ),
        # Amp envelope
        "attack": Param(
            default=0.01,
            min=0.001,
            max=10.0,
            scale="log",
            unit="s",
            label="Attack",
        ),
        "decay": Param(
            default=0.3,
            min=0.001,
            max=10.0,
            scale="log",
            unit="s",
            label="Decay",
        ),
        "sustain": Param(default=0.7, min=0.0, max=1.0, label="Sustain"),
        "release": Param(
            default=0.3,
            min=0.001,
            max=10.0,
            scale="log",
            unit="s",
            label="Release",
        ),
        "volume": Param(default=0.7, min=0.0, max=1.0, label="Volume"),
    }

    SEMANTIC_PARAMS: dict[str, dict] = {
        "texture": {
            "choices": list(TEXTURE_PRESETS.keys()),
            "help": "Timbral character preset",
        },
        "movement": {
            "min": 0.0,
            "max": 1.0,
            "help": "Sweep depth (0=static, 1=full sweep)",
        },
        "warmth": {
            "min": 0.0,
            "max": 1.0,
            "help": "Timbral warmth (0=bright/digital, 1=warm/sine)",
        },
    }

    @staticmethod
    def apply_semantic(name: str, raw_val: str, patch: dict) -> tuple[str, list[str]]:
        """Apply a semantic param, returning (description, list of raw params set)."""
        if name == "texture":
            val = raw_val.lower()
            if val not in TEXTURE_PRESETS:
                raise ValueError(f"must be one of: {', '.join(TEXTURE_PRESETS.keys())}")
            preset = TEXTURE_PRESETS[val]
            changed = []
            for k, v in preset.items():
                patch[k] = v
                changed.append(k)
            return f"{val}", changed

        if name == "movement":
            val = float(raw_val)
            if not 0.0 <= val <= 1.0:
                raise ValueError("must be 0.0-1.0")
            patch["sweep"] = val
            return f"{val:.2f} (sweep={val:.2f})", ["sweep"]

        if name == "warmth":
            val = float(raw_val)
            if not 0.0 <= val <= 1.0:
                raise ValueError("must be 0.0-1.0")
            # Invert: warmth 1 = position 0 (sine), warmth 0 = position 0.85 (digital)
            patch["position"] = 0.85 * (1.0 - val)
            return (
                f"{val:.2f} (position={0.85 * (1.0 - val):.2f})",
                ["position"],
            )

        raise ValueError(f"Unknown semantic param '{name}'")

    def __init__(self, note: int, velocity: int, patch: dict | None = None) -> None:
        super().__init__(note, velocity, patch)
        sr = self.SAMPLE_RATE

        freq = self.midi_to_hz(note)
        self._table = _WAVETABLE
        self._num_waves = self._table.shape[0]

        # Oscillator 1
        self._phase = 0.0
        self._phase_inc = freq * TABLE_SIZE / sr

        # Oscillator 2 (detuned) for stereo width
        detune_cents = float(self.p("detune"))
        freq2 = freq * (2.0 ** (detune_cents / 1200.0))
        self._phase2 = 0.0
        self._phase_inc2 = freq2 * TABLE_SIZE / sr

        # Position sweep
        self._base_pos = float(self.p("position"))
        self._sweep = float(self.p("sweep"))
        sweep_time = float(self.p("sweep_time"))
        self._sweep_samples = max(1, int(sweep_time * sr))
        self._sweep_count = 0

        # Amp envelope
        self._attack_s = max(1, int(float(self.p("attack")) * sr))
        self._decay_s = max(1, int(float(self.p("decay")) * sr))
        self._sustain = float(self.p("sustain"))
        self._release_s = max(1, int(float(self.p("release")) * sr))
        self._env_level = 0.0
        self._env_stage = "attack"
        self._env_count = 0
        self._release_level = 0.0

        self._vol = float(self.p("volume"))

    def _next_amp_env(self) -> float:
        stage = self._env_stage
        if stage == "attack":
            self._env_level = self._env_count / self._attack_s
            if self._env_count >= self._attack_s:
                self._env_stage = "decay"
                self._env_count = 0
                return 1.0
        elif stage == "decay":
            t = self._env_count / self._decay_s
            self._env_level = 1.0 - t * (1.0 - self._sustain)
            if self._env_count >= self._decay_s:
                self._env_stage = "sustain"
                self._env_level = self._sustain
        elif stage == "sustain":
            self._env_level = self._sustain
        elif stage == "release":
            t = self._env_count / self._release_s
            self._env_level = self._release_level * (1.0 - t)
            if self._env_count >= self._release_s:
                self._env_level = 0.0
                self.active = False
                return 0.0
        self._env_count += 1
        return self._env_level

    def _read_table(self, phase: float, pos: float) -> float:
        """Read from wavetable with linear interpolation in both dimensions."""
        table = self._table
        num_waves = self._num_waves

        # Clamp position to [0, 1]
        pos = max(0.0, min(1.0, pos))

        # Map position to waveform index (0 to num_waves-1)
        wave_pos = pos * (num_waves - 1)
        wave_idx = int(wave_pos)
        wave_frac = wave_pos - wave_idx
        wave_idx2 = min(wave_idx + 1, num_waves - 1)

        # Phase interpolation within waveform
        phase_mod = phase % TABLE_SIZE
        sample_idx = int(phase_mod)
        sample_frac = phase_mod - sample_idx
        next_idx = (sample_idx + 1) % TABLE_SIZE

        # Bilinear interpolation: wave dimension × sample dimension
        s00 = table[wave_idx, sample_idx]
        s01 = table[wave_idx, next_idx]
        s10 = table[wave_idx2, sample_idx]
        s11 = table[wave_idx2, next_idx]

        # Interpolate along sample axis
        s0 = s00 + sample_frac * (s01 - s00)
        s1 = s10 + sample_frac * (s11 - s10)

        # Interpolate along wave axis
        return s0 + wave_frac * (s1 - s0)

    def release(self) -> None:
        if not self._released:
            self._released = True
            self._release_level = self._env_level
            self._env_stage = "release"
            self._env_count = 0

    def render(self, frames: int) -> np.ndarray:
        out_l = np.empty(frames, dtype=np.float32)
        out_r = np.empty(frames, dtype=np.float32)

        phase = self._phase
        phase2 = self._phase2
        phase_inc = self._phase_inc
        phase_inc2 = self._phase_inc2
        base_pos = self._base_pos
        sweep = self._sweep
        sweep_samples = self._sweep_samples
        sweep_count = self._sweep_count
        vol = self._vol
        amp = self.amplitude
        detune = float(self.p("detune"))

        for i in range(frames):
            env = self._next_amp_env()

            # Compute current position with sweep
            if sweep_count < sweep_samples:
                t = sweep_count / sweep_samples
                # Exponential sweep for more musical feel
                pos = base_pos + sweep * (1.0 - (1.0 - t) * (1.0 - t))
                sweep_count += 1
            else:
                pos = base_pos + sweep

            # Read from wavetable
            sample1 = self._read_table(phase, pos)
            gain = env * amp * vol

            if detune > 0:
                sample2 = self._read_table(phase2, pos)
                out_l[i] = float(sample1 * gain)
                out_r[i] = float(sample2 * gain)
            else:
                out_l[i] = float(sample1 * gain)
                out_r[i] = out_l[i]

            phase += phase_inc
            if phase >= TABLE_SIZE:
                phase -= TABLE_SIZE
            phase2 += phase_inc2
            if phase2 >= TABLE_SIZE:
                phase2 -= TABLE_SIZE

        self._phase = phase
        self._phase2 = phase2
        self._sweep_count = sweep_count

        return np.stack([out_l, out_r], axis=1)
