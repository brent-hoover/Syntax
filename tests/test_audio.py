"""Tests for audio engine, voices, and synth dispatcher."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from audio.engine import BLOCK_SIZE, HIT_DELAY_SECONDS, MAX_VOICES, SAMPLE_RATE, AudioEngine
from audio.synths.drum import DrumVoice
from audio.synths.sampler import SamplerVoice
from audio.synths.sine import SineVoice
from audio.synths.subtr import SubtractiveVoice
from audio.voice import Voice
from core.pattern import Pattern
from core.tracks import Track
from tests.fake_midi_output import FakeMidiOutput

# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _set_sample_rate():
    """Ensure Voice.SAMPLE_RATE is set for all tests."""
    Voice.SAMPLE_RATE = 48000
    yield


@pytest.fixture()
def sine():
    return SineVoice(note=60, velocity=100)


@pytest.fixture()
def subtr():
    return SubtractiveVoice(note=60, velocity=100)


@pytest.fixture()
def sequencer():
    """A minimal Sequencer with a fake MIDI output for synth dispatcher tests."""
    from core.interface import CommandInterface

    ci = CommandInterface(FakeMidiOutput())
    return ci


def start_engine_without_device() -> AudioEngine:
    """A started engine whose stream is faked, so tests drive the callback themselves."""
    with patch("sounddevice.OutputStream"):
        engine = AudioEngine()
        engine.start()
    return engine


def finish_building(engine: AudioEngine) -> None:
    """Let every voice builder finish its queued notes."""
    for builder in engine._voice_builders.values():
        builder._note_events.put(None)
        builder._thread.join(timeout=2.0)
    engine._voice_builders.clear()


def render_pending_notes(engine: AudioEngine) -> None:
    """Let every voice builder finish its queued notes, then run one callback."""
    finish_building(engine)
    engine._callback(np.zeros((256, 2), dtype=np.float32), 256, None, None)


# ── Voice base class ──────────────────────────────────────────────────────────


class TestVoiceBase:
    def test_patch_defaults(self):
        """Voice with no patch uses PARAMS defaults."""
        v = SineVoice(note=60, velocity=100)
        assert v.p("attack") == SineVoice.PARAMS["attack"].default

    def test_patch_override(self):
        """Voice with patch overrides specific params."""
        v = SineVoice(note=60, velocity=100, patch={"attack": 0.5})
        assert v.p("attack") == pytest.approx(0.5)
        # Other params remain at default
        assert v.p("release") == SineVoice.PARAMS["release"].default

    def test_amplitude_from_velocity(self):
        v = SineVoice(note=60, velocity=64)
        assert v.amplitude == pytest.approx(64 / 127.0)

    def test_midi_to_hz_a4(self):
        assert Voice.midi_to_hz(69) == pytest.approx(440.0)

    def test_midi_to_hz_c4(self):
        assert Voice.midi_to_hz(60) == pytest.approx(261.63, rel=1e-3)

    def test_is_done_initially_false(self, sine):
        assert not sine.is_done

    def test_release_sets_flag(self, sine):
        sine.release()
        assert sine._released

    def test_double_release_safe(self, sine):
        """Calling release() twice should not raise or corrupt state."""
        sine.release()
        sine.release()
        assert sine._released


# ── SineVoice ─────────────────────────────────────────────────────────────────


class TestSineVoice:
    def test_renders_correct_shape(self, sine):
        buf = sine.render(256)
        assert buf.shape == (256, 2)
        assert buf.dtype == np.float32

    def test_renders_nonzero(self, sine):
        buf = sine.render(256)
        assert np.any(buf != 0.0)

    def test_stereo_channels_equal(self, sine):
        buf = sine.render(256)
        np.testing.assert_array_equal(buf[:, 0], buf[:, 1])

    def test_goes_silent_after_release(self, sine):
        """After release + enough render calls, voice.is_done == True."""
        sine.release()
        max_blocks = int(float(sine.p("release")) * Voice.SAMPLE_RATE / 256) + 20
        for _ in range(max_blocks):
            sine.render(256)
            if sine.is_done:
                break
        assert sine.is_done, "Voice should be done after release expired"

    def test_attack_applied(self):
        """With a long attack, the very first sample should be near zero."""
        v = SineVoice(note=60, velocity=127, patch={"attack": 1.0})
        buf = v.render(256)
        assert abs(buf[0, 0]) < 0.01

    def test_sustain_level(self):
        """After attack+decay, output magnitude should reflect sustain."""
        sr = Voice.SAMPLE_RATE
        v = SineVoice(
            note=60,
            velocity=127,
            patch={"attack": 0.001, "decay": 0.001, "sustain": 0.5, "release": 10.0},
        )
        # Render enough to clear attack+decay
        v.render(sr // 10)
        buf = v.render(256)
        peak = np.max(np.abs(buf))
        # Should be around sustain (0.5) × amplitude (1.0), not full 1.0
        assert peak < 0.7


# ── SubtractiveVoice ──────────────────────────────────────────────────────────


class TestSubtractiveVoice:
    def test_renders_correct_shape(self, subtr):
        buf = subtr.render(256)
        assert buf.shape == (256, 2)
        assert buf.dtype == np.float32

    def test_renders_nonzero(self, subtr):
        buf = subtr.render(256)
        assert np.any(buf != 0.0)

    def test_goes_silent_after_release(self, subtr):
        subtr.release()
        max_blocks = int(float(subtr.p("release")) * Voice.SAMPLE_RATE / 256) + 20
        for _ in range(max_blocks):
            subtr.render(256)
            if subtr.is_done:
                break
        assert subtr.is_done, "Voice should be done after release expired"

    def test_waveforms_differ(self):
        """Different waveform settings should produce different audio."""
        common = {"cutoff": 20000.0, "env_amt": 0.0}
        saw = SubtractiveVoice(note=60, velocity=100, patch={"wave": "saw", **common})
        sq = SubtractiveVoice(note=60, velocity=100, patch={"wave": "square", **common})
        tri = SubtractiveVoice(note=60, velocity=100, patch={"wave": "tri", **common})
        sine = SubtractiveVoice(note=60, velocity=100, patch={"wave": "sine", **common})
        frames = 1024
        buffers = [v.render(frames)[:, 0] for v in (saw, sq, tri, sine)]
        # Each pair should differ
        for i in range(len(buffers)):
            for j in range(i + 1, len(buffers)):
                assert not np.allclose(buffers[i], buffers[j]), (
                    f"Waveforms at index {i} and {j} are identical"
                )

    def test_low_cutoff_reduces_amplitude(self):
        """Very low cutoff should attenuate output compared to full-open."""
        open_v = SubtractiveVoice(note=60, velocity=127, patch={"cutoff": 20000.0, "env_amt": 0.0})
        closed_v = SubtractiveVoice(note=60, velocity=127, patch={"cutoff": 80.0, "env_amt": 0.0})
        frames = 2048
        open_rms = np.sqrt(np.mean(open_v.render(frames) ** 2))
        closed_rms = np.sqrt(np.mean(closed_v.render(frames) ** 2))
        assert open_rms > closed_rms

    def test_detune_shifts_frequency(self):
        """Detune param should produce a different waveform than zero detune."""
        v0 = SubtractiveVoice(note=60, velocity=100, patch={"detune": 0.0, "cutoff": 20000.0})
        v1 = SubtractiveVoice(note=60, velocity=100, patch={"detune": 50.0, "cutoff": 20000.0})
        frames = 512
        assert not np.allclose(v0.render(frames), v1.render(frames))

    def test_biquad_coeffs_stability(self):
        """Biquad coeffs should not blow up at edge cutoffs."""
        for cutoff in (20.0, 1000.0, 20000.0):
            coeffs = SubtractiveVoice._biquad_coeffs(cutoff, 0.5, 48000)
            assert all(np.isfinite(c) for c in coeffs)


# ── AudioEngine ───────────────────────────────────────────────────────────────


class TestAudioEngine:
    """Tests use the callback directly to avoid needing a real audio device."""

    def _engine(self) -> AudioEngine:
        return start_engine_without_device()

    def test_start_stop(self):
        """start/stop lifecycle — patches the real sounddevice stream."""
        with patch("sounddevice.OutputStream") as mock_stream_cls:
            mock_stream = MagicMock()
            mock_stream.active = True
            mock_stream_cls.return_value = mock_stream
            engine = AudioEngine()
            engine.start()
            assert engine.is_running
            engine.stop()
            assert not engine.is_running

    def test_double_start_safe(self):
        with patch("sounddevice.OutputStream") as mock_stream_cls:
            mock_stream = MagicMock()
            mock_stream.active = True
            mock_stream_cls.return_value = mock_stream
            engine = AudioEngine()
            engine.start()
            engine.start()  # should be a no-op
            assert engine.is_running
            engine.stop()

    def test_note_on_spawns_voice(self):
        """After note_on + callback tick, a voice appears in the pool."""
        engine = self._engine()
        engine.register("test", SineVoice)
        engine.note_on(60, 100, "test")
        render_pending_notes(engine)
        assert len(engine._voices) == 1

    def test_note_off_releases_voice(self):
        """note_off causes the matching voice to enter release."""
        engine = self._engine()
        engine.register("test", SineVoice)
        engine.note_on(60, 100, "test")
        render_pending_notes(engine)
        assert len(engine._voices) == 1
        engine.note_off(60, "test")
        render_pending_notes(engine)
        assert engine._voices[0]._released

    def test_note_off_leaves_same_note_on_other_track_sounding(self):
        """note_off is scoped to its track: another track holding the note keeps it."""
        engine = self._engine()
        engine.register("bass", SineVoice)
        engine.register("lead", SineVoice)
        engine.note_on(60, 100, "bass")
        engine.note_on(60, 100, "lead")
        render_pending_notes(engine)
        engine.note_off(60, "bass")
        render_pending_notes(engine)
        released_by_track = {voice.track_name: voice._released for voice in engine._voices}
        assert released_by_track == {"bass": True, "lead": False}

    def test_voice_stealing(self):
        """When pool is full, oldest voice is stolen rather than note dropped."""
        engine = self._engine()
        engine.register("test", SineVoice)
        for note in range(MAX_VOICES + 5):
            engine.note_on(note % 128, 100, "test")
        render_pending_notes(engine)
        # Voice stealing keeps exactly MAX_VOICES voices (oldest removed)
        assert len(engine._voices) == MAX_VOICES

    def test_unknown_track_ignored(self):
        """note_on for an unregistered track should not crash."""
        engine = self._engine()
        engine.note_on(60, 100, "no_such_track")
        render_pending_notes(engine)
        assert len(engine._voices) == 0


class TestVoiceBuilder:
    """Voices are built on their own thread: construction may read and resample a file."""

    @pytest.fixture()
    def engine(self):
        engine = start_engine_without_device()
        yield engine
        engine.stop()

    @staticmethod
    def _wait_until(is_reached) -> None:
        deadline = time.monotonic() + 1.0
        while not is_reached():
            if time.monotonic() > deadline:
                pytest.fail("condition not reached within 1s")
            time.sleep(0.001)

    @staticmethod
    def _render_until(engine: AudioEngine, is_reached) -> None:
        """Run the callback until the condition holds, or fail after two seconds."""
        fake_buf = np.zeros((256, 2), dtype=np.float32)
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            engine._callback(fake_buf, 256, None, None)
            if is_reached():
                return
            time.sleep(0.001)
        pytest.fail("condition not reached within 2s")

    def test_voice_is_not_built_by_note_on_or_the_callback(self, engine):
        """This test calls both note_on and the callback, so neither may build the voice."""
        building_threads = []

        class ThreadRecordingVoice(SineVoice):
            def __init__(self, *args) -> None:
                building_threads.append(threading.current_thread())
                super().__init__(*args)

        engine.register("test", ThreadRecordingVoice)
        engine.note_on(60, 100, "test")
        self._render_until(engine, lambda: engine._voices)
        assert len(building_threads) == 1
        assert building_threads[0] is not threading.current_thread()

    def test_note_off_during_slow_build_still_releases_the_voice(self, engine):
        """A note-off must not overtake the note-on whose voice is still loading."""
        may_finish_building = threading.Event()

        class SlowVoice(SineVoice):
            def __init__(self, *args) -> None:
                may_finish_building.wait(timeout=2.0)
                super().__init__(*args)

        engine.register("test", SlowVoice)
        engine.note_on(60, 100, "test", patch={"release": 1.0})
        engine.note_off(60, "test")
        engine._callback(np.zeros((256, 2), dtype=np.float32), 256, None, None)
        may_finish_building.set()
        self._render_until(engine, lambda: engine._voices and engine._voices[0]._released)

    def test_failed_build_is_logged_and_later_notes_play(self, engine, caplog):
        """A patch the voice rejects costs that note only, not the audio engine."""
        engine.register("test", SineVoice)
        engine.note_on(60, 100, "test", patch={"attack": "not-a-number"})
        engine.note_on(62, 100, "test")
        self._render_until(engine, lambda: engine._voices)
        assert [voice.note for voice in engine._voices] == [62]
        assert "track 'test'" in caplog.text

    def test_slow_build_does_not_hold_up_other_tracks(self, engine):
        """While one track loads a sample, a note sounding on another can still end."""
        may_finish_building = threading.Event()

        class SlowVoice(SineVoice):
            def __init__(self, *args) -> None:
                may_finish_building.wait(timeout=5.0)
                super().__init__(*args)

        engine.register("slow", SlowVoice)
        engine.register("test", SineVoice)
        engine.note_on(60, 100, "test", patch={"release": 1.0})
        self._render_until(engine, lambda: engine._voices)
        engine.note_on(60, 100, "slow")
        engine.note_off(60, "test")
        try:
            self._render_until(engine, lambda: engine._voices[0]._released)
        finally:
            may_finish_building.set()

    def test_stop_skips_voices_not_yet_being_built(self, engine):
        """stop() waits for the build in progress, not for the whole backlog."""
        build_started = threading.Event()
        may_finish_building = threading.Event()
        built_notes = []

        class SlowVoice(SineVoice):
            def __init__(self, note, *args) -> None:
                built_notes.append(note)
                build_started.set()
                may_finish_building.wait(timeout=2.0)
                super().__init__(note, *args)

        engine.register("test", SlowVoice)
        engine.note_on(60, 100, "test")
        engine.note_on(62, 100, "test")
        assert build_started.wait(timeout=2.0)
        builder = engine._voice_builders["test"]
        stopping = threading.Thread(target=engine.stop)
        stopping.start()
        self._wait_until(lambda: builder._is_cancelled)
        may_finish_building.set()
        stopping.join(timeout=2.0)
        assert not stopping.is_alive()
        assert built_notes == [60]

    def test_stop_cancels_every_track_before_waiting_on_any(self, engine):
        """A slow load on the first track must not let the second start another build."""
        both_builds_started = threading.Barrier(3)
        may_finish = {"first": threading.Event(), "second": threading.Event()}
        built = []

        def blocking_voice(track_name: str) -> type[SineVoice]:
            class BlockingVoice(SineVoice):
                def __init__(self, note, *args) -> None:
                    built.append((track_name, note))
                    if note == 60:
                        both_builds_started.wait(timeout=2.0)
                        may_finish[track_name].wait(timeout=2.0)
                    super().__init__(note, *args)

            return BlockingVoice

        for track_name in may_finish:
            engine.register(track_name, blocking_voice(track_name))
            engine.note_on(60, 100, track_name)
            engine.note_on(62, 100, track_name)
        both_builds_started.wait(timeout=2.0)
        second_builder = engine._voice_builders["second"]
        stopping = threading.Thread(target=engine.stop)
        stopping.start()
        # The first build is still blocked here, so stop() cannot have joined it yet
        self._wait_until(lambda: second_builder._is_cancelled)
        may_finish["second"].set()
        may_finish["first"].set()
        stopping.join(timeout=2.0)
        assert not stopping.is_alive()
        assert sorted(built) == [("first", 60), ("second", 60)]

    def test_queued_note_keeps_the_instrument_it_was_played_with(self, engine):
        """Changing a track's instrument must not pair the new voice with the old patch."""
        build_started = threading.Event()
        may_finish_building = threading.Event()

        class SlowVoice(SineVoice):
            def __init__(self, *args) -> None:
                build_started.set()
                may_finish_building.wait(timeout=2.0)
                super().__init__(*args)

        engine.register("test", SlowVoice)
        engine.note_on(60, 100, "test")
        engine.note_on(62, 100, "test")
        assert build_started.wait(timeout=2.0)
        engine.register("test", SubtractiveVoice)
        may_finish_building.set()
        self._render_until(engine, lambda: len(engine._voices) == 2)
        assert [type(voice) for voice in engine._voices] == [SlowVoice, SlowVoice]

    def test_silent_voice_does_not_steal_from_a_full_pool(self, engine):
        engine.register("test", SineVoice)
        for note in range(MAX_VOICES):
            engine.note_on(note, 100, "test")
        self._render_until(engine, lambda: len(engine._voices) == MAX_VOICES)
        sounding_voices = list(engine._voices)
        engine._start_voice(SamplerVoice(60, 100))
        assert engine._voices == sounding_voices

    def test_notes_pending_at_stop_do_not_sound_after_restart(self, engine):
        engine.register("test", SineVoice)
        engine.note_on(60, 100, "test")
        engine.stop()
        with patch("sounddevice.OutputStream"):
            engine.start()
        engine.note_on(62, 100, "test")
        self._render_until(engine, lambda: engine._voices)
        assert [voice.note for voice in engine._voices] == [62]


# ── Hit timing ────────────────────────────────────────────────────────────────


class SteadyVoice(Voice):
    """Plays a constant level until released, so its first and last samples are visible."""

    def render(self, frames: int) -> np.ndarray:
        return np.full((frames, 2), 0.0 if self._released else 0.5, dtype=np.float32)

    def release(self) -> None:
        super().release()
        self.active = False


class FakeOutputDevice:
    """Asks the engine for blocks as a device would, on clocks that the test controls.

    The device's clock has its own starting point, and the first block is heard some time
    after it was asked for.
    """

    FIRST_CALLBACK_TIME = 100.0  # on the sequencer's clock
    FIRST_BLOCK_HEARD_AT = 5000.0  # on the device's clock

    def __init__(self, engine: AudioEngine, monkeypatch: pytest.MonkeyPatch) -> None:
        self._engine = engine
        self._frames_played = 0
        sequencer_clock = SimpleNamespace(perf_counter=lambda: self.FIRST_CALLBACK_TIME)
        monkeypatch.setattr("audio.engine.time", sequencer_clock)

    def play_block(self) -> np.ndarray:
        """Return one channel of the next block."""
        heard_at = self.FIRST_BLOCK_HEARD_AT + self._frames_played / SAMPLE_RATE
        return self._play_block(SimpleNamespace(outputBufferDacTime=heard_at))

    def play_block_without_clock(self) -> np.ndarray:
        """PortAudio reports 0 when the audio system gives it no time."""
        return self._play_block(SimpleNamespace(outputBufferDacTime=0.0))

    def play_blocks(self, count: int) -> np.ndarray:
        return np.concatenate([self.play_block() for _ in range(count)])

    def due_time_of(self, sample: int) -> float:
        """The due time of a note that should be heard at `sample`, counted from the start."""
        return self.FIRST_CALLBACK_TIME + sample / SAMPLE_RATE - HIT_DELAY_SECONDS

    def _play_block(self, time_info: SimpleNamespace) -> np.ndarray:
        block = np.zeros((BLOCK_SIZE, 2), dtype=np.float32)
        self._engine._callback(block, BLOCK_SIZE, time_info, None)
        self._frames_played += BLOCK_SIZE
        return block[:, 0]


def sounding_samples(audio: np.ndarray) -> tuple[int, int]:
    """The first sample that sounds and the first silent one after it."""
    [sounding] = np.nonzero(audio)
    assert sounding.size, "nothing sounded"
    first, last = int(sounding[0]), int(sounding[-1])
    assert sounding.size == last - first + 1, "the note was interrupted"
    return first, last + 1


class TestHitTiming:
    """Notes with a due time sound at a fixed delay after it, wherever that is in a block."""

    @pytest.fixture()
    def engine(self):
        engine = start_engine_without_device()
        engine.register("kit", SteadyVoice)
        engine.register("bass", SteadyVoice)
        yield engine
        engine.stop()

    @pytest.fixture()
    def device(self, engine, monkeypatch):
        device = FakeOutputDevice(engine, monkeypatch)
        device.play_block()
        return device

    @pytest.mark.parametrize("sample", [300, 512, 767, 768, 1000])
    def test_hit_starts_on_its_sample(self, engine, device, sample):
        engine.note_on(42, 100, "kit", due_time=device.due_time_of(sample))
        finish_building(engine)
        first, _ = sounding_samples(device.play_blocks(8))
        assert first + BLOCK_SIZE == sample

    def test_hits_are_evenly_spaced_however_early_they_are_ready(self, engine, device):
        """The second hit is ready three blocks before its time, the first only one."""
        engine.note_on(42, 100, "kit", due_time=device.due_time_of(600))
        engine.note_off(42, "kit", due_time=device.due_time_of(700))
        finish_building(engine)
        before = device.play_block()
        engine.note_on(42, 100, "kit", due_time=device.due_time_of(1600))
        finish_building(engine)
        audio = np.concatenate([np.zeros(BLOCK_SIZE), before, device.play_blocks(6)])
        hit_starts = np.flatnonzero(np.diff((audio != 0).astype(int)) == 1) + 1
        assert hit_starts.tolist() == [600, 1600]

    def test_late_hit_starts_at_the_next_block(self, engine, device):
        engine.note_on(42, 100, "kit", due_time=device.due_time_of(100))
        finish_building(engine)
        first, _ = sounding_samples(device.play_block())
        assert first == 0

    def test_note_lasts_from_its_due_time_to_the_note_offs(self, engine, device):
        engine.note_on(42, 100, "kit", due_time=device.due_time_of(300))
        engine.note_off(42, "kit", due_time=device.due_time_of(1300))
        finish_building(engine)
        first, end = sounding_samples(device.play_blocks(8))
        assert end - first == 1000

    def test_hits_on_different_tracks_start_in_due_order(self, engine, device):
        """The later hit is ready first, and both fall in one block."""
        engine.note_on(36, 100, "bass", due_time=device.due_time_of(450))
        finish_building(engine)
        engine.note_on(42, 100, "kit", due_time=device.due_time_of(300))
        finish_building(engine)
        block = device.play_block()
        level_changes = np.flatnonzero(np.diff(block)) + 1 + BLOCK_SIZE
        assert level_changes.tolist() == [300, 450]

    def test_repeated_note_starts_on_the_sample_the_last_one_ends(self, engine, device):
        engine.note_on(42, 100, "kit", due_time=device.due_time_of(300))
        engine.note_off(42, "kit", due_time=device.due_time_of(900))
        engine.note_on(42, 100, "kit", due_time=device.due_time_of(900))
        finish_building(engine)
        audio = device.play_blocks(4)
        first, end = sounding_samples(audio)
        assert (first + BLOCK_SIZE, end) == (300, audio.size)
        assert len(engine._voices) == 1

    def test_note_without_a_due_time_starts_at_the_next_block(self, engine, device):
        engine.note_on(42, 100, "kit")
        finish_building(engine)
        first, _ = sounding_samples(device.play_block())
        assert first == 0

    def test_cancelling_discards_hits_that_have_not_started(self, engine, device):
        engine.note_on(42, 100, "kit", due_time=device.due_time_of(1000))
        engine.cancel_scheduled_notes()
        engine.note_on(36, 100, "kit")
        finish_building(engine)
        device.play_blocks(5)
        assert [voice.note for voice in engine._voices] == [36]

    def test_cancelling_releases_a_note_whose_end_was_scheduled(self, engine, device):
        engine.note_on(42, 100, "kit", due_time=device.due_time_of(300))
        engine.note_off(42, "kit", due_time=device.due_time_of(1300))
        # Not finish_building, which ends the builder that has to pass on the cancellation
        TestVoiceBuilder._wait_until(lambda: engine._ready_notes.qsize() == 2)
        device.play_block()
        engine.cancel_scheduled_notes()
        finish_building(engine)
        assert not device.play_block().any()

    def test_cancelling_leaves_a_note_without_a_due_time_sounding(self, engine, device):
        engine.note_on(42, 100, "kit")
        engine.cancel_scheduled_notes()
        finish_building(engine)
        assert device.play_block().all()

    def test_hit_with_an_unusable_due_time_starts_at_the_next_block(self, engine, device):
        """`bpm nan` is accepted; an error in the callback would end all audio."""
        engine.note_on(42, 100, "kit", due_time=float("nan"))
        finish_building(engine)
        assert device.play_block().all()

    def test_engine_stop_discards_hits_that_have_not_started(self, engine, device, monkeypatch):
        engine.note_on(42, 100, "kit", due_time=device.due_time_of(1000))
        finish_building(engine)
        device.play_block()
        engine.stop()
        with patch("sounddevice.OutputStream"):
            engine.start()
        assert not FakeOutputDevice(engine, monkeypatch).play_blocks(8).any()

    def test_restarted_stream_is_timed_by_its_own_first_block(self, engine, device, monkeypatch):
        engine.stop()
        with patch("sounddevice.OutputStream"):
            engine.start()
        monkeypatch.setattr(FakeOutputDevice, "FIRST_BLOCK_HEARD_AT", 9000.0)
        restarted_device = FakeOutputDevice(engine, monkeypatch)
        restarted_device.play_block()
        engine.note_on(42, 100, "kit", due_time=restarted_device.due_time_of(600))
        finish_building(engine)
        first, _ = sounding_samples(restarted_device.play_blocks(4))
        assert first + BLOCK_SIZE == 600

    def test_without_a_device_clock_hits_start_at_the_next_block(self, engine, monkeypatch):
        device = FakeOutputDevice(engine, monkeypatch)
        engine.note_on(42, 100, "kit", due_time=device.due_time_of(1000))
        finish_building(engine)
        first, _ = sounding_samples(device.play_block_without_clock())
        assert first == 0

    def test_waiting_hit_starts_if_the_device_clock_is_lost(self, engine, device):
        engine.note_on(42, 100, "kit", due_time=device.due_time_of(1000))
        finish_building(engine)
        assert not device.play_block().any()
        first, _ = sounding_samples(device.play_block_without_clock())
        assert first == 0


# ── SynthDispatcher ───────────────────────────────────────────────────────────


class TestSynthDispatcher:
    """Tests for @<track> commands via the command interface."""

    def _make_chat(self):
        from core.interface import CommandInterface

        return CommandInterface(FakeMidiOutput())

    def _setup_track(self, ci, track_name: str = "bass", instrument: str = "sine"):
        """Create a track with a given instrument via commands."""
        ci.handle(f"mktrack {track_name} audio")
        ci.handle(f"instrument {track_name} {instrument}")

    def test_set_valid_param(self):
        ci = self._make_chat()
        self._setup_track(ci)
        _, out = ci.handle("@bass set attack 0.1")
        assert any("attack" in line for line in out)
        assert ci.seq.tracks["bass"].patch.get("attack") == pytest.approx(0.1)

    def test_set_invalid_param(self):
        ci = self._make_chat()
        self._setup_track(ci)
        _, out = ci.handle("@bass set bogus 1.0")
        assert any("Unknown param" in line for line in out)

    def test_set_out_of_range(self):
        ci = self._make_chat()
        self._setup_track(ci)
        _, out = ci.handle("@bass set attack 999")
        assert any("Error" in line or "maximum" in line for line in out)

    def test_old_synth_prefix_fails(self):
        """Old @<synth> syntax should fail — 'sine' is not a track name."""
        ci = self._make_chat()
        self._setup_track(ci, instrument="sine")
        _, out = ci.handle("@sine set bass attack 0.1")
        # 'sine' is not a track, so it should error (not found or usage)
        assert not any("✓" in line for line in out)
        assert any("not found" in line or "Usage" in line for line in out)

    def test_track_first_syntax(self):
        """@<track> set <param> <value> should work (track-first)."""
        ci = self._make_chat()
        self._setup_track(ci)
        _, out = ci.handle("@bass set attack 0.05")
        assert any("attack" in line and "0.05" in line for line in out)

    def test_params_shows_all(self):
        ci = self._make_chat()
        self._setup_track(ci)
        _, out = ci.handle("@bass params")
        param_names = list(SineVoice.PARAMS.keys())
        for name in param_names:
            assert any(name in line for line in out), f"'{name}' not in params output"

    def test_params_unknown_track(self):
        ci = self._make_chat()
        _, out = ci.handle("@no_such_track params")
        assert any("not found" in line for line in out)

    def test_preset_save_load(self, tmp_path, monkeypatch):
        """Save a preset, modify patch, load preset, verify restored."""
        import core.synth_dispatch as sd

        monkeypatch.setattr(sd, "PRESETS_DIR", tmp_path)

        ci = self._make_chat()
        self._setup_track(ci)

        # Set a non-default value
        ci.handle("@bass set attack 0.5")
        assert ci.seq.tracks["bass"].patch["attack"] == pytest.approx(0.5)

        # Save preset
        _, out = ci.handle("@bass preset save mypreset")
        assert any("Saved" in line for line in out)

        # Modify
        ci.handle("@bass set attack 0.01")
        assert ci.seq.tracks["bass"].patch["attack"] == pytest.approx(0.01)

        # Load preset — should restore 0.5
        _, out = ci.handle("@bass preset load mypreset")
        assert any("Loaded" in line for line in out)
        assert ci.seq.tracks["bass"].patch["attack"] == pytest.approx(0.5)

    def test_preset_load_missing(self, tmp_path, monkeypatch):
        import core.synth_dispatch as sd

        monkeypatch.setattr(sd, "PRESETS_DIR", tmp_path)

        ci = self._make_chat()
        self._setup_track(ci)
        _, out = ci.handle("@bass preset load ghost")
        assert any("not found" in line for line in out)

    def test_reset_restores_defaults(self):
        ci = self._make_chat()
        self._setup_track(ci)
        ci.handle("@bass set attack 0.5 sustain 0.1")
        ci.handle("@bass reset")
        track = ci.seq.tracks["bass"]
        assert track.patch["attack"] == pytest.approx(SineVoice.PARAMS["attack"].default)
        assert track.patch["sustain"] == pytest.approx(SineVoice.PARAMS["sustain"].default)


# ── Modal Command System ─────────────────────────────────────────────────────


class TestViewCommand:
    """Tests for the view command and modal routing."""

    def _make_chat(self):
        from core.interface import CommandInterface

        return CommandInterface(FakeMidiOutput())

    def _setup_track(self, ci, track_name: str = "bass", instrument: str = "sine"):
        ci.handle(f"mktrack {track_name} audio")
        ci.handle(f"instrument {track_name} {instrument}")

    def test_view_sets_mode(self):
        ci = self._make_chat()
        _, out = ci.handle("view rack")
        assert ci._mode == "rack"
        assert any("rack" in line for line in out)

    def test_view_pattern(self):
        ci = self._make_chat()
        ci._mode = "rack"
        _, out = ci.handle("view pattern")
        assert ci._mode == "pattern"

    def test_view_arranger(self):
        ci = self._make_chat()
        _, out = ci.handle("view arranger")
        assert ci._mode == "arranger"

    def test_view_invalid(self):
        ci = self._make_chat()
        _, out = ci.handle("view bogus")
        assert any("Usage" in line for line in out)
        assert ci._mode == "pattern"  # unchanged

    def test_rack_mode_set_routes_to_synth(self):
        """In rack mode with a track focused, bare 'set' routes to synth dispatcher."""
        ci = self._make_chat()
        self._setup_track(ci)
        ci._mode = "rack"
        ci._rack_track = "bass"
        _, out = ci.handle("set attack 0.05")
        assert any("attack" in line for line in out)
        assert ci.seq.tracks["bass"].patch.get("attack") == pytest.approx(0.05)

    def test_rack_mode_params_routes_to_synth(self):
        ci = self._make_chat()
        self._setup_track(ci)
        ci._mode = "rack"
        ci._rack_track = "bass"
        _, out = ci.handle("params")
        param_names = list(SineVoice.PARAMS.keys())
        for name in param_names:
            assert any(name in line for line in out), f"'{name}' not in params output"

    def test_rack_mode_focus_sets_track(self):
        ci = self._make_chat()
        ci._mode = "rack"
        _, out = ci.handle("focus bass")
        assert ci._rack_track == "bass"
        assert any("focus" in line.lower() for line in out)

    def test_rack_mode_no_track_falls_through(self):
        """Without a rack track selected, non-focus commands fall through to pattern mode."""
        ci = self._make_chat()
        ci._mode = "rack"
        ci._rack_track = None
        # 'set' without rack_track should fall through (and likely error in pattern mode)
        _, out = ci.handle("set attack 0.05")
        # Should not route to synth dispatcher — should hit normal dispatch
        assert not any("attack" in line and "✓" in line for line in out)

    def test_reset_clears_mode(self):
        """The global 'reset' command should clear mode and rack_track."""
        ci = self._make_chat()
        ci._mode = "pattern"  # reset is only global in pattern mode
        ci.handle("reset")
        assert ci._mode == "pattern"
        assert ci._rack_track is None

    def test_rack_reset_routes_to_synth(self):
        """In rack mode, 'reset' resets synth params, not the session."""
        ci = self._make_chat()
        self._setup_track(ci)
        ci._mode = "rack"
        ci._rack_track = "bass"
        ci.handle("@bass set attack 0.5")
        _, out = ci.handle("reset")
        assert any("defaults" in line for line in out)
        assert ci.seq.tracks["bass"].patch["attack"] == pytest.approx(
            SineVoice.PARAMS["attack"].default
        )


# ── Sampler voice ─────────────────────────────────────────────────────────────


class TestSamplerVoice:
    """Tests for SamplerVoice with a synthetic in-memory sample."""

    def _make_voice(self, filepath: str, note: int = 60, **patch_overrides):
        from audio.synths.sampler import SamplerVoice

        SamplerVoice.clear_cache()
        patch = {"file": filepath, **patch_overrides}
        return SamplerVoice(note=note, velocity=100, patch=patch)

    def _write_wav(self, path, sr: int = 48000, duration: float = 0.5):
        """Write a simple sine wave WAV for testing."""
        import soundfile as sf

        t = np.linspace(0, duration, int(sr * duration), endpoint=False)
        data = np.sin(2 * np.pi * 440.0 * t).astype(np.float32)
        sf.write(str(path), data, sr)
        return path

    def test_renders_correct_shape(self, tmp_path):
        f = self._write_wav(tmp_path / "test.wav")
        v = self._make_voice(str(f))
        buf = v.render(256)
        assert buf.shape == (256, 2)
        assert buf.dtype == np.float32

    def test_renders_nonzero(self, tmp_path):
        f = self._write_wav(tmp_path / "test.wav")
        v = self._make_voice(str(f))
        buf = v.render(256)
        assert np.any(buf != 0.0)

    def test_missing_file_renders_silence(self):
        from audio.synths.sampler import SamplerVoice

        SamplerVoice.clear_cache()
        v = SamplerVoice(note=60, velocity=100, patch={"file": "/no/such/file.wav"})
        buf = v.render(256)
        assert buf.shape == (256, 2)
        np.testing.assert_array_equal(buf, 0.0)

    def test_empty_file_param_renders_silence(self):
        from audio.synths.sampler import SamplerVoice

        SamplerVoice.clear_cache()
        v = SamplerVoice(note=60, velocity=100)
        buf = v.render(256)
        np.testing.assert_array_equal(buf, 0.0)

    @pytest.mark.parametrize("filepath", ["", "/no/such/file.wav"])
    def test_voice_without_sample_leaves_the_pool(self, filepath):
        """A sampler note with nothing to play must not occupy a voice slot."""
        from audio.synths.sampler import SamplerVoice

        engine = start_engine_without_device()
        engine.register("pad", SamplerVoice)
        for _ in range(3):
            engine.note_on(60, 100, "pad", patch={"file": filepath})
            engine.note_off(60, "pad")
            render_pending_notes(engine)
        assert engine._voices == []

    @pytest.mark.parametrize("sample_rate", [44100, 48000])
    def test_zero_length_file_is_done(self, tmp_path, sample_rate):
        """A valid file with no frames has nothing to play, whatever its sample rate."""
        f = self._write_wav(tmp_path / "empty.wav", sr=sample_rate, duration=0.0)
        assert self._make_voice(str(f)).is_done

    def test_cache_reuse(self, tmp_path):
        """Second voice with same file should hit the cache."""
        from audio.synths.sampler import SamplerVoice

        f = self._write_wav(tmp_path / "test.wav")
        SamplerVoice.clear_cache()
        v1 = SamplerVoice(note=60, velocity=100, patch={"file": str(f)})
        v2 = SamplerVoice(note=60, velocity=100, patch={"file": str(f)})
        # Same underlying data array (identity, not just equality)
        assert v1._data is v2._data

    def test_goes_silent_after_playback(self, tmp_path):
        """Without loop, voice becomes inactive after sample ends."""
        f = self._write_wav(tmp_path / "test.wav", duration=0.01)
        v = self._make_voice(str(f))
        for _ in range(100):
            v.render(256)
            if v.is_done:
                break
        assert v.is_done

    def test_loop_does_not_go_silent(self, tmp_path):
        """With loop=on, voice should still be active after the sample would end."""
        f = self._write_wav(tmp_path / "test.wav", duration=0.01)
        v = self._make_voice(str(f), loop="on")
        for _ in range(100):
            v.render(256)
        assert not v.is_done

    def test_pitch_shift_up(self, tmp_path):
        """Higher note → faster playhead increment → shorter effective duration."""
        from audio.synths.sampler import SamplerVoice

        f = self._write_wav(tmp_path / "test.wav", duration=0.5)
        SamplerVoice.clear_cache()
        v_c4 = SamplerVoice(note=60, velocity=100, patch={"file": str(f)})
        SamplerVoice.clear_cache()
        v_c5 = SamplerVoice(note=72, velocity=100, patch={"file": str(f)})
        # C5 should have a larger phase increment than C4
        assert v_c5._inc > v_c4._inc

    def test_prime_warms_cache(self, tmp_path):
        from audio.synths.sampler import SamplerVoice

        f = self._write_wav(tmp_path / "test.wav")
        SamplerVoice.clear_cache()
        SamplerVoice.prime(str(f))
        assert str(f) in SamplerVoice._cache

    def test_release_fades_out(self, tmp_path):
        """After release(), output should diminish."""
        f = self._write_wav(tmp_path / "test.wav", duration=2.0)
        v = self._make_voice(str(f), attack=0.0, release=0.1)
        # Render a block without release
        buf_before = v.render(256)
        rms_before = np.sqrt(np.mean(buf_before**2))
        v.release()
        # Render several blocks into the release phase
        for _ in range(20):
            v.render(256)
        buf_after = v.render(256)
        rms_after = np.sqrt(np.mean(buf_after**2))
        assert rms_after < rms_before


# ── Sequencer note routing ────────────────────────────────────────────────────


class TestFireNotesRouting:
    """Sequencer._fire_notes sends each note to MIDI, audio, or both per the track."""

    @staticmethod
    def _fire_one_note(ci, track: Track | None, audio: MagicMock | None) -> Pattern:
        seq = ci.seq
        seq.audio = audio
        pat = Pattern("p")
        if track is not None:
            seq.tracks[track.name] = track
            pat.track = track.name
        seq._fire_notes(pat, [(60, 100, 1)], now=0.0)
        return pat

    def test_audio_track_with_instrument_plays_audio(self, sequencer):
        audio = MagicMock()
        track = Track("bass", output="audio", instrument="sine", patch={"attack": 0.1})
        self._fire_one_note(sequencer, track, audio)
        audio.note_on.assert_called_once_with(60, 100, "bass", patch={"attack": 0.1}, due_time=0.0)
        assert [n[:2] for n in sequencer.seq.audio_active_notes] == [(60, "bass")]
        assert sequencer.seq.port.sent == []

    def test_audio_track_without_instrument_plays_no_audio(self, sequencer):
        audio = MagicMock()
        self._fire_one_note(sequencer, Track("bass", output="audio"), audio)
        audio.note_on.assert_not_called()
        assert sequencer.seq.audio_active_notes == []

    def test_midi_track_plays_no_audio(self, sequencer):
        audio = MagicMock()
        self._fire_one_note(sequencer, Track("lead", output="midi", instrument="sine"), audio)
        audio.note_on.assert_not_called()
        assert len(sequencer.seq.port.sent) == 1

    def test_audio_track_without_audio_engine_plays_no_audio(self, sequencer):
        self._fire_one_note(sequencer, Track("bass", output="audio", instrument="sine"), None)
        assert sequencer.seq.audio_active_notes == []

    def test_unassigned_pattern_plays_midi_only(self, sequencer):
        audio = MagicMock()
        self._fire_one_note(sequencer, None, audio)
        audio.note_on.assert_not_called()
        assert len(sequencer.seq.port.sent) == 1


class TestNotePatchSnapshot:
    """Editing a kit after a note fires must not alter the note already sent."""

    @pytest.fixture()
    def engine(self, sequencer):
        """The sequencer's audio engine, with a drum kit on track 'drums'."""
        engine = start_engine_without_device()
        sequencer.seq.audio = engine
        sequencer.handle("mktrack drums audio")
        sequencer.handle("instrument drums drum")
        sequencer.handle("@drums kit kick volume 0.8")
        yield engine
        engine.stop()

    @staticmethod
    def _kick_volume(engine: AudioEngine) -> float:
        render_pending_notes(engine)
        [voice] = engine._voices
        assert isinstance(voice, DrumVoice)
        return voice._kit["kick"]["volume"]

    def test_fired_note_keeps_kit_slot_values(self, sequencer, engine):
        pat = Pattern("beat")
        pat.track = "drums"
        sequencer.seq._fire_notes(pat, [(36, 100, 1)], now=0.0)
        sequencer.handle("@drums kit kick volume 0.1")
        assert self._kick_volume(engine) == 0.8

    def test_tapped_note_keeps_kit_slot_values(self, sequencer, engine):
        sequencer.handle("tap 36 100 drums")
        sequencer.handle("@drums kit kick volume 0.1")
        assert self._kick_volume(engine) == 0.8

    def test_kit_edit_while_a_note_fires_does_not_raise(self, sequencer, engine):
        """An error here would end the playback thread."""
        slot = sequencer.seq.tracks["drums"].patch["kick"]

        class EditsSlotWhenCopied:
            """Stands in for a kit edit arriving partway through the copy."""

            def __deepcopy__(self, memo):
                slot["added_param"] = 1.0
                return self

        slot["file"] = EditsSlotWhenCopied()
        pat = Pattern("beat")
        pat.track = "drums"
        sequencer.seq._fire_notes(pat, [(36, 100, 1)], now=0.0)
        assert self._kick_volume(engine) == 0.8
