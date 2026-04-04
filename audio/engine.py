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
BLOCK_SIZE = 256        # frames per callback (~5.3ms at 48kHz)
MAX_VOICES = 32         # hard polyphony ceiling


@dataclass
class NoteEvent:
    """A note-on or note-off event pushed from the sequencer thread."""
    note: int
    velocity: int           # 0 = note-off
    track_name: str
    patch: dict | None = None  # snapshot of track patch at fire time


class AudioEngine:
    """Manages the sounddevice output stream, voice pool, and note event queue.

    Thread safety: note_on/note_off are called from the sequencer thread.
    The audio callback runs on a separate high-priority thread managed by
    PortAudio. Communication is via a lock-free queue — no mutexes in the
    callback.
    """

    def __init__(self) -> None:
        self._voice_factories: dict[str, type[Voice]] = {}
        self._voices: list[Voice] = []
        self._event_queue: queue.SimpleQueue[NoteEvent] = queue.SimpleQueue()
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

    def note_on(self, note: int, velocity: int, track_name: str,
                patch: dict | None = None) -> None:
        """Push a note-on event with the current patch snapshot."""
        if velocity > 0:
            self._event_queue.put(NoteEvent(note=note, velocity=velocity,
                                            track_name=track_name,
                                            patch=patch))

    def note_off(self, note: int, track_name: str) -> None:
        """Push a note-off event. Velocity 0 signals release."""
        self._event_queue.put(NoteEvent(note=note, velocity=0, track_name=track_name))

    # ── Audio callback (runs on PortAudio thread) ─────────────────────────

    def _callback(self, outdata: np.ndarray, frames: int,
                  time_info, status) -> None:
        """Fill outdata with mixed voice audio. Must be non-blocking."""
        if status:
            logger.warning("Audio callback status: %s", status)

        # Drain the event queue — spawn or release voices
        factories = self._voice_factories  # read-only snapshot, no lock needed
        while True:
            try:
                event = self._event_queue.get_nowait()
            except queue.Empty:
                break
            if event.velocity == 0:
                # Note-off: release all matching voices for this track+note
                for voice in self._voices:
                    if voice.note == event.note:
                        voice.release()
            else:
                # Note-on: spawn a new voice if a factory is registered
                factory = factories.get(event.track_name)
                if factory is not None:
                    if len(self._voices) >= MAX_VOICES:
                        # Steal the oldest voice to make room
                        self._voices[0].release()
                        self._voices.pop(0)
                        logger.debug("Voice pool full — stole oldest voice for note %d",
                                     event.note)
                    self._voices.append(
                        factory(event.note, event.velocity, event.patch)
                    )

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
        self._stream = None
        self._voices.clear()
        logger.info("Audio engine stopped")

    @property
    def is_running(self) -> bool:
        return self._stream is not None and self._stream.active
