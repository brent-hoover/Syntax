"""Tests for Sequencer playback through an injected MIDI output."""

import threading
from unittest.mock import patch

import pytest

from core.arrangement import Clip
from core.engine import Sequencer
from core.pattern import Pattern
from tests.fake_midi_output import FakeMidiOutput

# 2.5 ms per step keeps the real playback thread fast enough for unit tests.
FAST_BPM = 6000
PLAYBACK_TIMEOUT_SECONDS = 5
ALL_NOTES_OFF_CONTROL = 123


@pytest.fixture()
def midi_output():
    return FakeMidiOutput()


@pytest.fixture()
def sequencer(midi_output):
    seq = Sequencer(midi_output)
    seq.bpm = FAST_BPM
    yield seq
    seq.stop()


def add_pattern(sequencer, name="lead", steps=16, channel=2) -> Pattern:
    pattern = Pattern(name, steps=steps, channel=channel)
    sequencer.patterns[name] = pattern
    return pattern


def play_through_step(sequencer, last_step):
    """Play until `last_step` has fired, then stop."""
    reached = threading.Event()

    def watch_playhead(event):
        if event["type"] == "playhead" and event["step"] >= last_step:
            reached.set()

    sequencer.add_listener(watch_playhead)
    sequencer.play()
    assert reached.wait(PLAYBACK_TIMEOUT_SECONDS), f"playback never reached step {last_step}"
    sequencer.stop()


def test_construction_does_not_open_a_midi_port(midi_output):
    with patch("mido.open_output") as open_output:
        Sequencer(midi_output)
    open_output.assert_not_called()


def test_playback_sends_each_note_on_the_pattern_channel(sequencer, midi_output):
    pattern = add_pattern(sequencer, channel=2)
    pattern.data = {0: [(60, 100, 1)], 2: [(64, 90, 1)]}

    play_through_step(sequencer, last_step=3)

    played = [(m.note, m.velocity, m.channel) for m in midi_output.sent_of_type("note_on")]
    assert played[:2] == [(60, 100, 2), (64, 90, 2)]


def test_playback_releases_a_note_when_its_gate_ends(sequencer, midi_output):
    pattern = add_pattern(sequencer)
    pattern.data = {0: [(60, 100, 1)], 4: [(64, 100, 1)]}

    play_through_step(sequencer, last_step=5)

    note_events = [(m.type, m.note) for m in midi_output.sent if m.type.startswith("note_")]
    assert note_events[:3] == [("note_on", 60), ("note_off", 60), ("note_on", 64)]


def test_muted_pattern_sends_no_notes(sequencer, midi_output):
    pattern = add_pattern(sequencer)
    pattern.data = {0: [(60, 100, 1)]}
    pattern.muted = True

    play_through_step(sequencer, last_step=2)

    assert midi_output.sent_of_type("note_on") == []


def test_playback_sends_automated_control_changes(sequencer, midi_output):
    pattern = add_pattern(sequencer, steps=4, channel=2)
    pattern.cc_auto = {74: {0: 10, 2: 50}}

    play_through_step(sequencer, last_step=2)

    automated = [m for m in midi_output.sent_of_type("control_change") if m.control == 74]
    assert [(m.channel, m.value) for m in automated[:3]] == [(2, 10), (2, 30), (2, 50)]


def test_stop_releases_held_notes_and_silences_every_channel(sequencer, midi_output):
    pattern = add_pattern(sequencer, steps=10_000)
    pattern.data = {0: [(60, 100, 5_000)]}

    play_through_step(sequencer, last_step=1)

    assert [m.note for m in midi_output.sent_of_type("note_off")] == [60]
    silenced = [
        m.channel
        for m in midi_output.sent_of_type("control_change")
        if m.control == ALL_NOTES_OFF_CONTROL
    ]
    assert silenced == list(range(16))


def test_song_mode_plays_only_arranged_patterns(sequencer, midi_output):
    arranged = add_pattern(sequencer, name="lead")
    arranged.data = {0: [(60, 100, 1)]}
    unarranged = add_pattern(sequencer, name="bass")
    unarranged.data = {0: [(36, 100, 1)]}
    sequencer.arrangement.set_clip(0, "lead_track", Clip(pattern="lead"))
    sequencer.song_mode = True

    play_through_step(sequencer, last_step=1)

    assert [m.note for m in midi_output.sent_of_type("note_on")] == [60]


def test_close_closes_the_midi_output(sequencer, midi_output):
    sequencer.close()
    assert midi_output.is_closed
