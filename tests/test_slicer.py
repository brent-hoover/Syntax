"""Tests for the slicer (loop chopper) voice."""

import numpy as np
import pytest
import soundfile as sf

from audio.synths.slicer import SlicerVoice


class TestSlicerVoice:
    """Core slicer voice tests."""

    def test_renders_stereo(self):
        voice = SlicerVoice(60, 100)
        buf = voice.render(256)
        assert buf.shape == (256, 2)
        assert buf.dtype == np.float32

    def test_no_file_renders_silence(self):
        voice = SlicerVoice(60, 100)
        buf = voice.render(256)
        assert np.max(np.abs(buf)) == 0.0

    @pytest.mark.parametrize("sample_rate", [44100, 48000])
    def test_zero_length_file_is_done(self, tmp_path, sample_rate):
        """A valid file with no frames has nothing to play, whatever its sample rate."""
        empty_file = tmp_path / "empty.wav"
        sf.write(str(empty_file), np.zeros(0, dtype=np.float32), sample_rate)
        assert SlicerVoice(36, 100, {"file": str(empty_file)}).is_done

    @pytest.mark.parametrize("filepath", ["", "/no/such/file.wav"])
    def test_voice_without_sample_is_done(self, filepath):
        assert SlicerVoice(36, 100, {"file": filepath}).is_done

    def test_release_of_silent_voice_keeps_it_done(self):
        """Note-off can reach a voice that had nothing to play before it is discarded."""
        voice = SlicerVoice(36, 100)
        voice.release()
        assert voice.is_done

    def test_synth_name(self):
        assert SlicerVoice.SYNTH_NAME == "slicer"


class TestSlicePlayback:
    """Tests using synthetic audio data injected into the cache."""

    @pytest.fixture(autouse=True)
    def _inject_test_audio(self):
        """Inject a synthetic sample into the cache.

        Creates 4800 samples (0.1s at 48kHz) with 4 distinct slices:
        slice 0 = sine 440Hz, slice 1 = sine 880Hz,
        slice 2 = sine 220Hz, slice 3 = sine 660Hz.
        """
        sr = 48000
        slice_len = 1200  # 4800 / 4
        t0 = np.arange(slice_len) / sr
        t1 = np.arange(slice_len) / sr
        t2 = np.arange(slice_len) / sr
        t3 = np.arange(slice_len) / sr
        data = np.concatenate(
            [
                np.sin(2 * np.pi * 440 * t0),
                np.sin(2 * np.pi * 880 * t1),
                np.sin(2 * np.pi * 220 * t2),
                np.sin(2 * np.pi * 660 * t3),
            ]
        ).astype(np.float32)
        SlicerVoice._cache["test_loop.wav"] = data
        yield
        SlicerVoice._cache.pop("test_loop.wav", None)

    def _make_voice(self, note: int, **overrides) -> SlicerVoice:
        patch = {"file": "test_loop.wav", "slices": 4.0, "root_note": 36.0}
        patch.update(overrides)
        return SlicerVoice(note, 100, patch)

    def test_produces_audio(self):
        voice = self._make_voice(36)  # slice 0
        buf = voice.render(512)
        assert np.max(np.abs(buf)) > 0.01

    def test_different_slices_differ(self):
        v0 = self._make_voice(36)  # slice 0 (440Hz)
        v1 = self._make_voice(37)  # slice 1 (880Hz)
        buf0 = v0.render(512)
        buf1 = v1.render(512)
        assert not np.allclose(buf0, buf1, atol=0.01)

    def test_out_of_range_note_silent(self):
        voice = self._make_voice(40)  # slice 4, only 0-3 valid
        buf = voice.render(256)
        assert np.max(np.abs(buf)) == 0.0
        assert voice.is_done

    def test_below_root_silent(self):
        voice = self._make_voice(35)  # below root_note 36
        buf = voice.render(256)
        assert np.max(np.abs(buf)) == 0.0
        assert voice.is_done

    def test_slice_ends_naturally(self):
        """Voice should deactivate after playing through the slice."""
        voice = self._make_voice(36)
        for _ in range(20):
            voice.render(256)
        assert voice.is_done

    def test_volume_scales_output(self):
        loud = self._make_voice(36, volume=1.0)
        quiet = self._make_voice(36, volume=0.3)
        buf_loud = loud.render(512)
        buf_quiet = quiet.render(512)
        rms_loud = np.sqrt(np.mean(buf_loud[:, 0] ** 2))
        rms_quiet = np.sqrt(np.mean(buf_quiet[:, 0] ** 2))
        assert rms_loud > rms_quiet * 2

    def test_release_deactivates(self):
        voice = self._make_voice(36)
        voice.render(128)
        voice.release()
        for _ in range(20):
            voice.render(256)
        assert voice.is_done

    def test_pitch_up_shorter_playback(self):
        """Pitch +12 (octave up) should play at 2x speed, ending sooner."""
        normal = self._make_voice(36, pitch=0.0)
        pitched = self._make_voice(36, pitch=12.0)
        # At 2x speed, 1200-sample slice finishes in ~600 samples (3x256=768)
        for _ in range(3):
            pitched.render(256)
        assert pitched.is_done
        # Normal at 1x needs 1200 samples — 3x256=768 is not enough
        for _ in range(3):
            normal.render(256)
        assert not normal.is_done

    def test_reverse_plays_backwards(self):
        """Reverse should produce different output than forward."""
        fwd = self._make_voice(36, reverse="off")
        rev = self._make_voice(36, reverse="on")
        buf_fwd = fwd.render(512)
        buf_rev = rev.render(512)
        assert not np.allclose(buf_fwd, buf_rev, atol=0.01)

    def test_reverse_produces_audio(self):
        voice = self._make_voice(36, reverse="on")
        buf = voice.render(512)
        assert np.max(np.abs(buf)) > 0.01


class TestSlicerSemanticParams:
    def test_speed_normal(self):
        patch = {"pitch": 0.0}
        SlicerVoice.apply_semantic("speed", "0.5", patch)
        assert patch["pitch"] == pytest.approx(0.0)

    def test_speed_fast(self):
        patch = {"pitch": 0.0}
        SlicerVoice.apply_semantic("speed", "1.0", patch)
        assert patch["pitch"] == pytest.approx(12.0)

    def test_speed_slow(self):
        patch = {"pitch": 0.0}
        SlicerVoice.apply_semantic("speed", "0.0", patch)
        assert patch["pitch"] == pytest.approx(-12.0)

    def test_speed_invalid(self):
        patch = {}
        with pytest.raises(ValueError, match="must be 0.0-1.0"):
            SlicerVoice.apply_semantic("speed", "1.5", patch)

    def test_chop_sets_slices(self):
        patch = {"slices": 16.0}
        SlicerVoice.apply_semantic("chop", "32", patch)
        assert patch["slices"] == 32.0

    def test_chop_invalid(self):
        patch = {}
        with pytest.raises(ValueError, match="must be one of"):
            SlicerVoice.apply_semantic("chop", "7", patch)

    def test_all_chop_values_valid(self):
        from audio.synths.slicer import CHOP_VALUES

        for name in CHOP_VALUES:
            patch = {}
            SlicerVoice.apply_semantic("chop", name, patch)
            assert patch["slices"] == float(CHOP_VALUES[name])

    def test_unknown_semantic_raises(self):
        with pytest.raises(ValueError, match="Unknown semantic param"):
            SlicerVoice.apply_semantic("invalid", "1", {})


class TestSlicerRegistration:
    def test_slicer_is_registered(self):
        from audio.registry import get_voice

        assert get_voice("slicer") is SlicerVoice
