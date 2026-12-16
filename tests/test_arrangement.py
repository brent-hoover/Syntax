"""Tests for the arrangement data model and its integration with the sequencer."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from core.arrangement import Arrangement, AutomationPoint, AutomationTrack, Clip
from core.interface import CommandInterface
from tests.fake_midi_output import FakeMidiOutput


@pytest.fixture()
def chat():
    """Create a fresh CommandInterface for each test."""
    return CommandInterface(FakeMidiOutput())


def run(chat, cmd):
    """Run a command and return the output lines."""
    _, output = chat.handle(cmd)
    return output


# ── Clip ────────────────────────────────────────────────────────────────────


class TestClip:
    def test_clip_defaults(self):
        clip = Clip(pattern="drums")
        assert clip.pattern == "drums"
        assert clip.start == 0
        assert clip.end is None
        assert clip.volume == 1.0
        assert clip.pan == 0.0
        assert clip.time_sig == "4/4"
        assert clip.muted is False

    def test_clip_serialization(self):
        """Round-trip Clip.to_dict() / Clip.from_dict()."""
        clip = Clip(
            pattern="bass",
            start=4,
            end=12,
            volume=0.8,
            pan=-0.5,
            time_sig="3/4",
            muted=True,
        )
        d = clip.to_dict()
        restored = Clip.from_dict(d)
        assert restored.pattern == "bass"
        assert restored.start == 4
        assert restored.end == 12
        assert restored.volume == 0.8
        assert restored.pan == -0.5
        assert restored.time_sig == "3/4"
        assert restored.muted is True

    def test_clip_from_dict_defaults(self):
        """from_dict with minimal data uses defaults."""
        clip = Clip.from_dict({"pattern": "lead"})
        assert clip.start == 0
        assert clip.end is None
        assert clip.volume == 1.0


# ── Arrangement ─────────────────────────────────────────────────────────────


class TestArrangement:
    def test_set_get_clear(self):
        """Set a clip, verify it's retrievable, clear it, verify it's gone."""
        arr = Arrangement()
        clip = Clip(pattern="drums")
        arr.set_clip(0, "drums_track", clip)

        assert arr.clips[0]["drums_track"] is clip

        arr.clear_clip(0, "drums_track")
        assert 0 not in arr.clips  # measure dict cleaned up

    def test_clear_nonexistent_is_noop(self):
        """Clearing a clip that doesn't exist doesn't raise."""
        arr = Arrangement()
        arr.clear_clip(5, "nope")  # should not raise

    def test_clear_keeps_other_tracks(self):
        """Clearing one track in a measure preserves other tracks."""
        arr = Arrangement()
        arr.set_clip(0, "drums", Clip(pattern="drums"))
        arr.set_clip(0, "bass", Clip(pattern="bass"))
        arr.clear_clip(0, "drums")

        assert "bass" in arr.clips[0]
        assert "drums" not in arr.clips[0]

    def test_arrangement_serialization(self):
        """Round-trip Arrangement.to_dict() / Arrangement.from_dict()."""
        arr = Arrangement(measure_steps=32)
        arr.set_clip(0, "drums", Clip(pattern="drums", start=0, end=15))
        arr.set_clip(1, "bass", Clip(pattern="bass", volume=0.7))
        arr.set_clip(0, "lead", Clip(pattern="lead", muted=True))

        d = arr.to_dict()
        # Measure keys should be strings for JSON compat
        assert "0" in d["clips"]
        assert "1" in d["clips"]

        # Verify JSON round-trip works
        json_str = json.dumps(d)
        d2 = json.loads(json_str)
        restored = Arrangement.from_dict(d2)

        assert restored.measure_steps == 32
        assert restored.clips[0]["drums"].pattern == "drums"
        assert restored.clips[0]["drums"].end == 15
        assert restored.clips[1]["bass"].volume == 0.7
        assert restored.clips[0]["lead"].muted is True


# ── AutomationTrack ─────────────────────────────────────────────────────────


class TestAutomationTrack:
    def test_automation_track_serialization(self):
        """Round-trip AutomationTrack.to_dict() / AutomationTrack.from_dict()."""
        at = AutomationTrack(
            name="~cutoff",
            target_track="lead",
            target_param="cutoff",
            points=[
                AutomationPoint(measure=0, step=0, value=0.0),
                AutomationPoint(measure=0, step=8, value=0.5),
                AutomationPoint(measure=1, step=0, value=1.0),
            ],
        )
        d = at.to_dict()
        restored = AutomationTrack.from_dict(d)

        assert restored.name == "~cutoff"
        assert restored.target_track == "lead"
        assert restored.target_param == "cutoff"
        assert len(restored.points) == 3
        assert restored.points[0].measure == 0
        assert restored.points[0].step == 0
        assert restored.points[0].value == 0.0
        assert restored.points[2].value == 1.0

    def test_automation_track_empty_points(self):
        """AutomationTrack with no points serializes correctly."""
        at = AutomationTrack(name="~vol", target_track="bass", target_param="volume")
        d = at.to_dict()
        restored = AutomationTrack.from_dict(d)
        assert restored.points == []


# ── Sequencer integration ───────────────────────────────────────────────────


class TestSequencerArrangement:
    def test_song_mode_flag_default(self, chat):
        """song_mode defaults to False."""
        assert chat.seq.song_mode is False

    def test_song_mode_flag_set(self, chat):
        """song_mode can be toggled."""
        chat.seq.song_mode = True
        assert chat.seq.song_mode is True

    def test_arrangement_in_state(self, chat):
        """get_state() includes arrangement and song_mode."""
        state = chat.seq.get_state()
        assert "arrangement" in state
        assert "song_mode" in state
        assert state["song_mode"] is False

    def test_save_load_arrangement(self, chat):
        """Save a session with an arrangement, load it back, verify preserved."""
        # Create a pattern and arrangement
        run(chat, "new drums 16 9")
        chat.seq.arrangement.set_clip(0, "drums_track", Clip(pattern="drums", end=15))
        chat.seq.arrangement.set_clip(1, "drums_track", Clip(pattern="drums", volume=0.8))
        chat.seq.song_mode = True

        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "test_arr.json")
            run(chat, f"save {path}")

            # Create a fresh interface and load
            chat2 = CommandInterface(FakeMidiOutput())
            run(chat2, f"load {path}")

            assert chat2.seq.song_mode is True
            arr = chat2.seq.arrangement
            assert 0 in arr.clips
            assert arr.clips[0]["drums_track"].pattern == "drums"
            assert arr.clips[0]["drums_track"].end == 15
            assert arr.clips[1]["drums_track"].volume == 0.8

    def test_save_load_no_arrangement(self, chat):
        """Loading a file without arrangement data gives a fresh Arrangement."""
        run(chat, "new drums 16 9")

        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "test_no_arr.json")
            # Save, then manually strip arrangement from the file
            run(chat, f"save {path}")
            with open(path) as f:
                data = json.load(f)
            data.pop("arrangement", None)
            data.pop("song_mode", None)
            with open(path, "w") as f:
                json.dump(data, f)

            chat2 = CommandInterface(FakeMidiOutput())
            run(chat2, f"load {path}")
            assert chat2.seq.song_mode is False
            assert chat2.seq.arrangement.clips == {}
