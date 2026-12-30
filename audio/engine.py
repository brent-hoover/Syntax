"""AudioEngine — real-time audio output via sounddevice + numpy."""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass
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


@dataclass
class NoteEvent:
    """A note-on or note-off event pushed from the sequencer thread."""

    note: int
    velocity: int  # 0 = note-off
    track_name: str
    patch: dict | None = None  # snapshot of track patch at fire time
    voice_class: type[Voice] | None = None  # the track's voice at fire time; None = unregistered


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

    def __init__(self, track_name: str, prepare: Callable[[NoteEvent], None]) -> None:
        self._prepare = prepare
        # None wakes the thread so it can exit
        self._note_events: queue.SimpleQueue[NoteEvent | None] = queue.SimpleQueue()
        self._is_cancelled = False
        self._thread = threading.Thread(
            target=self._run, name=f"voice-builder-{track_name}", daemon=True
        )
        self._thread.start()

    def enqueue(self, event: NoteEvent) -> None:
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
    3. The PortAudio callback starts and releases voices, then mixes them. It
       must not block: no I/O, no voice construction, no mutexes.

    Note-offs take the same path as note-ons so they cannot overtake a voice
    that is still being built.
    """

    def __init__(self) -> None:
        self._voice_factories: dict[str, type[Voice]] = {}
        self._voices: list[Voice] = []
        self._voice_builders: dict[str, _TrackVoiceBuilder] = {}
        # A Voice is ready to start; a NoteEvent here is always a note-off
        self._ready_events: queue.SimpleQueue[Voice | NoteEvent] = queue.SimpleQueue()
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

    def note_on(self, note: int, velocity: int, track_name: str, patch: dict | None = None) -> None:
        """Push a note-on event with a snapshot of the patch as it is now."""
        if velocity <= 0:
            return
        with self._lock:
            voice_class = self._voice_factories.get(track_name)
        patch_snapshot = _snapshot_patch(patch) if patch else None
        self._enqueue(NoteEvent(note, velocity, track_name, patch_snapshot, voice_class))

    def note_off(self, note: int, track_name: str) -> None:
        """Push a note-off event. Velocity 0 signals release."""
        self._enqueue(NoteEvent(note=note, velocity=0, track_name=track_name))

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

    def _prepare_event(self, event: NoteEvent) -> None:
        """Hand the callback a finished voice for a note-on, or the note-off itself."""
        ready_event = event if event.velocity == 0 else self._build_voice(event)
        if ready_event is not None:
            self._ready_events.put(ready_event)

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

        self._apply_ready_events()

        # Mix active voices into output buffer
        outdata.fill(0.0)
        still_active = []
        for voice in self._voices:
            if voice.is_done:
                continue
            buf = voice.render(frames)
            outdata += buf
            if not voice.is_done:
                still_active.append(voice)
        self._voices = still_active

        # Soft-limit via tanh — gives gentle saturation instead of harsh clipping
        np.tanh(outdata, out=outdata)

    def _apply_ready_events(self) -> None:
        """Start or release voices for every event the builder has finished."""
        while True:
            try:
                event = self._ready_events.get_nowait()
            except queue.Empty:
                return
            if isinstance(event, Voice):
                self._start_voice(event)
            else:
                self._release_voices(event.note, event.track_name)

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
        self._ready_events = queue.SimpleQueue()
