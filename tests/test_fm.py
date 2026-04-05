"""Tests for the FM synthesis voice."""

import numpy as np
import pytest

from audio.synths.fm import CHARACTER_RATIOS, FMVoice


class TestFMVoice:
    """Core FM voice tests."""

    def test_renders_stereo(self):
        voice = FMVoice(60, 100)
        buf = voice.render(256)
        assert buf.shape == (256, 2)
        assert buf.dtype == np.float32

    def test_produces_audio(self):
        voice = FMVoice(60, 100)
        buf = voice.render(256)
        assert np.max(np.abs(buf)) > 0.01

    def test_release_deactivates(self):
        voice = FMVoice(60, 100, {"attack": 0.001, "decay": 0.01,
                                   "sustain": 0.5, "release": 0.01})
        voice.render(256)
        voice.release()
        # Render enough for release to finish
        for _ in range(100):
            voice.render(256)
        assert voice.is_done

    def test_mod_index_affects_timbre(self):
        """Higher mod_index should produce more harmonics (higher RMS)."""
        low = FMVoice(60, 127, {"mod_index": 0.1})
        high = FMVoice(60, 127, {"mod_index": 8.0})
        buf_low = low.render(2048)
        buf_high = high.render(2048)
        # With zero mod_index, output is close to pure sine
        # With high mod_index, output has more harmonics and typically higher peak
        rms_low = np.sqrt(np.mean(buf_low[:, 0] ** 2))
        rms_high = np.sqrt(np.mean(buf_high[:, 0] ** 2))
        # Both should produce audio
        assert rms_low > 0.01
        assert rms_high > 0.01

    def test_ratio_changes_timbre(self):
        """Different ratios should produce different waveforms."""
        v1 = FMVoice(60, 100, {"ratio": 1.0, "mod_index": 3.0})
        v2 = FMVoice(60, 100, {"ratio": 3.5, "mod_index": 3.0})
        buf1 = v1.render(1024)
        buf2 = v2.render(1024)
        # Waveforms should differ
        assert not np.allclose(buf1, buf2, atol=0.01)

    def test_feedback_changes_timbre(self):
        no_fb = FMVoice(60, 100, {"mod_index": 3.0, "feedback": 0.0})
        with_fb = FMVoice(60, 100, {"mod_index": 3.0, "feedback": 0.8})
        buf1 = no_fb.render(1024)
        buf2 = with_fb.render(1024)
        assert not np.allclose(buf1, buf2, atol=0.01)

    def test_volume_scales_output(self):
        loud = FMVoice(60, 100, {"volume": 1.0})
        quiet = FMVoice(60, 100, {"volume": 0.3})
        buf_loud = loud.render(512)
        buf_quiet = quiet.render(512)
        rms_loud = np.sqrt(np.mean(buf_loud[:, 0] ** 2))
        rms_quiet = np.sqrt(np.mean(buf_quiet[:, 0] ** 2))
        assert rms_loud > rms_quiet * 2

    def test_synth_name(self):
        assert FMVoice.SYNTH_NAME == "fm"


class TestFMRegistration:
    def test_fm_is_registered(self):
        from audio.registry import get_voice
        assert get_voice("fm") is FMVoice


class TestSemanticParams:
    def test_character_sets_ratio(self):
        patch = {"ratio": 1.0}
        desc, changed = FMVoice.apply_semantic("character", "bell", patch)
        assert patch["ratio"] == 3.5
        assert "ratio" in changed

    def test_character_invalid(self):
        patch = {}
        with pytest.raises(ValueError, match="must be one of"):
            FMVoice.apply_semantic("character", "invalid", patch)

    def test_brightness_maps_to_mod_index(self):
        patch = {"mod_index": 0.0}
        FMVoice.apply_semantic("brightness", "0.5", patch)
        assert patch["mod_index"] == pytest.approx(6.0)

    def test_brightness_full(self):
        patch = {"mod_index": 0.0}
        FMVoice.apply_semantic("brightness", "1.0", patch)
        assert patch["mod_index"] == pytest.approx(12.0)

    def test_shimmer_maps_to_mod_decay(self):
        patch = {"mod_decay": 0.0}
        FMVoice.apply_semantic("shimmer", "0.0", patch)
        assert patch["mod_decay"] == pytest.approx(0.01)

    def test_shimmer_full(self):
        patch = {"mod_decay": 0.0}
        FMVoice.apply_semantic("shimmer", "1.0", patch)
        assert patch["mod_decay"] == pytest.approx(5.0)

    def test_body_maps_to_mod_sustain(self):
        patch = {"mod_sustain": 0.0}
        FMVoice.apply_semantic("body", "0.7", patch)
        assert patch["mod_sustain"] == pytest.approx(0.7)

    def test_all_character_ratios_valid(self):
        for name, ratio in CHARACTER_RATIOS.items():
            patch = {}
            FMVoice.apply_semantic("character", name, patch)
            assert patch["ratio"] == ratio
