"""AudioEngine — real-time audio output via sounddevice + numpy."""

from __future__ import annotations

import logging
import queue
import threading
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


class AudioEngine:
    """Manages the sounddevice output stream, voice pool, and note event queues.

    Notes cross three threads, in order, through two queues:

    1. The sequencer thread calls note_on/note_off, which only enqueue.
    2. The voice builder thread constructs the Voice for each note-on. This may
       read and resample a file, so it can delay neither step timing nor audio.
    3. The PortAudio callback starts and releases voices, then mixes them. It
       must not block: no I/O, no voice construction, no mutexes.

    Note-offs take the same path as note-ons so they cannot overtake a voice
    that is still being built.
    """

    def __init__(self) -> None:
        self._voice_factories: dict[str, type[Voice]] = {}
        self._voices: list[Voice] = []
        # None tells the voice builder to exit
        self._note_events: queue.SimpleQueue[NoteEvent | None] = queue.SimpleQueue()
        # A Voice is ready to start; a NoteEvent here is always a note-off
        self._ready_events: queue.SimpleQueue[Voice | NoteEvent] = queue.SimpleQueue()
        self._voice_builder: threading.Thread | None = None
        self._stream: sd.OutputStream | None = None
        self._lock = threading.Lock()  # protects _voice_factories only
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
        """Push a note-on event with the current patch snapshot."""
        if velocity > 0:
            self._note_events.put(
                NoteEvent(note=note, velocity=velocity, track_name=track_name, patch=patch)
            )

    def note_off(self, note: int, track_name: str) -> None:
        """Push a note-off event. Velocity 0 signals release."""
        self._note_events.put(NoteEvent(note=note, velocity=0, track_name=track_name))

    # ── Voice construction (runs on voice builder thread) ─────────────────

    def _build_voices(self) -> None:
        """Turn note events into ready events, in order, until told to exit."""
        while (event := self._note_events.get()) is not None:
            if event.velocity == 0:
                self._ready_events.put(event)
                continue
            voice = self._build_voice(event)
            if voice is not None:
                self._ready_events.put(voice)

    def _build_voice(self, event: NoteEvent) -> Voice | None:
        """Construct the voice for a note-on, or None if the track cannot play it."""
        with self._lock:
            factory = self._voice_factories.get(event.track_name)
        if factory is None:
            return None
        try:
            voice = factory(event.note, event.velocity, event.patch)
        except Exception:
            # Patches hold user-typed values; one bad note must not end the builder thread
            logger.error(
                "Could not build %s for note %d on track '%s'",
                factory.__name__,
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
        self._voice_builder = threading.Thread(
            target=self._build_voices, name="voice-builder", daemon=True
        )
        self._voice_builder.start()
        logger.info("Audio engine started: %dHz, block=%d", SAMPLE_RATE, BLOCK_SIZE)

    def stop(self) -> None:
        """Stop and close the audio output stream."""
        if self._stream is None:
            return
        self._stream.stop()
        self._stream.close()
        self._stream = None
        self._stop_voice_builder()
        self._voices.clear()
        logger.info("Audio engine stopped")

    @property
    def is_running(self) -> bool:
        return self._stream is not None and self._stream.active

    def _stop_voice_builder(self) -> None:
        """End the builder thread and discard the voices it built but never started."""
        if self._voice_builder is None:
            return
        self._note_events.put(None)
        self._voice_builder.join()
        self._voice_builder = None
        self._ready_events = queue.SimpleQueue()
