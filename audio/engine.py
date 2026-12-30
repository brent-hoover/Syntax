"""AudioEngine — real-time audio output via sounddevice + numpy."""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from operator import itemgetter
from typing import TYPE_CHECKING

import numpy as np
import sounddevice as sd

from audio.voice import Voice

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

SAMPLE_RATE = 48000
BLOCK_SIZE = 256  # frames per callback (~5.3ms at 48kHz)
MAX_VOICES = 32  # hard polyphony ceiling
# From a note's due time to its place in the audio, on top of the output latency. A note can
# only join a block that the device has yet to ask for. On the Mac this was measured on, the
# device asks for several blocks at once, in bursts about 23 ms apart, so notes used to wait
# 17 ms on average and up to about 31 ms. This is 20 ms more than that average: enough for
# every note to be ready, so that all of them wait equally long. A device with longer gaps
# between bursts needs a larger value.
HIT_DELAY_SECONDS = 0.037


@dataclass
class NoteEvent:
    """A note-on or note-off event pushed from the sequencer thread."""

    note: int
    velocity: int  # 0 = note-off
    track_name: str
    patch: dict | None = None  # snapshot of track patch at fire time
    voice_class: type[Voice] | None = None  # the track's voice at fire time; None = unregistered
    due_time: float | None = None  # on the time.perf_counter() clock; None = as soon as possible


@dataclass
class _ReadyNote:
    """A note event that the callback can act on without building anything."""

    event: NoteEvent
    voice: Voice | None  # None for a note-off


@dataclass
class _ScheduleCancellation:
    """Ends what the notes queued before it on this track have scheduled."""

    track_name: str


def _snapshot_patch(patch: dict) -> dict:
    """Copy a patch and its drum kit slots, so later edits cannot reach the note.

    Not copy.deepcopy: that iterates the live dicts, and raises if a command on
    another thread adds a param meanwhile. dict() copies each one in a single step.
    """
    return {
        name: dict(value) if isinstance(value, dict) else value
        for name, value in dict(patch).items()
    }


class _TrackVoiceBuilder:
    """Prepares one track's note events, in order, on a thread of its own."""

    def __init__(
        self, track_name: str, prepare: Callable[[NoteEvent | _ScheduleCancellation], None]
    ) -> None:
        self._prepare = prepare
        # None wakes the thread so it can exit
        self._note_events: queue.SimpleQueue[NoteEvent | _ScheduleCancellation | None] = (
            queue.SimpleQueue()
        )
        self._is_cancelled = False
        self._thread = threading.Thread(
            target=self._run, name=f"voice-builder-{track_name}", daemon=True
        )
        self._thread.start()

    def enqueue(self, event: NoteEvent | _ScheduleCancellation) -> None:
        self._note_events.put(event)

    def cancel(self) -> None:
        """Drop events not yet started. The one in progress still completes."""
        self._is_cancelled = True
        self._note_events.put(None)

    def join(self) -> None:
        """Wait for a cancelled builder to complete the event in progress."""
        self._thread.join()

    def _run(self) -> None:
        while (event := self._note_events.get()) is not None and not self._is_cancelled:
            self._prepare(event)


class AudioEngine:
    """Manages the sounddevice output stream, voice pool, and note events.

    Notes cross three threads:

    1. The sequencer thread calls note_on/note_off, which only enqueue.
    2. The track's voice builder thread constructs the Voice for each note-on.
       This may read and resample a file, so it can delay neither step timing
       nor audio. Each track has its own builder, so a slow load on one track
       does not hold up notes on the others.
    3. The PortAudio callback mixes the voices, starting and releasing each on
       the sample its due time falls on. It must not block: no I/O, no voice
       construction, no mutexes.

    Note-offs take the same path as note-ons so they cannot overtake a voice
    that is still being built.
    """

    def __init__(self) -> None:
        self._voice_factories: dict[str, type[Voice]] = {}
        self._voices: list[Voice] = []
        self._voice_builders: dict[str, _TrackVoiceBuilder] = {}
        self._ready_notes: queue.SimpleQueue[_ReadyNote | _ScheduleCancellation] = (
            queue.SimpleQueue()
        )
        # Taken from _ready_notes, but due in a later block. Only the callback uses it.
        self._waiting_notes: list[_ReadyNote] = []
        # From a note's due time to the device time at which it is heard. It also converts
        # between the two clocks. None until the stream's first callback.
        self._due_to_heard: float | None = None
        self._stream: sd.OutputStream | None = None
        self._lock = threading.Lock()  # protects _voice_factories and _voice_builders
        Voice.SAMPLE_RATE = SAMPLE_RATE

    # ── Voice factory registration ────────────────────────────────────────

    def register(self, track_name: str, voice_class: type[Voice]) -> None:
        """Register a Voice subclass for a named track."""
        with self._lock:
            self._voice_factories[track_name] = voice_class
        logger.debug("Registered voice factory '%s' → %s", track_name, voice_class.__name__)

    def unregister(self, track_name: str) -> None:
        with self._lock:
            self._voice_factories.pop(track_name, None)

    # ── Note events (called from sequencer thread) ────────────────────────

    def note_on(
        self,
        note: int,
        velocity: int,
        track_name: str,
        patch: dict | None = None,
        due_time: float | None = None,
    ) -> None:
        """Push a note-on event with a snapshot of the patch as it is now.

        `due_time`, from time.perf_counter(), makes the note sound HIT_DELAY_SECONDS after
        it. Without one the note starts as soon as possible.
        """
        if velocity <= 0:
            return
        with self._lock:
            voice_class = self._voice_factories.get(track_name)
        patch_snapshot = _snapshot_patch(patch) if patch else None
        self._enqueue(NoteEvent(note, velocity, track_name, patch_snapshot, voice_class, due_time))

    def note_off(self, note: int, track_name: str, due_time: float | None = None) -> None:
        """Push a note-off event. Velocity 0 signals release.

        `due_time` delays it as it does a note-on, which keeps the note's length. Without
        one the note is released as soon as possible.
        """
        self._enqueue(NoteEvent(note=note, velocity=0, track_name=track_name, due_time=due_time))

    def cancel_scheduled_notes(self) -> None:
        """Discard notes still waiting for their due time; release those waiting to end.

        Notes played without a due time are not affected.
        """
        with self._lock:
            for track_name, builder in self._voice_builders.items():
                # Behind the track's notes, so that it also covers one still being built
                builder.enqueue(_ScheduleCancellation(track_name))

    def _enqueue(self, event: NoteEvent) -> None:
        """Pass the event to its track's voice builder, unless the engine is stopped."""
        with self._lock:
            if self._stream is None:
                return
            builder = self._voice_builders.get(event.track_name)
            if builder is None:
                builder = _TrackVoiceBuilder(event.track_name, self._prepare_event)
                self._voice_builders[event.track_name] = builder
            builder.enqueue(event)

    # ── Voice construction (runs on voice builder threads) ────────────────

    def _prepare_event(self, event: NoteEvent | _ScheduleCancellation) -> None:
        """Hand the callback the event, with its finished voice if it is a note-on."""
        if isinstance(event, _ScheduleCancellation):
            self._ready_notes.put(event)
            return
        if event.velocity == 0:
            self._ready_notes.put(_ReadyNote(event, voice=None))
            return
        voice = self._build_voice(event)
        if voice is not None:
            self._ready_notes.put(_ReadyNote(event, voice))

    def _build_voice(self, event: NoteEvent) -> Voice | None:
        """Construct the voice for a note-on, or None if the track cannot play it."""
        if event.voice_class is None:
            return None
        try:
            voice = event.voice_class(event.note, event.velocity, event.patch)
        except Exception:
            # Patches hold user-typed values; one bad note must not end the builder thread
            logger.error(
                "Could not build %s for note %d on track '%s'",
                event.voice_class.__name__,
                event.note,
                event.track_name,
                exc_info=True,
            )
            return None
        voice.track_name = event.track_name
        return voice

    # ── Audio callback (runs on PortAudio thread) ─────────────────────────

    def _callback(self, outdata: np.ndarray, frames: int, time_info, status) -> None:
        """Fill outdata with mixed voice audio. Must be non-blocking."""
        if status:
            logger.warning("Audio callback status: %s", status)

        block_due_time = self._due_time_at_block_start(time_info)
        self._receive_ready_notes()

        outdata.fill(0.0)
        mixed_frames = 0
        for start_frame, ready_note in self._take_notes_for_block(block_due_time, frames):
            self._mix_voices(outdata[mixed_frames:start_frame])
            mixed_frames = start_frame
            self._apply_note(ready_note)
        self._mix_voices(outdata[mixed_frames:])

        # Soft-limit via tanh — gives gentle saturation instead of harsh clipping
        np.tanh(outdata, out=outdata)

    def _due_time_at_block_start(self, time_info) -> float | None:
        """The due time of a note that starts on the block's first frame.

        None if the device does not say when the block will be heard.
        """
        if time_info is None or time_info.outputBufferDacTime <= 0:
            return None
        heard_at = time_info.outputBufferDacTime
        if self._due_to_heard is None:
            # Measured once, so that every note gets the same delay. The first block of a
            # stream is asked for as late as any, so it gives the shortest output latency.
            self._due_to_heard = heard_at - time.perf_counter() + HIT_DELAY_SECONDS
        return heard_at - self._due_to_heard

    def _receive_ready_notes(self) -> None:
        """Move every note the builders have finished to the waiting notes."""
        while True:
            try:
                ready_note = self._ready_notes.get_nowait()
            except queue.Empty:
                return
            if isinstance(ready_note, _ScheduleCancellation):
                self._cancel_waiting_notes(ready_note.track_name)
            else:
                self._waiting_notes.append(ready_note)

    def _cancel_waiting_notes(self, track_name: str) -> None:
        still_waiting = []
        for ready_note in self._waiting_notes:
            event = ready_note.event
            if event.track_name != track_name or event.due_time is None:
                still_waiting.append(ready_note)
            elif ready_note.voice is None:
                self._apply_note(ready_note)
        self._waiting_notes = still_waiting

    def _take_notes_for_block(
        self, block_due_time: float | None, frames: int
    ) -> list[tuple[int, _ReadyNote]]:
        """Remove the notes that fall in this block; return them in order with their frames."""
        notes_for_block: list[tuple[int, _ReadyNote]] = []
        still_waiting = []
        for ready_note in self._waiting_notes:
            start_frame = self._start_frame(ready_note.event.due_time, block_due_time)
            if start_frame < frames:
                notes_for_block.append((start_frame, ready_note))
            else:
                still_waiting.append(ready_note)
        self._waiting_notes = still_waiting
        # By frame only: notes on the same frame stay in the order they were played
        notes_for_block.sort(key=itemgetter(0))
        return notes_for_block

    @staticmethod
    def _start_frame(due_time: float | None, block_due_time: float | None) -> int:
        """Frames from the block's start to the note. 0 if it is late or cannot be timed."""
        if due_time is None or block_due_time is None:
            return 0
        frames_until_due = (due_time - block_due_time) * SAMPLE_RATE
        # Also 0 for NaN, which `bpm nan` causes; rounding it would raise and end the audio
        return round(frames_until_due) if frames_until_due > 0 else 0

    def _mix_voices(self, outdata: np.ndarray) -> None:
        """Add the next len(outdata) frames of every voice, and drop finished voices."""
        frames = len(outdata)
        if frames == 0:
            return
        still_active = []
        for voice in self._voices:
            if voice.is_done:
                continue
            outdata += voice.render(frames)
            if not voice.is_done:
                still_active.append(voice)
        self._voices = still_active

    def _apply_note(self, ready_note: _ReadyNote) -> None:
        if ready_note.voice is None:
            self._release_voices(ready_note.event.note, ready_note.event.track_name)
        else:
            self._start_voice(ready_note.voice)

    def _start_voice(self, voice: Voice) -> None:
        if voice.is_done:
            return  # nothing to play, so it must not take a sounding voice's place
        if len(self._voices) >= MAX_VOICES:
            # Steal the oldest voice to make room
            self._voices.pop(0).release()
            logger.debug("Voice pool full — stole oldest voice for note %d", voice.note)
        self._voices.append(voice)

    def _release_voices(self, note: int, track_name: str) -> None:
        for voice in self._voices:
            if voice.note == note and voice.track_name == track_name:
                voice.release()

    # ── Stream lifecycle ──────────────────────────────────────────────────

    def start(self) -> None:
        """Open and start the audio output stream."""
        if self._stream is not None:
            return
        self._due_to_heard = None  # each stream has its own latency
        self._stream = sd.OutputStream(
            samplerate=SAMPLE_RATE,
            blocksize=BLOCK_SIZE,
            channels=2,
            dtype="float32",
            callback=self._callback,
        )
        self._stream.start()
        logger.info("Audio engine started: %dHz, block=%d", SAMPLE_RATE, BLOCK_SIZE)

    def stop(self) -> None:
        """Stop and close the audio output stream."""
        if self._stream is None:
            return
        self._stream.stop()
        self._stream.close()
        self._cancel_voice_builders()
        self._voices.clear()
        logger.info("Audio engine stopped")

    @property
    def is_running(self) -> bool:
        return self._stream is not None and self._stream.active

    def _cancel_voice_builders(self) -> None:
        """Refuse new notes, end the builders and discard voices never started."""
        with self._lock:
            self._stream = None
            builders = list(self._voice_builders.values())
            self._voice_builders.clear()
        # Cancel all before joining any, or a slow build lets the others keep going.
        # Join outside the lock, which note_on needs, because a build can be slow.
        for builder in builders:
            builder.cancel()
        for builder in builders:
            builder.join()
        self._ready_notes = queue.SimpleQueue()
        self._waiting_notes.clear()
