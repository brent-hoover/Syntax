"""Tests for drum synth voice and engines."""

from __future__ import annotations

import copy
from typing import Any

import numpy as np
import pytest

from audio.voice import Voice
from core.constants import _GM_DRUM_DEFAULTS, DRUM_MAP
from tests.fake_midi_output import FakeMidiOutput


@pytest.fixture(autouse=True)
def _set_sample_rate():
    Voice.SAMPLE_RATE = 48000
    yield


@pytest.fixture(autouse=True)
def _isolate_drum_map():
    """Start from GM defaults and undo edits: DRUM_MAP is shared by every test module."""
    original_drum_map = dict(DRUM_MAP)
    DRUM_MAP.clear()
    DRUM_MAP.update(_GM_DRUM_DEFAULTS)
    yield
    DRUM_MAP.clear()
    DRUM_MAP.update(original_drum_map)


@pytest.fixture()
def chat():
    """Command interface with a 'drums' track that holds the default 808 kit."""
    from core.interface import CommandInterface

    ci = CommandInterface(FakeMidiOutput())
    ci.handle("mktrack drums audio")
    ci.handle("instrument drums drum")
    return ci


# ── Engine base ──────────────────────────────────────────────────────────────


class TestDrumEngineBase:
    def test_engine_registry_has_all_engines(self):
        from audio.synths.drum.engines import ENGINE_REGISTRY

        expected = {
            "pitch_sweep",
            "tone_noise",
            "metallic",
            "noise_burst",
            "dual_osc",
            "ping",
            "sample",
        }
        assert set(ENGINE_REGISTRY.keys()) == expected

    def test_engine_base_interface(self):
        from audio.synths.drum.engines import DrumEngine

        engine = DrumEngine(note=36, velocity=100, params={})
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert buf.dtype == np.float32
        assert engine.is_done is False


# ── PitchSweepEngine ────────────────────────────────────────────────────────


class TestPitchSweepEngine:
    def test_render_produces_audio(self):
        from audio.synths.drum.engines.pitch_sweep import PitchSweepEngine

        engine = PitchSweepEngine(
            note=36,
            velocity=100,
            params={
                "pitch": -12.0,
                "decay": 0.4,
                "sweep_range": 105.0,
                "sweep_time": 0.08,
                "click": 0.5,
            },
        )
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert buf.dtype == np.float32
        assert np.max(np.abs(buf)) > 0.01

    def test_goes_silent(self):
        from audio.synths.drum.engines.pitch_sweep import PitchSweepEngine

        engine = PitchSweepEngine(
            note=36,
            velocity=100,
            params={
                "pitch": 0.0,
                "decay": 0.01,
                "sweep_range": 50.0,
                "sweep_time": 0.01,
                "click": 0.0,
            },
        )
        for _ in range(100):
            engine.render(256)
            if engine.is_done:
                break
        assert engine.is_done

    def test_pitch_affects_frequency(self):
        from audio.synths.drum.engines.pitch_sweep import PitchSweepEngine

        params_low = {
            "pitch": -12.0,
            "decay": 0.3,
            "sweep_range": 50.0,
            "sweep_time": 0.05,
            "click": 0.0,
        }
        params_high = {
            "pitch": 12.0,
            "decay": 0.3,
            "sweep_range": 50.0,
            "sweep_time": 0.05,
            "click": 0.0,
        }
        eng_low = PitchSweepEngine(note=36, velocity=100, params=params_low)
        eng_high = PitchSweepEngine(note=36, velocity=100, params=params_high)
        buf_low = eng_low.render(1024)
        buf_high = eng_high.render(1024)
        assert not np.allclose(buf_low, buf_high)


# ── ToneNoiseEngine ─────────────────────────────────────────────────────────


class TestToneNoiseEngine:
    def test_render_produces_audio(self):
        from audio.synths.drum.engines.tone_noise import ToneNoiseEngine

        engine = ToneNoiseEngine(
            note=38,
            velocity=100,
            params={
                "pitch": 0.0,
                "decay": 0.2,
                "noise_mix": 0.6,
                "tone_freq": 180.0,
                "noise_cutoff": 5000.0,
            },
        )
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert buf.dtype == np.float32
        assert np.max(np.abs(buf)) > 0.01

    def test_noise_mix_affects_output(self):
        from audio.synths.drum.engines.tone_noise import ToneNoiseEngine

        np.random.seed(42)
        eng_tone = ToneNoiseEngine(
            note=38,
            velocity=100,
            params={
                "pitch": 0.0,
                "decay": 0.2,
                "noise_mix": 0.0,
                "tone_freq": 180.0,
                "noise_cutoff": 5000.0,
            },
        )
        np.random.seed(42)
        eng_noise = ToneNoiseEngine(
            note=38,
            velocity=100,
            params={
                "pitch": 0.0,
                "decay": 0.2,
                "noise_mix": 1.0,
                "tone_freq": 180.0,
                "noise_cutoff": 5000.0,
            },
        )
        buf_tone = eng_tone.render(1024)
        buf_noise = eng_noise.render(1024)
        assert not np.allclose(buf_tone, buf_noise)

    def test_goes_silent(self):
        from audio.synths.drum.engines.tone_noise import ToneNoiseEngine

        engine = ToneNoiseEngine(
            note=38,
            velocity=100,
            params={
                "pitch": 0.0,
                "decay": 0.01,
                "noise_mix": 0.5,
                "tone_freq": 180.0,
                "noise_cutoff": 5000.0,
            },
        )
        for _ in range(100):
            engine.render(256)
            if engine.is_done:
                break
        assert engine.is_done


# ── MetallicEngine ──────────────────────────────────────────────────────────


class TestMetallicEngine:
    def test_render_produces_audio(self):
        from audio.synths.drum.engines.metallic import MetallicEngine

        engine = MetallicEngine(
            note=42,
            velocity=100,
            params={
                "pitch": 0.0,
                "decay": 0.08,
                "num_oscs": 6,
                "freq_base": 400.0,
                "freq_spread": 1.5,
                "bp_freq": 10000.0,
                "bp_q": 1.0,
            },
        )
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert buf.dtype == np.float32
        assert np.max(np.abs(buf)) > 0.01

    def test_goes_silent(self):
        from audio.synths.drum.engines.metallic import MetallicEngine

        engine = MetallicEngine(
            note=42,
            velocity=100,
            params={
                "pitch": 0.0,
                "decay": 0.01,
                "num_oscs": 6,
                "freq_base": 400.0,
                "freq_spread": 1.5,
                "bp_freq": 10000.0,
                "bp_q": 1.0,
            },
        )
        for _ in range(100):
            engine.render(256)
            if engine.is_done:
                break
        assert engine.is_done

    def test_longer_decay_for_open_hat(self):
        from audio.synths.drum.engines.metallic import MetallicEngine

        eng_closed = MetallicEngine(
            note=42,
            velocity=100,
            params={
                "pitch": 0.0,
                "decay": 0.08,
                "num_oscs": 6,
                "freq_base": 400.0,
                "freq_spread": 1.5,
                "bp_freq": 10000.0,
                "bp_q": 1.0,
            },
        )
        eng_open = MetallicEngine(
            note=46,
            velocity=100,
            params={
                "pitch": 0.0,
                "decay": 0.5,
                "num_oscs": 6,
                "freq_base": 400.0,
                "freq_spread": 1.5,
                "bp_freq": 10000.0,
                "bp_q": 1.0,
            },
        )
        n_frames = int(0.2 * 48000)
        buf_closed = eng_closed.render(n_frames)
        buf_open = eng_open.render(n_frames)
        rms_closed = np.sqrt(np.mean(buf_closed[-1000:] ** 2))
        rms_open = np.sqrt(np.mean(buf_open[-1000:] ** 2))
        assert rms_open > rms_closed


# ── NoiseBurstEngine ────────────────────────────────────────────────────────


class TestNoiseBurstEngine:
    def test_render_produces_audio(self):
        from audio.synths.drum.engines.noise_burst import NoiseBurstEngine

        engine = NoiseBurstEngine(
            note=39,
            velocity=100,
            params={
                "pitch": 0.0,
                "decay": 0.15,
                "bursts": 3,
                "burst_gap": 0.02,
                "hp_freq": 1000.0,
            },
        )
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert buf.dtype == np.float32
        assert np.max(np.abs(buf)) > 0.01

    def test_single_burst_for_maracas(self):
        from audio.synths.drum.engines.noise_burst import NoiseBurstEngine

        engine = NoiseBurstEngine(
            note=70,
            velocity=100,
            params={
                "pitch": 0.0,
                "decay": 0.03,
                "bursts": 1,
                "burst_gap": 0.0,
                "hp_freq": 5000.0,
            },
        )
        for _ in range(50):
            engine.render(256)
            if engine.is_done:
                break
        assert engine.is_done

    def test_multiple_bursts_create_clap_feel(self):
        from audio.synths.drum.engines.noise_burst import NoiseBurstEngine

        engine = NoiseBurstEngine(
            note=39,
            velocity=100,
            params={
                "pitch": 0.0,
                "decay": 0.15,
                "bursts": 3,
                "burst_gap": 0.015,
                "hp_freq": 1000.0,
            },
        )
        gap_samples = int(3 * 0.015 * 48000)
        buf = engine.render(gap_samples + 256)
        assert np.max(np.abs(buf)) > 0.01


# ── DualOscEngine ───────────────────────────────────────────────────────────


class TestDualOscEngine:
    def test_render_produces_audio(self):
        from audio.synths.drum.engines.dual_osc import DualOscEngine

        engine = DualOscEngine(
            note=56,
            velocity=100,
            params={
                "pitch": 0.0,
                "decay": 0.3,
                "freq1": 560.0,
                "freq2": 845.0,
                "mix": 0.5,
            },
        )
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert buf.dtype == np.float32
        assert np.max(np.abs(buf)) > 0.01

    def test_goes_silent(self):
        from audio.synths.drum.engines.dual_osc import DualOscEngine

        engine = DualOscEngine(
            note=56,
            velocity=100,
            params={
                "pitch": 0.0,
                "decay": 0.01,
                "freq1": 560.0,
                "freq2": 845.0,
                "mix": 0.5,
            },
        )
        for _ in range(100):
            engine.render(256)
            if engine.is_done:
                break
        assert engine.is_done


# ── PingEngine ──────────────────────────────────────────────────────────────


class TestPingEngine:
    def test_render_produces_audio(self):
        from audio.synths.drum.engines.ping import PingEngine

        engine = PingEngine(
            note=37,
            velocity=100,
            params={
                "pitch": 12.0,
                "decay": 0.05,
                "click_mix": 0.3,
            },
        )
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert buf.dtype == np.float32
        assert np.max(np.abs(buf)) > 0.01

    def test_very_short_claves(self):
        from audio.synths.drum.engines.ping import PingEngine

        engine = PingEngine(
            note=75,
            velocity=100,
            params={
                "pitch": 17.0,
                "decay": 0.03,
                "click_mix": 0.0,
            },
        )
        for _ in range(50):
            engine.render(256)
            if engine.is_done:
                break
        assert engine.is_done


# ── SampleEngine ────────────────────────────────────────────────────────────


class TestSampleEngine:
    def test_empty_file_produces_silence(self):
        from audio.synths.drum.engines.sample import SampleEngine

        engine = SampleEngine(
            note=36,
            velocity=100,
            params={
                "file": "",
                "pitch": 0.0,
            },
        )
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert np.allclose(buf, 0.0)
        assert engine.is_done

    def test_nonexistent_file_produces_silence(self):
        from audio.synths.drum.engines.sample import SampleEngine

        engine = SampleEngine(
            note=36,
            velocity=100,
            params={
                "file": "/nonexistent/path.wav",
                "pitch": 0.0,
            },
        )
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert np.allclose(buf, 0.0)
        assert engine.is_done

    def test_render_shape(self):
        from audio.synths.drum.engines.sample import SampleEngine

        engine = SampleEngine(
            note=36,
            velocity=100,
            params={
                "file": "",
                "pitch": 0.0,
            },
        )
        buf = engine.render(512)
        assert buf.shape == (512,)
        assert buf.dtype == np.float32


# ── DrumVoice ──────────────────────────────────────────────────────────────


class TestDrumVoice:
    def test_p_returns_track_level_volume_from_patch(self):
        from audio.synths.drum import DEFAULT_808_KIT, DrumVoice

        # Any: a drum patch mixes kit slots (dicts) with track-level params (floats).
        kit: dict[str, Any] = copy.deepcopy(DEFAULT_808_KIT)
        kit["volume"] = 0.4
        voice = DrumVoice(note=36, velocity=100, patch=kit)
        assert voice.p("volume") == pytest.approx(0.4)

    def test_p_defaults_track_level_volume(self):
        from audio.synths.drum import DEFAULT_808_KIT, DrumVoice

        voice = DrumVoice(note=36, velocity=100, patch=copy.deepcopy(DEFAULT_808_KIT))
        assert voice.p("volume") == DrumVoice.PARAMS["volume"].default

    def test_render_shape(self):
        from audio.synths.drum import DEFAULT_808_KIT, DrumVoice

        voice = DrumVoice(note=36, velocity=100, patch=copy.deepcopy(DEFAULT_808_KIT))
        buf = voice.render(256)
        assert buf.shape == (256, 2)
        assert buf.dtype == np.float32

    def test_kick_produces_audio(self):
        from audio.synths.drum import DEFAULT_808_KIT, DrumVoice

        voice = DrumVoice(note=36, velocity=100, patch=copy.deepcopy(DEFAULT_808_KIT))
        buf = voice.render(256)
        assert np.max(np.abs(buf)) > 0.01

    def test_unknown_note_produces_silence(self):
        from audio.synths.drum import DEFAULT_808_KIT, DrumVoice

        voice = DrumVoice(note=1, velocity=100, patch=copy.deepcopy(DEFAULT_808_KIT))
        buf = voice.render(256)
        assert np.allclose(buf, 0.0)
        assert voice.is_done

    def test_goes_silent_after_decay(self):
        from audio.synths.drum import DEFAULT_808_KIT, DrumVoice

        # claves has short decay
        voice = DrumVoice(note=75, velocity=100, patch=copy.deepcopy(DEFAULT_808_KIT))
        for _ in range(200):
            voice.render(256)
            if voice.is_done:
                break
        assert voice.is_done

    def test_pan_creates_stereo_difference(self):
        from audio.synths.drum import DEFAULT_808_KIT, DrumVoice

        kit = copy.deepcopy(DEFAULT_808_KIT)
        kit["kick"]["pan"] = -1.0  # hard left
        voice = DrumVoice(note=36, velocity=100, patch=kit)
        buf = voice.render(1024)
        left_rms = np.sqrt(np.mean(buf[:, 0] ** 2))
        right_rms = np.sqrt(np.mean(buf[:, 1] ** 2))
        assert left_rms > right_rms * 2  # left should be much louder

    def test_filter_cutoff_affects_brightness(self):
        from audio.synths.drum import DEFAULT_808_KIT, DrumVoice

        kit_bright = copy.deepcopy(DEFAULT_808_KIT)
        kit_bright["hihat"]["cutoff"] = 20000.0
        kit_dark = copy.deepcopy(DEFAULT_808_KIT)
        kit_dark["hihat"]["cutoff"] = 500.0

        v_bright = DrumVoice(note=42, velocity=100, patch=kit_bright)
        v_dark = DrumVoice(note=42, velocity=100, patch=kit_dark)
        buf_bright = v_bright.render(2048)
        buf_dark = v_dark.render(2048)
        assert not np.allclose(buf_bright, buf_dark)

    def test_default_808_has_all_16_sounds(self):
        from audio.synths.drum import DEFAULT_808_KIT

        expected_slots = {
            "kick",
            "snare",
            "tom3",
            "tom2",
            "tom1",
            "rimshot",
            "clap",
            "cowbell",
            "crash",
            "ohh",
            "hihat",
            "hiconga",
            "midconga",
            "loconga",
            "maracas",
            "claves",
        }
        assert set(DEFAULT_808_KIT.keys()) == expected_slots

    def test_synth_name(self):
        from audio.synths.drum import DrumVoice

        assert DrumVoice.SYNTH_NAME == "drum"

    def test_release_is_noop_for_oneshot(self):
        """Drums are one-shots; release should not crash."""
        from audio.synths.drum import DEFAULT_808_KIT, DrumVoice

        voice = DrumVoice(note=36, velocity=100, patch=copy.deepcopy(DEFAULT_808_KIT))
        voice.render(256)
        voice.release()  # Should not raise
        voice.render(256)  # Should still work


# ── Drum map changes ───────────────────────────────────────────────────────


class TestDrumMapChanges:
    def test_voice_plays_sound_on_remapped_note(self, chat):
        from audio.synths.drum import DrumVoice

        chat.handle("drummap hihat 44")
        voice = DrumVoice(note=44, velocity=100, patch=chat.seq.tracks["drums"].patch)
        assert np.max(np.abs(voice.render(256))) > 0.01

    def test_voice_is_silent_on_note_the_sound_moved_from(self, chat):
        from audio.synths.drum import DrumVoice

        chat.handle("drummap hihat 44")
        voice = DrumVoice(note=42, velocity=100, patch=chat.seq.tracks["drums"].patch)
        assert np.allclose(voice.render(256), 0.0)
        assert voice.is_done

    def test_drummap_moves_hits_on_drum_track_outside_channel_9(self, chat):
        chat.handle("new beat 16 0")
        chat.handle("assign beat drums")
        chat.handle("put beat 0 hihat")
        beat = chat.seq.patterns["beat"]
        beat.muted_notes.add(42)
        beat.swing_notes[42] = 30

        chat.handle("drummap hihat 44")

        assert [note for note, _, _ in beat.data[0]] == [44]
        assert beat.muted_notes == {44}
        assert beat.swing_notes == {44: 30}

    @pytest.mark.parametrize("track_name", ["bass", None])
    def test_drummap_leaves_melodic_pattern_alone(self, chat, track_name):
        chat.handle("mktrack bass audio")
        chat.handle("instrument bass sine")
        chat.handle("new riff 16 0")
        riff = chat.seq.patterns["riff"]
        riff.track = track_name
        riff.set_step(0, 42)

        chat.handle("drummap hihat 44")

        assert [note for note, _, _ in riff.data[0]] == [42]

    def test_demo_song_drums_all_find_a_kit_sound_after_drummap(self, chat):
        from audio.synths.drum import find_kit_sound

        chat.handle("load examples/demo_song.json")
        kit = chat.seq.tracks["drums"].patch
        hits = chat.seq.patterns["drums_main"].data

        chat.handle("drummap hihat 44")

        sounds = {find_kit_sound(note, kit) for step in hits.values() for note, _, _ in step}
        assert sounds == {"kick", "snare", "hihat"}

    def test_name_without_kit_slot_does_not_hide_sound_on_same_note(self, chat):
        """'ride' has no 808 slot, so sharing the kick's note must not silence the kick."""
        from audio.synths.drum import DrumVoice

        chat.handle("drummap ride 36")
        voice = DrumVoice(note=36, velocity=100, patch=chat.seq.tracks["drums"].patch)
        assert np.max(np.abs(voice.render(256))) > 0.01

    def test_last_drum_map_entry_wins_when_kit_sounds_share_a_note(self, chat):
        from audio.synths.drum import find_kit_sound

        chat.handle("drummap kick 38")  # kick precedes snare in DRUM_MAP
        assert find_kit_sound(38, chat.seq.tracks["drums"].patch) == "snare"

    def test_tap_routes_remapped_sound_to_drum_track(self, chat):
        chat.handle("drummap hihat 44")
        _, output = chat.handle("tap hihat")
        assert "→ drums" in "\n".join(output)


class TestDrumMapMovesHits:
    """'drummap' moves the hits of one sound and leaves the others where they are."""

    @pytest.fixture(params=[0, 9], ids=["drum-track", "channel-9"])
    def beat(self, chat, request):
        """Kick on step 0, snare on step 4, hihat on step 8."""
        chat.handle(f"new beat 16 {request.param}")
        if request.param != 9:
            chat.handle("assign beat drums")
        for step, sound in [(0, "kick"), (4, "snare"), (8, "hihat")]:
            chat.handle(f"put beat {step} {sound}")
        return chat.seq.patterns["beat"]

    @staticmethod
    def _notes(pattern) -> dict[int, list[int]]:
        return {step: [n for n, _, _ in hits] for step, hits in pattern.data.items() if hits}

    def test_gm_note_taken_by_another_sound_is_not_moved(self, chat, beat):
        for remap in ("kick 40", "snare 36", "kick 41"):
            chat.handle(f"drummap {remap}")
        assert self._notes(beat) == {0: [41], 4: [36], 8: [42]}

    def test_note_shared_with_another_sound_is_not_moved(self, chat, beat):
        chat.handle("drummap ride 38")
        chat.handle("drummap ride 51")
        assert self._notes(beat) == {0: [36], 4: [38], 8: [42]}

    def test_hits_on_unused_gm_note_follow_the_sound(self, chat, beat):
        chat.handle("drummap kick 40")
        beat.set_step(12, 36)
        chat.handle("drummap kick 41")
        assert self._notes(beat) == {0: [41], 4: [38], 8: [42], 12: [41]}

    def test_repeating_a_remap_moves_leftover_gm_hits(self, chat, beat):
        """Sessions saved before drummap covered drum tracks still hold GM notes."""
        chat.handle("drummap kick 40")
        beat.set_step(12, 36)
        chat.handle("drummap kick 40")
        assert self._notes(beat)[12] == [40]

    def test_reset_moves_hits_mutes_and_swing_back(self, chat, beat):
        chat.handle("drummap hihat 44")
        beat.muted_notes.add(44)
        beat.swing_notes[44] = 30
        _, output = chat.handle("drummap reset")
        assert self._notes(beat) == {0: [36], 4: [38], 8: [42]}
        assert beat.muted_notes == {42}
        assert beat.swing_notes == {42: 30}
        assert "Updated 1 hit(s)" in "\n".join(output)

    def test_reset_keeps_swapped_sounds_apart(self, chat, beat):
        for remap in ("kick 40", "snare 36", "kick 38"):
            chat.handle(f"drummap {remap}")
        assert self._notes(beat) == {0: [38], 4: [36], 8: [42]}
        beat.muted_notes.add(38)
        beat.swing_notes.update({38: 10, 36: 20})

        chat.handle("drummap reset")

        assert self._notes(beat) == {0: [36], 4: [38], 8: [42]}
        assert beat.muted_notes == {36}
        assert beat.swing_notes == {36: 10, 38: 20}

    def test_reset_does_not_move_hits_already_on_a_gm_note(self, chat, beat):
        """'ride' shares the kick's note; the hits there must stay with the kick."""
        chat.handle("drummap ride 36")
        chat.handle("drummap reset")
        assert self._notes(beat)[0] == [36]

    def test_reset_ignores_removed_custom_name_on_the_same_note(self, chat, beat):
        chat.handle("drummap hihat 44")
        chat.handle("drummap shaker 44")
        chat.handle("drummap reset")
        assert self._notes(beat)[8] == [42]

    @pytest.mark.parametrize(
        ("remaps", "expected_kick"),
        [(["kick 40", "ride 40", "reset"], 36), (["ride 36", "kick 40"], 40)],
    )
    def test_name_without_kit_slot_does_not_claim_kit_hits(self, chat, remaps, expected_kick):
        """The 808 kit has no 'ride', so a shared note plays the kick and belongs to it."""
        chat.handle("new beat 16 0")
        chat.handle("assign beat drums")
        chat.handle("put beat 0 kick")
        for remap in remaps:
            chat.handle(f"drummap {remap}")
        assert self._notes(chat.seq.patterns["beat"]) == {0: [expected_kick]}

    def test_every_name_can_claim_hits_without_a_kit(self, chat):
        """A MIDI pattern has no kit to consult: an external synth may play 'ride'."""
        chat.handle("new beat 16 9")
        chat.handle("put beat 0 kick")
        chat.handle("drummap ride 36")
        chat.handle("drummap kick 40")
        assert self._notes(chat.seq.patterns["beat"]) == {0: [36]}

    def test_kit_is_ignored_on_midi_only_drum_track(self, chat):
        """The kit does not play there, so 'ride' keeps its hits despite having no slot."""
        chat.handle("output drums midi")
        chat.handle("new beat 16 0")
        chat.handle("assign beat drums")
        chat.handle("drummap ride 36")
        chat.handle("put beat 0 ride")
        chat.handle("drummap kick 40")
        assert self._notes(chat.seq.patterns["beat"]) == {0: [36]}
        chat.handle("drummap ride 41")
        assert self._notes(chat.seq.patterns["beat"]) == {0: [41]}

    @pytest.mark.parametrize("note", ["128", "20000", "C-5", "C20"])
    def test_note_outside_midi_range_is_rejected(self, chat, beat, note):
        drum_map_before = dict(DRUM_MAP)
        _, output = chat.handle(f"drummap kick {note}")
        assert "0-127" in "\n".join(output)
        assert drum_map_before == DRUM_MAP
        assert self._notes(beat)[0] == [36]

    @pytest.mark.parametrize("note", [0, 127])
    def test_midi_range_limits_are_accepted(self, chat, beat, note):
        chat.handle(f"drummap kick {note}")
        assert self._notes(beat)[0] == [note]

    def test_count_covers_only_hits_that_moved(self, chat, beat):
        beat.set_step(12, 40)
        _, output = chat.handle("drummap kick 40")
        assert "Updated 1 hit(s)" in "\n".join(output)
        _, output = chat.handle("drummap kick 40")
        assert "Updated" not in "\n".join(output)


class TestUndoAfterDrummap:
    """Undo keeps the drum map and converts the restored hits to it."""

    @pytest.fixture(params=[0, 9], ids=["drum-track", "channel-9"])
    def beat_chat(self, chat, request):
        chat.handle(f"new beat 16 {request.param}")
        if request.param != 9:
            chat.handle("assign beat drums")
        chat.handle("put beat 0 kick")
        chat.handle("put beat 8 hihat")
        return chat

    @staticmethod
    def _notes(chat, pattern_name: str = "beat") -> dict[int, list[int]]:
        steps = chat.seq.patterns[pattern_name].data
        return {step: [n for n, _, _ in hits] for step, hits in steps.items() if hits}

    def test_undo_keeps_drum_map_and_converts_hits(self, beat_chat):
        beat_chat.handle("drummap hihat 44")
        beat_chat.handle("undo")
        assert DRUM_MAP["hihat"] == 44
        assert self._notes(beat_chat) == {0: [36], 8: [44]}

    def test_undo_and_redo_of_older_command_convert_hits(self, beat_chat):
        beat_chat.handle("drummap hihat 44")
        beat_chat.handle("undo")
        beat_chat.handle("undo")
        assert self._notes(beat_chat) == {0: [36]}
        beat_chat.handle("redo")
        assert self._notes(beat_chat) == {0: [36], 8: [44]}
        beat_chat.handle("redo")
        assert self._notes(beat_chat) == {0: [36], 8: [44]}

    def test_undo_and_redo_convert_mutes_and_swing(self, beat_chat):
        beat = beat_chat.seq.patterns["beat"]
        beat.muted_notes.add(42)
        beat.swing_notes[42] = 30
        beat_chat.handle("drummap hihat 44")
        for command in ("undo", "redo"):
            beat_chat.handle(command)
            beat = beat_chat.seq.patterns["beat"]
            assert beat.muted_notes == {44}
            assert beat.swing_notes == {44: 30}

    def test_undo_keeps_swapped_sounds_apart(self, beat_chat):
        for remap in ("kick 40", "hihat 36", "kick 42"):
            beat_chat.handle(f"drummap {remap}")
        for _ in range(3):
            beat_chat.handle("undo")
            assert self._notes(beat_chat) == {0: [42], 8: [36]}

    def test_undo_gives_shared_note_to_the_sound_in_the_kit(self, chat):
        chat.handle("new beat 16 0")
        chat.handle("assign beat drums")
        chat.handle("drummap ride 36")
        chat.handle("put beat 0 kick")
        chat.handle("drummap ride 51")
        chat.handle("drummap kick 40")
        for _ in range(2):
            chat.handle("undo")
            assert self._notes(chat) == {0: [40]}

    def test_undo_after_reset_converts_to_gm_notes(self, beat_chat):
        beat_chat.handle("drummap hihat 44")
        beat_chat.handle("drummap reset")
        beat_chat.handle("undo")
        assert self._notes(beat_chat) == {0: [36], 8: [42]}

    def test_undo_leaves_melodic_pattern_alone(self, beat_chat):
        beat_chat.handle("new riff 16 0")
        beat_chat.seq.patterns["riff"].set_step(0, 42)
        beat_chat.handle("drummap hihat 44")
        beat_chat.handle("undo")
        assert self._notes(beat_chat, "riff") == {0: [42]}


# ── Track-level params, reset and attack ───────────────────────────────────


class TestDrumTrackControls:
    @staticmethod
    def _peak(patch: dict, frames: int = 1024) -> float:
        from audio.synths.drum import DrumVoice

        voice = DrumVoice(note=36, velocity=100, patch=patch)
        return float(np.max(np.abs(voice.render(frames))))

    def test_set_volume_zero_silences_drums(self, chat):
        chat.handle("@drums set volume 0")
        assert self._peak(chat.seq.tracks["drums"].patch) == 0.0

    def test_track_volume_scales_output(self, chat):
        patch = chat.seq.tracks["drums"].patch
        patch["kick"]["click"] = 0.0  # the click is random noise; drop it to compare levels
        full = self._peak(patch)
        chat.handle("@drums set volume 0.5")
        assert self._peak(patch) == pytest.approx(full / 2)

    def test_reset_restores_default_kit(self, chat):
        from audio.synths.drum import DEFAULT_808_KIT

        chat.handle("@drums kit kick decay 0.9")
        chat.handle("@drums set volume 0.2")
        chat.handle("@drums reset")
        assert chat.seq.tracks["drums"].patch == {**DEFAULT_808_KIT, "volume": 1.0}

    def test_reset_never_exposes_a_patch_without_the_kit(self, chat):
        """The playback thread can snapshot track.patch at any point during a reset."""
        track = chat.seq.tracks["drums"]
        published: list[dict] = []

        class RecordingTrack(type(track)):
            def __setattr__(self, name, value):
                if name == "patch":
                    published.append(dict(value))
                super().__setattr__(name, value)

        track.__class__ = RecordingTrack
        chat.handle("@drums reset")
        assert published
        assert all("kick" in patch for patch in published)

    def test_edits_after_reset_do_not_change_default_kit(self, chat):
        from audio.synths.drum import DEFAULT_808_KIT

        chat.handle("@drums reset")
        chat.handle("@drums kit kick decay 0.9")
        assert DEFAULT_808_KIT["kick"]["decay"] == pytest.approx(0.4)

    def test_attack_fades_sound_in(self, chat):
        patch = chat.seq.tracks["drums"].patch
        fast = self._peak(patch, frames=480)
        chat.handle("@drums kit kick attack 0.1")  # 4800 samples at 48 kHz
        assert self._peak(patch, frames=480) < fast * 0.2

    def test_attack_ramp_continues_across_blocks(self, chat):
        """The fade-in must not restart at each audio block."""
        from audio.synths.drum import DrumVoice

        patch = chat.seq.tracks["drums"].patch
        patch["kick"]["click"] = 0.0
        patch["kick"]["attack"] = 0.02
        whole = DrumVoice(note=36, velocity=100, patch=patch).render(1024)
        voice = DrumVoice(note=36, velocity=100, patch=patch)
        blocks = np.concatenate([voice.render(256) for _ in range(4)])
        assert np.allclose(whole, blocks)

    def test_zero_attack_starts_at_full_level(self, chat):
        patch = chat.seq.tracks["drums"].patch
        patch["cowbell"]["attack"] = 0.0
        from audio.synths.drum import DrumVoice

        voice = DrumVoice(note=56, velocity=127, patch=patch)
        assert np.max(np.abs(voice.render(1))) > 0.1


# ── Registration ───────────────────────────────────────────────────────────


class TestDrumRegistration:
    def test_drum_voice_is_registered(self):
        from audio.registry import get_voice

        cls = get_voice("drum")
        assert cls is not None
        assert cls.SYNTH_NAME == "drum"

    def test_new_drum_map_entries(self):
        from core.constants import DRUM_MAP

        assert DRUM_MAP["hiconga"] == 62
        assert DRUM_MAP["midconga"] == 63
        assert DRUM_MAP["loconga"] == 64
        assert DRUM_MAP["maracas"] == 70
        assert DRUM_MAP["claves"] == 75


# ── Kit Commands ───────────────────────────────────────────────────────────


class TestKitCommands:
    @pytest.fixture()
    def chat(self):
        from core.interface import CommandInterface

        ci = CommandInterface(FakeMidiOutput())
        ci.handle("mktrack drums audio")
        ci.handle("instrument drums drum")
        return ci

    def test_kit_list(self, chat):
        _, output = chat.handle("@drums kit")
        text = "\n".join(output)
        assert "kick" in text
        assert "snare" in text

    def test_kit_show_sound(self, chat):
        _, output = chat.handle("@drums kit kick")
        text = "\n".join(output)
        assert "decay" in text
        assert "pitch" in text

    def test_kit_set_param(self, chat):
        _, output = chat.handle("@drums kit kick decay 0.5")
        text = "\n".join(output)
        assert "0.5" in text
        assert chat.seq.tracks["drums"].patch["kick"]["decay"] == pytest.approx(0.5)

    def test_kit_set_engine(self, chat):
        _, output = chat.handle("@drums kit kick engine sample")
        text = "\n".join(output)
        assert "sample" in text
        assert chat.seq.tracks["drums"].patch["kick"]["engine"] == "sample"

    def test_kit_unknown_sound(self, chat):
        _, output = chat.handle("@drums kit bogus decay 0.5")
        text = "\n".join(output)
        assert "not found" in text.lower() or "unknown" in text.lower()

    def test_kit_synth_mode(self, chat):
        """Kit command works in synth mode without @ prefix."""
        chat.handle("synth drums")
        _, output = chat.handle("kit kick decay 0.6")
        text = "\n".join(output)
        assert "0.6" in text
        chat.handle("exit")


class TestKitValidation:
    @pytest.mark.parametrize(
        ("sound", "param", "bad_value"),
        [
            ("kick", "volume", "bad"),
            ("kick", "volume", "nan"),
            ("clap", "hp_freq", "0"),
            ("snare", "noise_cutoff", "0"),
            ("hihat", "resonance", "-0.05"),
        ],
    )
    def test_invalid_value_keeps_previous(self, chat, sound, param, bad_value):
        before = chat.seq.tracks["drums"].patch[sound][param]
        _, output = chat.handle(f"@drums kit {sound} {param} {bad_value}")
        assert f"Error setting '{param}'" in "\n".join(output)
        assert chat.seq.tracks["drums"].patch[sound][param] == before

    def test_unknown_param_is_rejected(self, chat):
        _, output = chat.handle("@drums kit kick decya 0.5")
        assert "Unknown param 'decya'" in "\n".join(output)
        assert "decya" not in chat.seq.tracks["drums"].patch["kick"]

    def test_unmatched_trailing_param_is_an_error(self, chat):
        before = copy.deepcopy(chat.seq.tracks["drums"].patch["kick"])
        _, output = chat.handle("@drums kit kick decay 0.5 pan")
        assert "Usage" in "\n".join(output)
        assert chat.seq.tracks["drums"].patch["kick"] == before

    def test_default_kit_is_valid(self):
        from audio.synths.drum import DEFAULT_808_KIT, KIT_PARAMS

        for slot in DEFAULT_808_KIT.values():
            for name, value in slot.items():
                assert KIT_PARAMS[name].validate(str(value)) == value

    @pytest.mark.parametrize("limit", ["min", "max"])
    def test_every_engine_renders_at_param_limits(self, limit):
        """The declared ranges exist so that no accepted value can break the audio thread."""
        from audio.synths.drum import KIT_PARAMS, DrumVoice
        from audio.synths.drum.engines import ENGINE_REGISTRY

        numeric = {n: p for n, p in KIT_PARAMS.items() if n not in ("engine", "file")}
        slot = {name: getattr(param, limit) for name, param in numeric.items()}
        for engine in ENGINE_REGISTRY:
            kit = {"kick": {**slot, "engine": engine}}
            assert np.all(np.isfinite(DrumVoice(36, 127, kit).render(1024))), engine


# ── Instrument Assignment ──────────────────────────────────────────────────


class TestDrumInstrumentAssignment:
    def test_instrument_drum_populates_kit(self):
        from core.interface import CommandInterface

        ci = CommandInterface(FakeMidiOutput())
        ci.handle("mktrack drums audio")
        ci.handle("instrument drums drum")
        kit = ci.seq.tracks["drums"].patch
        assert "kick" in kit
        assert "snare" in kit
        assert isinstance(kit["kick"], dict)
        assert kit["kick"]["engine"] == "pitch_sweep"

    def test_instrument_drum_preserves_existing_kit(self):
        """If patch already has kit data, don't overwrite."""
        from core.interface import CommandInterface

        ci = CommandInterface(FakeMidiOutput())
        ci.handle("mktrack drums audio")
        ci.handle("instrument drums drum")
        ci.seq.tracks["drums"].patch["kick"]["decay"] = 0.99
        # Re-assign same instrument
        ci.handle("instrument drums drum")
        assert ci.seq.tracks["drums"].patch["kick"]["decay"] == pytest.approx(0.99)

    def test_instrument_non_drum_does_not_populate_kit(self):
        from core.interface import CommandInterface

        ci = CommandInterface(FakeMidiOutput())
        ci.handle("mktrack bass audio")
        ci.handle("instrument bass sine")
        patch = ci.seq.tracks["bass"].patch
        assert "kick" not in patch
