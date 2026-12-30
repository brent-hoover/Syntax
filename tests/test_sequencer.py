"""Tests for the sequencer command interface.

Each test creates a fresh CommandInterface, issues commands via chat.handle(),
and asserts on the output lines returned.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from threading import Event

import pytest

from core.constants import _GM_DRUM_DEFAULTS, DRUM_MAP, OCTAVE_PRESETS
from core.helpers import note_name_to_midi
from core.interface import CommandInterface
from core.pattern import Pattern, remap_drum_notes
from tests.fake_midi_output import FakeMidiOutput


@pytest.fixture(autouse=True)
def _reset_drum_map():
    """Reset DRUM_MAP to GM defaults before every test."""
    DRUM_MAP.clear()
    DRUM_MAP.update(_GM_DRUM_DEFAULTS)


@pytest.fixture()
def chat():
    """Create a fresh CommandInterface for each test."""
    return CommandInterface(FakeMidiOutput())


def run(chat, cmd):
    """Run a command and return the output lines."""
    _, output = chat.handle(cmd)
    return output


# ── Note parsing ─────────────────────────────────────────────────────────


class TestNoteParsing:
    def test_b_natural_not_mangled(self):
        """B2 should parse as B natural, not crash from 'b' being treated as flat."""
        midi = note_name_to_midi("B2")
        assert midi == 12 * 2 + 11  # B is index 11

    def test_b_natural_lowercase(self):
        midi = note_name_to_midi("b2")
        assert midi == 12 * 2 + 11

    def test_bb_is_a_sharp(self):
        """Bb5 should be A#5, not B#5."""
        assert note_name_to_midi("Bb5") == note_name_to_midi("A#5")

    def test_eb_is_d_sharp(self):
        assert note_name_to_midi("Eb3") == note_name_to_midi("D#3")

    def test_ab_is_g_sharp(self):
        assert note_name_to_midi("Ab4") == note_name_to_midi("G#4")

    def test_put_b2_no_error(self, chat):
        """put with B2 should not raise."""
        run(chat, "new test 16 0")
        out = run(chat, "put test 0 B2")
        assert any("✓" in line for line in out)


# ── Load & basic commands ─────────────────────────────────────────────────


class TestLoadExample:
    def test_load_example(self, chat):
        out = run(chat, "load examples/example.json")
        assert any("Loaded" in line for line in out)
        assert "drums" in chat.seq.patterns
        assert "bass" in chat.seq.patterns

    def test_load_preserves_notes(self, chat):
        run(chat, "load examples/example.json")
        pat = chat.seq.patterns["drums"]
        step0_notes = [n for n, v, g in pat.data[0]]
        assert 36 in step0_notes, f"kick (36) not in step 0: {pat.data[0]}"
        assert 44 in step0_notes, f"hihat (44) not in step 0: {pat.data[0]}"

    def test_list_after_load(self, chat):
        run(chat, "load examples/example.json")
        out = run(chat, "list")
        assert any("drums" in line for line in out)
        assert any("bass" in line for line in out)


# ── Velocity ──────────────────────────────────────────────────────────────


class TestVelocity:
    def test_vel_changes_existing_hits(self, chat):
        run(chat, "load examples/example.json")
        out = run(chat, "vel drums 0-15 hihat 120")
        assert any("16 hit" in line for line in out), f"Expected 16 hits, got: {out}"

    def test_vel_on_even_steps(self, chat):
        run(chat, "load examples/example.json")
        out = run(chat, "vel drums 0-15:2 hihat 120")
        assert any("8 hit" in line for line in out), f"Expected 8 hits, got: {out}"

    def test_vel_no_hits_gives_helpful_error(self, chat):
        run(chat, "load examples/example.json")
        out = run(chat, "vel drums 0-15 cowbell 120")
        assert any("No cowbell hits" in line for line in out), (
            f"Expected no-hits message, got: {out}"
        )

    def test_vel_actually_updates_data(self, chat):
        run(chat, "load examples/example.json")
        run(chat, "vel drums 0 hihat 42")
        pat = chat.seq.patterns["drums"]
        hihat_vel = [v for n, v, g in pat.data[0] if n == 44]
        assert hihat_vel == [42], f"Expected velocity 42, got: {hihat_vel}"


# ── Drummap remap on load ────────────────────────────────────────────────


class TestDrummapRemap:
    def test_remap_drum_notes_function(self):
        """remap_drum_notes should change GM-default notes to match DRUM_MAP."""
        pat = Pattern("test", 4, 9)
        pat.data[0] = [(42, 100, 1)]
        pat.data[1] = [(36, 80, 1), (42, 60, 1)]
        patterns = {"test": pat}
        DRUM_MAP["hihat"] = 44
        remap_drum_notes(patterns)
        assert pat.data[0] == [(44, 100, 1)], f"Step 0: {pat.data[0]}"
        assert pat.data[1] == [(36, 80, 1), (44, 60, 1)], f"Step 1: {pat.data[1]}"

    def test_remap_leaves_non_drum_patterns_alone(self):
        pat = Pattern("bass", 4, 0)
        pat.data[0] = [(42, 100, 1)]
        patterns = {"bass": pat}
        DRUM_MAP["hihat"] = 44
        remap_drum_notes(patterns)
        assert pat.data[0] == [(42, 100, 1)]

    def test_drummap_command_then_save_load(self, chat):
        """Simulate: load example, drummap hihat, save, reload from file."""
        run(chat, "load examples/example.json")
        run(chat, "drummap hihat 44")

        pat = chat.seq.patterns["drums"]
        step0_notes = [n for n, v, g in pat.data[0]]
        assert 44 in step0_notes, f"After drummap, step 0 should have 44: {pat.data[0]}"
        assert 42 not in step0_notes, f"After drummap, step 0 should NOT have 42: {pat.data[0]}"

        with tempfile.NamedTemporaryFile(suffix=".json", delete=False, mode="w") as f:
            chat.seq.save(f.name)
            tmppath = f.name

        chat2 = CommandInterface(FakeMidiOutput())
        out = run(chat2, f"load {tmppath}")
        pat2 = chat2.seq.patterns["drums"]
        step0_notes2 = [n for n, v, g in pat2.data[0]]
        assert 44 in step0_notes2, f"After reload, step 0 should have 44: {pat2.data[0]}"
        out = run(chat2, "vel drums 0-15 hihat 120")
        assert any("hit" in line and "No" not in line for line in out), (
            f"vel should find hits: {out}"
        )
        Path(tmppath).unlink()

    def test_stale_autosave_remap(self, chat):
        """Simulate the exact bug: autosave has GM notes (42) but drum_map says 44."""
        stale_data = {
            "bpm": 120,
            "steps_per_beat": 4,
            "patterns": {
                "drums": {
                    "name": "drums",
                    "steps": 4,
                    "channel": 9,
                    "data": {
                        "0": [[42, 100, 1]],
                        "1": [[36, 80, 1], [42, 60, 1]],
                    },
                }
            },
            "drum_map": dict(_GM_DRUM_DEFAULTS, hihat=44),
        }

        with tempfile.NamedTemporaryFile(suffix=".json", delete=False, mode="w") as f:
            json.dump(stale_data, f)
            tmppath = f.name

        try:
            run(chat, f"load {tmppath}")
            pat = chat.seq.patterns["drums"]
            step0_notes = [n for n, v, g in pat.data[0]]
            assert 44 in step0_notes, f"Expected 44 after remap, got: {pat.data[0]}"
            assert 42 not in step0_notes, f"42 should be remapped away: {pat.data[0]}"
            out = run(chat, "vel drums 0-1 hihat 120")
            assert any("hit" in line and "No" not in line for line in out), (
                f"vel should find hits: {out}"
            )
        finally:
            Path(tmppath).unlink()


# ── Mute ──────────────────────────────────────────────────────────────────


class TestMute:
    def test_mute_preserves_all_patterns_in_state(self, chat):
        """Muting one pattern must not remove others from state."""
        run(chat, "load examples/example.json")
        state_before = chat.seq.get_state()
        assert "drums" in state_before["patterns"]
        assert "bass" in state_before["patterns"]

        run(chat, "mute bass")
        state_after = chat.seq.get_state()
        assert "drums" in state_after["patterns"], "drums disappeared after mute bass"
        assert "bass" in state_after["patterns"], "bass disappeared after mute bass"
        assert state_after["patterns"]["bass"]["muted"] is True

    def test_mute_does_not_alter_other_pattern_data(self, chat):
        run(chat, "load examples/example.json")
        drums_before = chat.seq.patterns["drums"].to_dict()
        run(chat, "mute bass")
        drums_after = chat.seq.patterns["drums"].to_dict()
        assert drums_before == drums_after


# ── Swing error ───────────────────────────────────────────────────────────


class TestSwing:
    def test_swing_with_step_range_gives_error(self, chat):
        run(chat, "new drums 16 9")
        out = run(chat, "swing drums 0-15 kick")
        assert any("0-100" in line for line in out), f"Expected usage hint, got: {out}"

    def test_swing_valid(self, chat):
        run(chat, "new drums 16 9")
        out = run(chat, "swing drums 50")
        assert any("50%" in line for line in out), f"Expected confirmation, got: {out}"

    def test_swing_per_note(self, chat):
        run(chat, "new drums 16 9")
        run(chat, "put drums 0 kick 100")
        out = run(chat, "swing drums 60 kick")
        assert any("60%" in line for line in out), f"Expected confirmation, got: {out}"


# ── Transport ────────────────────────────────────────────────────────────


class TestTransport:
    def test_play_starts_playback(self, chat):
        run(chat, "new beat 16 9")
        out = run(chat, "play")
        assert chat.seq.playing is True
        assert any("Playing" in line for line in out)
        chat.seq.stop()

    def test_stop_halts_playback(self, chat):
        run(chat, "new beat 16 9")
        run(chat, "play")
        out = run(chat, "stop")
        assert chat.seq.playing is False
        assert any("Stopped" in line for line in out)

    def test_bpm_changes_tempo(self, chat):
        run(chat, "bpm 140")
        assert chat.seq.bpm == 140

    def test_bpm_invalid(self, chat):
        out = run(chat, "bpm abc")
        assert any("Error" in line for line in out)


# ── Pattern Management ───────────────────────────────────────────────────


class TestPatternManagement:
    def test_new_creates_pattern(self, chat):
        out = run(chat, "new mybeat 16 9")
        assert "mybeat" in chat.seq.patterns
        pat = chat.seq.patterns["mybeat"]
        assert pat.steps == 16
        assert pat.channel == 9
        assert any("Created" in line for line in out)

    def test_new_with_defaults(self, chat):
        run(chat, "new mybeat")
        pat = chat.seq.patterns["mybeat"]
        assert pat.steps == 16
        assert pat.channel == 0

    def test_delete_removes_pattern(self, chat):
        run(chat, "new mybeat 16 9")
        assert "mybeat" in chat.seq.patterns
        out = run(chat, "delete mybeat")
        assert "mybeat" not in chat.seq.patterns
        assert any("Deleted" in line for line in out)

    def test_delete_nonexistent(self, chat):
        out = run(chat, "delete nope")
        assert any("not found" in line for line in out)

    def test_list_shows_all(self, chat):
        run(chat, "load examples/example.json")
        out = run(chat, "list")
        assert any("drums" in line for line in out)
        assert any("bass" in line for line in out)

    def test_list_empty(self, chat):
        out = run(chat, "list")
        assert any("No patterns" in line for line in out)


# ── Note Editing ─────────────────────────────────────────────────────────


class TestNoteEditing:
    def test_put_individual_steps(self, chat):
        run(chat, "new beat 16 9")
        run(chat, "put beat 0,4 kick 100")
        pat = chat.seq.patterns["beat"]
        assert any(n == 36 for n, v, g in pat.data.get(0, []))
        assert any(n == 36 for n, v, g in pat.data.get(4, []))
        assert not pat.data.get(1, [])

    def test_put_range(self, chat):
        run(chat, "new beat 16 9")
        run(chat, "put beat 0-7 hihat 80")
        pat = chat.seq.patterns["beat"]
        for s in range(8):
            assert any(n == DRUM_MAP["hihat"] for n, v, g in pat.data.get(s, [])), (
                f"hihat missing at step {s}"
            )
        assert not pat.data.get(8, [])

    def test_put_stride(self, chat):
        run(chat, "new beat 16 9")
        run(chat, "put beat 0-15:2 snare 90")
        pat = chat.seq.patterns["beat"]
        for s in range(0, 16, 2):
            assert any(n == 38 for n, v, g in pat.data.get(s, []))
        for s in range(1, 16, 2):
            assert not pat.data.get(s, [])

    def test_put_velocity_and_gate(self, chat):
        run(chat, "new melody 16 0")
        run(chat, "put melody 0 C4 80 2")
        pat = chat.seq.patterns["melody"]
        notes = pat.data.get(0, [])
        assert len(notes) == 1
        n, v, g = notes[0]
        assert v == 80
        assert g == 2

    def test_put_nonexistent_pattern(self, chat):
        out = run(chat, "put nope 0 kick 100")
        assert any("not found" in line for line in out)

    def test_clear_steps(self, chat):
        run(chat, "new beat 16 9")
        run(chat, "put beat 0,4 kick 100")
        run(chat, "clear beat 0,4")
        pat = chat.seq.patterns["beat"]
        assert not pat.data.get(0, [])
        assert not pat.data.get(4, [])

    def test_clear_all(self, chat):
        run(chat, "new beat 16 9")
        run(chat, "put beat 0-15 kick 100")
        run(chat, "clear beat")
        pat = chat.seq.patterns["beat"]
        has_notes = any(pat.data.get(s, []) for s in range(16))
        assert not has_notes

    def test_clear_note_from_steps(self, chat):
        run(chat, "new beat 16 9")
        run(chat, "put beat 0,4 kick 100")
        run(chat, "put beat 0,4 hihat 80")
        run(chat, "clear beat 0,4 kick")
        pat = chat.seq.patterns["beat"]
        # kick removed, hihat remains
        for s in [0, 4]:
            notes = [n for n, v, g in pat.data.get(s, [])]
            assert 36 not in notes  # kick gone
            assert 42 in notes  # hihat stays

    def test_clear_note_reports_count(self, chat):
        run(chat, "new beat 16 9")
        run(chat, "put beat 0,4,8 kick 100")
        out = run(chat, "clear beat 0,4,8 kick")
        assert any("3" in line and "✓" in line for line in out)

    def test_remove_specific_note(self, chat):
        run(chat, "new beat 16 9")
        run(chat, "put beat 0-3 kick 100")
        run(chat, "put beat 0-3 hihat 80")
        run(chat, "remove beat 0-3 kick")
        pat = chat.seq.patterns["beat"]
        for s in range(4):
            notes_at = pat.data.get(s, [])
            assert not any(n == 36 for n, v, g in notes_at), f"kick still at step {s}"
            assert any(n == DRUM_MAP["hihat"] for n, v, g in notes_at), f"hihat gone at step {s}"

    def test_replace_note(self, chat):
        run(chat, "new beat 16 9")
        run(chat, "put beat 0,4 kick 100")
        run(chat, "replace beat kick snare")
        pat = chat.seq.patterns["beat"]
        for s in [0, 4]:
            assert any(n == 38 for n, v, g in pat.data.get(s, []))
            assert not any(n == 36 for n, v, g in pat.data.get(s, []))


class TestVolume:
    def test_volume_decrease(self, chat):
        run(chat, "new beat 16 9")
        run(chat, "put beat 0,4 kick 100")
        run(chat, "volume beat -20")
        pat = chat.seq.patterns["beat"]
        for s in [0, 4]:
            assert pat.data[s][0][1] == 80

    def test_volume_increase(self, chat):
        run(chat, "new beat 16 9")
        run(chat, "put beat 0 kick 80")
        run(chat, "volume beat +20")
        pat = chat.seq.patterns["beat"]
        assert pat.data[0][0][1] == 100

    def test_volume_clamps_to_127(self, chat):
        run(chat, "new beat 16 9")
        run(chat, "put beat 0 kick 120")
        run(chat, "volume beat +50")
        pat = chat.seq.patterns["beat"]
        assert pat.data[0][0][1] == 127

    def test_volume_clamps_to_1(self, chat):
        run(chat, "new beat 16 9")
        run(chat, "put beat 0 kick 10")
        run(chat, "volume beat -50")
        pat = chat.seq.patterns["beat"]
        assert pat.data[0][0][1] == 1

    def test_volume_percent_decrease(self, chat):
        run(chat, "new beat 16 9")
        run(chat, "put beat 0 kick 100")
        run(chat, "volume beat -50%")
        pat = chat.seq.patterns["beat"]
        assert pat.data[0][0][1] == 50

    def test_volume_percent_increase(self, chat):
        run(chat, "new beat 16 9")
        run(chat, "put beat 0 kick 80")
        run(chat, "volume beat +50%")
        pat = chat.seq.patterns["beat"]
        assert pat.data[0][0][1] == 120

    def test_vol_alias(self, chat):
        run(chat, "new beat 16 9")
        run(chat, "put beat 0 kick 100")
        out = run(chat, "vol beat -10")
        assert any("✓" in line for line in out)
        assert chat.seq.patterns["beat"].data[0][0][1] == 90


class TestTranspose:
    def test_transpose_all_up(self, chat):
        run(chat, "new bass 16 0")
        run(chat, "put bass 0 C3 100")
        run(chat, "put bass 4 E3 100")
        run(chat, "transpose bass +7")
        pat = chat.seq.patterns["bass"]
        assert pat.data[0][0][0] == 55  # C3(48) + 7 = G3(55)
        assert pat.data[4][0][0] == 59  # E3(52) + 7 = B3(59)

    def test_transpose_all_down(self, chat):
        run(chat, "new bass 16 0")
        run(chat, "put bass 0 C4 100")
        run(chat, "transpose bass -12")
        pat = chat.seq.patterns["bass"]
        assert pat.data[0][0][0] == 48  # C4(60) - 12 = C3(48)

    def test_transpose_specific_note(self, chat):
        run(chat, "new bass 16 0")
        run(chat, "put bass 0 C3 100")
        run(chat, "put bass 4 E3 100")
        run(chat, "transpose bass C3 +2")
        pat = chat.seq.patterns["bass"]
        assert pat.data[0][0][0] == 50  # C3(48) + 2 = D3(50)
        assert pat.data[4][0][0] == 52  # E3 unchanged

    def test_transpose_clamp_high(self, chat):
        run(chat, "new lead 16 0")
        run(chat, "put lead 0 120 100")  # raw MIDI 120
        run(chat, "transpose lead +20")
        pat = chat.seq.patterns["lead"]
        assert pat.data[0][0][0] == 127

    def test_transpose_clamp_low(self, chat):
        run(chat, "new lead 16 0")
        run(chat, "put lead 0 5 100")  # raw MIDI 5
        run(chat, "transpose lead -20")
        pat = chat.seq.patterns["lead"]
        assert pat.data[0][0][0] == 0

    def test_tp_alias(self, chat):
        run(chat, "new bass 16 0")
        run(chat, "put bass 0 C3 100")
        out = run(chat, "tp bass +5")
        assert any("✓" in line for line in out)
        assert chat.seq.patterns["bass"].data[0][0][0] == 53  # C3(48) + 5

    def test_transpose_missing_pattern(self, chat):
        out = run(chat, "transpose nope +5")
        assert any("not found" in line for line in out)


# ── Generators ───────────────────────────────────────────────────────────


class TestGenerators:
    def test_euclid(self, chat):
        run(chat, "new euc 16 9")
        out = run(chat, "euclid euc 5 hihat 100")
        pat = chat.seq.patterns["euc"]
        filled = [s for s in range(16) if pat.data.get(s, [])]
        assert len(filled) == 5, f"Expected 5 hits, got {len(filled)}: {filled}"
        assert any("Euclidean" in line for line in out)

    def test_euclid_defaults(self, chat):
        run(chat, "new euc 8 0")
        run(chat, "euclid euc 3")
        pat = chat.seq.patterns["euc"]
        filled = [s for s in range(8) if pat.data.get(s, [])]
        assert len(filled) == 3

    def test_arp_up(self, chat):
        run(chat, "new melody 8 0")
        run(chat, "arp melody C4,E4,G4 up")
        pat = chat.seq.patterns["melody"]
        notes_seq = [pat.data[s][0][0] for s in range(8)]
        offset = chat.seq.octave_offset
        c4 = note_name_to_midi("C4", offset)
        e4 = note_name_to_midi("E4", offset)
        g4 = note_name_to_midi("G4", offset)
        expected = [c4, e4, g4, c4, e4, g4, c4, e4]
        assert notes_seq == expected, f"Expected {expected}, got {notes_seq}"

    def test_arp_down(self, chat):
        run(chat, "new melody 4 0")
        run(chat, "arp melody C4,E4,G4 down")
        pat = chat.seq.patterns["melody"]
        offset = chat.seq.octave_offset
        g4 = note_name_to_midi("G4", offset)
        e4 = note_name_to_midi("E4", offset)
        c4 = note_name_to_midi("C4", offset)
        notes_seq = [pat.data[s][0][0] for s in range(4)]
        assert notes_seq == [g4, e4, c4, g4]


# ── Mute / Solo ──────────────────────────────────────────────────────────


class TestMuteSolo:
    def test_solo_mutes_others(self, chat):
        run(chat, "load examples/example.json")
        run(chat, "solo drums")
        assert chat.seq.patterns["drums"].muted is False
        assert chat.seq.patterns["bass"].muted is True

    def test_solo_toggle_unsolo(self, chat):
        run(chat, "load examples/example.json")
        run(chat, "solo drums")
        run(chat, "solo drums")
        assert chat.seq.patterns["drums"].muted is False
        assert chat.seq.patterns["bass"].muted is False

    def test_unmute_specific(self, chat):
        run(chat, "load examples/example.json")
        run(chat, "mute bass")
        assert chat.seq.patterns["bass"].muted is True
        run(chat, "unmute bass")
        assert chat.seq.patterns["bass"].muted is False

    def test_unmute_all(self, chat):
        run(chat, "load examples/example.json")
        run(chat, "mute drums")
        run(chat, "mute bass")
        run(chat, "unmute all")
        assert chat.seq.patterns["drums"].muted is False
        assert chat.seq.patterns["bass"].muted is False

    def test_mute_note(self, chat):
        run(chat, "load examples/example.json")
        out = run(chat, "mute drums hihat")
        pat = chat.seq.patterns["drums"]
        assert DRUM_MAP["hihat"] in pat.muted_notes
        assert any("Muted" in line for line in out)

    def test_mute_note_toggle(self, chat):
        run(chat, "load examples/example.json")
        run(chat, "mute drums hihat")
        run(chat, "mute drums hihat")
        pat = chat.seq.patterns["drums"]
        assert DRUM_MAP["hihat"] not in pat.muted_notes


# ── CC Automation ────────────────────────────────────────────────────────


class TestCCAutomation:
    def test_auto_keyframes(self, chat):
        run(chat, "new synth 16 0")
        out = run(chat, "auto synth cc74 0:0 15:127")
        pat = chat.seq.patterns["synth"]
        assert 74 in pat.cc_auto
        assert pat.cc_auto[74][0] == 0
        assert pat.cc_auto[74][15] == 127
        assert any("CC74" in line for line in out)

    def test_auto_interp_mode(self, chat):
        run(chat, "new synth 16 0")
        run(chat, "auto synth cc74 0:0 15:127")
        out = run(chat, "auto synth cc74 interp exp")
        pat = chat.seq.patterns["synth"]
        assert pat.cc_interp[74] == "exp"
        assert any("exp" in line for line in out)

    def test_auto_clear(self, chat):
        run(chat, "new synth 16 0")
        run(chat, "auto synth cc74 0:0 15:127")
        run(chat, "auto synth cc74 clear")
        pat = chat.seq.patterns["synth"]
        assert 74 not in pat.cc_auto

    def test_auto_list(self, chat):
        run(chat, "new synth 16 0")
        run(chat, "auto synth cc74 0:0 15:127")
        out = run(chat, "auto synth list")
        assert any("CC74" in line for line in out)


# ── Save / Load ──────────────────────────────────────────────────────────


class TestSaveLoad:
    def test_save_and_reload(self, chat):
        run(chat, "new drums 16 9")
        run(chat, "put drums 0,4 kick 100")
        run(chat, "bpm 140")

        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            tmppath = f.name
        run(chat, f"save {tmppath}")

        chat2 = CommandInterface(FakeMidiOutput())
        run(chat2, f"load {tmppath}")
        assert "drums" in chat2.seq.patterns
        assert chat2.seq.bpm == 140
        pat = chat2.seq.patterns["drums"]
        assert any(n == 36 for n, v, g in pat.data.get(0, []))
        assert any(n == 36 for n, v, g in pat.data.get(4, []))
        Path(tmppath).unlink()

    def test_save_includes_drum_map(self, chat):
        run(chat, "new drums 16 9")

        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            tmppath = f.name
        run(chat, f"save {tmppath}")

        with open(tmppath) as f:
            data = json.load(f)
        assert "drum_map" in data
        assert data["drum_map"]["kick"] == 36
        Path(tmppath).unlink()

    def test_load_nonexistent_file(self, chat):
        out = run(chat, "load nonexistent_file.json")
        assert any("Error" in line for line in out)

    def test_load_rejects_non_json(self, chat):
        out = run(chat, "load script.txt")
        assert any("json" in line.lower() for line in out)


# ── Undo / Redo ──────────────────────────────────────────────────────────


class TestUndoRedo:
    def test_undo_reverts_put(self, chat):
        run(chat, "new beat 16 9")
        run(chat, "put beat 0 kick 100")
        assert chat.seq.patterns["beat"].data.get(0, [])
        out = run(chat, "undo")
        assert any("Undid" in line for line in out)
        pat = chat.seq.patterns["beat"]
        assert not pat.data.get(0, [])

    def test_redo_restores(self, chat):
        run(chat, "new beat 16 9")
        run(chat, "put beat 0 kick 100")
        run(chat, "undo")
        out = run(chat, "redo")
        assert any("Redid" in line for line in out)
        pat = chat.seq.patterns["beat"]
        assert any(n == 36 for n, v, g in pat.data.get(0, []))

    def test_undo_nothing(self, chat):
        out = run(chat, "undo")
        assert any("Nothing" in line for line in out)

    def test_redo_nothing(self, chat):
        out = run(chat, "redo")
        assert any("Nothing" in line for line in out)


# ── Macros ───────────────────────────────────────────────────────────────


class TestMacros:
    def test_macro_def_and_run(self, chat):
        run(chat, "new drums 16 9")
        run(chat, "macro def fourkick put drums 0,4,8,12 kick 100")
        assert "fourkick" in chat._macros
        run(chat, "fourkick")
        pat = chat.seq.patterns["drums"]
        for s in [0, 4, 8, 12]:
            assert any(n == 36 for n, v, g in pat.data.get(s, []))

    def test_macro_with_variables(self, chat):
        run(chat, "new drums 16 9")
        run(chat, "macro def fourfloor put ${pat} 0,4,8,12 kick 100")
        macro = chat._macros["fourfloor"]
        assert "pat" in macro.params
        run(chat, "fourfloor pat=drums")
        pat = chat.seq.patterns["drums"]
        for s in [0, 4, 8, 12]:
            assert any(n == 36 for n, v, g in pat.data.get(s, []))

    def test_macro_missing_params(self, chat):
        run(chat, "macro def testmacro put ${pat} 0 kick 100")
        out = run(chat, "testmacro")
        assert any("Missing" in line for line in out)

    def test_macro_list(self, chat):
        run(chat, "macro def mymacro put drums 0 kick 100")
        out = run(chat, "macro list")
        assert any("mymacro" in line for line in out)

    def test_macro_show(self, chat):
        run(chat, "macro def mymacro put drums 0 kick 100")
        out = run(chat, "macro show mymacro")
        assert any("mymacro" in line for line in out)
        assert any("put drums" in line for line in out)

    def test_macro_delete(self, chat):
        run(chat, "macro def mymacro put drums 0 kick 100")
        run(chat, "macro delete mymacro")
        assert "mymacro" not in chat._macros

    def test_macro_multi_command(self, chat):
        run(chat, "new drums 16 9")
        run(chat, "macro def combo put drums 0 kick 100; put drums 4 snare 100")
        run(chat, "combo")
        pat = chat.seq.patterns["drums"]
        assert any(n == 36 for n, v, g in pat.data.get(0, []))
        assert any(n == 38 for n, v, g in pat.data.get(4, []))


class TestNestedCommandOutput:
    """Commands that run other commands show each line and its output once, in order."""

    def test_macro(self, chat):
        run(chat, "macro def demo bpm 90; bpm; list")
        assert run(chat, "demo") == [
            "  ▶ Running macro 'demo'",
            "  > bpm 90",
            "  BPM → 90.0",
            "  > bpm",
            "Usage: bpm <N>",
            "  > list",
            "  No patterns yet. Use: new <n>",
        ]

    def test_macro_inside_a_macro(self, chat):
        run(chat, "macro def inner bpm 90")
        run(chat, "macro def outer inner; bpm 80")
        assert run(chat, "outer") == [
            "  ▶ Running macro 'outer'",
            "  > inner",
            "  ▶ Running macro 'inner'",
            "  > bpm 90",
            "  BPM → 90.0",
            "  > bpm 80",
            "  BPM → 80.0",
        ]

    def test_script(self, chat, tmp_path):
        script = tmp_path / "song.txt"
        script.write_text("# tempo\nbpm 90\nbpm 80\n")
        assert run(chat, f"run {script}") == [
            "  > bpm 90",
            "  BPM → 90.0",
            "  > bpm 80",
            "  BPM → 80.0",
            f"  ✓ Ran 2 commands from {script}",
        ]

    def test_history_paste(self, chat):
        run(chat, "bpm 90")
        run(chat, "bpm 80")
        run(chat, "history copy 1-2")
        assert run(chat, "history paste") == [
            "  > bpm 90",
            "  BPM → 90.0",
            "  > bpm 80",
            "  BPM → 80.0",
        ]


# ── Display ──────────────────────────────────────────────────────────────


class TestDisplay:
    def test_show_output(self, chat):
        run(chat, "load examples/example.json")
        out = run(chat, "show drums")
        assert len(out) > 0
        assert any("drums" in line for line in out)
        assert any("│" in line for line in out)

    def test_show_nonexistent(self, chat):
        out = run(chat, "show nope")
        assert any("not found" in line for line in out)

    def test_describe_output(self, chat):
        run(chat, "load examples/example.json")
        out = run(chat, "describe")
        assert any("BPM" in line for line in out)
        assert any("drums" in line for line in out)
        assert any("bass" in line for line in out)

    def test_dump_is_valid_json(self, chat):
        run(chat, "load examples/example.json")
        out = run(chat, "dump")
        json_str = "\n".join(out)
        parsed = json.loads(json_str)
        assert "bpm" in parsed
        assert "patterns" in parsed

    def test_select_output(self, chat):
        run(chat, "load examples/example.json")
        out = run(chat, "select bass")
        assert any("Selected" in line for line in out)

    def test_select_nonexistent(self, chat):
        out = run(chat, "select nope")
        assert any("not found" in line for line in out)

    def test_fold_unfold(self, chat):
        run(chat, "load examples/example.json")
        out = run(chat, "fold drums")
        assert not any("Error" in line for line in out)
        out = run(chat, "unfold drums")
        assert not any("Error" in line for line in out)


# ── MIDI commands ────────────────────────────────────────────────────────


class TestMIDI:
    def test_panic_output(self, chat):
        out = run(chat, "panic")
        assert any("All notes off" in line for line in out)

    def test_ports_output(self, chat):
        out = run(chat, "ports")
        assert any("Output ports" in line for line in out)

    def test_tap_no_error(self, chat):
        out = run(chat, "tap C4")
        assert any("C" in line for line in out)
        assert not any("Error" in line for line in out)

    def test_tap_on_a_channel(self, chat):
        out = run(chat, "tap 60 100 9")
        assert out[0].endswith("v100 → channel 9")
        [note_on] = chat.seq.port.sent_of_type("note_on")
        assert (note_on.note, note_on.velocity, note_on.channel) == (60, 100, 9)

    def test_tap_on_a_track_whose_name_is_a_number(self, chat):
        run(chat, "mktrack 9")
        assert run(chat, "tap 60 100 9")[0].endswith("v100 → 9")

    @pytest.mark.parametrize(
        ("target", "error"),
        [
            ("nope", "  Track 'nope' not found"),
            ("16", "  Error: channel must be a whole number from 0 to 15, got '16'"),
        ],
    )
    def test_tap_on_an_unknown_target_plays_nothing(self, chat, target, error):
        assert run(chat, f"tap 60 100 {target}") == [error]
        assert chat.seq.port.sent == []

    def test_tap_without_a_target_uses_channel_0(self, chat):
        run(chat, "tap 60")
        [note_on] = chat.seq.port.sent_of_type("note_on")
        assert note_on.channel == 0

    def test_cc_send(self, chat):
        out = run(chat, "cc 0 74 64")
        assert any("CC" in line for line in out)

    def test_pc_send(self, chat):
        out = run(chat, "pc 0 5")
        assert any("Program" in line for line in out)


# ── Drums / Drummap ──────────────────────────────────────────────────────


class TestDrums:
    def test_drums_shows_map(self, chat):
        out = run(chat, "drums")
        assert any("kick" in line for line in out)
        assert any("snare" in line for line in out)

    def test_drummap_remap(self, chat):
        out = run(chat, "drummap kick 37")
        assert DRUM_MAP["kick"] == 37
        assert any("37" in line for line in out)

    def test_drummap_reset(self, chat):
        run(chat, "drummap kick 37")
        run(chat, "drummap reset")
        assert DRUM_MAP["kick"] == 36


# ── Octave ───────────────────────────────────────────────────────────────


class TestOctave:
    def test_octave_show_current(self, chat):
        out = run(chat, "octave")
        assert any("Current" in line for line in out)

    def test_octave_set_yamaha(self, chat):
        out = run(chat, "octave yamaha")
        assert chat.seq.octave_offset == OCTAVE_PRESETS["yamaha"]
        assert any("yamaha" in line for line in out)

    def test_octave_invalid(self, chat):
        out = run(chat, "octave foobar")
        assert any("Unknown" in line for line in out)


# ── Help ─────────────────────────────────────────────────────────────────


class TestHelp:
    def test_help_output(self, chat):
        out = run(chat, "help")
        assert len(out) > 5
        assert any("TRANSPORT" in line for line in out)
        assert any("play" in line.lower() for line in out)

    def test_cls_clears_log(self, chat):
        run(chat, "new beat 16 9")
        events = []
        chat.seq.add_listener(lambda e: events.append(e))
        out = run(chat, "cls")
        assert out == []
        ui_events = [e for e in events if e.get("type") == "ui"]
        assert any(e.get("clear_log") is True for e in ui_events)

    def test_unknown_command(self, chat):
        out = run(chat, "xyzgarbage")
        assert any("Unknown command" in line for line in out)


# ── History ──────────────────────────────────────────────────────────────


class TestHistory:
    def test_history_view(self, chat):
        run(chat, "new beat 16 9")
        run(chat, "put beat 0 kick 100")
        out = run(chat, "history view")
        assert any("new beat" in line for line in out)
        assert any("put beat" in line for line in out)

    def test_history_delete(self, chat):
        run(chat, "new beat 16 9")
        run(chat, "history delete 1")
        out = run(chat, "history view")
        assert not any("#1" in line for line in out)

    def test_history_copy_paste(self, chat):
        run(chat, "new drums 16 9")
        run(chat, "put drums 0 kick 100")
        run(chat, "history copy 2")
        assert len(chat._clipboard) == 1
        run(chat, "clear drums")
        run(chat, "history paste 0")
        pat = chat.seq.patterns["drums"]
        assert any(n == 36 for n, v, g in pat.data.get(0, []))


# ── Explain ──────────────────────────────────────────────────────────


class TestExplain:
    def test_explain_put_returns_detail(self, chat):
        out = run(chat, "explain put")
        text = "\n".join(out)
        assert "EXPLAIN: put" in text
        assert "velocity" in text.lower()
        assert "gate" in text.lower()

    def test_explain_no_args_shows_usage(self, chat):
        out = run(chat, "explain")
        text = "\n".join(out)
        assert "Usage: explain" in text
        assert "put" in text  # listed as available

    def test_explain_unknown_command(self, chat):
        out = run(chat, "explain nonexistent")
        text = "\n".join(out)
        assert "Unknown command" in text

    def test_explain_alias_lookup(self, chat):
        """explain vol should find the volume command."""
        out = run(chat, "explain vol")
        text = "\n".join(out)
        assert "EXPLAIN: volume" in text

    def test_explain_command_without_detail(self, chat):
        """Commands without detailed explanations show a basic fallback."""
        out = run(chat, "explain play")
        text = "\n".join(out)
        assert "play" in text
        assert "No detailed explanation" in text


# ── Theory commands ──────────────────────────────────────────────────────


class TestChordCommand:
    def test_chord_fills_all_steps(self, chat):
        run(chat, "new bass 8 0")
        out = run(chat, "chord bass C")
        assert any("✓" in line for line in out)
        pat = chat.seq.patterns["bass"]
        for s in range(8):
            assert len(pat.data.get(s, [])) > 0

    def test_chord_specific_steps(self, chat):
        run(chat, "new bass 16 0")
        out = run(chat, "chord bass 0,4,8 Cm7")
        assert any("✓" in line for line in out)
        pat = chat.seq.patterns["bass"]
        assert len(pat.data.get(0, [])) > 0
        assert len(pat.data.get(4, [])) > 0
        assert len(pat.data.get(1, [])) == 0

    def test_chord_pattern_not_found(self, chat):
        out = run(chat, "chord nope C")
        assert any("not found" in line for line in out)

    def test_chord_no_args(self, chat):
        out = run(chat, "chord")
        assert any("Usage" in line for line in out)


class TestKeyCommand:
    def test_set_key(self, chat):
        out = run(chat, "key C minor")
        assert any("✓" in line or "Key" in line for line in out)
        assert chat.seq.key_root == "C"
        assert chat.seq.key_scale == "minor"

    def test_key_off(self, chat):
        run(chat, "key C minor")
        run(chat, "key off")
        assert chat.seq.key_root is None
        assert chat.seq.key_scale is None

    def test_key_no_args_shows_current(self, chat):
        run(chat, "key C minor")
        out = run(chat, "key")
        combined = " ".join(out)
        assert "C" in combined and "minor" in combined

    def test_key_no_args_no_key(self, chat):
        out = run(chat, "key")
        assert any("No key" in line or "Usage" in line for line in out)

    def test_key_in_state(self, chat):
        run(chat, "key D dorian")
        state = chat.seq.get_state()
        assert state["key_root"] == "D"
        assert state["key_scale"] == "dorian"

    def test_key_save_load(self, chat, tmp_path):
        run(chat, "key E minor")
        path = str(tmp_path / "test.json")
        chat.seq.save(path)
        run(chat, "key off")
        assert chat.seq.key_root is None
        chat.seq.load(path)
        assert chat.seq.key_root == "E"
        assert chat.seq.key_scale == "minor"

    @pytest.mark.parametrize("root", ["H", "C4"])
    def test_invalid_root_keeps_the_current_key(self, chat, root):
        run(chat, "key D dorian")
        out = run(chat, f"key {root} major")
        assert out == [f"  Error: key root must be like C, F# or Bb, got '{root}'"]
        assert (chat.seq.key_root, chat.seq.key_scale) == ("D", "dorian")

    def test_lower_case_root_works_with_degree(self, chat):
        run(chat, "new bass 4 0")
        assert run(chat, "key bb major") == ["  ✓ Key set to Bb major"]
        run(chat, "degree bass 0 1")
        assert chat.seq.patterns["bass"].data[0] == [(58, 100, 1)]


class TestDegreeCommand:
    def test_degree_places_notes(self, chat):
        run(chat, "new bass 8 0")
        run(chat, "key C major")
        out = run(chat, "degree bass 0-7 1,3,5")
        assert any("✓" in line for line in out)
        pat = chat.seq.patterns["bass"]
        for s in range(8):
            assert len(pat.data.get(s, [])) > 0

    def test_degree_requires_key(self, chat):
        run(chat, "new bass 8 0")
        out = run(chat, "degree bass 0-7 1,3,5")
        assert any("key" in line.lower() for line in out)

    def test_degree_no_args(self, chat):
        out = run(chat, "degree")
        assert any("Usage" in line for line in out)


class TestSnapCommand:
    def test_snap_on(self, chat):
        run(chat, "key C major")
        out = run(chat, "snap on")
        assert any("✓" in line for line in out)
        assert chat.seq.snap_enabled is True

    def test_snap_off(self, chat):
        run(chat, "key C major")
        run(chat, "snap on")
        run(chat, "snap off")
        assert chat.seq.snap_enabled is False

    def test_snap_requires_key(self, chat):
        out = run(chat, "snap on")
        assert any("key" in line.lower() for line in out)

    def test_put_with_snap(self, chat):
        run(chat, "new bass 4 0")
        run(chat, "key C major")
        run(chat, "snap on")
        # C#3 (49) should snap to C3 (48) or D3 (50)
        run(chat, "put bass 0 C#3")
        pat = chat.seq.patterns["bass"]
        notes_at_0 = [n for n, _v, _g in pat.data.get(0, [])]
        assert len(notes_at_0) == 1
        assert notes_at_0[0] in (48, 50)

    def test_put_without_snap_no_change(self, chat):
        run(chat, "new bass 4 0")
        run(chat, "key C major")
        # snap is off by default
        run(chat, "put bass 0 C#3")
        pat = chat.seq.patterns["bass"]
        notes_at_0 = [n for n, _v, _g in pat.data.get(0, [])]
        assert notes_at_0[0] == 49  # C#3 unchanged

    @pytest.fixture()
    def snapping_chat(self, chat):
        """Hold 60 and 61 on step 0; F major has 60 but not 61."""
        run(chat, "new bass 4 0")
        run(chat, "put bass 0 60,61")
        run(chat, "key F major")
        run(chat, "snap on")
        return chat

    def test_put_keeps_a_note_that_is_in_the_scale(self, snapping_chat):
        run(snapping_chat, "put bass 1 60")
        assert snapping_chat.seq.patterns["bass"].data[1] == [(60, 100, 1)]

    @pytest.mark.parametrize(
        ("line", "hits"),
        [
            ("remove bass 0 61", [(60, 100, 1)]),
            ("clear bass 0 61", [(60, 100, 1)]),
            ("vel bass 0 61 50", [(60, 100, 1), (61, 50, 1)]),
            ("transpose bass 61 +1", [(60, 100, 1), (62, 100, 1)]),
            ("replace bass 61 64", [(60, 100, 1), (64, 100, 1)]),
        ],
    )
    def test_commands_change_the_note_they_name(self, snapping_chat, line, hits):
        run(snapping_chat, line)
        assert snapping_chat.seq.patterns["bass"].data[0] == hits

    def test_mute_solo_and_swing_use_the_note_they_name(self, snapping_chat):
        pattern = snapping_chat.seq.patterns["bass"]
        run(snapping_chat, "mute bass 61")
        assert pattern.muted_notes == {61}
        run(snapping_chat, "solo bass 61")
        assert pattern.muted_notes == {60}
        run(snapping_chat, "swing bass 50 61")
        assert pattern.swing_notes == {61: 50}

    def test_put_rejects_an_invalid_note_instead_of_snapping_it(self, snapping_chat):
        assert run(snapping_chat, "put bass 1 128") == ["  Error: note 128 is outside 0-127"]


class TestIdentifyCommand:
    def test_identify_chord(self, chat):
        run(chat, "new bass 4 0")
        run(chat, "put bass 0 C3,E3,G3")
        out = run(chat, "identify bass")
        combined = " ".join(out).lower()
        assert "major" in combined or "c" in combined

    def test_identify_empty_pattern(self, chat):
        run(chat, "new bass 4 0")
        out = run(chat, "identify bass")
        assert any("empty" in line.lower() for line in out)

    def test_identify_pattern_not_found(self, chat):
        out = run(chat, "identify nope")
        assert any("not found" in line for line in out)


class TestProgressionCommand:
    def test_progression_fills_pattern(self, chat):
        run(chat, "new bass 16 0")
        out = run(chat, "progression bass I-IV-V-I Cmaj")
        assert any("✓" in line for line in out)
        pat = chat.seq.patterns["bass"]
        for s in range(16):
            assert len(pat.data.get(s, [])) > 0

    def test_progression_even_distribution(self, chat):
        run(chat, "new bass 16 0")
        run(chat, "progression bass I-IV Cmaj")
        pat = chat.seq.patterns["bass"]
        # 2 chords across 16 steps = 8 steps each
        notes_first = {n for n, _v, _g in pat.data.get(0, [])}
        notes_second = {n for n, _v, _g in pat.data.get(8, [])}
        assert notes_first != notes_second

    def test_progression_that_does_not_fit_changes_nothing(self, chat):
        run(chat, "new bass 2 0")
        run(chat, "put bass 0 60")
        out = run(chat, "progression bass I-IV-V-I Cmaj")
        assert out == ["  Error: 4 chords do not fit in the 2 steps of 'bass'"]
        assert chat.seq.patterns["bass"].data == {0: [(60, 100, 1)]}

    @pytest.mark.parametrize("key", ["C4maj", "Hmaj"])
    def test_progression_with_an_invalid_key_changes_nothing(self, chat, key):
        run(chat, "new bass 4 0")
        run(chat, "put bass 0 60")
        out = run(chat, f"progression bass I-V {key}")
        assert out == [f"  Error: key root must be like C, F# or Bb, got '{key[:-3]}'"]
        assert chat.seq.patterns["bass"].data == {0: [(60, 100, 1)]}

    def test_progression_with_notes_outside_the_midi_range_changes_nothing(self, chat):
        # pytheory reads "C" as the Roman numeral for 100
        run(chat, "new bass 4 0")
        run(chat, "put bass 0 60")
        out = run(chat, "progression bass C Cmaj")
        assert len(out) == 1 and "is outside 0-127" in out[0]
        assert chat.seq.patterns["bass"].data == {0: [(60, 100, 1)]}

    def test_progression_with_one_step_per_chord(self, chat):
        run(chat, "new bass 4 0")
        run(chat, "progression bass I-IV-V-I Cmaj")
        assert [chat.seq.patterns["bass"].data[s][0][0] for s in range(4)] == [48, 53, 55, 48]

    def test_progression_no_args(self, chat):
        out = run(chat, "progression")
        assert any("Usage" in line for line in out)

    def test_progression_minor(self, chat):
        run(chat, "new bass 12 0")
        out = run(chat, "progression bass i-iv-v Cmin")
        assert any("✓" in line for line in out)


class TestScaleKeyword:
    def test_arp_scale(self, chat):
        run(chat, "new bass 8 0")
        run(chat, "key C major")
        out = run(chat, "arp bass scale up")
        assert any("✓" in line for line in out)
        pat = chat.seq.patterns["bass"]
        for s in range(8):
            assert len(pat.data.get(s, [])) > 0

    def test_arp_scale_requires_key(self, chat):
        run(chat, "new bass 8 0")
        out = run(chat, "arp bass scale up")
        assert any("key" in line.lower() for line in out)

    def test_euclid_scale(self, chat):
        run(chat, "new bass 8 0")
        run(chat, "key C minor")
        out = run(chat, "euclid bass 5 scale")
        assert any("✓" in line for line in out)
        pat = chat.seq.patterns["bass"]
        filled = sum(1 for s in range(8) if pat.data.get(s, []))
        assert filled == 5

    def test_euclid_scale_requires_key(self, chat):
        run(chat, "new bass 8 0")
        out = run(chat, "euclid bass 5 scale")
        assert any("key" in line.lower() for line in out)

    def test_arp_explicit_notes_still_works(self, chat):
        run(chat, "new bass 8 0")
        out = run(chat, "arp bass C3,E3,G3 up")
        assert any("✓" in line for line in out)


def test_command_interface_import_does_not_load_audio_backend():
    """The MIDI-only CLI must start on machines without PortAudio (sounddevice)."""
    probe = "import sys, core.interface; print('sounddevice' in sys.modules)"
    completed = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, check=True
    )
    assert completed.stdout.strip() == "False"


# ── Missing arguments ────────────────────────────────────────────────────


class TestMissingArguments:
    @pytest.mark.parametrize(
        ("line", "usage"),
        [
            ("bpm", "bpm <N>"),
            ("new", "new <n> [steps] [ch]"),
            ("mute", "mute <pattern|track> [note]"),
            ("solo", "solo <pattern|track> [note]"),
            ("cc", "cc <ch> <cc#> <val>"),
            ("cc 0 74", "cc <ch> <cc#> <val>"),
            ("pc", "pc <ch> <program>"),
            ("pc 0", "pc <ch> <program>"),
        ],
    )
    def test_shows_the_command_usage(self, chat, line, usage):
        assert run(chat, line) == [f"Usage: {usage}"]

    def test_leaves_undo_and_redo_untouched(self, chat):
        run(chat, "bpm 140")
        run(chat, "undo")
        run(chat, "mute")
        assert run(chat, "undo") == ["  Nothing to undo"]
        run(chat, "redo")
        assert chat.seq.bpm == 140


# ── Invalid values ───────────────────────────────────────────────────────


class TestInvalidValues:
    @pytest.fixture()
    def beat_chat(self, chat):
        run(chat, "new beat 16 9")
        run(chat, "put beat 0 kick")
        run(chat, "key C major")
        return chat

    @pytest.mark.parametrize(
        ("line", "error"),
        [
            ("bpm 0", "tempo must be a number from 1 to 999, got '0'"),
            ("bpm -5", "tempo must be a number from 1 to 999, got '-5'"),
            ("bpm nan", "tempo must be a number from 1 to 999, got 'nan'"),
            ("bpm inf", "tempo must be a number from 1 to 999, got 'inf'"),
            ("bpm x", "tempo must be a number from 1 to 999, got 'x'"),
            ("new p 0", "steps must be a whole number from 1 to 4096, got '0'"),
            ("new p x", "steps must be a whole number from 1 to 4096, got 'x'"),
            ("new p 16 16", "channel must be a whole number from 0 to 15, got '16'"),
            ("put beat 0 kick 128", "velocity must be a whole number from 0 to 127, got '128'"),
            ("put beat 0 kick 100 x", "gate must be a whole number from 0 to 4096, got 'x'"),
            ("vel beat 0 kick 200", "velocity must be a whole number from 0 to 127, got '200'"),
            ("volume beat x", "volume change must be a whole number, got 'x'"),
            ("volume beat nan%", "volume change must be a number from -100 to 12700, got 'nan'"),
            (
                "volume beat 1.7e308%",
                "volume change must be a number from -100 to 12700, got '1.7e308'",
            ),
            ("volume beat -101%", "volume change must be a number from -100 to 12700, got '-101'"),
            ("transpose beat x", "semitones must be a whole number, got 'x'"),
            ("euclid beat x", "hits must be a whole number of at least 0, got 'x'"),
            ("euclid beat -1", "hits must be a whole number of at least 0, got '-1'"),
            ("euclid beat 4 kick 128", "velocity must be a whole number from 0 to 127, got '128'"),
            ("degree beat 0 x", "degree must be a whole number of at least 1, got 'x'"),
            ("auto beat cc128 0:1", "controller must be a whole number from 0 to 127, got '128'"),
            ("auto beat cc1 0:128", "CC value must be a whole number from 0 to 127, got '128'"),
            ("cc x 1 1", "channel must be a whole number from 0 to 15, got 'x'"),
            ("cc 0 128 1", "controller must be a whole number from 0 to 127, got '128'"),
            ("cc 0 1 128", "CC value must be a whole number from 0 to 127, got '128'"),
            ("pc 16 1", "channel must be a whole number from 0 to 15, got '16'"),
            ("pc 0 x", "program must be a whole number from 0 to 127, got 'x'"),
            ("put beat x kick", "steps must be like 0,4,8 or 0-15 or 0-15:2, got 'x'"),
            ("put beat 0,x kick", "steps must be like 0,4,8 or 0-15 or 0-15:2, got 'x'"),
            ("put beat 0-15:x kick", "steps must be like 0,4,8 or 0-15 or 0-15:2, got '0-15:x'"),
            ("put beat 0-15:0 kick", "steps must be like 0,4,8 or 0-15 or 0-15:2, got '0-15:0'"),
            ("put beat 8-4 kick", "steps must be like 0,4,8 or 0-15 or 0-15:2, got '8-4'"),
            ("clear beat ,", "no steps in ','"),
            ("tap 60 x", "velocity must be a whole number from 0 to 127, got 'x'"),
        ],
    )
    def test_is_explained_and_changes_nothing(self, beat_chat, line, error):
        state = beat_chat.seq.get_state()
        assert run(beat_chat, line) == [f"  Error: {error}"]
        assert beat_chat.seq.get_state() == state

    @pytest.mark.parametrize(
        "line",
        [
            "mute beat ,",
            "solo beat ,",
            "put beat 0 ,",
            "vel beat 0 , 90",
            "remove beat 0 ,",
            "clear beat 0 ,",
            "replace beat , kick",
            "replace beat kick ,",
            "transpose beat , 2",
            "swing beat 10 ,",
            "arp beat , up",
            "euclid beat 4 ,",
            "tap ,",
        ],
    )
    def test_empty_note_list_is_explained_and_changes_nothing(self, beat_chat, line):
        state = beat_chat.seq.get_state()
        assert run(beat_chat, line) == ["  Error: no notes in ','"]
        assert beat_chat.seq.get_state() == state

    @pytest.mark.parametrize(
        "line",
        [
            "put beat 0-15 128",
            "put beat 0-15 kick,128",
            "arp beat 128 up",
            "euclid beat 16 128",
            "replace beat kick 128",
            "tap 128",
        ],
    )
    def test_note_outside_the_midi_range_is_explained_and_changes_nothing(self, beat_chat, line):
        state = beat_chat.seq.get_state()
        assert run(beat_chat, line) == ["  Error: note 128 is outside 0-127"]
        assert beat_chat.seq.get_state() == state

    def test_named_note_outside_the_midi_range(self, beat_chat):
        beat_chat.seq.octave_offset = 0
        assert run(beat_chat, "put beat 0 G#10") == ["  Error: note 128 is outside 0-127"]
        assert run(beat_chat, "put beat 0 C-2") == ["  Error: note -24 is outside 0-127"]

    def test_invalid_note_from_a_session_can_be_removed(self, beat_chat):
        beat_chat.seq.patterns["beat"].set_step(0, 200)
        run(beat_chat, "remove beat 0 200")
        assert beat_chat.seq.patterns["beat"].data[0] == [(36, 100, 1)]

    @pytest.mark.parametrize(
        "line",
        [
            "bpm 0",
            "new p 0",
            "auto beat cc1 0:300",
            "euclid beat 16 128",
            "euclid beat 16 kick 128",
        ],
    )
    def test_does_not_end_playback(self, beat_chat, line):
        run(beat_chat, "bpm 999")
        run(beat_chat, "play")
        run(beat_chat, line)
        steps_played = Event()
        target_step = beat_chat.seq.current_step + 3

        def note_playhead(event):
            if event["type"] == "playhead" and event["step"] >= target_step:
                steps_played.set()

        beat_chat.seq.add_listener(note_playhead)
        try:
            assert steps_played.wait(timeout=2)
        finally:
            run(beat_chat, "stop")

    def test_every_step_of_a_long_pattern_from_a_session_can_be_edited(self, chat):
        chat.seq.patterns["long"] = Pattern("long", 8192)
        run(chat, "put long 5000 60")
        assert chat.seq.patterns["long"].data[5000] == [(60, 100, 1)]

    def test_invalid_controller_from_a_session_can_be_cleared(self, beat_chat):
        beat_chat.seq.patterns["beat"].cc_auto = {128: {0: 1}, 74: {0: 1}}
        run(beat_chat, "auto beat cc128 clear")
        assert beat_chat.seq.patterns["beat"].cc_auto == {74: {0: 1}}

    @pytest.mark.parametrize("line", ["bpm 1", "bpm 999", "new p 1", "new p 4096 15"])
    def test_limits_themselves_are_accepted(self, chat, line):
        assert not any("Error" in text for text in run(chat, line))
