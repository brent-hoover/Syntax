"""Tests for the Karplus-Strong pluck voice."""

import numpy as np
import pytest

from audio.synths.pluck import MATERIAL_PRESETS, PluckVoice


class TestPluckVoice:
    """Core pluck voice tests."""

    def test_renders_stereo(self):
        voice = PluckVoice(60, 100)
        buf = voice.render(256)
        assert buf.shape == (256, 2)
        assert buf.dtype == np.float32

    def test_produces_audio(self):
        voice = PluckVoice(60, 100)
        buf = voice.render(256)
        assert np.max(np.abs(buf)) > 0.01

    def test_naturally_decays(self):
        """Pluck should decay over time without needing release."""
        voice = PluckVoice(60, 100, {"damping": 0.5})
        early = voice.render(512)
        # Render enough for natural decay
        for _ in range(200):
            voice.render(512)
        late = voice.render(512)
        rms_early = np.sqrt(np.mean(early[:, 0] ** 2))
        rms_late = np.sqrt(np.mean(late[:, 0] ** 2))
        assert rms_early > rms_late * 2

    def test_release_deactivates(self):
        voice = PluckVoice(60, 100)
        voice.render(256)
        voice.release()
        # 50ms fade at 48kHz = ~2400 samples
        for _ in range(20):
            voice.render(256)
        assert voice.is_done

    def test_damping_affects_decay(self):
        """Higher damping should produce faster decay."""
        low_damp = PluckVoice(60, 100, {"damping": 0.05})
        high_damp = PluckVoice(60, 100, {"damping": 0.8})
        # Skip initial transient
        low_damp.render(2048)
        high_damp.render(2048)
        # Compare RMS after some time
        buf_low = low_damp.render(2048)
        buf_high = high_damp.render(2048)
        rms_low = np.sqrt(np.mean(buf_low[:, 0] ** 2))
        rms_high = np.sqrt(np.mean(buf_high[:, 0] ** 2))
        assert rms_low > rms_high

    def test_brightness_affects_timbre(self):
        """Different brightness should produce different waveforms."""
        dark = PluckVoice(60, 100, {"brightness": 0.1})
        bright = PluckVoice(60, 100, {"brightness": 1.0})
        buf_dark = dark.render(1024)
        buf_bright = bright.render(1024)
        assert not np.allclose(buf_dark, buf_bright, atol=0.01)

    def test_pick_pos_affects_timbre(self):
        """Different pick positions should produce different waveforms."""
        bridge = PluckVoice(60, 100, {"pick_pos": 0.05})
        middle = PluckVoice(60, 100, {"pick_pos": 0.5})
        buf_bridge = bridge.render(1024)
        buf_middle = middle.render(1024)
        assert not np.allclose(buf_bridge, buf_middle, atol=0.01)

    def test_volume_scales_output(self):
        loud = PluckVoice(60, 100, {"volume": 1.0})
        quiet = PluckVoice(60, 100, {"volume": 0.3})
        buf_loud = loud.render(512)
        buf_quiet = quiet.render(512)
        rms_loud = np.sqrt(np.mean(buf_loud[:, 0] ** 2))
        rms_quiet = np.sqrt(np.mean(buf_quiet[:, 0] ** 2))
        assert rms_loud > rms_quiet * 2

    def test_synth_name(self):
        assert PluckVoice.SYNTH_NAME == "pluck"

    def test_low_note_renders(self):
        """Very low notes need large delay lines — should not crash."""
        voice = PluckVoice(24, 100)  # C1
        buf = voice.render(512)
        assert buf.shape == (512, 2)
        assert np.max(np.abs(buf)) > 0.001

    def test_high_note_renders(self):
        """Very high notes have tiny delay lines — should not crash."""
        voice = PluckVoice(96, 100)  # C7
        buf = voice.render(512)
        assert buf.shape == (512, 2)


class TestPluckRegistration:
    def test_pluck_is_registered(self):
        from audio.registry import get_voice

        assert get_voice("pluck") is PluckVoice


class TestPluckSemanticParams:
    def test_material_sets_params(self):
        patch = {"damping": 0.0, "brightness": 0.0, "stretch": 1.0}
        desc, changed = PluckVoice.apply_semantic("material", "steel", patch)
        assert patch["damping"] == 0.15
        assert patch["brightness"] == 0.9
        assert "damping" in changed
        assert "brightness" in changed

    def test_material_invalid(self):
        patch = {}
        with pytest.raises(ValueError, match="must be one of"):
            PluckVoice.apply_semantic("material", "invalid", patch)

    def test_size_maps_to_stretch_and_body(self):
        patch = {"stretch": 1.0, "body": 0.0}
        PluckVoice.apply_semantic("size", "0.5", patch)
        assert patch["stretch"] == pytest.approx(1.015)
        assert patch["body"] == pytest.approx(0.125)

    def test_size_zero(self):
        patch = {"stretch": 1.0, "body": 0.0}
        PluckVoice.apply_semantic("size", "0.0", patch)
        assert patch["stretch"] == pytest.approx(0.95)
        assert patch["body"] == pytest.approx(0.0)

    def test_pick_maps_to_pick_pos(self):
        patch = {"pick_pos": 0.5}
        PluckVoice.apply_semantic("pick", "1.0", patch)
        assert patch["pick_pos"] == pytest.approx(0.5)

    def test_pick_zero(self):
        patch = {"pick_pos": 0.5}
        PluckVoice.apply_semantic("pick", "0.0", patch)
        assert patch["pick_pos"] == pytest.approx(0.02)

    def test_all_material_presets_valid(self):
        for name in MATERIAL_PRESETS:
            patch = {}
            PluckVoice.apply_semantic("material", name, patch)
            for key in MATERIAL_PRESETS[name]:
                assert key in patch
