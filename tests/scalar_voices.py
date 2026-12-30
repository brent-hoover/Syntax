"""Sample-by-sample versions of every voice: the sound the block renderers must reproduce.

Each function yields one sample at a time and returns when the sound has ended. They are
written for clarity, not speed. Change one only when the sound of that voice should change.
"""

import itertools
import math
from collections.abc import Iterator

import numpy as np

from audio.synths.drum import DrumVoice
from audio.synths.drum.engines import DrumEngine
from audio.synths.drum.engines.sample import SampleEngine
from audio.synths.fm import FMVoice
from audio.synths.pluck import PluckVoice
from audio.synths.sampler import SamplerVoice
from audio.synths.sine import SineVoice
from audio.synths.slicer import SlicerVoice
from audio.synths.subtr import SubtractiveVoice
from audio.synths.wavetable import _WAVETABLE, WavetableVoice
from audio.voice import Voice

TWO_PI = 2.0 * math.pi


# ── Building blocks ───────────────────────────────────────────────────────


class ScalarEnvelope:
    """Linear attack, decay, sustain and release. `next()` returns None once released to zero."""

    def __init__(self, voice: Voice, attack="attack", decay="decay", sustain="sustain") -> None:
        self._attack = seconds_to_samples(voice, attack)
        self._decay = seconds_to_samples(voice, decay) if decay else 1
        self._sustain = float(voice.p(sustain)) if sustain else 1.0
        self._release = 1
        self._level = 0.0
        self._count = 0
        self._release_level: float | None = None

    def with_release(self, voice: Voice, release="release") -> "ScalarEnvelope":
        self._release = seconds_to_samples(voice, release)
        return self

    def next(self, is_released: bool) -> float | None:
        if is_released and self._release_level is None:
            self._release_level = self._level
            self._count = 0
        count = self._count
        self._count += 1
        if self._release_level is not None:
            if count >= self._release:
                return None
            self._level = self._release_level * (1.0 - count / self._release)
        elif count <= self._attack:
            self._level = count / self._attack
        else:
            decay_progress = min(1.0, (count - self._attack - 1) / self._decay)
            self._level = 1.0 - decay_progress * (1.0 - self._sustain)
        return self._level


class ScalarBiquad:
    def __init__(self) -> None:
        self._x1 = self._x2 = self._y1 = self._y2 = 0.0

    def next(self, x0, b0, b1, b2, a1, a2) -> float:
        y0 = b0 * x0 + b1 * self._x1 + b2 * self._x2 - a1 * self._y1 - a2 * self._y2
        self._x2, self._x1 = self._x1, x0
        self._y2, self._y1 = self._y1, y0
        return y0


def seconds_to_samples(voice: Voice, param: str) -> int:
    return max(1, int(float(voice.p(param)) * voice.SAMPLE_RATE))


def wrapped(phase: float) -> float:
    return phase - TWO_PI if phase > TWO_PI else phase


def interpolated(samples: np.ndarray, position: float, last_index: int) -> float:
    index = int(position)
    current, following = float(samples[index]), float(samples[min(index + 1, last_index)])
    return current + (position - index) * (following - current)


def lowpass_coefficients(cutoff: float, resonance: float, sample_rate: int) -> tuple:
    w0 = TWO_PI * max(20.0, min(sample_rate * 0.499, cutoff)) / sample_rate
    alpha = math.sin(w0) / (2.0 * (0.5 + resonance * 9.5))
    a0 = 1.0 + alpha
    b1 = (1.0 - math.cos(w0)) / a0
    return b1 / 2.0, b1, b1 / 2.0, -2.0 * math.cos(w0) / a0, (1.0 - alpha) / a0


# ── Voices: yield (left, right) ───────────────────────────────────────────


def scalar_sine(voice: SineVoice) -> Iterator[tuple[float, float]]:
    envelope = ScalarEnvelope(voice).with_release(voice)
    increment = TWO_PI * voice.midi_to_hz(voice.note) / voice.SAMPLE_RATE
    gain = voice.amplitude * float(voice.p("volume"))
    phase = 0.0
    while (level := envelope.next(voice._released)) is not None:
        sample = math.sin(phase) * level * gain
        yield sample, sample
        phase = wrapped(phase + increment)


def scalar_subtractive(voice: SubtractiveVoice) -> Iterator[tuple[float, float]]:
    """The phase is added up every 256 samples, as the voice did when it was written.

    Where the wave jumps exactly on a sample, as with a saw at 69, that rounding decides
    the side.
    """
    amp_envelope = ScalarEnvelope(voice).with_release(voice)
    filter_envelope = ScalarEnvelope(voice, "f_attack", "f_decay", "f_sustain")
    lowpass = ScalarBiquad()
    frequency = voice.midi_to_hz(voice.note) * 2.0 ** (float(voice.p("detune")) / 1200.0)
    gain = voice.amplitude * float(voice.p("volume"))
    increment = TWO_PI * frequency / voice.SAMPLE_RATE
    phase_at_256 = 0.0
    position = 0
    while (level := amp_envelope.next(voice._released)) is not None:
        filter_level = 0.0 if voice._released else filter_envelope.next(False) or 0.0
        cutoff = float(voice.p("cutoff")) * (1.0 + float(voice.p("env_amt")) * filter_level)
        coefficients = lowpass_coefficients(
            max(20.0, min(20000.0, cutoff)), float(voice.p("resonance")), voice.SAMPLE_RATE
        )
        if position == 256:
            phase_at_256 = (phase_at_256 + increment * 256) % TWO_PI
            position = 0
        phase = (phase_at_256 + increment * position) % TWO_PI
        cycle = phase / TWO_PI
        waves = {
            "sine": math.sin(phase),
            "square": square(phase),
            "tri": 2.0 * abs(2.0 * cycle - 1.0) - 1.0,
            "saw": 2.0 * cycle - 1.0,
        }
        sample = lowpass.next(waves[str(voice.p("wave"))], *coefficients) * level * gain
        yield sample, sample
        position += 1


def scalar_fm(voice: FMVoice) -> Iterator[tuple[float, float]]:
    amp_envelope = ScalarEnvelope(voice).with_release(voice)
    mod_envelope = ScalarEnvelope(voice, "mod_attack", "mod_decay", "mod_sustain")
    mod_envelope.with_release(voice, "mod_release")
    carrier_increment = TWO_PI * voice.midi_to_hz(voice.note) / voice.SAMPLE_RATE
    modulator_increment = carrier_increment * float(voice.p("ratio"))
    gain = voice.amplitude * float(voice.p("volume"))
    carrier_phase = modulator_phase = modulator = 0.0
    while (level := amp_envelope.next(voice._released)) is not None:
        depth = float(voice.p("mod_index")) * (mod_envelope.next(voice._released) or 0.0)
        modulator = math.sin(modulator_phase + float(voice.p("feedback")) * modulator)
        sample = math.sin(carrier_phase + modulator * depth) * level * gain
        yield sample, sample
        carrier_phase = wrapped(carrier_phase + carrier_increment)
        modulator_phase = wrapped(modulator_phase + modulator_increment)


def scalar_wavetable(voice: WavetableVoice) -> Iterator[tuple[float, float]]:
    envelope = ScalarEnvelope(voice).with_release(voice)
    waves, table_size = _WAVETABLE.shape
    increment = voice.midi_to_hz(voice.note) * table_size / voice.SAMPLE_RATE
    detune = float(voice.p("detune"))
    detuned_increment = increment * 2.0 ** (detune / 1200.0)
    sweep_samples = seconds_to_samples(voice, "sweep_time")
    gain = voice.amplitude * float(voice.p("volume"))

    def read(phase: float, wave_position: float) -> float:
        wave = int(wave_position)
        index = int(phase)
        rows = _WAVETABLE[[wave, min(wave + 1, waves - 1)]]
        near, far = rows[:, index] + (phase - index) * (
            rows[:, (index + 1) % table_size] - rows[:, index]
        )
        return float(near + (wave_position - wave) * (far - near))

    count = 0
    while (level := envelope.next(voice._released)) is not None:
        remaining = 1.0 - min(1.0, count / sweep_samples)
        table_position = float(voice.p("position")) + float(voice.p("sweep")) * (1.0 - remaining**2)
        wave_position = max(0.0, min(1.0, table_position)) * (waves - 1)
        left = read((count * increment) % table_size, wave_position) * level * gain
        right = read((count * detuned_increment) % table_size, wave_position) * level * gain
        yield left, right if detune > 0 else left
        count += 1


def scalar_pluck(voice: PluckVoice) -> Iterator[tuple[float, float]]:
    """Karplus-Strong. Starts from the voice's own noise burst, so read it before rendering."""
    delay_line = voice._buf.tolist()
    delay = voice.SAMPLE_RATE / voice.midi_to_hz(voice.note) * float(voice.p("stretch"))
    fraction = delay - max(2, round(delay))
    loss = (1.0 - float(voice.p("damping"))) * 0.5
    body = float(voice.p("body"))
    fade_samples = int(0.05 * voice.SAMPLE_RATE)
    body_state, fade, position = 0.0, 1.0, 0
    while True:
        current = delay_line[position]
        following = delay_line[(position + 1) % len(delay_line)]
        delay_line[position] = loss * (current + following)
        sample = current + fraction * (following - current)
        body_state += body * (sample - body_state)
        sample = sample * (1.0 - body * 0.5) + body_state * body * 0.5
        if voice._released:
            fade -= 1.0 / fade_samples
            if fade <= 0.0:
                return
        faded = sample * float(voice.p("volume")) * fade
        yield faded, faded
        position = (position + 1) % len(delay_line)


def scalar_sampler(voice: SamplerVoice) -> Iterator[tuple[float, float]]:
    envelope = ScalarEnvelope(voice, decay="", sustain="").with_release(voice)
    samples = voice._data
    start = int(float(voice.p("start")) * len(samples))
    end = min(len(samples), max(start + 1, int(float(voice.p("end")) * len(samples))))
    increment = 2.0 ** ((voice.note - 60 + float(voice.p("pitch"))) / 12.0)
    gain = voice.amplitude * float(voice.p("volume"))
    position = float(start)
    if end <= start:
        return
    while (level := envelope.next(voice._released)) is not None:
        if position >= end:
            if voice.p("loop") != "on":
                return
            position = start + math.fmod(position - start, end - start)
        sample = interpolated(samples, position, end - 1) * level * gain
        yield sample, sample
        position += increment


def scalar_slicer(voice: SlicerVoice) -> Iterator[tuple[float, float]]:
    envelope = ScalarEnvelope(voice, decay="", sustain="").with_release(voice)
    samples = voice._data
    slice_length = len(samples) / int(float(voice.p("slices")))
    slice_index = voice.note - int(float(voice.p("root_note")))
    if not 0 <= slice_index < int(float(voice.p("slices"))):
        return
    start, end = int(slice_index * slice_length), int((slice_index + 1) * slice_length)
    is_reversed = voice.p("reverse") == "on"
    increment = 2.0 ** (float(voice.p("pitch")) / 12.0) * (-1.0 if is_reversed else 1.0)
    gain = voice.amplitude * float(voice.p("volume"))
    position = float(end - 1 if is_reversed else start)
    while (level := envelope.next(voice._released)) is not None:
        if position < start if is_reversed else position >= end:
            return
        sample = interpolated(samples, position, len(samples) - 1) * level * gain
        yield sample, sample
        position += increment


def scalar_drum_voice(
    voice: DrumVoice, slot: dict, engine_samples: Iterator[float]
) -> Iterator[tuple[float, float]]:
    """The filter rings on after the engine, up to the next multiple of 256 samples."""
    attack_samples = int(slot.get("attack", 0.001) * voice.SAMPLE_RATE)
    is_filtered = slot.get("cutoff", 20000.0) < 19999.0
    coefficients = lowpass_coefficients(
        slot.get("cutoff", 20000.0), slot.get("resonance", 0.0), voice.SAMPLE_RATE
    )
    lowpass = ScalarBiquad()
    angle = (slot.get("pan", 0.0) + 1.0) * math.pi / 4.0
    gain = slot.get("volume", 1.0) * float(voice.p("volume"))
    has_engine_ended = False
    for index in itertools.count():
        if has_engine_ended and index % 256 == 0:
            return
        engine_sample = next(engine_samples, None)
        has_engine_ended = engine_sample is None
        sample = engine_sample or 0.0
        if index < attack_samples:
            sample *= index / attack_samples
        if is_filtered:
            sample = lowpass.next(sample, *coefficients)
        yield sample * gain * math.cos(angle), sample * gain * math.sin(angle)


# ── Drum engines: yield mono ──────────────────────────────────────────────


def drum_decay(engine: DrumEngine, default_decay: float) -> Iterator[tuple[int, float]]:
    """Yield each sample's index and how much of the decay is left, from 1 towards 0."""
    decay_samples = max(1, int(engine.p("decay", default_decay) * engine.SAMPLE_RATE))
    for index in range(decay_samples):
        yield index, 1.0 - index / decay_samples


def white_noise() -> float:
    return np.random.random() * 2.0 - 1.0


def square(phase: float) -> float:
    return 1.0 if math.sin(phase) >= 0.0 else -1.0


def highpass_smoothing(cutoff: float, sample_rate: int) -> float:
    time_constant = 1.0 / (TWO_PI * cutoff)
    return time_constant / (time_constant + 1.0 / sample_rate)


def scalar_dual_osc(engine: DrumEngine) -> Iterator[float]:
    pitch = 2.0 ** (engine.p("pitch") / 12.0)
    increments = [
        TWO_PI * (engine.p(name, default) * pitch) / engine.SAMPLE_RATE
        for name, default in (("freq1", 560.0), ("freq2", 845.0))
    ]
    phases = [0.0, 0.0]
    smoothing = highpass_smoothing(500.0, engine.SAMPLE_RATE)
    mix = engine.p("mix", 0.5)
    previous = filtered = 0.0
    for _, remaining in drum_decay(engine, 0.3):
        mixed = (1.0 - mix) * square(phases[0]) + mix * square(phases[1])
        phases = [
            wrapped(phase + increment) for phase, increment in zip(phases, increments, strict=True)
        ]
        filtered = smoothing * (filtered + mixed - previous)
        previous = mixed
        yield filtered * remaining**1.5 * engine.amplitude


def scalar_metallic(engine: DrumEngine) -> Iterator[float]:
    ratios = [1.0, 1.4471, 1.7409, 1.9307, 2.5377, 2.7619][: int(engine.p("num_oscs", 6))]
    base = engine.p("freq_base", 400.0) * 2.0 ** (engine.p("pitch") / 12.0)
    spread = engine.p("freq_spread", 1.5)
    increments = [TWO_PI * (base * (ratio * spread)) / engine.SAMPLE_RATE for ratio in ratios]
    phases = [0.0] * len(ratios)
    w0 = TWO_PI * min(engine.p("bp_freq", 10000.0), engine.SAMPLE_RATE * 0.499) / engine.SAMPLE_RATE
    alpha = math.sin(w0) / (2.0 * max(0.1, engine.p("bp_q", 1.0)))
    a0 = 1.0 + alpha
    bandpass = ScalarBiquad()
    for _, remaining in drum_decay(engine, 0.08):
        mixed = sum(square(phase) for phase in phases)
        phases = [
            wrapped(phase + increment) for phase, increment in zip(phases, increments, strict=True)
        ]
        filtered = bandpass.next(
            mixed, alpha / a0, 0.0, -alpha / a0, -2.0 * math.cos(w0) / a0, (1.0 - alpha) / a0
        )
        yield filtered * remaining**1.5 * engine.amplitude


def scalar_noise_burst(engine: DrumEngine) -> Iterator[float]:
    burst_samples = int(0.008 * engine.SAMPLE_RATE)
    period = burst_samples + int(engine.p("burst_gap", 0.02) * engine.SAMPLE_RATE)
    smoothing = highpass_smoothing(engine.p("hp_freq", 1000.0), engine.SAMPLE_RATE)
    previous = filtered = 0.0
    for index, remaining in drum_decay(engine, 0.15):
        is_burst = index // period < int(engine.p("bursts", 3)) and index % period < burst_samples
        noise = white_noise() * (1.0 if is_burst else 0.0)
        filtered = smoothing * (filtered + noise - previous)
        previous = noise
        yield filtered * remaining**2 * engine.amplitude


def scalar_tone_noise(engine: DrumEngine) -> Iterator[float]:
    frequency = engine.p("tone_freq", 180.0) * 2.0 ** (engine.p("pitch") / 12.0)
    smoothing = 1.0 - highpass_smoothing(engine.p("noise_cutoff", 5000.0), engine.SAMPLE_RATE)
    mix = engine.p("noise_mix", 0.6)
    noise = 0.0
    for index, remaining in drum_decay(engine, 0.2):
        tone = math.sin(TWO_PI * frequency * index / engine.SAMPLE_RATE) * remaining**2
        noise += smoothing * (white_noise() - noise)
        yield ((1.0 - mix) * tone + mix * noise * remaining**1.5) * engine.amplitude


def scalar_ping(engine: DrumEngine) -> Iterator[float]:
    frequency = 440.0 * 2.0 ** ((engine.note + engine.p("pitch") - 69) / 12.0)
    click_samples = int(0.002 * engine.SAMPLE_RATE)
    click = engine.p("click_mix", 0.3)
    for index, remaining in drum_decay(engine, 0.05):
        sample = math.sin(TWO_PI * frequency * index / engine.SAMPLE_RATE) * remaining**3
        if index < click_samples and click > 0:
            sample += white_noise() * (1.0 - index / click_samples) * click
        yield sample * engine.amplitude


def scalar_pitch_sweep(engine: DrumEngine) -> Iterator[float]:
    base = 440.0 * 2.0 ** ((engine.note + engine.p("pitch") - 69) / 12.0)
    sweep_samples = max(1, int(engine.p("sweep_time", 0.08) * engine.SAMPLE_RATE))
    click_samples = int(0.003 * engine.SAMPLE_RATE)
    click = engine.p("click", 0.5)
    phase = 0.0
    for index, remaining in drum_decay(engine, 0.3):
        sweep_left = 1.0 - min(1.0, index / sweep_samples)
        frequency = base + engine.p("sweep_range", 105.0) * sweep_left**2
        phase = wrapped(phase + TWO_PI * frequency / engine.SAMPLE_RATE)
        sample = math.sin(phase) * remaining**2
        if index < click_samples and click > 0:
            sample += white_noise() * (1.0 - index / click_samples) * click
        yield sample * engine.amplitude


def scalar_drum_sample(engine: DrumEngine) -> Iterator[float]:
    assert isinstance(engine, SampleEngine)
    samples = engine._data
    increment = 2.0 ** ((engine.note - 60 + engine.p("pitch")) / 12.0)
    position = 0.0
    while position < len(samples) - 1:
        yield interpolated(samples, position, len(samples) - 1) * engine.amplitude
        position += increment
