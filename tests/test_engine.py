"""Tests for Sequencer playback through an injected MIDI output."""

import threading
from unittest.mock import MagicMock, patch

import pytest

from core.arrangement import Clip
from core.engine import Sequencer
from core.pattern import Pattern
from core.tracks import Track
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


class HandFiredTimer:
    """Replaces threading.Timer: the test decides when the delay has passed."""

    pending: list["HandFiredTimer"] = []

    def __init__(self, interval, function, args=(), kwargs=None) -> None:
        self._fire = lambda: function(*args, **(kwargs or {}))

    def start(self) -> None:
        self.pending.append(self)

    @classmethod
    def fire_pending(cls) -> None:
        while cls.pending:
            cls.pending.pop(0)._fire()


@pytest.fixture()
def swing_timer(monkeypatch):
    monkeypatch.setattr(HandFiredTimer, "pending", [])
    monkeypatch.setattr("core.engine.threading.Timer", HandFiredTimer)
    return HandFiredTimer


@pytest.fixture()
def swung_note(sequencer, swing_timer) -> Pattern:
    """A pattern whose only note is delayed by swing, on a track playing MIDI and audio."""
    sequencer.audio = MagicMock()
    sequencer.tracks["bass"] = Track("bass", output="both", instrument="sine")
    pattern = add_pattern(sequencer, steps=10_000)
    pattern.track = "bass"
    pattern.swing = 50
    pattern.data = {1: [(60, 100, 1)]}
    return pattern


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


def record_transport(sequencer) -> list[bool]:
    """Collect the `playing` value of every transport event."""
    transport: list[bool] = []

    def watch_transport(event):
        if event["type"] == "transport":
            transport.append(event["playing"])

    sequencer.add_listener(watch_transport)
    return transport


def play_to_song_end(sequencer):
    """Play in song mode until the playback thread ends by itself."""
    sequencer.song_mode = True
    sequencer.play()
    playback_thread = sequencer._thread
    playback_thread.join(PLAYBACK_TIMEOUT_SECONDS)
    assert not playback_thread.is_alive(), "playback did not end with the song"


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


def test_song_end_releases_a_note_that_is_still_sounding(sequencer, midi_output, caplog):
    pattern = add_pattern(sequencer)
    pattern.data = {15: [(60, 100, 8)]}
    sequencer.arrangement.set_clip(0, "lead_track", Clip(pattern="lead"))
    transport = record_transport(sequencer)

    play_to_song_end(sequencer)

    assert [m.note for m in midi_output.sent_of_type("note_off")] == [60]
    assert not sequencer.playing
    assert transport == [True, False]
    assert "Exception in playback thread" not in caplog.text


def test_empty_arrangement_stops_playback(sequencer, caplog):
    transport = record_transport(sequencer)

    play_to_song_end(sequencer)

    assert not sequencer.playing
    assert transport == [True, False]
    assert "Exception in playback thread" not in caplog.text


def test_empty_arrangement_without_a_measure_length_stops_playback(sequencer):
    """A loaded session can hold measure_steps 0; with no clips it must not matter."""
    sequencer.arrangement.measure_steps = 0
    transport = record_transport(sequencer)

    play_to_song_end(sequencer)

    assert transport == [True, False]


def test_listener_can_stop_playback_as_it_starts(sequencer, midi_output):
    pattern = add_pattern(sequencer)
    pattern.data = {0: [(60, 100, 1)]}
    transport = record_transport(sequencer)
    sequencer.add_listener(lambda event: event.get("playing") and sequencer.stop())

    sequencer.play()

    assert not sequencer.playing
    assert transport == [True, False]
    assert midi_output.sent_of_type("note_on") == []


def test_song_plays_again_from_the_start_after_it_ended(sequencer, midi_output):
    pattern = add_pattern(sequencer)
    pattern.data = {0: [(60, 100, 1)]}
    sequencer.arrangement.set_clip(0, "lead_track", Clip(pattern="lead"))
    transport = record_transport(sequencer)

    play_to_song_end(sequencer)
    play_to_song_end(sequencer)

    assert [m.note for m in midi_output.sent_of_type("note_on")] == [60, 60]
    assert transport == [True, False, True, False]


def test_stop_after_song_end_does_not_report_a_second_stop(sequencer):
    transport = record_transport(sequencer)
    play_to_song_end(sequencer)

    assert sequencer.stop() is None
    assert transport == [True, False]


def test_close_waits_for_a_song_that_is_ending():
    """The ending song still sends note-offs, which must not reach a closed port."""
    is_silencing = threading.Event()
    may_finish = threading.Event()

    class BlockingMidiOutput(FakeMidiOutput):
        def send(self, message, /) -> None:
            is_silencing.set()
            may_finish.wait(PLAYBACK_TIMEOUT_SECONDS)
            assert not self.is_closed
            super().send(message)

    midi_output = BlockingMidiOutput()
    sequencer = Sequencer(midi_output)
    sequencer.song_mode = True
    sequencer.play()
    # An empty song sends nothing until it ends and silences the channels
    assert is_silencing.wait(PLAYBACK_TIMEOUT_SECONDS)
    closing = threading.Thread(target=sequencer.close)
    closing.start()
    closing.join(0.05)
    may_finish.set()
    closing.join(PLAYBACK_TIMEOUT_SECONDS)

    assert midi_output.is_closed
    assert len(midi_output.sent_of_type("control_change")) == 16


def test_swung_note_plays_when_its_delay_ends(sequencer, midi_output, swung_note, swing_timer):
    def fire_after_the_swung_step(event):
        if event["type"] == "playhead" and event["step"] == 1:
            swing_timer.fire_pending()

    sequencer.add_listener(fire_after_the_swung_step)
    play_through_step(sequencer, last_step=2)

    assert [m.note for m in midi_output.sent_of_type("note_on")] == [60]
    sequencer.audio.note_on.assert_called_once()


def test_swung_note_pending_at_stop_does_not_play(sequencer, midi_output, swung_note, swing_timer):
    play_through_step(sequencer, last_step=1)
    assert len(swing_timer.pending) == 1

    swing_timer.fire_pending()

    assert midi_output.sent_of_type("note_on") == []
    sequencer.audio.note_on.assert_not_called()


def test_swung_note_from_a_stopped_run_does_not_play_in_the_next(
    sequencer, midi_output, swung_note, swing_timer
):
    play_through_step(sequencer, last_step=1)
    assert len(swing_timer.pending) == 1

    swung_note.data = {}
    sequencer.play()
    swing_timer.fire_pending()
    sequencer.stop()

    assert midi_output.sent_of_type("note_on") == []
    sequencer.audio.note_on.assert_not_called()


def test_run_that_outlives_its_stop_does_not_affect_the_next(
    sequencer, midi_output, swung_note, swing_timer, monkeypatch
):
    """stop() gives up on a stuck playback thread, which may resume during a later run."""
    swung_note.cc_auto = {74: {0: 10}}  # its event comes just before the step's notes
    is_stuck = threading.Event()
    may_resume = threading.Event()
    playhead_threads = []

    def block_on_the_swung_step(event):
        if event["type"] == "playhead":
            playhead_threads.append(threading.current_thread())
        if event["type"] == "midi_out" and event["step"] == 1 and not is_stuck.is_set():
            is_stuck.set()
            may_resume.wait(PLAYBACK_TIMEOUT_SECONDS)

    sequencer.add_listener(block_on_the_swung_step)
    sequencer.play()
    assert is_stuck.wait(PLAYBACK_TIMEOUT_SECONDS)
    stuck_thread = sequencer._thread
    wait_for_stuck_thread = stuck_thread.join
    # Stands in for the join timing out, without the test waiting for it
    monkeypatch.setattr(stuck_thread, "join", lambda timeout=None: None)
    sequencer.stop()

    # The next run plays a silent song, so any note comes from the stuck one
    sequencer.arrangement.set_clip(10_000, "bass", Clip(pattern="silent"))
    sequencer.song_mode = True
    sequencer.play()
    playhead_threads.clear()
    may_resume.set()
    wait_for_stuck_thread(PLAYBACK_TIMEOUT_SECONDS)
    swing_timer.fire_pending()

    assert not stuck_thread.is_alive()
    assert midi_output.sent_of_type("note_on") == []
    sequencer.audio.note_on.assert_not_called()
    assert stuck_thread not in playhead_threads


def test_note_being_sent_when_playback_stops_is_released(swing_timer):
    """The timer has fired and is inside the MIDI send when stop() clears the notes."""
    is_sending = threading.Event()
    may_send = threading.Event()

    class SlowNoteOnOutput(FakeMidiOutput):
        def send(self, message, /) -> None:
            if message.dict()["type"] == "note_on":
                is_sending.set()
                may_send.wait(PLAYBACK_TIMEOUT_SECONDS)
            super().send(message)

    midi_output = SlowNoteOnOutput()
    sequencer = Sequencer(midi_output)
    sequencer.bpm = FAST_BPM
    pattern = add_pattern(sequencer, steps=10_000)
    pattern.swing = 50
    pattern.data = {1: [(60, 100, 1)]}
    has_swung = threading.Event()
    sequencer.add_listener(lambda event: event.get("step") == 1 and has_swung.set())
    sequencer.play()
    assert has_swung.wait(PLAYBACK_TIMEOUT_SECONDS)

    sending = threading.Thread(target=swing_timer.fire_pending)
    sending.start()
    assert is_sending.wait(PLAYBACK_TIMEOUT_SECONDS)
    stopping = threading.Thread(target=sequencer.stop)
    stopping.start()
    stopping.join(0.05)
    may_send.set()
    sending.join(PLAYBACK_TIMEOUT_SECONDS)
    stopping.join(PLAYBACK_TIMEOUT_SECONDS)

    sent = [message.dict() for message in midi_output.sent]
    note_events = [(message["type"], message["note"]) for message in sent if "note" in message]
    assert note_events == [("note_on", 60), ("note_off", 60)]


def test_close_closes_the_midi_output(sequencer, midi_output):
    sequencer.close()
    assert midi_output.is_closed
