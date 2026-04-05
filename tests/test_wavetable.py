"""Tests for the wavetable synthesis voice."""

import numpy as np
import pytest

from audio.synths.wavetable import TEXTURE_PRESETS, WavetableVoice


class TestWavetableVoice:
    """Core wavetable voice tests."""

    def test_renders_stereo(self):
        voice = WavetableVoice(60, 100)
        buf = voice.render(256)
        assert buf.shape == (256, 2)
        assert buf.dtype == np.float32

    def test_produces_audio(self):
        voice = WavetableVoice(60, 100)
        buf = voice.render(256)
        assert np.max(np.abs(buf)) > 0.01

    def test_release_deactivates(self):
        voice = WavetableVoice(60, 100, {"attack": 0.001, "decay": 0.01,
                                          "sustain": 0.5, "release": 0.01})
        voice.render(256)
        voice.release()
        for _ in range(100):
            voice.render(256)
        assert voice.is_done

    def test_position_changes_timbre(self):
        """Different table positions should produce different waveforms."""
        v1 = WavetableVoice(60, 100, {"position": 0.0})   # sine
        v2 = WavetableVoice(60, 100, {"position": 0.5})   # mid-table
        buf1 = v1.render(1024)
        buf2 = v2.render(1024)
        assert not np.allclose(buf1, buf2, atol=0.01)

    def test_sweep_changes_over_time(self):
        """With sweep, the timbre should evolve."""
        static = WavetableVoice(60, 100, {"position": 0.0, "sweep": 0.0})
        moving = WavetableVoice(60, 100, {"position": 0.0, "sweep": 0.8,
                                           "sweep_time": 0.5})
        # Render early
        buf_s1 = static.render(512)
        buf_m1 = moving.render(512)
        # Early samples should be similar (both start at position 0)
        # But later samples diverge as sweep progresses
        static.render(4096)
        moving.render(4096)
        buf_s2 = static.render(512)
        buf_m2 = moving.render(512)
        # Static should stay similar; moving should have changed
        rms_diff_early = np.sqrt(np.mean((buf_s1[:, 0] - buf_m1[:, 0]) ** 2))
        rms_diff_late = np.sqrt(np.mean((buf_s2[:, 0] - buf_m2[:, 0]) ** 2))
        assert rms_diff_late > rms_diff_early

    def test_detune_creates_stereo(self):
        """With detune, left and right channels should differ."""
        voice = WavetableVoice(60, 100, {"detune": 10.0})
        buf = voice.render(1024)
        # Left and right should be different due to detuned oscillators
        assert not np.allclose(buf[:, 0], buf[:, 1], atol=0.001)

    def test_no_detune_mono(self):
        """Without detune, left and right should be identical."""
        voice = WavetableVoice(60, 100, {"detune": 0.0})
        buf = voice.render(1024)
        np.testing.assert_array_equal(buf[:, 0], buf[:, 1])

    def test_volume_scales_output(self):
        loud = WavetableVoice(60, 100, {"volume": 1.0})
        quiet = WavetableVoice(60, 100, {"volume": 0.3})
        buf_loud = loud.render(512)
        buf_quiet = quiet.render(512)
        rms_loud = np.sqrt(np.mean(buf_loud[:, 0] ** 2))
        rms_quiet = np.sqrt(np.mean(buf_quiet[:, 0] ** 2))
        assert rms_loud > rms_quiet * 2

    def test_synth_name(self):
        assert WavetableVoice.SYNTH_NAME == "wave"

    def test_position_zero_is_sine(self):
        """Position 0 should be a pure sine wave."""
        voice = WavetableVoice(60, 100, {"position": 0.0, "attack": 0.001,
                                          "decay": 10.0, "sustain": 1.0})
        # Skip attack transient
        voice.render(256)
        buf = voice.render(2048)
        # FFT should show fundamental dominates
        spectrum = np.abs(np.fft.rfft(buf[:, 0]))
        fundamental_idx = np.argmax(spectrum[1:]) + 1
        # Energy should be concentrated at fundamental
        total_energy = np.sum(spectrum[1:] ** 2)
        fund_energy = spectrum[fundamental_idx] ** 2
        assert fund_energy / total_energy > 0.8


class TestWavetableRegistration:
    def test_wave_is_registered(self):
        from audio.registry import get_voice
        assert get_voice("wave") is WavetableVoice


class TestWavetableSemanticParams:
    def test_texture_sets_params(self):
        patch = {"position": 0.0, "sweep": 0.0, "sweep_time": 1.0}
        desc, changed = WavetableVoice.apply_semantic("texture", "digital", patch)
        assert patch["position"] == 0.85
        assert patch["sweep"] == 0.15
        assert "position" in changed

    def test_texture_invalid(self):
        patch = {}
        with pytest.raises(ValueError, match="must be one of"):
            WavetableVoice.apply_semantic("texture", "invalid", patch)

    def test_movement_maps_to_sweep(self):
        patch = {"sweep": 0.0}
        WavetableVoice.apply_semantic("movement", "0.7", patch)
        assert patch["sweep"] == pytest.approx(0.7)

    def test_warmth_maps_to_position(self):
        patch = {"position": 0.5}
        WavetableVoice.apply_semantic("warmth", "1.0", patch)
        # Full warmth = position 0 (sine)
        assert patch["position"] == pytest.approx(0.0)

    def test_warmth_zero_is_bright(self):
        patch = {"position": 0.0}
        WavetableVoice.apply_semantic("warmth", "0.0", patch)
        assert patch["position"] == pytest.approx(0.85)

    def test_all_texture_presets_valid(self):
        for name in TEXTURE_PRESETS:
            patch = {}
            WavetableVoice.apply_semantic("texture", name, patch)
            for key in TEXTURE_PRESETS[name]:
                assert key in patch
