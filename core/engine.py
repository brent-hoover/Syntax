"""Sequencer engine — MIDI playback and timing."""

import json
import logging
import threading
import time
from pathlib import Path

import mido

from core.arrangement import Arrangement
from core.constants import _GM_DRUM_DEFAULTS, DRUM_MAP, OCTAVE_PRESETS
from core.helpers import _load_settings, midi_to_note_name
from core.midi_output import MidiOutput
from core.pattern import Pattern, remap_drum_notes
from core.tracks import Track

logger = logging.getLogger(__name__)

# A note that ends exactly on a step can come out a rounding error after it.
ROUNDING_TOLERANCE_SECONDS = 1e-6


class Sequencer:
    def __init__(self, port: MidiOutput) -> None:
        self.port = port
        self.bpm = 120
        self.steps_per_beat = 4  # 16th notes
        self.playing = False
        self.current_step = 0
        self.patterns: dict[str, Pattern] = {}
        self.tracks: dict[str, Track] = {}
        self.arrangement: Arrangement = Arrangement()
        self.song_mode: bool = False
        self.key_root: str | None = None
        self.key_scale: str | None = None
        self.snap_enabled: bool = False
        self.audio = None  # AudioEngine — injected by server/desktop after init
        settings = _load_settings()
        self.octave_offset: int = settings.get("octave_offset", 0)
        self.active_notes: list[tuple[int, int, float]] = []  # (note, channel, off_time)
        self.audio_active_notes: list[tuple[int, str, float]] = []  # (note, track_name, off_time)
        # Protects active_notes and audio_active_notes — accessed from both the
        # playback thread (_run / _fire_notes / swing Timer threads) and the
        # main thread (_all_notes_off via stop()). A note is sent and recorded under
        # one hold, so stop() either releases it or prevents it.
        self._notes_lock = threading.Lock()
        # Makes a stop() that races the end of a song clean up only once
        self._transport_lock = threading.Lock()

        self._listeners: list = []
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()  # replaced by each play(), so each run has its own

    def add_listener(self, callback) -> None:
        self._listeners.append(callback)

    def remove_listener(self, callback) -> None:
        self._listeners.remove(callback)

    def _notify(self, event: dict) -> None:
        for cb in self._listeners:
            cb(event)

    @property
    def step_duration(self) -> float:
        return 60.0 / (self.bpm * self.steps_per_beat)

    def _send(self, msg) -> None:
        self.port.send(msg)

    def _fire_notes(self, pat, step_notes, now, *, step=None, swing=0, stop_event=None) -> None:
        """Send note events for a pattern step, routing via track config.

        `now` is when the notes are due. They are sent at once, perhaps a little late,
        but their gates count from it, so a late step does not lengthen its notes. The
        audio engine places its notes by it, so there they are not even late.
        `stop_event` belongs to the run the notes are part of (default: the current
        one). Once it is set nothing more is sent, even if a later run is playing.
        """
        if stop_event is None:
            stop_event = self._stop_event
        track = self.tracks.get(pat.track) if pat.track else None
        if track and track.muted:
            return
        send_midi = track.sends_midi if track else True
        audio = self.audio
        audio_track = (
            track if track and track.sends_audio and track.instrument is not None else None
        )

        fired = []
        for note, vel, gate in step_notes:
            if note in pat.muted_notes:
                continue

            off_time = now + self.step_duration * gate * 0.9

            with self._notes_lock:
                if stop_event.is_set():
                    break
                if send_midi:
                    msg = mido.Message("note_on", note=note, channel=pat.channel, velocity=vel)
                    self._send(msg)
                    self.active_notes.append((note, pat.channel, off_time))

                if audio is not None and audio_track is not None:
                    audio.note_on(
                        note, vel, audio_track.name, patch=dict(audio_track.patch), due_time=now
                    )
                    self.audio_active_notes.append((note, audio_track.name, off_time))

            note_name = midi_to_note_name(note, self.octave_offset)
            fired.append(
                {
                    "note": note,
                    "name": note_name,
                    "vel": vel,
                    "gate": gate,
                    "ch": pat.channel,
                    "swing": swing,
                }
            )
        if fired:
            self._notify(
                {
                    "type": "midi_out",
                    "pattern": pat.name,
                    "step": step if step is not None else -1,
                    "notes": fired,
                }
            )

    def _interpolate_cc(
        self, keyframes: dict[int, int], step: int, total_steps: int, mode: str
    ) -> int:
        """Interpolate CC value at a given step from keyframes with wrap-around."""
        if not keyframes:
            return 0
        sorted_steps = sorted(keyframes.keys())
        if len(sorted_steps) == 1:
            return keyframes[sorted_steps[0]]
        step = step % total_steps
        if step in keyframes:
            return keyframes[step]
        prev_s = next_s = None
        for s in sorted_steps:
            if s < step:
                prev_s = s
            elif s > step and next_s is None:
                next_s = s
        if prev_s is None:
            prev_s = sorted_steps[-1]
        if next_s is None:
            next_s = sorted_steps[0]
        prev_v = keyframes[prev_s]
        next_v = keyframes[next_s]
        if prev_s < next_s:
            span = next_s - prev_s
            pos = step - prev_s
        else:
            span = (total_steps - prev_s) + next_s
            pos = (step - prev_s) % total_steps
        t = pos / span if span > 0 else 0.0
        if mode == "step":
            return prev_v
        elif mode == "exp":
            t = t * t
        return max(0, min(127, round(prev_v + (next_v - prev_v) * t)))

    def _all_notes_off(self) -> None:
        """Silence every note at once, including audio hits that have not started yet."""
        midi_notes, audio_notes = self._take_held_notes()
        # After taking the notes: one played in between is then cancelled as well, and not
        # released before it starts, which would leave it sounding.
        if self.audio is not None:
            self.audio.cancel_scheduled_notes()
        self._release_notes(midi_notes, audio_notes, audio_due_time=None)

    def _take_held_notes(self) -> tuple[list[tuple[int, int, float]], list[tuple[int, str, float]]]:
        """Return the held MIDI and audio notes, which the caller must then release."""
        with self._notes_lock:
            midi_notes = list(self.active_notes)
            audio_notes = list(self.audio_active_notes)
            self.active_notes.clear()
            self.audio_active_notes.clear()
        return midi_notes, audio_notes

    def _release_notes(
        self,
        midi_notes: list[tuple[int, int, float]],
        audio_notes: list[tuple[int, str, float]],
        audio_due_time: float | None,
    ) -> None:
        """Send note-offs: MIDI for now, audio for its due time (None: also for now)."""
        for note, ch, _t in midi_notes:
            self._send(mido.Message("note_off", note=note, channel=ch, velocity=0))
        for ch in range(16):
            self._send(mido.Message("control_change", channel=ch, control=123, value=0))
        if self.audio is not None:
            for note, track_name, _t in audio_notes:
                self.audio.note_off(note, track_name, due_time=audio_due_time)

    def _kill_thread(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)
        self._thread = None

    def _run(self, stop_event: threading.Event) -> None:
        """Play steps until `stop_event`, which belongs to this run only, is set."""
        _debug = logger.isEnabledFor(logging.DEBUG)
        # When the step is due, not when this thread wakes: waits end a few ms late, and
        # measuring from there would add that to every step.
        step_time = time.perf_counter()
        while not stop_event.is_set():
            try:
                if _debug:
                    logger.debug("step %d", self.current_step)

                now = time.perf_counter()
                if now >= step_time + self.step_duration:
                    # Resume the beat from now: playing the missed steps at once to catch
                    # up would sound as a burst.
                    step_time = now

                # MIDI goes by `now`, as it is sent now. Audio goes by the step, or the wake-up
                # delay could decide on which step a note ends.
                audio_now = step_time + ROUNDING_TOLERANCE_SECONDS
                with self._notes_lock:
                    midi_expired = [(n, ch) for n, ch, t in self.active_notes if now >= t]
                    self.active_notes = [(n, ch, t) for n, ch, t in self.active_notes if now < t]
                    audio_expired = [
                        (n, tn) for n, tn, t in self.audio_active_notes if audio_now >= t
                    ]
                    self.audio_active_notes = [
                        (n, tn, t) for n, tn, t in self.audio_active_notes if audio_now < t
                    ]
                for note, ch in midi_expired:
                    self._send(mido.Message("note_off", note=note, channel=ch, velocity=0))
                if self.audio is not None:
                    for note, track_name in audio_expired:
                        self.audio.note_off(note, track_name, due_time=step_time)

                if stop_event.is_set():
                    break

                if self.song_mode:
                    if self._is_song_over():
                        self._end_song(step_time)
                        break
                    self._run_song_step(step_time, stop_event)
                else:
                    self._run_pattern_step(step_time, stop_event)

                if stop_event.is_set():
                    break  # current_step may already belong to the next run

                self.current_step += 1
                self._notify({"type": "playhead", "step": self.current_step - 1})

                step_time += self.step_duration
                sleep_time = step_time - time.perf_counter()
                if sleep_time > 0:
                    stop_event.wait(sleep_time)
            except Exception:
                logger.error("Exception in playback thread", exc_info=True)
                break

    def _run_pattern_step(self, step_time: float, stop_event: threading.Event) -> None:
        """Fire notes for all patterns at the current step (loop mode)."""
        is_odd_step = self.current_step % 2 == 1
        for pat in self.patterns.values():
            if pat.muted:
                continue
            cur = self.current_step % pat.steps

            if pat.cc_auto:
                cc_sent = []
                for cc_num, keyframes in pat.cc_auto.items():
                    mode = pat.cc_interp.get(cc_num, "linear")
                    val = self._interpolate_cc(keyframes, cur, pat.steps, mode)
                    self._send(
                        mido.Message(
                            "control_change", channel=pat.channel, control=cc_num, value=val
                        )
                    )
                    cc_sent.append({"cc": cc_num, "value": val})
                if cc_sent:
                    self._notify(
                        {
                            "type": "midi_out",
                            "pattern": pat.name,
                            "step": cur,
                            "notes": [],
                            "cc": cc_sent,
                        }
                    )

            step_notes = pat.data.get(cur, [])
            if not step_notes:
                continue
            if not is_odd_step:
                self._fire_notes(pat, step_notes, step_time, step=cur, stop_event=stop_event)
            else:
                straight = []
                by_swing: dict[int, list] = {}
                for entry in step_notes:
                    note = entry[0]
                    sw = pat.swing_notes.get(note, pat.swing)
                    if sw == 0:
                        straight.append(entry)
                    else:
                        by_swing.setdefault(sw, []).append(entry)
                if straight:
                    self._fire_notes(pat, straight, step_time, step=cur, stop_event=stop_event)
                for sw_val, notes in by_swing.items():
                    swung_time = step_time + self.step_duration * (sw_val / 100) * 0.5
                    threading.Timer(
                        max(0.0, swung_time - time.perf_counter()),
                        self._fire_notes,
                        args=(pat, notes, swung_time),
                        kwargs={"step": cur, "swing": sw_val, "stop_event": stop_event},
                    ).start()

    def _is_song_over(self) -> bool:
        """True once the current step is past the last measure that has clips."""
        if not self.arrangement.clips:
            return True
        measure = self.current_step // self.arrangement.measure_steps
        return measure > max(self.arrangement.clips)

    def _end_song(self, end_time: float) -> None:
        """Stop from the playback thread, which cannot use stop(): that joins this thread.

        Audio is heard later than it is sent, so its last notes are left to end on time.
        """
        if not self._claim_stop():
            return  # stop() got here first and does the cleanup
        logger.info("Song ended")
        self._stop_event.set()
        midi_notes, audio_notes = self._take_held_notes()
        self._release_notes(midi_notes, audio_notes, audio_due_time=end_time)
        self._notify_stopped()

    def _run_song_step(self, step_time: float, stop_event: threading.Event) -> None:
        """Fire clips from the arrangement at the current step (song mode)."""
        measure = self.current_step // self.arrangement.measure_steps
        step_within_measure = self.current_step % self.arrangement.measure_steps

        measure_clips = self.arrangement.clips.get(measure, {})
        for _track_name, clip in measure_clips.items():
            if clip.muted:
                continue
            pat = self.patterns.get(clip.pattern)
            if pat is None or pat.muted:
                continue

            effective_end = clip.end if clip.end is not None else pat.steps - 1
            pat_step = clip.start + step_within_measure
            if pat_step > effective_end:
                continue

            step_notes = pat.data.get(pat_step, [])
            if step_notes:
                self._fire_notes(pat, step_notes, step_time, step=pat_step, stop_event=stop_event)

    def play(self) -> str | None:
        if self.playing:
            return None
        logger.info("Starting playback at %s BPM", self.bpm)
        self._kill_thread()
        self.playing = True
        self.current_step = 0
        self._stop_event = threading.Event()
        playback_thread = threading.Thread(
            target=self._run, args=(self._stop_event,), daemon=True, name="sequencer-playback"
        )
        self._thread = playback_thread
        # Before the thread starts: an empty song can end, and say so, immediately.
        # A listener may call stop() here; the thread then finds its event set and exits.
        self._notify({"type": "transport", "playing": True, "bpm": self.bpm})
        playback_thread.start()
        return f"▶ Playing at {self.bpm} BPM"

    def stop(self) -> str | None:
        if not self._claim_stop():
            return None
        logger.info("Stopping playback")
        self._kill_thread()
        self._all_notes_off()
        self._notify_stopped()
        return "⏹ Stopped"

    def _claim_stop(self) -> bool:
        """Mark playback as stopped. False if it already was, so there is nothing to clean up."""
        with self._transport_lock:
            was_playing = self.playing
            self.playing = False
        return was_playing

    def _notify_stopped(self) -> None:
        self._notify({"type": "transport", "playing": False, "bpm": self.bpm})

    def close(self) -> None:
        self.stop()
        self._kill_thread()  # a song that just ended may still be sending its note-offs
        self.port.close()
        logger.info("MIDI port closed")

    def get_state(self) -> dict:
        return {
            "type": "state",
            "bpm": self.bpm,
            "playing": self.playing,
            "octave_offset": self.octave_offset,
            "patterns": {name: pat.to_dict() for name, pat in self.patterns.items()},
            "tracks": {name: t.to_dict() for name, t in self.tracks.items()},
            "drum_map": {v: k for k, v in DRUM_MAP.items()},
            "arrangement": self.arrangement.to_dict(),
            "song_mode": self.song_mode,
            "key_root": self.key_root,
            "key_scale": self.key_scale,
            "snap_enabled": self.snap_enabled,
        }

    def describe(self) -> str:
        """Return a compact human-readable description of the full song state."""
        lines = []
        status = "playing" if self.playing else "stopped"
        preset = next(
            (k for k, v in OCTAVE_PRESETS.items() if v == self.octave_offset),
            "custom",
        )
        lines.append(f"BPM: {self.bpm}  Status: {status}  Octave: {preset}")
        lines.append(f"Patterns: {len(self.patterns)}")
        lines.append("")
        if not self.patterns:
            lines.append("(no patterns)")
            return "\n".join(lines)

        reverse_drums = {v: k for k, v in DRUM_MAP.items()}
        for pat in self.patterns.values():
            muted = " [MUTED]" if pat.muted else ""
            swing_info = f" swing={pat.swing}%" if pat.swing else ""
            lines.append(
                f'Pattern "{pat.name}" (ch={pat.channel}, {pat.steps} steps{muted}{swing_info}):'
            )
            all_notes: set[int] = set()
            for step_notes in pat.data.values():
                for n, _v, _g in step_notes:
                    all_notes.add(n)
            if not all_notes:
                lines.append("  (empty)")
            else:
                for note in sorted(all_notes):
                    if pat.channel == 9 and note in reverse_drums:
                        label = f"{reverse_drums[note]}({note})"
                    else:
                        label = f"{midi_to_note_name(note, self.octave_offset)}({note})"
                    hits = []
                    for step in sorted(pat.data.keys()):
                        for n, v, g in pat.data[step]:
                            if n == note:
                                hits.append((step, v, g))
                    steps = [h[0] for h in hits]
                    vels = {h[1] for h in hits}
                    gates = {h[2] for h in hits}
                    suffix = ""
                    if len(vels) == 1:
                        v = next(iter(vels))
                        if v != 100:
                            suffix += f" v{v}"
                    else:
                        suffix += f" v[{','.join(str(v) for v in sorted(vels))}]"
                    if len(gates) == 1:
                        g = next(iter(gates))
                        if g != 1:
                            suffix += f" g{g}"
                    else:
                        suffix += f" g[{','.join(str(g) for g in sorted(gates))}]"
                    if note in pat.swing_notes:
                        suffix += f" sw{pat.swing_notes[note]}%"
                    if note in pat.muted_notes:
                        suffix += " [muted]"
                    lines.append(f"  {label:>14s}: [{','.join(str(s) for s in steps)}]{suffix}")
            if pat.cc_auto:
                for cc_num in sorted(pat.cc_auto):
                    mode = pat.cc_interp.get(cc_num, "linear")
                    kf = pat.cc_auto[cc_num]
                    kf_str = " ".join(f"{s}:{v}" for s, v in sorted(kf.items()))
                    lines.append(f"  CC{cc_num} ({mode}): {kf_str}")
            lines.append("")
        return "\n".join(lines)

    def sync_audio(self) -> None:
        """Re-register all track instruments with the audio engine.

        Called after engine start or session load to ensure any saved track
        assignments are wired up to the audio engine.
        """
        if self.audio is None:
            return
        from audio.registry import get_voice

        for track in self.tracks.values():
            if track.instrument:
                voice_cls = get_voice(track.instrument)
                if voice_cls is not None:
                    self.audio.register(track.name, voice_cls)
                    logger.info("Synced instrument '%s' → track '%s'", track.instrument, track.name)
                else:
                    logger.warning(
                        "Unknown instrument '%s' on track '%s'", track.instrument, track.name
                    )

    def save(self, filepath: str) -> str:
        data = {
            "bpm": self.bpm,
            "steps_per_beat": self.steps_per_beat,
            "octave_offset": self.octave_offset,
            "patterns": {name: pat.to_dict() for name, pat in self.patterns.items()},
            "tracks": {name: t.to_dict() for name, t in self.tracks.items()},
            "drum_map": dict(DRUM_MAP),
            "arrangement": self.arrangement.to_dict(),
            "song_mode": self.song_mode,
            "key_root": self.key_root,
            "key_scale": self.key_scale,
            "snap_enabled": self.snap_enabled,
        }
        path = Path(filepath)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w") as f:
            json.dump(data, f, indent=2)
        logger.info("Saved %d patterns to %s", len(self.patterns), path)
        return str(path)

    def load(self, filepath: str) -> str:
        with open(filepath) as f:
            data = json.load(f)
        self.bpm = data["bpm"]
        self.steps_per_beat = data.get("steps_per_beat", 4)
        self.octave_offset = data.get("octave_offset", 0)
        self.patterns.clear()
        for name, pat_dict in data["patterns"].items():
            self.patterns[name] = Pattern.from_dict(pat_dict)
        self.tracks.clear()
        for name, track_dict in data.get("tracks", {}).items():
            self.tracks[name] = Track.from_dict(track_dict)
        DRUM_MAP.clear()
        DRUM_MAP.update(data.get("drum_map", _GM_DRUM_DEFAULTS))
        remap_drum_notes(self.patterns)
        if "arrangement" in data:
            self.arrangement = Arrangement.from_dict(data["arrangement"])
        else:
            self.arrangement = Arrangement()
        self.song_mode = data.get("song_mode", False)
        self.key_root = data.get("key_root")
        self.key_scale = data.get("key_scale")
        self.snap_enabled = data.get("snap_enabled", False)
        logger.info(
            "Loaded %d patterns, %d arrangement clips from %s",
            len(self.patterns),
            len(self.arrangement.clips),
            filepath,
        )
        return str(filepath)
