"""Tests for drum synth voice and engines."""

from __future__ import annotations

from unittest.mock import MagicMock, patch as mock_patch

import numpy as np
import pytest

from audio.voice import Voice


@pytest.fixture(autouse=True)
def _set_sample_rate():
    Voice.SAMPLE_RATE = 48000
    yield


# ── Engine base ──────────────────────────────────────────────────────────────


class TestDrumEngineBase:
    def test_engine_registry_has_all_engines(self):
        from audio.synths.drum.engines import ENGINE_REGISTRY

        expected = {
            "pitch_sweep", "tone_noise", "metallic", "noise_burst",
            "dual_osc", "ping", "sample",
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

        engine = PitchSweepEngine(note=36, velocity=100, params={
            "pitch": -12.0, "decay": 0.4,
            "sweep_range": 105.0, "sweep_time": 0.08, "click": 0.5,
        })
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert buf.dtype == np.float32
        assert np.max(np.abs(buf)) > 0.01

    def test_goes_silent(self):
        from audio.synths.drum.engines.pitch_sweep import PitchSweepEngine

        engine = PitchSweepEngine(note=36, velocity=100, params={
            "pitch": 0.0, "decay": 0.01, "sweep_range": 50.0,
            "sweep_time": 0.01, "click": 0.0,
        })
        for _ in range(100):
            engine.render(256)
            if engine.is_done:
                break
        assert engine.is_done

    def test_pitch_affects_frequency(self):
        from audio.synths.drum.engines.pitch_sweep import PitchSweepEngine

        params_low = {"pitch": -12.0, "decay": 0.3, "sweep_range": 50.0,
                      "sweep_time": 0.05, "click": 0.0}
        params_high = {"pitch": 12.0, "decay": 0.3, "sweep_range": 50.0,
                       "sweep_time": 0.05, "click": 0.0}
        eng_low = PitchSweepEngine(note=36, velocity=100, params=params_low)
        eng_high = PitchSweepEngine(note=36, velocity=100, params=params_high)
        buf_low = eng_low.render(1024)
        buf_high = eng_high.render(1024)
        assert not np.allclose(buf_low, buf_high)


# ── ToneNoiseEngine ─────────────────────────────────────────────────────────


class TestToneNoiseEngine:
    def test_render_produces_audio(self):
        from audio.synths.drum.engines.tone_noise import ToneNoiseEngine

        engine = ToneNoiseEngine(note=38, velocity=100, params={
            "pitch": 0.0, "decay": 0.2, "noise_mix": 0.6,
            "tone_freq": 180.0, "noise_cutoff": 5000.0,
        })
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert buf.dtype == np.float32
        assert np.max(np.abs(buf)) > 0.01

    def test_noise_mix_affects_output(self):
        from audio.synths.drum.engines.tone_noise import ToneNoiseEngine

        np.random.seed(42)
        eng_tone = ToneNoiseEngine(note=38, velocity=100, params={
            "pitch": 0.0, "decay": 0.2, "noise_mix": 0.0,
            "tone_freq": 180.0, "noise_cutoff": 5000.0,
        })
        np.random.seed(42)
        eng_noise = ToneNoiseEngine(note=38, velocity=100, params={
            "pitch": 0.0, "decay": 0.2, "noise_mix": 1.0,
            "tone_freq": 180.0, "noise_cutoff": 5000.0,
        })
        buf_tone = eng_tone.render(1024)
        buf_noise = eng_noise.render(1024)
        assert not np.allclose(buf_tone, buf_noise)

    def test_goes_silent(self):
        from audio.synths.drum.engines.tone_noise import ToneNoiseEngine

        engine = ToneNoiseEngine(note=38, velocity=100, params={
            "pitch": 0.0, "decay": 0.01, "noise_mix": 0.5,
            "tone_freq": 180.0, "noise_cutoff": 5000.0,
        })
        for _ in range(100):
            engine.render(256)
            if engine.is_done:
                break
        assert engine.is_done


# ── MetallicEngine ──────────────────────────────────────────────────────────


class TestMetallicEngine:
    def test_render_produces_audio(self):
        from audio.synths.drum.engines.metallic import MetallicEngine

        engine = MetallicEngine(note=42, velocity=100, params={
            "pitch": 0.0, "decay": 0.08, "num_oscs": 6,
            "freq_base": 400.0, "freq_spread": 1.5,
            "bp_freq": 10000.0, "bp_q": 1.0,
        })
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert buf.dtype == np.float32
        assert np.max(np.abs(buf)) > 0.01

    def test_goes_silent(self):
        from audio.synths.drum.engines.metallic import MetallicEngine

        engine = MetallicEngine(note=42, velocity=100, params={
            "pitch": 0.0, "decay": 0.01, "num_oscs": 6,
            "freq_base": 400.0, "freq_spread": 1.5,
            "bp_freq": 10000.0, "bp_q": 1.0,
        })
        for _ in range(100):
            engine.render(256)
            if engine.is_done:
                break
        assert engine.is_done

    def test_longer_decay_for_open_hat(self):
        from audio.synths.drum.engines.metallic import MetallicEngine

        eng_closed = MetallicEngine(note=42, velocity=100, params={
            "pitch": 0.0, "decay": 0.08, "num_oscs": 6,
            "freq_base": 400.0, "freq_spread": 1.5,
            "bp_freq": 10000.0, "bp_q": 1.0,
        })
        eng_open = MetallicEngine(note=46, velocity=100, params={
            "pitch": 0.0, "decay": 0.5, "num_oscs": 6,
            "freq_base": 400.0, "freq_spread": 1.5,
            "bp_freq": 10000.0, "bp_q": 1.0,
        })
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

        engine = NoiseBurstEngine(note=39, velocity=100, params={
            "pitch": 0.0, "decay": 0.15, "bursts": 3,
            "burst_gap": 0.02, "hp_freq": 1000.0,
        })
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert buf.dtype == np.float32
        assert np.max(np.abs(buf)) > 0.01

    def test_single_burst_for_maracas(self):
        from audio.synths.drum.engines.noise_burst import NoiseBurstEngine

        engine = NoiseBurstEngine(note=70, velocity=100, params={
            "pitch": 0.0, "decay": 0.03, "bursts": 1,
            "burst_gap": 0.0, "hp_freq": 5000.0,
        })
        for _ in range(50):
            engine.render(256)
            if engine.is_done:
                break
        assert engine.is_done

    def test_multiple_bursts_create_clap_feel(self):
        from audio.synths.drum.engines.noise_burst import NoiseBurstEngine

        engine = NoiseBurstEngine(note=39, velocity=100, params={
            "pitch": 0.0, "decay": 0.15, "bursts": 3,
            "burst_gap": 0.015, "hp_freq": 1000.0,
        })
        gap_samples = int(3 * 0.015 * 48000)
        buf = engine.render(gap_samples + 256)
        assert np.max(np.abs(buf)) > 0.01


# ── DualOscEngine ───────────────────────────────────────────────────────────


class TestDualOscEngine:
    def test_render_produces_audio(self):
        from audio.synths.drum.engines.dual_osc import DualOscEngine

        engine = DualOscEngine(note=56, velocity=100, params={
            "pitch": 0.0, "decay": 0.3, "freq1": 560.0,
            "freq2": 845.0, "mix": 0.5,
        })
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert buf.dtype == np.float32
        assert np.max(np.abs(buf)) > 0.01

    def test_goes_silent(self):
        from audio.synths.drum.engines.dual_osc import DualOscEngine

        engine = DualOscEngine(note=56, velocity=100, params={
            "pitch": 0.0, "decay": 0.01, "freq1": 560.0,
            "freq2": 845.0, "mix": 0.5,
        })
        for _ in range(100):
            engine.render(256)
            if engine.is_done:
                break
        assert engine.is_done


# ── PingEngine ──────────────────────────────────────────────────────────────


class TestPingEngine:
    def test_render_produces_audio(self):
        from audio.synths.drum.engines.ping import PingEngine

        engine = PingEngine(note=37, velocity=100, params={
            "pitch": 12.0, "decay": 0.05, "click_mix": 0.3,
        })
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert buf.dtype == np.float32
        assert np.max(np.abs(buf)) > 0.01

    def test_very_short_claves(self):
        from audio.synths.drum.engines.ping import PingEngine

        engine = PingEngine(note=75, velocity=100, params={
            "pitch": 17.0, "decay": 0.03, "click_mix": 0.0,
        })
        for _ in range(50):
            engine.render(256)
            if engine.is_done:
                break
        assert engine.is_done


# ── SampleEngine ────────────────────────────────────────────────────────────


class TestSampleEngine:
    def test_empty_file_produces_silence(self):
        from audio.synths.drum.engines.sample import SampleEngine

        engine = SampleEngine(note=36, velocity=100, params={
            "file": "", "pitch": 0.0,
        })
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert np.allclose(buf, 0.0)
        assert engine.is_done

    def test_nonexistent_file_produces_silence(self):
        from audio.synths.drum.engines.sample import SampleEngine

        engine = SampleEngine(note=36, velocity=100, params={
            "file": "/nonexistent/path.wav", "pitch": 0.0,
        })
        buf = engine.render(256)
        assert buf.shape == (256,)
        assert np.allclose(buf, 0.0)
        assert engine.is_done

    def test_render_shape(self):
        from audio.synths.drum.engines.sample import SampleEngine

        engine = SampleEngine(note=36, velocity=100, params={
            "file": "", "pitch": 0.0,
        })
        buf = engine.render(512)
        assert buf.shape == (512,)
        assert buf.dtype == np.float32
