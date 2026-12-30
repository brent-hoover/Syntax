"""Every voice renders in blocks what its sample-by-sample version in scalar_voices.py defines."""

import copy
import itertools
import math
from collections.abc import Callable, Iterator

import numpy as np
import pytest

from audio.synths.drum import DEFAULT_808_KIT, DrumVoice
from audio.synths.drum.engines import ENGINE_REGISTRY, DrumEngine
from audio.synths.drum.engines.sample import SampleEngine
from audio.synths.fm import FMVoice
from audio.synths.pluck import PluckVoice
from audio.synths.sampler import SamplerVoice
from audio.synths.sine import SineVoice
from audio.synths.slicer import SlicerVoice
from audio.synths.subtr import SubtractiveVoice
from audio.synths.wavetable import WavetableVoice
from audio.voice import Voice
from core.constants import DRUM_MAP
from tests import scalar_voices as scalar

# -120 dB relative to full scale: about 8 float32 rounding steps at full level, and 30 times
# below the smallest step of 16-bit audio. Rounding order differs; nothing audible may.
TOLERANCE = 1e-6

# Uneven on purpose, so block edges, releases and endings fall at many different offsets
BLOCK_SIZES = [256, 37, 1, 256, 512, 100, 255, 2, 257]
MAX_BLOCKS = 200
SAMPLE_FILE = "block-rendering-test.wav"

FAST_ENVELOPE = {"attack": 0.004, "decay": 0.006, "release": 0.01}


@pytest.fixture(autouse=True)
def loaded_sample(monkeypatch):
    """Put a sample in every sample cache, as if it had been loaded from a file."""
    time = np.arange(6000)
    samples = (np.sin(time * 0.05) * np.linspace(1.0, 0.2, len(time))).astype(np.float32)
    for sample_player in (SamplerVoice, SlicerVoice, SampleEngine):
        monkeypatch.setitem(sample_player._cache, SAMPLE_FILE, samples)


def take_block(reference: Iterator, frames: int) -> tuple[np.ndarray, bool]:
    """Pull a block from a reference, zero-padded. True if the sound ended inside it."""
    samples = list(itertools.islice(reference, frames))
    has_ended = len(samples) < frames
    if not samples:
        return np.zeros(frames), has_ended
    block = np.array(samples)
    padding = [(0, frames - len(block))] + [(0, 0)] * (block.ndim - 1)
    return np.pad(block, padding), has_ended


VOICE_CASES: list[tuple[type[Voice], Callable, int, dict]] = [
    (SineVoice, scalar.scalar_sine, 69, {}),
    (SineVoice, scalar.scalar_sine, 100, {**FAST_ENVELOPE, "sustain": 0.3, "volume": 0.5}),
    (SubtractiveVoice, scalar.scalar_subtractive, 45, {}),
    # At 45 and 69 the wave jumps exactly on some samples
    (SubtractiveVoice, scalar.scalar_subtractive, 45, {"wave": "square"}),
    (SubtractiveVoice, scalar.scalar_subtractive, 69, {}),
    (SubtractiveVoice, scalar.scalar_subtractive, 69, {"wave": "square"}),
    (SubtractiveVoice, scalar.scalar_subtractive, 60, {**FAST_ENVELOPE, "wave": "square"}),
    (SubtractiveVoice, scalar.scalar_subtractive, 72, {"wave": "tri", "env_amt": 0.0}),
    (
        SubtractiveVoice,
        scalar.scalar_subtractive,
        33,
        {**FAST_ENVELOPE, "wave": "sine", "f_attack": 0.003, "f_decay": 0.005, "cutoff": 60.0},
    ),
    (
        SubtractiveVoice,
        scalar.scalar_subtractive,
        57,
        {"cutoff": 15000.0, "env_amt": 1.0, "resonance": 0.99, "detune": 13.0},
    ),
    (FMVoice, scalar.scalar_fm, 60, {}),
    (FMVoice, scalar.scalar_fm, 48, {**FAST_ENVELOPE, "feedback": 0.8, "ratio": 3.5}),
    (FMVoice, scalar.scalar_fm, 84, {"mod_index": 15.0, "mod_release": 0.002, "mod_decay": 0.01}),
    (WavetableVoice, scalar.scalar_wavetable, 60, {}),
    (WavetableVoice, scalar.scalar_wavetable, 40, {"position": 0.4, "sweep": 0.9, "detune": 20.0}),
    (
        WavetableVoice,
        scalar.scalar_wavetable,
        90,
        {**FAST_ENVELOPE, "position": 0.8, "sweep": -1.0, "sweep_time": 0.01},
    ),
    (PluckVoice, scalar.scalar_pluck, 50, {}),
    (PluckVoice, scalar.scalar_pluck, 69, {"body": 0.3, "stretch": 1.07, "damping": 0.0}),
    (PluckVoice, scalar.scalar_pluck, 108, {"damping": 0.01, "brightness": 0.2}),
    (SamplerVoice, scalar.scalar_sampler, 60, {}),
    (SamplerVoice, scalar.scalar_sampler, 67, {"start": 0.2, "end": 0.7, "pitch": -3.0}),
    (SamplerVoice, scalar.scalar_sampler, 65, {"loop": "on", "start": 0.5, "end": 0.55}),
    (SamplerVoice, scalar.scalar_sampler, 60, {"loop": "on", "start": 0.5, "end": 0.2}),
    # Three samples long at a fractional speed: a rounding error picks another sample
    (
        SamplerVoice,
        scalar.scalar_sampler,
        60,
        {"loop": "on", "end": 0.0005, "pitch": 12 * math.log2(1.2)},
    ),
    (SlicerVoice, scalar.scalar_slicer, 35, {}),
    (SlicerVoice, scalar.scalar_slicer, 40, {"slices": 4.0}),
    (SlicerVoice, scalar.scalar_slicer, 36, {}),
    (SlicerVoice, scalar.scalar_slicer, 38, {"slices": 4.0, "pitch": 5.0}),
    (SlicerVoice, scalar.scalar_slicer, 37, {"slices": 4.0, "pitch": -7.0, "reverse": "on"}),
]


# 0: released before it sounds. None: never released, for voices that end by themselves.
@pytest.mark.parametrize("blocks_before_release", [0, 1, 4, 12, None])
@pytest.mark.parametrize(("voice_class", "scalar_voice", "note", "patch"), VOICE_CASES)
def test_voice_matches_its_scalar_version(
    voice_class, scalar_voice, note, patch, blocks_before_release
):
    if voice_class is PluckVoice and blocks_before_release is None:
        pytest.skip("a held pluck ends by block: see test_held_pluck_ends_once_it_is_quiet")
    if voice_class in (SamplerVoice, SlicerVoice):
        patch = {**patch, "file": SAMPLE_FILE}
    voice = voice_class(note, 100, patch)
    reference = scalar_voice(voice)

    for block_index, frames in enumerate(
        itertools.islice(itertools.cycle(BLOCK_SIZES), MAX_BLOCKS)
    ):
        if block_index == blocks_before_release:
            voice.release()
            # The scalar version follows this flag, so it cannot notice a missing release
            assert voice._released or voice.is_done
        expected, has_ended = take_block(reference, frames)
        rendered = voice.render(frames)

        assert rendered.shape == (frames, 2)
        assert rendered.dtype == np.float32
        if expected.ndim == 1:  # the sound had already ended
            expected = np.zeros((frames, 2))
        np.testing.assert_allclose(rendered, expected, rtol=0, atol=TOLERANCE)
        assert voice.is_done == has_ended
        if has_ended:
            return
    assert blocks_before_release is None, "a released voice never ended"


def test_held_pluck_ends_once_it_is_quiet():
    voice = PluckVoice(108, 100, {"damping": 0.01, "brightness": 0.2})
    reference = scalar.scalar_pluck(voice)

    for block_count in range(1, MAX_BLOCKS):
        expected, _ = take_block(reference, 256)
        np.testing.assert_allclose(voice.render(256), expected, rtol=0, atol=TOLERANCE)
        has_rung = block_count * 256 > voice.SAMPLE_RATE * 0.1
        is_quiet = np.abs(expected).max() < 0.0001
        assert voice.is_done == (has_rung and is_quiet)
        if voice.is_done:
            return
    pytest.fail("the held pluck never ended")


@pytest.mark.parametrize(
    "voice_class",
    [SineVoice, SubtractiveVoice, FMVoice, WavetableVoice, PluckVoice, SamplerVoice, SlicerVoice],
)
def test_empty_block_leaves_the_sound_unchanged(voice_class):
    voice = voice_class(36, 100, {"file": SAMPLE_FILE})
    voice.render(100)
    untouched = copy.deepcopy(voice)

    assert voice.render(0).shape == (0, 2)
    voice.release()
    untouched.release()
    assert voice.render(0).shape == (0, 2)
    assert not voice.is_done
    np.testing.assert_array_equal(voice.render(100), untouched.render(100))


# `set` rejects NaN, but a saved session is not checked, so it can reach the audio callback
@pytest.mark.parametrize(
    ("voice_class", "param"),
    [
        (SubtractiveVoice, "cutoff"),
        (SubtractiveVoice, "env_amt"),
        (WavetableVoice, "position"),
        (WavetableVoice, "sweep"),
        (WavetableVoice, "detune"),
    ],
)
def test_clamped_param_set_to_nan_stays_out_of_the_mix(voice_class, param):
    voice = voice_class(60, 100, {param: math.nan})

    assert np.isfinite(voice.render(256)).all()
    voice.release()
    assert np.isfinite(voice.render(256)).all()


def test_release_keeps_the_cutoff_limit():
    # A preset file can hold a cutoff above the limit of 20 kHz
    above_limit = SubtractiveVoice(80, 100, {"cutoff": 22000.0, "env_amt": 0.0})
    at_limit = SubtractiveVoice(80, 100, {"cutoff": 20000.0, "env_amt": 0.0})
    for voice in (above_limit, at_limit):
        voice.render(256)
        voice.release()

    np.testing.assert_array_equal(above_limit.render(256), at_limit.render(256))


SCALAR_ENGINES = {
    "pitch_sweep": scalar.scalar_pitch_sweep,
    "tone_noise": scalar.scalar_tone_noise,
    "metallic": scalar.scalar_metallic,
    "noise_burst": scalar.scalar_noise_burst,
    "dual_osc": scalar.scalar_dual_osc,
    "ping": scalar.scalar_ping,
    "sample": scalar.scalar_drum_sample,
}

ENGINE_CASES = [(sound, {}) for sound in DEFAULT_808_KIT] + [
    ("kick", {"pitch": 3.7, "decay": 0.02, "sweep_time": 0.005, "click": 0.0}),
    ("snare", {"pitch": -5.0, "noise_mix": 0.1}),
    ("hihat", {"pitch": 2.3, "num_oscs": 3.0, "bp_freq": 3000.0, "bp_q": 4.0}),
    ("clap", {"bursts": 2.0, "burst_gap": 0.001, "decay": 0.01}),
    ("cowbell", {"pitch": -4.1, "mix": 0.8}),
    ("rimshot", {"click_mix": 0.0}),
    ("clap", {"engine": "sample", "file": SAMPLE_FILE, "pitch": 24.0}),
    ("rimshot", {"engine": "sample", "file": SAMPLE_FILE, "pitch": 27.3}),
    # `kit` can switch a slot to an engine whose own params the slot does not have
    *[
        ("kick", {"engine": name})
        for name in ("tone_noise", "metallic", "noise_burst", "dual_osc", "ping")
    ],
    ("snare", {"engine": "pitch_sweep"}),
]


@pytest.mark.parametrize(("sound", "changes"), ENGINE_CASES)
def test_drum_engine_matches_its_scalar_version(sound, changes):
    assert_engine_matches_its_scalar_version({**DEFAULT_808_KIT[sound], **changes}, DRUM_MAP[sound])


@pytest.mark.parametrize("engine_name", [name for name in SCALAR_ENGINES if name != "sample"])
def test_drum_engine_without_params_matches_its_scalar_version(engine_name):
    assert_engine_matches_its_scalar_version({"engine": engine_name}, 45)


def assert_engine_matches_its_scalar_version(slot, note):
    engine_name = slot["engine"]
    engine: DrumEngine = ENGINE_REGISTRY[engine_name](note, 100, slot)
    reference = SCALAR_ENGINES[engine_name](engine)

    for frames in itertools.cycle(BLOCK_SIZES):
        # Both draw from numpy's global generator, so give each the same numbers
        noise_state = np.random.get_state()
        expected, has_ended = take_block(reference, frames)
        np.random.set_state(noise_state)
        rendered = engine.render(frames)

        assert rendered.shape == (frames,)
        assert rendered.dtype == np.float32
        np.testing.assert_allclose(rendered, expected, rtol=0, atol=TOLERANCE)
        assert engine.is_done == has_ended
        if has_ended:
            return


DRUM_VOICE_CASES = [
    ("kick", DEFAULT_808_KIT["kick"]),
    (
        "kick",
        {
            **DEFAULT_808_KIT["kick"],
            "attack": 0.0,
            "cutoff": 300.0,
            "resonance": 0.9,
            "pan": -1.0,
        },
    ),
    ("snare", {**DEFAULT_808_KIT["snare"], "attack": 0.02, "cutoff": 4000.0, "resonance": 0.5}),
    ("snare", {**DEFAULT_808_KIT["snare"], "pan": 0.4, "volume": 0.6}),
    ("hihat", {**DEFAULT_808_KIT["hihat"], "attack": 0.5, "cutoff": 8000.0, "volume": 0.3}),
    ("clap", {"engine": "sample", "file": SAMPLE_FILE, "cutoff": 222.0, "resonance": 0.82}),
    # A preset may leave out any param
    ("rimshot", {"engine": "ping"}),
]


@pytest.mark.parametrize(("sound", "slot"), DRUM_VOICE_CASES)
def test_drum_voice_matches_its_scalar_version(sound, slot):
    voice = DrumVoice(DRUM_MAP[sound], 100, {sound: slot, "volume": 0.7})
    engine = ENGINE_REGISTRY[slot["engine"]](DRUM_MAP[sound], 100, slot)
    np.random.seed(1)
    engine_samples = SCALAR_ENGINES[slot["engine"]](engine)
    expected = np.array(list(scalar.scalar_drum_voice(voice, slot, engine_samples)))

    np.random.seed(1)
    rendered = render_to_end(voice, BLOCK_SIZES)

    assert len(expected) <= len(rendered) < len(expected) + max(BLOCK_SIZES)
    silence = np.zeros((len(rendered) - len(expected), 2))
    np.testing.assert_allclose(
        rendered, np.concatenate([expected, silence]), rtol=0, atol=TOLERANCE
    )


# A note can start in the middle of an audio block, so a voice may get any block length
SPLIT_CASES = [
    # At 69 the jumps of the wave fall exactly on samples, where rounding picks the side
    *[(SubtractiveVoice, note, {"wave": wave}) for note in (45, 69) for wave in ("saw", "square")],
    (SubtractiveVoice, 57, {"wave": "tri", "resonance": 0.9}),
    (SineVoice, 69, {}),
    (FMVoice, 60, {"feedback": 0.8}),
    (WavetableVoice, 60, {"detune": 20.0, "sweep": 0.5}),
    # The first rings through, the second falls silent and ends while it is held
    (PluckVoice, 50, {"body": 0.3}),
    (PluckVoice, 108, {"damping": 0.05}),
    (SamplerVoice, 67, {"file": SAMPLE_FILE}),
    (SamplerVoice, 67, {"file": SAMPLE_FILE, "loop": "on", "start": 0.5, "end": 0.55}),
    (SlicerVoice, 37, {"file": SAMPLE_FILE, "slices": 4.0, "pitch": 5.0}),
    (SlicerVoice, 37, {"file": SAMPLE_FILE, "slices": 4.0, "pitch": -7.0, "reverse": "on"}),
    *[
        (DrumVoice, DRUM_MAP[sound], {sound: {**slot, "cutoff": 900.0, "resonance": 0.8}})
        for sound, slot in DEFAULT_808_KIT.items()
    ],
]
SAMPLES_BEFORE_RELEASE = 256 * 40


@pytest.mark.parametrize("block_sizes", [[1], [3, 253], [100, 156], [512], BLOCK_SIZES])
@pytest.mark.parametrize(("voice_class", "note", "patch"), SPLIT_CASES)
def test_sound_does_not_depend_on_block_sizes(voice_class, note, patch, block_sizes):
    np.random.seed(1)
    voice = voice_class(note, 100, patch)
    same_voice = copy.deepcopy(voice)

    np.random.seed(2)
    in_even_blocks = render_to_end(voice, [256])
    np.random.seed(2)
    in_split_blocks = render_to_end(same_voice, block_sizes)

    length = max(len(in_even_blocks), len(in_split_blocks))
    np.testing.assert_allclose(
        padded(in_split_blocks, length), padded(in_even_blocks, length), rtol=0, atol=TOLERANCE
    )


@pytest.mark.parametrize("block_sizes", [[1], [100], [256], [1536]])
def test_pluck_stops_at_the_first_grid_point_after_its_longest_time(block_sizes):
    voice = PluckVoice(50, 100, {})
    voice._max_samples = 1000
    reference = scalar.scalar_pluck(voice)
    expected, _ = take_block(reference, 1024)

    rendered = render_to_end(voice, block_sizes)

    np.testing.assert_allclose(rendered[:1024], expected, rtol=0, atol=TOLERANCE)
    assert np.abs(expected[-10:]).max() > 0.001, "it should still ring when it is stopped"
    assert not rendered[1024:].any()


def render_to_end(voice: Voice, block_sizes: list[int]) -> np.ndarray:
    """Render until the voice ends, releasing it after SAMPLES_BEFORE_RELEASE samples."""
    blocks = []
    rendered_samples = 0
    for block_size in itertools.cycle(block_sizes):
        if voice.is_done:
            return np.concatenate(blocks)
        assert rendered_samples < 20 * SAMPLES_BEFORE_RELEASE, "the voice never ended"
        until_release = SAMPLES_BEFORE_RELEASE - rendered_samples
        if until_release == 0:
            voice.release()
        frames = min(block_size, until_release) if until_release > 0 else block_size
        blocks.append(voice.render(frames))
        rendered_samples += frames
    raise AssertionError("cycle() does not end")


def padded(block: np.ndarray, length: int) -> np.ndarray:
    return np.pad(block, [(0, length - len(block)), (0, 0)])
