"""Tests for Sequencer playback through an injected MIDI output."""

import threading
from unittest.mock import MagicMock, call, patch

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
        self.interval = interval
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


STEP_SECONDS = 0.125  # one step at 120 BPM
WAKE_DELAY_SECONDS = 0.003  # about what macOS adds to a wait of one step


class SimulatedTime(threading.Event):
    """Stands in for both the clock and the stop event of a run on the test's thread.

    Waiting returns at once and moves the clock on, always later than asked, as a real
    wait does. The run stops once `last_step` has played. `oversleep` adds to the wait
    before the given steps.
    """

    def __init__(
        self,
        last_step: int,
        wake_delay: float = WAKE_DELAY_SECONDS,
        oversleep: dict[int, float] | None = None,
    ) -> None:
        super().__init__()
        self.now = 1000.0
        self._last_step = last_step
        self._wake_delay = wake_delay
        self._oversleep = oversleep or {}
        self._next_step = 0

    def perf_counter(self) -> float:
        return self.now

    def wait(self, timeout: float | None = None) -> bool:
        assert timeout is not None, "the playback thread would never wake"
        self.now += timeout + self._wake_delay + self._oversleep.get(self._next_step, 0)
        return self.is_set()

    def stop_after_last_step(self, event: dict) -> None:
        """Listener that ends the run after the last step."""
        if event["type"] != "playhead":
            return
        self._next_step = event["step"] + 1
        if event["step"] >= self._last_step:
            self.set()


class TimedMidiOutput(FakeMidiOutput):
    """Records when each note message is sent, in steps from the start of the run."""

    def __init__(self, clock: SimulatedTime) -> None:
        super().__init__()
        self._clock = clock
        self._start = clock.now
        self.sent_at: dict[str, list[float]] = {"note_on": [], "note_off": []}

    def send(self, message, /) -> None:
        super().send(message)
        message_type = message.dict()["type"]
        if message_type in self.sent_at:
            self.sent_at[message_type].append(self._clock.now - self._start)


def simulate_run(monkeypatch, clock, pattern, listener=None, audio=None) -> TimedMidiOutput:
    """Play one run of `pattern` at 120 BPM on this thread, against the simulated clock."""
    monkeypatch.setattr("core.engine.time", clock)
    midi_output = TimedMidiOutput(clock)
    sequencer = Sequencer(midi_output)
    sequencer.patterns[pattern.name] = pattern
    sequencer.audio = audio
    sequencer.tracks["kit"] = Track("kit", output="both", instrument="drum")
    sequencer.add_listener(clock.stop_after_last_step)
    if listener is not None:
        sequencer.add_listener(lambda event: listener(sequencer, event))
    sequencer._run(clock)
    return midi_output


def every_step_pattern(gate=1) -> Pattern:
    pattern = Pattern("beat", steps=1, channel=9)
    pattern.data = {0: [(42, 100, gate)]}
    return pattern


def test_late_wake_ups_do_not_slow_the_tempo(monkeypatch):
    midi_output = simulate_run(monkeypatch, SimulatedTime(last_step=100), every_step_pattern())

    late = WAKE_DELAY_SECONDS
    expected = [0] + [step * STEP_SECONDS + late for step in range(1, 101)]
    assert midi_output.sent_at["note_on"] == pytest.approx(expected)


def test_tempo_change_applies_from_the_step_it_was_made_in(monkeypatch):
    def double_tempo_on_step_2(sequencer, event):
        if event["type"] == "playhead" and event["step"] == 2:
            sequencer.bpm = 240

    midi_output = simulate_run(
        monkeypatch, SimulatedTime(last_step=4), every_step_pattern(), double_tempo_on_step_2
    )

    steps_from_start = [0, 1, 2, 2.5, 3]
    expected = [0] + [s * STEP_SECONDS + WAKE_DELAY_SECONDS for s in steps_from_start[1:]]
    assert midi_output.sent_at["note_on"] == pytest.approx(expected)


def test_step_that_overruns_does_not_cause_a_burst(monkeypatch):
    clock = SimulatedTime(last_step=6)
    overrun_steps = 3.5

    def overrun_on_step_2(_sequencer, event):
        if event["type"] == "playhead" and event["step"] == 2:
            clock.now += overrun_steps * STEP_SECONDS

    midi_output = simulate_run(monkeypatch, clock, every_step_pattern(), overrun_on_step_2)

    times = midi_output.sent_at["note_on"]
    gaps = [later - earlier for earlier, later in zip(times[3:], times[4:], strict=False)]
    assert times[3] - times[2] == pytest.approx(overrun_steps * STEP_SECONDS, abs=0.01)
    assert min(gaps) >= STEP_SECONDS - WAKE_DELAY_SECONDS


def test_oversleeping_does_not_cause_a_burst(monkeypatch):
    clock = SimulatedTime(last_step=6, oversleep={3: 2.5 * STEP_SECONDS})

    midi_output = simulate_run(monkeypatch, clock, every_step_pattern())

    times = midi_output.sent_at["note_on"]
    gaps = [later - earlier for earlier, later in zip(times[3:], times[4:], strict=False)]
    assert times[3] - times[2] == pytest.approx(3.5 * STEP_SECONDS)
    assert min(gaps) >= STEP_SECONDS - WAKE_DELAY_SECONDS


def test_waking_exactly_one_step_late_does_not_cause_a_burst(monkeypatch):
    # At 100 BPM the lateness, rounded, comes out just under one step.
    step_seconds = 0.15
    monkeypatch.setattr(Sequencer, "step_duration", step_seconds)
    clock = SimulatedTime(last_step=3, wake_delay=0, oversleep={1: step_seconds})

    midi_output = simulate_run(monkeypatch, clock, every_step_pattern())

    assert midi_output.sent_at["note_on"] == pytest.approx([0, 0.3, 0.45, 0.6])


def test_short_overrun_is_made_up(monkeypatch):
    clock = SimulatedTime(last_step=5)

    def overrun_on_step_2(_sequencer, event):
        if event["type"] == "playhead" and event["step"] == 2:
            clock.now += 1.4 * STEP_SECONDS

    midi_output = simulate_run(monkeypatch, clock, every_step_pattern(), overrun_on_step_2)

    late = WAKE_DELAY_SECONDS
    assert midi_output.sent_at["note_on"][4] == pytest.approx(4 * STEP_SECONDS + late)


def test_each_run_starts_its_own_schedule(monkeypatch):
    sequencer = Sequencer(FakeMidiOutput())
    sequencer.patterns["beat"] = every_step_pattern()
    sent_at = []
    for pause_seconds in (0, 60):
        clock = SimulatedTime(last_step=2)
        clock.now += pause_seconds
        monkeypatch.setattr("core.engine.time", clock)
        midi_output = sequencer.port = TimedMidiOutput(clock)
        sequencer.current_step = 0  # as play() does
        sequencer._listeners = [clock.stop_after_last_step]
        sequencer._run(clock)
        sent_at.append(midi_output.sent_at["note_on"])

    assert len(sent_at[0]) == 3
    assert sent_at[1] == pytest.approx(sent_at[0])


def test_late_step_does_not_hold_its_note_for_an_extra_step(monkeypatch):
    # A note of one step ends 0.1 steps before the next one, so starting it later than
    # that must not push the release past the next step.
    pattern = Pattern("beat", steps=100, channel=2)
    pattern.data = {1: [(60, 100, 1)]}
    clock = SimulatedTime(last_step=4, oversleep={1: 0.2 * STEP_SECONDS})

    midi_output = simulate_run(monkeypatch, clock, pattern)

    assert midi_output.sent_at["note_off"] == pytest.approx([2 * STEP_SECONDS + WAKE_DELAY_SECONDS])


@pytest.mark.parametrize("bpm", [93, 97, 113, 120, 137, 174])
def test_note_that_ends_exactly_on_a_step_is_released_on_it(monkeypatch, bpm):
    pattern = Pattern("beat", steps=100, channel=2)
    pattern.data = {step: [(60 + step, 100, 10)] for step in range(20)}  # 10 * 0.9 = 9 steps
    released_on = {}

    def watch_releases(sequencer, event):
        if event["type"] == "playhead":
            held = {note for note, _channel, _off_time in sequencer.active_notes}
            for note in range(60, 60 + min(20, event["step"] + 1)):
                if note not in held:
                    released_on.setdefault(note - 60, event["step"])

    monkeypatch.setattr(Sequencer, "step_duration", 60.0 / (bpm * 4))
    simulate_run(monkeypatch, SimulatedTime(last_step=30, wake_delay=1e-6), pattern, watch_releases)

    assert released_on == {step: step + 9 for step in range(20)}


def test_swing_delay_counts_from_the_scheduled_step(monkeypatch, swing_timer):
    pattern = Pattern("beat", steps=2, channel=9)
    pattern.data = {1: [(42, 100, 1)]}
    pattern.swing = 50

    simulate_run(monkeypatch, SimulatedTime(last_step=1), pattern)

    swing_seconds = STEP_SECONDS * 0.25
    assert [timer.interval for timer in swing_timer.pending] == pytest.approx(
        [swing_seconds - WAKE_DELAY_SECONDS]
    )


def test_audio_notes_carry_the_times_of_their_steps(monkeypatch):
    """The audio engine places notes by due time, so late wake-ups must not show in it."""
    clock = SimulatedTime(last_step=3)
    start = clock.now
    audio = MagicMock()
    pattern = every_step_pattern()
    pattern.track = "kit"
    simulate_run(monkeypatch, clock, pattern, audio=audio)
    note_on_times = [call.kwargs["due_time"] - start for call in audio.note_on.call_args_list]
    note_off_times = [call.kwargs["due_time"] - start for call in audio.note_off.call_args_list]
    assert note_on_times == pytest.approx([step * STEP_SECONDS for step in range(4)])
    assert note_off_times == pytest.approx([step * STEP_SECONDS for step in range(1, 4)])


@pytest.mark.parametrize("wake_delay", [0.001, 0.004])
def test_wake_up_delay_does_not_change_the_length_of_an_audio_note(monkeypatch, wake_delay):
    """With this swing the gate ends 2.5 ms after a step, so it has not ended on that step."""
    clock = SimulatedTime(last_step=4, wake_delay=wake_delay)
    start = clock.now
    audio = MagicMock()
    sequencer = Sequencer(FakeMidiOutput())
    sequencer.audio = audio
    sequencer.audio_active_notes = [(42, "kit", start + 2 * STEP_SECONDS + 0.0025)]
    sequencer.add_listener(clock.stop_after_last_step)
    monkeypatch.setattr("core.engine.time", clock)
    sequencer._run(clock)
    [note_off] = audio.note_off.call_args_list
    assert note_off.kwargs["due_time"] - start == pytest.approx(3 * STEP_SECONDS)


def test_stop_cancels_scheduled_audio_before_releasing_held_notes(sequencer):
    sequencer.audio = MagicMock()
    sequencer.audio_active_notes = [(42, "kit", 1.0)]
    sequencer._all_notes_off()
    assert sequencer.audio.mock_calls == [
        call.cancel_scheduled_notes(),
        call.note_off(42, "kit", due_time=None),
    ]


def test_song_end_lets_audio_notes_last_until_the_end(monkeypatch):
    """The last hits are still to be heard when the song ends, so they are not cancelled."""
    clock = SimulatedTime(last_step=100)
    start = clock.now
    audio = MagicMock()
    sequencer = Sequencer(FakeMidiOutput())
    sequencer.audio = audio
    sequencer.tracks["kit"] = Track("kit", output="audio", instrument="drum")
    pattern = add_pattern(sequencer, name="beat", steps=2)
    pattern.track = "kit"
    pattern.data = {1: [(42, 100, 4)]}
    sequencer.arrangement.measure_steps = 2
    sequencer.arrangement.clips = {0: {"kit": Clip("beat")}}
    sequencer.song_mode = True
    sequencer.playing = True
    monkeypatch.setattr("core.engine.time", clock)
    sequencer._run(clock)
    [note_off] = audio.note_off.call_args_list
    assert note_off.kwargs["due_time"] - start == pytest.approx(2 * STEP_SECONDS)
    audio.cancel_scheduled_notes.assert_not_called()


def test_panic_does_not_release_a_note_that_it_did_not_cancel(sequencer):
    """Released before its delayed start, a note would then sound without end."""
    sequencer.audio = MagicMock()
    sequencer.audio.cancel_scheduled_notes.side_effect = lambda: (
        sequencer.audio_active_notes.append((38, "kit", 2.0))
    )
    sequencer.audio_active_notes = [(42, "kit", 1.0)]
    sequencer._all_notes_off()
    sequencer.audio.note_off.assert_called_once_with(42, "kit", due_time=None)
    assert sequencer.audio_active_notes == [(38, "kit", 2.0)]
