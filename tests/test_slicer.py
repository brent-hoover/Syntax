"""Tests for the slicer (loop chopper) voice."""

import numpy as np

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

    def test_synth_name(self):
        assert SlicerVoice.SYNTH_NAME == "slicer"
