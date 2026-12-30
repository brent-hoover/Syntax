"""Tests for arranger-mode commands (Phase 5)."""

from __future__ import annotations

import pytest

from core.arrangement import Clip
from core.interface import CommandInterface
from tests.fake_midi_output import FakeMidiOutput


@pytest.fixture()
def chat():
    """Create a fresh CommandInterface with arranger mode active."""
    ci = CommandInterface(FakeMidiOutput())
    # Set up a pattern and track for testing
    run(ci, "new drums 16 9")
    run(ci, "mktrack perc")
    run(ci, "view arranger")
    return ci


def run(ci, cmd):
    """Run a command and return the output lines."""
    _, output = ci.handle(cmd)
    return output


# ── put ────────────────────────────────────────────────────────────────────


class TestArrangerPut:
    def test_put_places_clip(self, chat):
        out = run(chat, "put perc 0 drums")
        assert any("\u2713" in line for line in out)
        assert 0 in chat.seq.arrangement.clips
        assert "perc" in chat.seq.arrangement.clips[0]
        assert chat.seq.arrangement.clips[0]["perc"].pattern == "drums"

    def test_put_range(self, chat):
        run(chat, "put perc 0-3 drums")
        for bar in range(4):
            assert bar in chat.seq.arrangement.clips
            assert chat.seq.arrangement.clips[bar]["perc"].pattern == "drums"

    def test_put_missing_track(self, chat):
        out = run(chat, "put nonexistent 0 drums")
        assert any("not found" in line for line in out)

    def test_put_missing_pattern(self, chat):
        out = run(chat, "put perc 0 nonexistent")
        assert any("not found" in line for line in out)

    def test_put_too_few_args(self, chat):
        out = run(chat, "put perc")
        assert any("Usage" in line for line in out)

    def test_put_outside_arranger_falls_through(self):
        """In pattern mode, put should NOT be consumed by arranger handler."""
        ci = CommandInterface(FakeMidiOutput())
        run(ci, "new drums 16 9")
        # Pattern-mode put — should work as normal pattern put
        out = run(ci, "put drums 0 kick")
        # Should not error about track not found (that's arranger mode error)
        assert not any("Track" in line and "not found" in line for line in out)


# ── clear ──────────────────────────────────────────────────────────────────


class TestArrangerClear:
    def test_clear_removes_clip(self, chat):
        run(chat, "put perc 0 drums")
        assert 0 in chat.seq.arrangement.clips
        run(chat, "clear perc 0")
        assert 0 not in chat.seq.arrangement.clips

    def test_clear_range(self, chat):
        run(chat, "put perc 0-3 drums")
        run(chat, "clear perc 0-1")
        assert 0 not in chat.seq.arrangement.clips
        assert 1 not in chat.seq.arrangement.clips
        assert 2 in chat.seq.arrangement.clips

    def test_clear_all(self, chat):
        run(chat, "put perc 0-3 drums")
        run(chat, "clear perc all")
        for bar in range(4):
            assert "perc" not in chat.seq.arrangement.clips.get(bar, {})

    def test_clear_missing_track(self, chat):
        out = run(chat, "clear nonexistent 0")
        assert any("not found" in line for line in out)


# ── mute ───────────────────────────────────────────────────────────────────


class TestArrangerMute:
    def test_mute_toggles_clip(self, chat):
        run(chat, "put perc 0 drums")
        clip = chat.seq.arrangement.clips[0]["perc"]
        assert clip.muted is False
        run(chat, "mute perc 0")
        assert clip.muted is True
        run(chat, "mute perc 0")
        assert clip.muted is False

    def test_mute_missing_clip(self, chat):
        """Muting a bar with no clip silently toggles 0 clips."""
        out = run(chat, "mute perc 5")
        assert any("0 clip" in line for line in out)

    def test_mute_without_bars_mutes_the_track_not_a_pattern_of_the_same_name(self, chat):
        run(chat, "mktrack drums")
        out = run(chat, "mute drums")
        assert out == ["  \u2713 Track 'drums' muted"]
        assert chat.seq.tracks["drums"].muted is True
        assert chat.seq.patterns["drums"].muted is False

    def test_mute_without_bars_can_be_undone(self, chat):
        run(chat, "mktrack lead")
        run(chat, "mute lead")
        run(chat, "undo")
        assert chat.seq.tracks["lead"].muted is False
        run(chat, "redo")
        assert chat.seq.tracks["lead"].muted is True


# ── show / hide ────────────────────────────────────────────────────────────


class TestArrangerShowHide:
    @pytest.mark.parametrize(
        ("line", "event_key"), [("show perc", "arranger_show"), ("hide perc", "arranger_hide")]
    )
    def test_tells_the_ui_which_track(self, chat, line, event_key):
        events = []
        chat.seq.add_listener(events.append)
        out = run(chat, line)
        assert {"type": "ui", event_key: "perc"} in events
        assert out == [f"  \u2713 Track 'perc' {'shown' if 'show' in line else 'hidden'}"]

    def test_hidden_tracks_are_part_of_the_view_state(self, chat):
        run(chat, "mktrack lead")
        run(chat, "hide perc")
        run(chat, "hide lead")
        assert chat.view_state()["hidden_tracks"] == ["lead", "perc"]
        run(chat, "show perc")
        assert chat.view_state()["hidden_tracks"] == ["lead"]

    def test_a_deleted_track_is_forgotten(self, chat):
        run(chat, "hide perc")
        run(chat, "reset")
        run(chat, "mktrack perc")
        assert chat.view_state()["hidden_tracks"] == []

    @pytest.mark.parametrize("command", ["show", "hide"])
    def test_needs_an_existing_track(self, chat, command):
        events = []
        chat.seq.add_listener(events.append)
        assert run(chat, command) == [f"  Usage: {command} <track>"]
        assert run(chat, f"{command} nope") == ["  Track 'nope' not found"]
        assert not any("arranger_show" in e or "arranger_hide" in e for e in events)


# ── Invalid values ─────────────────────────────────────────────────────────


class TestArrangerInvalidValues:
    @pytest.mark.parametrize(
        ("line", "output"),
        [
            ("focus", "  Usage: focus <bar>"),
            ("focus drums", "  Error: bar must be a whole number of at least 0, got 'drums'"),
            ("put perc x drums", "  Error: bars must be like 0,4,8 or 0-15 or 0-15:2, got 'x'"),
            (
                "put perc 0-8:0 drums",
                "  Error: bars must be like 0,4,8 or 0-15 or 0-15:2, got '0-8:0'",
            ),
            ("clear perc x", "  Error: bars must be like 0,4,8 or 0-15 or 0-15:2, got 'x'"),
            ("mute perc x", "  Error: bars must be like 0,4,8 or 0-15 or 0-15:2, got 'x'"),
        ],
    )
    def test_is_explained_and_changes_nothing(self, chat, line, output):
        run(chat, "put perc 0 drums")
        state = chat.seq.get_state()
        assert run(chat, line) == [output]
        assert chat.seq.get_state() == state

    def test_a_late_bar_from_a_session_can_be_cleared(self, chat):
        chat.seq.arrangement.set_clip(20000, "perc", Clip(pattern="drums"))
        run(chat, "clear perc 20000")
        assert chat.seq.arrangement.clips == {}

    def test_does_not_lose_the_output_of_the_macro_around_it(self, chat):
        run(chat, "macro def demo bpm 90; focus bad")
        assert run(chat, "demo") == [
            "  ▶ Running macro 'demo'",
            "  > bpm 90",
            "  BPM → 90.0",
            "  > focus bad",
            "  Error: bar must be a whole number of at least 0, got 'bad'",
        ]

    @pytest.mark.parametrize("line", ["@perc set volume 1", "focus 1"])
    def test_an_unexpected_error_is_reported_instead_of_raised(self, chat, monkeypatch, line):
        def fail(*_args):
            raise RuntimeError("broken")

        monkeypatch.setattr(chat._synth_dispatcher, "dispatch", fail)
        monkeypatch.setattr(chat, "_handle_arranger", fail)
        assert run(chat, line) == ["  Error: broken"]


# ── clip ───────────────────────────────────────────────────────────────────


class TestClipCommand:
    def test_clip_set_vol(self, chat):
        run(chat, "put perc 0 drums")
        run(chat, "clip perc 0 vol 0.8")
        assert chat.seq.arrangement.clips[0]["perc"].volume == pytest.approx(0.8)

    def test_clip_set_pan(self, chat):
        run(chat, "put perc 0 drums")
        run(chat, "clip perc 0 pan -0.5")
        assert chat.seq.arrangement.clips[0]["perc"].pan == pytest.approx(-0.5)

    def test_clip_set_start(self, chat):
        run(chat, "put perc 0 drums")
        run(chat, "clip perc 0 start 4")
        assert chat.seq.arrangement.clips[0]["perc"].start == 4

    def test_clip_set_end(self, chat):
        run(chat, "put perc 0 drums")
        run(chat, "clip perc 0 end 12")
        assert chat.seq.arrangement.clips[0]["perc"].end == 12

    def test_clip_set_sig(self, chat):
        run(chat, "put perc 0 drums")
        run(chat, "clip perc 0 sig 3/4")
        assert chat.seq.arrangement.clips[0]["perc"].time_sig == "3/4"

    def test_clip_unknown_prop(self, chat):
        run(chat, "put perc 0 drums")
        out = run(chat, "clip perc 0 foo 1")
        assert any("Unknown" in line for line in out)

    def test_clip_no_clip_at_bar(self, chat):
        out = run(chat, "clip perc 5 vol 1.0")
        assert any("No clip" in line for line in out)

    def test_clip_outside_arranger(self):
        ci = CommandInterface(FakeMidiOutput())
        out = run(ci, "clip perc 0 vol 1.0")
        assert any("Arranger mode" in line for line in out)

    def test_clip_vol_clamped(self, chat):
        run(chat, "put perc 0 drums")
        run(chat, "clip perc 0 vol 5.0")
        assert chat.seq.arrangement.clips[0]["perc"].volume == pytest.approx(2.0)

    @pytest.mark.parametrize(
        ("prop", "expected"),
        [("vol", "a number"), ("pan", "a number"), ("start", "a whole number")],
    )
    def test_clip_value_that_is_not_a_number(self, chat, prop, expected):
        run(chat, "put perc 0 drums")
        out = run(chat, f"clip perc 0 {prop} loud")
        assert out == [f"  Error: {prop} must be {expected}, got 'loud'"]


# ── loop ───────────────────────────────────────────────────────────────────


class TestLoopCommand:
    def test_loop_sets_bounds(self, chat):
        run(chat, "loop 2 8")
        assert chat.seq.arrangement.loop_start == 2
        assert chat.seq.arrangement.loop_end == 8

    def test_loop_outside_arranger(self):
        ci = CommandInterface(FakeMidiOutput())
        out = run(ci, "loop 0 4")
        assert any("Arranger mode" in line for line in out)

    def test_loop_too_few_args(self, chat):
        out = run(chat, "loop 2")
        assert any("Usage" in line for line in out)


# ── goto ───────────────────────────────────────────────────────────────────


class TestGotoCommand:
    def test_goto_emits_message(self, chat):
        """goto should succeed in arranger mode."""
        out = run(chat, "goto 4")
        assert any("Scrolled" in line for line in out)

    def test_goto_outside_arranger(self):
        ci = CommandInterface(FakeMidiOutput())
        out = run(ci, "goto 4")
        assert any("Arranger mode" in line for line in out)


# ── fork ───────────────────────────────────────────────────────────────────


class TestForkCommand:
    def test_fork_duplicates_pattern(self):
        ci = CommandInterface(FakeMidiOutput())
        run(ci, "new drums 16 9")
        run(ci, "put drums 0 kick")
        out = run(ci, "fork drums as drums2")
        assert any("\u2713" in line for line in out)
        assert "drums2" in ci.seq.patterns
        # Verify it's a copy, not the same object
        assert ci.seq.patterns["drums2"] is not ci.seq.patterns["drums"]
        assert ci.seq.patterns["drums2"].name == "drums2"

    def test_fork_without_as(self):
        ci = CommandInterface(FakeMidiOutput())
        run(ci, "new drums 16 9")
        run(ci, "fork drums drums_copy")
        assert "drums_copy" in ci.seq.patterns

    def test_fork_source_not_found(self):
        ci = CommandInterface(FakeMidiOutput())
        out = run(ci, "fork nonexistent as copy")
        assert any("not found" in line for line in out)

    def test_fork_target_exists(self):
        ci = CommandInterface(FakeMidiOutput())
        run(ci, "new drums 16 9")
        run(ci, "new drums2 16 9")
        out = run(ci, "fork drums as drums2")
        assert any("already exists" in line for line in out)

    def test_fork_bad_usage(self):
        ci = CommandInterface(FakeMidiOutput())
        out = run(ci, "fork")
        assert any("Usage" in line for line in out)


# ── _parse_bars ────────────────────────────────────────────────────────────


class TestParseBars:
    def test_single(self):
        ci = CommandInterface(FakeMidiOutput())
        assert ci._parse_bars("5") == [5]

    def test_range(self):
        ci = CommandInterface(FakeMidiOutput())
        assert ci._parse_bars("0-3") == [0, 1, 2, 3]

    def test_stride(self):
        ci = CommandInterface(FakeMidiOutput())
        assert ci._parse_bars("0-8:2") == [0, 2, 4, 6, 8]

    def test_comma_separated(self):
        ci = CommandInterface(FakeMidiOutput())
        assert ci._parse_bars("0,4,8") == [0, 4, 8]

    def test_mixed(self):
        ci = CommandInterface(FakeMidiOutput())
        assert ci._parse_bars("0,2-4,8") == [0, 2, 3, 4, 8]


# ── Arrangement loop serialization ─────────────────────────────────────────


class TestArrangementLoopSerialization:
    def test_loop_fields_in_to_dict(self):
        from core.arrangement import Arrangement

        arr = Arrangement(loop_start=2, loop_end=8)
        d = arr.to_dict()
        assert d["loop_start"] == 2
        assert d["loop_end"] == 8

    def test_loop_fields_from_dict(self):
        from core.arrangement import Arrangement

        d = {"measure_steps": 16, "clips": {}, "loop_start": 4, "loop_end": 12}
        arr = Arrangement.from_dict(d)
        assert arr.loop_start == 4
        assert arr.loop_end == 12

    def test_loop_fields_default_none(self):
        from core.arrangement import Arrangement

        arr = Arrangement.from_dict({"measure_steps": 16, "clips": {}})
        assert arr.loop_start is None
        assert arr.loop_end is None
