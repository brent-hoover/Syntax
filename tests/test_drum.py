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
