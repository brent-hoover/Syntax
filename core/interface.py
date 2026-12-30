"""Command registry, Macro, and CommandInterface."""

import copy
import json
import logging
import random
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path

import mido

from audio.registry import VOICE_REGISTRY, get_voice
from audio.synths.drum import DEFAULT_808_KIT, find_kit_sound
from core.arguments import (
    InvalidArgumentError,
    parse_decimal,
    parse_number_ranges,
    parse_whole_number,
)
from core.arrangement import Clip
from core.constants import (
    _GM_DRUM_DEFAULTS,
    CATEGORY_ORDER,
    DRUM_MAP,
    OCTAVE_PRESETS,
)
from core.engine import Sequencer
from core.helpers import (
    MACROS_DIR,
    _load_settings,
    _save_settings,
    midi_to_note_name,
    note_name_to_midi,
    parse_note_list,
)
from core.midi_output import MidiOutput
from core.pattern import Pattern, drop_silent_sharers, drum_note_moves
from core.synth_dispatch import SynthDispatcher
from core.theory import (
    available_scales,
    chord_notes,
    degree_to_midi,
    identify_notes,
    parse_key_root,
    progression_chords,
    scale_notes,
    snap_to_scale,
)
from core.tracks import VALID_OUTPUTS, Track

logger = logging.getLogger(__name__)

MAX_MIDI_NOTE = 127
MAX_MIDI_DATA = 127  # velocities, controllers, CC values and programs are 7-bit
MAX_MIDI_CHANNEL = 15
MAX_VOLUME_PERCENT = 12700  # takes the quietest hit (velocity 1) to the loudest
# Zero stops the clock and very large tempos make it spin without sleeping.
MIN_TEMPO = 1
MAX_TEMPO = 999
# 256 bars of 4/4: far above real use, low enough that filling a pattern stays quick.
MAX_PATTERN_STEPS = 4096
MAX_BAR = 9999
TAP_SECONDS = 0.3


@dataclass
class Macro:
    name: str
    commands: list[str]
    params: list[str]
    description: str = ""
    scope: str = "project"

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "commands": self.commands,
            "params": self.params,
            "description": self.description,
            "scope": self.scope,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Macro":
        return cls(
            name=d["name"],
            commands=d["commands"],
            params=d.get("params", []),
            description=d.get("description", ""),
            scope=d.get("scope", "project"),
        )


# The name becomes a file name in MACROS_DIR, so path separators must never match.
_MACRO_NAME_PATTERN = re.compile(r"[\w-]+")


def macro_name_error(name: str) -> str | None:
    """Return the message to show if `name` is not a valid macro name, else None."""
    if _MACRO_NAME_PATTERN.fullmatch(name):
        return None
    return f"Invalid macro name {name!r}: use letters, digits, '-' and '_'"


@dataclass
class CommandDef:
    name: str
    handler: str
    category: str
    description: str
    usage: str = ""
    aliases: list[str] = field(default_factory=list)
    hint_args: list[str] = field(default_factory=list)
    hidden: bool = False


_command_registry: list[CommandDef] = []


class MissingArgumentsError(Exception):
    """A command was called with fewer arguments than it requires."""


def command(
    name: str,
    category: str,
    description: str,
    usage: str = "",
    aliases: list[str] | None = None,
    hint_args: list[str] | None = None,
    hidden: bool = False,
):
    def decorator(fn):
        _command_registry.append(
            CommandDef(
                name=name,
                handler=fn.__name__,
                category=category,
                description=description,
                usage=usage,
                aliases=aliases or [],
                hint_args=hint_args or [],
                hidden=hidden,
            )
        )
        return fn

    return decorator


_COMMAND_DETAILS: dict[str, str] = {
    "put": (
        "Set notes at steps.\nUsage: put <pattern> <steps> <notes> [velocity] [gate]"
        "\nSteps: 0,4,8 | 0-15 | 0-15:2\nNotes: C3 | kick | 60 | C3,E3,G3"
    ),
    "euclid": "Euclidean rhythm.\nUsage: euclid <pattern> <hits> [notes|scale] [vel]",
    "arp": "Arpeggiator.\nUsage: arp <pattern> <notes|scale> <up|down|updown|random>",
    "clear": "Clear pattern steps.\nUsage: clear <pattern> [steps] [note]",
    "swing": "Set swing amount.\nUsage: swing <pattern> <0-100> [note]",
    "vel": "Change velocity of existing hits.\nUsage: vel <pattern> <steps> <note> <velocity>",
    "remove": "Remove a note from steps.\nUsage: remove <pattern> <steps> <note>",
    "replace": "Swap one note for another.\nUsage: replace <pattern> <old_note> <new_note>",
    "transpose": "Shift notes by semitones.\nUsage: transpose <pattern> [note] <+/-N>",
    "auto": "CC automation keyframes.\nUsage: auto <pattern> cc<N> <step:val ...>",
    "mute": "Toggle mute.\nUsage: mute <pattern> [note]",
    "solo": "Solo pattern or note.\nUsage: solo <pattern> [note]",
    "volume": "Adjust velocity.\nUsage: volume <pattern> <+/-N or N%>\nAlias: vol",
    "macro": (
        "Reusable command sequences.\nUsage: macro <def|list|show|delete|global|local|edit> ..."
    ),
    "save": "Save session.\nUsage: save [filename]",
    "load": "Load session.\nUsage: load <filename>",
    "history": "Command history.\nUsage: history <view|delete|copy|paste> [args]",
    "tap": "Play a single note.\nUsage: tap <note> [velocity] [track|channel]",
    "octave": "Set note naming convention.\nUsage: octave <element|yamaha|ableton>",
    "drummap": "Edit drum name mappings.\nUsage: drummap <name> <note> | reset",
    "new": "Create pattern.\nUsage: new <name> [steps] [channel]",
    "chord": (
        "Place chord tones on a pattern."
        "\nUsage: chord <pat> [steps] <symbol>"
        "\nExamples: chord bass Cm7 | chord bass 0,4,8 Gmaj7"
    ),
    "key": (
        "Set global musical key."
        "\nUsage: key <root> <scale> | key off"
        "\nExamples: key C minor | key F# dorian | key off"
    ),
    "degree": (
        "Place scale degrees on a pattern. Requires key."
        "\nUsage: degree <pat> <steps> <degrees>"
        "\nExamples: degree bass 0-15 1,3,5"
    ),
    "snap": "Toggle scale snapping for put.\nUsage: snap <on|off>",
    "identify": "Identify the chord in a pattern.\nUsage: identify <pattern>",
    "progression": (
        "Generate a chord progression."
        "\nUsage: progression <pat> <numerals> <key>"
        "\nExamples: progression bass I-IV-V-I Cmaj"
    ),
}


class CommandInterface:
    """Command dispatcher shared by CLI and web UI."""

    _META_COMMANDS = {"undo", "redo", "history"}

    def __init__(self, midi_output: MidiOutput) -> None:
        self.seq = Sequencer(midi_output)
        self._output: list[str] = []
        self._commands: dict[str, CommandDef] = {}
        for cmd_def in _command_registry:
            self._commands[cmd_def.name] = cmd_def
            for alias in cmd_def.aliases:
                self._commands[alias] = cmd_def
        self._macros: dict[str, Macro] = {}
        self._load_global_macros()
        self._history: list[tuple[int, str]] = []
        self._next_id: int = 1
        self._undo_stack: list[tuple[int, dict]] = []
        self._redo_stack: list[tuple[int, dict]] = []
        self._clipboard: list[str] = []
        self._max_undo: int = 100
        self._synth_context: tuple[str, str] | None = None
        self._mode: str = "pattern"
        self._rack_track: str | None = None
        self._rack_sound: str | None = None  # drill-down into a kit sound
        self._selected_pattern: str | None = None
        self._hidden_tracks: set[str] = set()  # in the arranger view
        # Reentrant lock: guards shared mutable state (history, undo/redo stacks,
        # patterns, tracks) against concurrent calls from the WebSocket thread pool
        # and the AI endpoint. RLock allows the same thread to reacquire it
        # (needed for _run_macro → handle() recursive calls).
        self._lock = threading.RLock()

        self._synth_dispatcher = SynthDispatcher(self.seq)

    def _emit(self, text: str) -> None:
        self._output.append(text)

    def _notify_state(self) -> None:
        self.seq._notify(self.seq.get_state())

    def view_state(self) -> dict[str, str | None | list[str]]:
        """Return what the UI is showing, for a client that missed the one-time events.

        Kept out of `Sequencer.get_state()`, which is also the undo snapshot.
        """
        return {
            "mode": self._mode,
            "selected_pattern": self._selected_pattern,
            "rack_track": self._rack_track,
            "rack_sound": self._rack_sound,
            "synth_focus": self._synth_context[0] if self._synth_context else None,
            "hidden_tracks": sorted(self._hidden_tracks),
        }

    def replace_missing_selection(self) -> None:
        """Select the first pattern if the selected one is gone.

        Announced to open tabs, because their own fallback can pick another pattern:
        browsers list integer-like names first.
        """
        if self._selected_pattern in self.seq.patterns:
            return
        self._selected_pattern = None
        if self.seq.patterns:
            self._select_pattern(next(iter(self.seq.patterns)))

    def forget_deleted_tracks(self) -> None:
        """Otherwise a new track with the name of a deleted hidden one would start hidden."""
        self._hidden_tracks &= self.seq.tracks.keys()

    def _select_pattern(self, name: str) -> None:
        self._selected_pattern = name
        self.seq._notify({"type": "ui", "select": name})

    def _snapshot(self) -> dict:
        # get_state()["drum_map"] is keyed by note, which loses sounds that share one.
        return {**self.seq.get_state(), "note_by_drum_name": dict(DRUM_MAP)}

    def _restore(self, snapshot: dict) -> None:
        self.seq.bpm = snapshot["bpm"]
        self.seq.octave_offset = snapshot.get("octave_offset", 0)
        self.seq.patterns.clear()
        for name, pat_dict in snapshot["patterns"].items():
            self.seq.patterns[name] = Pattern.from_dict(pat_dict)
        self.seq.tracks.clear()
        for name, track_dict in snapshot.get("tracks", {}).items():
            self.seq.tracks[name] = Track.from_dict(track_dict)
        # Undo does not restore the drum map, so hits must follow the current one.
        self._move_drum_hits(snapshot["note_by_drum_name"], leftover_moves={})

    @staticmethod
    def _extract_params(commands: list[str]) -> list[str]:
        seen: set[str] = set()
        params: list[str] = []
        for cmd in commands:
            for m in re.finditer(r"\$\{(\w+)\}", cmd):
                name = m.group(1)
                if name not in seen:
                    seen.add(name)
                    params.append(name)
        return params

    def _load_global_macros(self) -> None:
        if not MACROS_DIR.is_dir():
            return
        for path in MACROS_DIR.glob("*.json"):
            try:
                data = json.loads(path.read_text())
                macro = Macro.from_dict(data)
                macro.scope = "global"
                self._macros[macro.name] = macro
            except Exception:
                logger.error("Failed to load macro from %s", path, exc_info=True)

    @staticmethod
    def _global_macro_path(name: str) -> Path:
        """Return the file for a global macro, raising ValueError for an invalid name.

        Checked here as well as on entry because session files bring in macros unchecked.
        """
        if name_error := macro_name_error(name):
            raise ValueError(name_error)
        return MACROS_DIR / f"{name}.json"

    def _save_global_macro(self, macro: Macro) -> None:
        path = self._global_macro_path(macro.name)
        MACROS_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(macro.to_dict(), indent=2))

    def _delete_global_macro(self, name: str) -> None:
        path = self._global_macro_path(name)
        if path.exists():
            path.unlink()

    def _run_macro(self, macro: Macro, args_str: str) -> None:
        kwargs: dict[str, str] = {}
        for token in args_str.split():
            if "=" in token:
                key, _, val = token.partition("=")
                kwargs[key] = val
        missing = [p for p in macro.params if p not in kwargs]
        if missing:
            self._emit(f"  Missing param(s): {', '.join(missing)}")
            self._emit(f"  Usage: {macro.name} {' '.join(p + '=<val>' for p in macro.params)}")
            return
        self._emit(f"  ▶ Running macro '{macro.name}'")
        for cmd_template in macro.commands:
            cmd_line = cmd_template
            for key, val in kwargs.items():
                cmd_line = cmd_line.replace(f"${{{key}}}", val)
            self._run_nested(cmd_line)

    def _run_nested(self, line: str) -> None:
        """Run `line` as part of the current command, adding its output to this command's."""
        self._emit(f"  > {line}")
        outer_output = self._output  # handle() starts a new list
        _, nested_output = self.handle(line)
        outer_output.extend(nested_output)
        self._output = outer_output

    def _require_args(self, args: str, required_count: int) -> None:
        """Abort the command when arguments are missing; the dispatcher then shows its usage."""
        given_count = len(args.split())
        if given_count < required_count:
            raise MissingArgumentsError(f"needs {required_count} arguments, got {given_count}")

    def _note_name(self, midi_num: int) -> str:
        return midi_to_note_name(midi_num, self.seq.octave_offset)

    def _parse_notes(self, text: str) -> list[int]:
        """Return the notes to place or play, snapped to the key if snap is on.

        There is at least one, and all of them are valid in MIDI.
        """
        notes = self._read_notes(text)
        self._require_midi_notes(notes)
        if self.seq.snap_enabled and self.seq.key_root and self.seq.key_scale:
            return [snap_to_scale(n, self.seq.key_root, self.seq.key_scale) for n in notes]
        return notes

    @staticmethod
    def _require_midi_notes(notes: list[int]) -> None:
        for note in notes:
            if not 0 <= note <= MAX_MIDI_NOTE:
                raise InvalidArgumentError(f"note {note} is outside 0-{MAX_MIDI_NOTE}")

    def _parse_note_selector(self, text: str) -> int:
        """Return the note whose existing hits a command changes.

        It is not snapped, because the hits can be older than the key. Numbers above
        127 are allowed, so that an invalid note from a session file can be removed.
        """
        return self._read_notes(text)[0]

    def _read_notes(self, text: str) -> list[int]:
        notes = parse_note_list(text, self.seq.octave_offset)
        if not notes:
            raise InvalidArgumentError(f"no notes in {text!r}")
        return notes

    @staticmethod
    def _parse_velocity(text: str) -> int:
        return parse_whole_number(text, "velocity", 0, MAX_MIDI_DATA)

    @staticmethod
    def _parse_channel(text: str) -> int:
        return parse_whole_number(text, "channel", 0, MAX_MIDI_CHANNEL)

    @staticmethod
    def _parse_controller(text: str) -> int:
        return parse_whole_number(text, "controller", 0, MAX_MIDI_DATA)

    @staticmethod
    def _parse_cc_value(text: str) -> int:
        return parse_whole_number(text, "CC value", 0, MAX_MIDI_DATA)

    def parse_steps(self, text: str, max_steps: int) -> list[int]:
        # A pattern from an older session file can be longer than `new` allows
        last_step = max(MAX_PATTERN_STEPS, max_steps) - 1
        return [step % max_steps for step in parse_number_ranges(text, "steps", last_step)]

    def euclidean_rhythm(self, hits: int, steps: int) -> list[int]:
        if hits >= steps:
            return list(range(steps))
        pattern = [[1]] * hits + [[0]] * (steps - hits)
        while True:
            remainder = [x for x in pattern if x != pattern[0]]
            if len(remainder) <= 1:
                break
            boundary = len(pattern) - len(remainder)
            pairs = min(boundary, len(remainder))
            new_pattern = [pattern[k] + pattern[boundary + k] for k in range(pairs)]
            new_pattern.extend(pattern[pairs:boundary])
            new_pattern.extend(pattern[boundary + pairs :])
            pattern = new_pattern
        flat = [v for group in pattern for v in group]
        return [i for i, v in enumerate(flat) if v == 1]

    # ── Transport ─────────────────────────────────────────────────────────

    @command("play", "transport", "start playback")
    def cmd_play(self, args: str) -> None:
        msg = self.seq.play()
        if msg:
            self._emit(msg)

    @command("stop", "transport", "stop playback")
    def cmd_stop(self, args: str) -> None:
        msg = self.seq.stop()
        if msg:
            self._emit(msg)

    @command("bpm", "transport", "set tempo", usage="bpm <N>", hint_args=["<tempo>"])
    def cmd_bpm(self, args: str) -> None:
        self._require_args(args, 1)
        self.seq.bpm = parse_decimal(args, "tempo", MIN_TEMPO, MAX_TEMPO)
        self._emit(f"  BPM → {self.seq.bpm}")

    # ── Patterns ──────────────────────────────────────────────────────────

    @command(
        "new",
        "patterns",
        "create pattern",
        usage="new <n> [steps] [ch]",
        hint_args=["<n>", "[steps=16]", "[channel=0]"],
    )
    def cmd_new(self, args: str) -> None:
        self._require_args(args, 1)
        parts = args.split()
        name = parts[0]
        steps = (
            parse_whole_number(parts[1], "steps", 1, MAX_PATTERN_STEPS) if len(parts) > 1 else 16
        )
        ch = self._parse_channel(parts[2]) if len(parts) > 2 else 0
        self.seq.patterns[name] = Pattern(name, steps, ch)
        self._emit(f"  ✓ Created pattern '{name}' ({steps} steps, channel {ch})")
        self._select_pattern(name)

    @command("list", "patterns", "show all patterns")
    def cmd_list(self, args: str) -> None:
        if not self.seq.patterns:
            self._emit("  No patterns yet. Use: new <n>")
        for p in self.seq.patterns.values():
            track_info = f" → {p.track}" if p.track else ""
            self._emit(
                f"  {p.name:12s} ch={p.channel}  {p.steps} steps"
                f"  {'[MUTED]' if p.muted else '[active]'}{track_info}"
            )

    @command("delete", "patterns", "remove a pattern", usage="delete <n>", hint_args=["<pattern>"])
    def cmd_delete(self, args: str) -> None:
        if args in self.seq.patterns:
            del self.seq.patterns[args]
            self._emit(f"  ✓ Deleted '{args}'")
        else:
            self._emit(f"  Pattern '{args}' not found")

    @command(
        "mute",
        "patterns",
        "toggle mute on pattern, note, or track",
        usage="mute <pattern|track> [note]",
        hint_args=["<pattern|track>", "[note]"],
    )
    def cmd_mute(self, args: str) -> None:
        self._require_args(args, 1)
        parts = args.split(None, 1)
        target = parts[0]

        # Track-level mute. The arranger lists tracks, so there a track comes before
        # a pattern of the same name.
        is_track_first = self._mode == "arranger" and len(parts) == 1
        if target in self.seq.tracks and (is_track_first or target not in self.seq.patterns):
            track = self.seq.tracks[target]
            track.muted = not track.muted
            self._emit(f"  ✓ Track '{target}' {'muted' if track.muted else 'unmuted'}")
            return

        if target not in self.seq.patterns:
            self._emit(f"  '{target}' not found as pattern or track")
            return
        pat = self.seq.patterns[target]
        if len(parts) == 1:
            pat.muted = not pat.muted
            self._emit(f"  ✓ '{target}' {'muted' if pat.muted else 'unmuted'}")
        else:
            note = self._parse_note_selector(parts[1])
            if note in pat.muted_notes:
                pat.muted_notes.discard(note)
                self._emit(f"  ✓ Unmuted {self._note_name(note)} in '{target}'")
            else:
                pat.muted_notes.add(note)
                self._emit(f"  ✓ Muted {self._note_name(note)} in '{target}'")

    @command(
        "unmute",
        "patterns",
        "unmute pattern, track, or all",
        usage="unmute [pattern|track|all]",
        hint_args=["[pattern|track|all]"],
    )
    def cmd_unmute(self, args: str) -> None:
        if args == "all" or not args:
            for p in self.seq.patterns.values():
                p.muted = False
                p.muted_notes.clear()
            for t in self.seq.tracks.values():
                t.muted = False
            self._emit("  ✓ All patterns, tracks, and notes unmuted")
        elif args in self.seq.tracks:
            self.seq.tracks[args].muted = False
            self._emit(f"  ✓ Track '{args}' unmuted")
        elif args in self.seq.patterns:
            pat = self.seq.patterns[args]
            pat.muted = False
            pat.muted_notes.clear()
            self._emit(f"  ✓ '{args}' fully unmuted")
        else:
            self._emit(f"  '{args}' not found as pattern or track")

    @command(
        "solo",
        "patterns",
        "solo pattern, note, or track",
        usage="solo <pattern|track> [note]",
        hint_args=["<pattern|track>", "[note]"],
    )
    def cmd_solo(self, args: str) -> None:
        self._require_args(args, 1)
        parts = args.split(None, 1)
        target = parts[0]

        # Track-level solo
        if target in self.seq.tracks and target not in self.seq.patterns:
            already = (
                all(t.muted for n, t in self.seq.tracks.items() if n != target)
                and not self.seq.tracks[target].muted
            )
            if already:
                for t in self.seq.tracks.values():
                    t.muted = False
                self._emit("  ✓ Unsolo'd — all tracks unmuted")
            else:
                for n, t in self.seq.tracks.items():
                    t.muted = n != target
                self._emit(f"  ✓ Solo track '{target}'")
            return

        if target not in self.seq.patterns:
            self._emit(f"  '{target}' not found as pattern or track")
            return
        pat = self.seq.patterns[target]
        if len(parts) == 1:
            already = (
                all(p.muted for _n, p in self.seq.patterns.items() if _n != target)
                and not pat.muted
            )
            if already:
                for p in self.seq.patterns.values():
                    p.muted = False
                self._emit("  ✓ Unsolo'd — all patterns unmuted")
            else:
                for n, p in self.seq.patterns.items():
                    p.muted = n != target
                self._emit(f"  ✓ Solo '{target}'")
        else:
            note = self._parse_note_selector(parts[1])
            all_notes = {n for step in pat.data.values() for n, _v, _g in step}
            if pat.muted_notes == all_notes - {note}:
                pat.muted_notes.clear()
                self._emit(f"  ✓ Unsolo'd {self._note_name(note)} in '{target}'")
            else:
                pat.muted_notes = all_notes - {note}
                self._emit(f"  ✓ Solo {self._note_name(note)} in '{target}'")

    # ── Editing ───────────────────────────────────────────────────────────

    @command(
        "put",
        "editing",
        "set notes at steps",
        usage="put <pat> <steps> <notes> [vel] [gate]",
        hint_args=["<pattern>", "<steps>", "<notes>", "[vel=100]", "[gate=1]"],
    )
    def cmd_put(self, args: str) -> None:
        parts = args.split(None, 4)
        if len(parts) < 3:
            self._emit("Usage: put <pattern> <steps> <notes> [velocity] [gate]")
            return
        pat_name, step_str, note_str = parts[0], parts[1], parts[2]
        vel = self._parse_velocity(parts[3]) if len(parts) > 3 else 100
        gate = parse_whole_number(parts[4], "gate", 0, MAX_PATTERN_STEPS) if len(parts) > 4 else 1
        if pat_name not in self.seq.patterns:
            self._emit(f"  Pattern '{pat_name}' not found. Create it with: new {pat_name}")
            return
        pat = self.seq.patterns[pat_name]
        steps = self.parse_steps(step_str, pat.steps)
        notes = self._parse_notes(note_str)
        for s in steps:
            for n in notes:
                pat.set_step(s, n, vel, gate)
        self._emit(f"  ✓ Set {len(steps)} step(s) × {len(notes)} note(s) in '{pat_name}'")

    @command(
        "vel",
        "editing",
        "change velocity of existing hits",
        usage="vel <pat> <steps> <note> <velocity>",
        hint_args=["<pattern>", "<steps>", "<note>", "<velocity>"],
    )
    def cmd_vel(self, args: str) -> None:
        parts = args.split(None, 3)
        if len(parts) < 4:
            self._emit("Usage: vel <pattern> <steps> <note> <velocity>")
            return
        pat_name, step_str, note_str, vel_str = parts
        if pat_name not in self.seq.patterns:
            self._emit(f"  Pattern '{pat_name}' not found")
            return
        pat = self.seq.patterns[pat_name]
        steps = self.parse_steps(step_str, pat.steps)
        note = self._parse_note_selector(note_str)
        new_vel = self._parse_velocity(vel_str)
        count = 0
        for s in steps:
            pat.data[s] = [(n, new_vel if n == note else v, g) for n, v, g in pat.data.get(s, [])]
            count += sum(1 for n, _v, _g in pat.data[s] if n == note)
        if count == 0:
            self._emit(f"  No {note_str} hits found on those steps. Use 'put' first.")
        else:
            self._emit(f"  ✓ Set velocity {new_vel} on {count} hit(s)")

    @command(
        "volume",
        "editing",
        "adjust pattern velocity",
        usage="volume <pat> <+/-N or N%>",
        hint_args=["<pattern>", "<+/-N or N%>"],
        aliases=["vol"],
    )
    def cmd_volume(self, args: str) -> None:
        parts = args.split()
        if len(parts) < 2:
            self._emit("Usage: volume <pattern> <+/-N or +/-N%>")
            return
        pat_name, val_str = parts[0], parts[1]
        if pat_name not in self.seq.patterns:
            self._emit(f"  Pattern '{pat_name}' not found")
            return
        pat = self.seq.patterns[pat_name]
        if val_str.endswith("%"):
            factor = 1.0 + (
                parse_decimal(val_str[:-1], "volume change", -100, MAX_VOLUME_PERCENT) / 100.0
            )
            delta = 0
        else:
            factor = 1.0
            delta = parse_whole_number(val_str, "volume change")
        count = 0
        for step in pat.data:
            pat.data[step] = [
                (n, max(1, min(127, round(v * factor) + delta)), g) for n, v, g in pat.data[step]
            ]
            count += len(pat.data[step])
        self._emit(f"  ✓ Adjusted {count} hit(s) in '{pat_name}' by {val_str}")

    @command(
        "remove",
        "editing",
        "remove a note from steps",
        usage="remove <pat> <steps> <note>",
        hint_args=["<pattern>", "<steps>", "<note>"],
    )
    def cmd_remove(self, args: str) -> None:
        parts = args.split(None, 2)
        if len(parts) < 3:
            self._emit("Usage: remove <pattern> <steps> <note>")
            return
        pat_name, step_str, note_str = parts
        if pat_name not in self.seq.patterns:
            self._emit(f"  Pattern '{pat_name}' not found")
            return
        pat = self.seq.patterns[pat_name]
        steps = self.parse_steps(step_str, pat.steps)
        note = self._parse_note_selector(note_str)
        count = sum(len([e for e in pat.data.get(s, []) if e[0] == note]) for s in steps)
        for s in steps:
            pat.data[s] = [(n, v, g) for n, v, g in pat.data.get(s, []) if n != note]
        self._emit(f"  ✓ Removed {count} hit(s)")

    @command(
        "clear",
        "editing",
        "clear steps or entire pattern",
        usage="clear <pat> [steps] [note]",
        hint_args=["<pattern>", "[steps]", "[note]"],
    )
    def cmd_clear(self, args: str) -> None:
        parts = args.split()
        if not parts:
            self._emit("Usage: clear <pattern> [steps] [note]")
            return
        pat_name = parts[0]
        if pat_name not in self.seq.patterns:
            self._emit(f"  Pattern '{pat_name}' not found")
            return
        pat = self.seq.patterns[pat_name]
        if len(parts) >= 3:
            steps = self.parse_steps(parts[1], pat.steps)
            note = self._parse_note_selector(parts[2])
            count = 0
            for s in steps:
                before = len(pat.data.get(s, []))
                pat.data[s] = [(n, v, g) for n, v, g in pat.data.get(s, []) if n != note]
                count += before - len(pat.data[s])
            self._emit(f"  ✓ Cleared {count} {self._note_name(note)} hit(s) from '{pat_name}'")
        elif len(parts) == 2:
            steps = self.parse_steps(parts[1], pat.steps)
            for s in steps:
                pat.clear_step(s)
            self._emit(f"  ✓ Cleared steps {steps} in '{pat_name}'")
        else:
            pat.clear()
            self._emit(f"  ✓ Cleared all of '{pat_name}'")

    @command(
        "replace",
        "editing",
        "replace one note with another",
        usage="replace <pat> <old> <new>",
        hint_args=["<pattern>", "<old_note>", "<new_note>"],
    )
    def cmd_replace(self, args: str) -> None:
        parts = args.split()
        if len(parts) < 3:
            self._emit("Usage: replace <pattern> <old_note> <new_note>")
            return
        pat_name = parts[0]
        if pat_name not in self.seq.patterns:
            self._emit(f"  Pattern '{pat_name}' not found")
            return
        old_note = self._parse_note_selector(parts[1])
        new_note = self._parse_notes(parts[2])[0]
        pat = self.seq.patterns[pat_name]
        count = 0
        for step in list(pat.data.keys()):
            new_entries, hits = [], 0
            for n, v, g in pat.data[step]:
                if n == old_note:
                    new_entries.append((new_note, v, g))
                    hits += 1
                else:
                    new_entries.append((n, v, g))
            pat.data[step] = new_entries
            count += hits
        self._emit(f"  ✓ Replaced {count} occurrence(s) in '{pat_name}'")

    @command(
        "transpose",
        "editing",
        "shift notes by semitones",
        usage="transpose <pat> [note] <+/-N>",
        hint_args=["<pattern>", "[note]", "<+/-N>"],
        aliases=["tp"],
    )
    def cmd_transpose(self, args: str) -> None:
        parts = args.split()
        if len(parts) < 2:
            self._emit("Usage: transpose <pattern> [note] <+/-N>")
            return
        pat_name = parts[0]
        if pat_name not in self.seq.patterns:
            self._emit(f"  Pattern '{pat_name}' not found")
            return
        pat = self.seq.patterns[pat_name]
        filter_note = self._parse_note_selector(parts[1]) if len(parts) == 3 else None
        semitones = parse_whole_number(parts[2] if len(parts) == 3 else parts[1], "semitones")
        count = 0
        for step in pat.data:
            new_entries = []
            for n, v, g in pat.data[step]:
                if filter_note is None or n == filter_note:
                    new_entries.append((max(0, min(127, n + semitones)), v, g))
                    count += 1
                else:
                    new_entries.append((n, v, g))
            pat.data[step] = new_entries
        sign = "+" if semitones >= 0 else ""
        self._emit(f"  ✓ Transposed {count} hit(s) in '{pat_name}' by {sign}{semitones}")

    @command("show", "editing", "visualize pattern", usage="show <pat>", hint_args=["<pattern>"])
    def cmd_show(self, args: str) -> None:
        pat_name = args
        if pat_name not in self.seq.patterns:
            self._emit(f"  Pattern '{pat_name}' not found.")
            return
        pat = self.seq.patterns[pat_name]
        self._emit(
            f"\n  Pattern: {pat.name}  (ch={pat.channel}, {pat.steps} steps)"
            f"  {'[MUTED]' if pat.muted else ''}"
        )
        self._emit(f"  {'─' * (pat.steps * 3 + 4)}")
        all_notes = {n for step in pat.data.values() for n, _v, _g in step}
        for note in sorted(all_notes, reverse=True):
            row = "".join(
                " ■ " if any(n == note for n, v, g in pat.data.get(s, [])) else " · "
                for s in range(pat.steps)
            )
            self._emit(f"  {self._note_name(note).rjust(4)} │{row}│")
        self._emit(f"  {'':>4} │{''.join(f'{s:3d}' for s in range(pat.steps))}│")
        if pat.cc_auto:
            self._emit(f"  {'─' * (pat.steps * 3 + 4)}")
            for cc_num in sorted(pat.cc_auto):
                kf = pat.cc_auto[cc_num]
                mode = pat.cc_interp.get(cc_num, "linear")
                row = "".join(f"{kf[s]:3d}" if s in kf else " · " for s in range(pat.steps))
                self._emit(f"  {('CC' + str(cc_num)).rjust(4)} │{row}│ ({mode})")

    # ── Generators ────────────────────────────────────────────────────────

    @command(
        "euclid",
        "generators",
        "distribute hits evenly",
        usage="euclid <pat> <hits> [notes|scale] [vel]",
        hint_args=["<pattern>", "<hits>", "[notes|scale]", "[vel]"],
    )
    def cmd_euclid(self, args: str) -> None:
        parts = args.split()
        if len(parts) < 2:
            self._emit("Usage: euclid <pattern> <hits> [notes|scale] [velocity]")
            return
        pat_name, hits = parts[0], parse_whole_number(parts[1], "hits", minimum=0)
        note_str = parts[2] if len(parts) > 2 else "C3"
        vel = self._parse_velocity(parts[3]) if len(parts) > 3 else 100
        if pat_name not in self.seq.patterns:
            self._emit(f"  Pattern '{pat_name}' not found.")
            return
        pat = self.seq.patterns[pat_name]
        if note_str.lower() == "scale":
            if not self.seq.key_root or not self.seq.key_scale:
                self._emit("  Set a key first: key <root> <scale>")
                return

            notes = scale_notes(self.seq.key_root, self.seq.key_scale)
        else:
            notes = self._parse_notes(note_str)
        steps = self.euclidean_rhythm(hits, pat.steps)
        pat.clear()
        for s in steps:
            for n in notes:
                pat.set_step(s, n, vel)
        self._emit(f"  ✓ Euclidean({hits},{pat.steps}) → steps {steps}")

    @command(
        "arp",
        "generators",
        "arpeggiator",
        usage="arp <pat> <notes|scale> <style>",
        hint_args=["<pattern>", "<notes|scale>", "<up|down|updown|random>"],
    )
    def cmd_arp(self, args: str) -> None:
        parts = args.split(None, 2)
        if len(parts) < 3:
            self._emit("Usage: arp <pattern> <notes|scale> <up|down|updown|random>")
            return
        pat_name, note_str, style = parts
        if pat_name not in self.seq.patterns:
            self._emit(f"  Pattern '{pat_name}' not found.")
            return
        pat = self.seq.patterns[pat_name]
        if note_str.lower() == "scale":
            if not self.seq.key_root or not self.seq.key_scale:
                self._emit("  Set a key first: key <root> <scale>")
                return

            notes = scale_notes(self.seq.key_root, self.seq.key_scale)
        else:
            notes = self._parse_notes(note_str)
        if style == "up":
            seq = notes
        elif style == "down":
            seq = list(reversed(notes))
        elif style == "updown":
            seq = notes + list(reversed(notes[1:-1])) if len(notes) > 2 else notes
        elif style == "random":
            seq = notes[:]
            random.shuffle(seq)
        else:
            self._emit(f"  Unknown style '{style}'. Use: up, down, updown, random")
            return
        pat.clear()
        for s in range(pat.steps):
            pat.set_step(s, seq[s % len(seq)], 100)
        self._emit(f"  ✓ Arp '{style}' across {pat.steps} steps")

    @command(
        "chord",
        "generators",
        "place chord tones on a pattern",
        usage="chord <pat> [steps] <symbol>",
        hint_args=["<pattern>", "[steps]", "<chord_symbol>"],
    )
    def cmd_chord(self, args: str) -> None:
        parts = args.split()
        if len(parts) < 2:
            self._emit("Usage: chord <pattern> [steps] <chord_symbol>")
            return
        pat_name = parts[0]
        if pat_name not in self.seq.patterns:
            self._emit(f"  Pattern '{pat_name}' not found.")
            return
        pat = self.seq.patterns[pat_name]
        # Determine if steps are specified: chord bass 0,4,8 Cm7 vs chord bass Cm7
        if len(parts) >= 3 and any(c.isdigit() for c in parts[1]):
            step_list = self.parse_steps(parts[1], pat.steps)
            symbol = parts[2]
        else:
            step_list = list(range(pat.steps))
            symbol = parts[1]
        notes = chord_notes(symbol)
        for s in step_list:
            for n in notes:
                pat.set_step(s, n, 100)
        self._emit(f"  ✓ Chord {symbol} → {len(step_list)} step(s), {len(notes)} note(s)")

    @command(
        "key",
        "other",
        "set global musical key",
        usage="key <root> <scale> | key off",
        hint_args=["<root>", "<scale>"],
    )
    def cmd_key(self, args: str) -> None:
        parts = args.split()
        if not parts:
            if self.seq.key_root:
                self._emit(f"  Key: {self.seq.key_root} {self.seq.key_scale}")
            else:
                self._emit("  No key set. Usage: key <root> <scale> | key off")
            return
        if parts[0].lower() == "off":
            self.seq.key_root = None
            self.seq.key_scale = None
            self._emit("  ✓ Key cleared")
            return
        if len(parts) < 2:
            self._emit("Usage: key <root> <scale> | key off")
            return
        root, scale_name = parse_key_root(parts[0]), parts[1].lower()

        if scale_name not in available_scales():
            self._emit(f"  Unknown scale '{scale_name}'. Try: major, minor, dorian, ...")
            return
        self.seq.key_root = root
        self.seq.key_scale = scale_name
        self._emit(f"  ✓ Key set to {root} {scale_name}")

    @command(
        "degree",
        "generators",
        "place scale degrees on a pattern",
        usage="degree <pat> <steps> <degrees>",
        hint_args=["<pattern>", "<steps>", "<degrees>"],
    )
    def cmd_degree(self, args: str) -> None:
        parts = args.split()
        if len(parts) < 3:
            self._emit("Usage: degree <pattern> <steps> <degrees>")
            return
        pat_name, step_str, degree_str = parts[0], parts[1], parts[2]
        if not self.seq.key_root or not self.seq.key_scale:
            self._emit("  Set a key first: key <root> <scale>")
            return
        if pat_name not in self.seq.patterns:
            self._emit(f"  Pattern '{pat_name}' not found.")
            return
        pat = self.seq.patterns[pat_name]
        step_list = self.parse_steps(step_str, pat.steps)
        degrees = [parse_whole_number(d, "degree", minimum=1) for d in degree_str.split(",")]
        notes = degree_to_midi(degrees, self.seq.key_root, self.seq.key_scale)
        for i, s in enumerate(step_list):
            n = notes[i % len(notes)]
            pat.set_step(s, n, 100)
        self._emit(f"  ✓ Degrees {degrees} across {len(step_list)} steps in '{pat_name}'")

    @command(
        "snap",
        "other",
        "toggle scale snapping for put",
        usage="snap <on|off>",
        hint_args=["<on|off>"],
    )
    def cmd_snap(self, args: str) -> None:
        if not args.strip():
            state = "on" if self.seq.snap_enabled else "off"
            self._emit(f"  Snap is {state}")
            return
        val = args.strip().lower()
        if val == "on":
            if not self.seq.key_root or not self.seq.key_scale:
                self._emit("  Set a key first: key <root> <scale>")
                return
            self.seq.snap_enabled = True
            self._emit("  ✓ Snap on")
        elif val == "off":
            self.seq.snap_enabled = False
            self._emit("  ✓ Snap off")
        else:
            self._emit("Usage: snap <on|off>")

    @command(
        "identify",
        "other",
        "identify the chord in a pattern",
        usage="identify <pattern>",
        hint_args=["<pattern>"],
    )
    def cmd_identify(self, args: str) -> None:
        pat_name = args.strip()
        if not pat_name:
            self._emit("Usage: identify <pattern>")
            return
        if pat_name not in self.seq.patterns:
            self._emit(f"  Pattern '{pat_name}' not found.")
            return
        pat = self.seq.patterns[pat_name]
        all_notes: set[int] = set()
        for step_data in pat.data.values():
            for note, _vel, _gate in step_data:
                all_notes.add(note)
        if not all_notes:
            self._emit(f"  Pattern '{pat_name}' is empty — no notes to identify.")
            return
        result = identify_notes(sorted(all_notes))
        if result:
            self._emit(f"  ✓ {pat_name}: {result}")
        else:
            self._emit(f"  Could not identify chord in '{pat_name}'")

    @command(
        "progression",
        "generators",
        "generate a chord progression",
        usage="progression <pat> <numerals> <key>",
        hint_args=["<pattern>", "<I-IV-V-I>", "<Cmaj|Cmin>"],
    )
    def cmd_progression(self, args: str) -> None:
        parts = args.split()
        if len(parts) < 3:
            self._emit("Usage: progression <pattern> <I-IV-V-I> <Cmaj|Cmin>")
            return
        pat_name, numerals, key_str = parts[0], parts[1], parts[2]
        if pat_name not in self.seq.patterns:
            self._emit(f"  Pattern '{pat_name}' not found.")
            return
        pat = self.seq.patterns[pat_name]
        chords = progression_chords(numerals, key_str)
        if not chords:
            self._emit("  Could not parse progression.")
            return
        if len(chords) > pat.steps:
            raise InvalidArgumentError(
                f"{len(chords)} chords do not fit in the {pat.steps} steps of '{pat_name}'"
            )
        for chord_midi in chords:
            self._require_midi_notes(chord_midi)
        steps_per_chord = pat.steps // len(chords)
        remainder = pat.steps % len(chords)
        pat.clear()
        step = 0
        for i, chord_midi in enumerate(chords):
            count = steps_per_chord + (1 if i < remainder else 0)
            for s in range(step, step + count):
                for n in chord_midi:
                    pat.set_step(s, n, 100)
            step += count
        self._emit(
            f"  ✓ Progression {numerals} in {key_str} → "
            f"{len(chords)} chords across {pat.steps} steps"
        )

    @command(
        "swing",
        "generators",
        "set swing amount",
        usage="swing <pat> <0-100> [note]",
        hint_args=["<pattern>", "<0-100>", "[note]"],
    )
    def cmd_swing(self, args: str) -> None:
        parts = args.split()
        if len(parts) < 2:
            self._emit("Usage: swing <pattern> <0-100> [note]")
            return
        pat_name = parts[0]
        if pat_name not in self.seq.patterns:
            self._emit(f"  Pattern '{pat_name}' not found")
            return
        pat = self.seq.patterns[pat_name]
        try:
            val = max(0, min(100, int(parts[1])))
        except ValueError:
            self._emit("  Swing amount must be 0-100, not a step range")
            return
        if len(parts) >= 3:
            note = self._parse_note_selector(parts[2])
            if val == 0:
                pat.swing_notes.pop(note, None)
                self._emit(f"  ✓ {self._note_name(note)} in '{pat_name}' → no swing")
            else:
                pat.swing_notes[note] = val
                self._emit(f"  ✓ {self._note_name(note)} in '{pat_name}' swing → {val}%")
        else:
            pat.swing = val
            self._emit(f"  ✓ '{pat_name}' swing → {val}%")

    # ── CC Automation ─────────────────────────────────────────────────────

    @command(
        "auto",
        "cc automation",
        "CC automation keyframes",
        usage="auto <pat> cc<N> <step:val ...>",
        hint_args=["<pattern>", "cc<N>", "<step:val ...>"],
    )
    def cmd_auto(self, args: str) -> None:
        parts = args.split()
        if len(parts) < 2:
            self._emit("Usage: auto <pattern> cc<N> <step:val ...> | interp <mode> | clear | list")
            return
        pat_name = parts[0]
        if pat_name not in self.seq.patterns:
            self._emit(f"  Pattern '{pat_name}' not found")
            return
        pat = self.seq.patterns[pat_name]
        if parts[1] == "list":
            if not pat.cc_auto:
                self._emit(f"  No CC automation on '{pat_name}'")
                return
            for cc_num in sorted(pat.cc_auto):
                mode = pat.cc_interp.get(cc_num, "linear")
                kf_str = " ".join(f"{s}:{v}" for s, v in sorted(pat.cc_auto[cc_num].items()))
                self._emit(f"  CC{cc_num} ({mode}): {kf_str}")
            return
        cc_match = re.match(r"^cc(\d+)$", parts[1], re.IGNORECASE)
        if not cc_match:
            self._emit(f"  Expected cc<N>, got '{parts[1]}'")
            return
        cc_num = int(cc_match.group(1))
        if len(parts) < 3:
            self._emit("  Expected: step:value pairs, 'interp <mode>', or 'clear'")
            return
        if parts[2] == "clear":
            pat.cc_auto.pop(cc_num, None)
            pat.cc_interp.pop(cc_num, None)
            self._emit(f"  ✓ Cleared CC{cc_num} on '{pat_name}'")
            return
        # After "clear", so an invalid controller from a session file can still be removed
        self._parse_controller(cc_match.group(1))
        if parts[2] == "interp":
            if len(parts) < 4 or parts[3] not in ("linear", "step", "exp"):
                self._emit("  Usage: auto <pat> cc<N> interp <linear|step|exp>")
                return
            pat.cc_interp[cc_num] = parts[3]
            self._emit(f"  ✓ CC{cc_num} interpolation → {parts[3]}")
            return
        keyframes = {}
        for token in parts[2:]:
            m = re.match(r"^(\d+):(\d+)$", token)
            if not m:
                self._emit(f"  Invalid keyframe '{token}', expected step:value")
                return
            keyframes[int(m.group(1)) % pat.steps] = self._parse_cc_value(m.group(2))
        pat.cc_auto.setdefault(cc_num, {}).update(keyframes)
        pat.cc_interp.setdefault(cc_num, "linear")
        kf_str = " ".join(f"{s}:{v}" for s, v in sorted(pat.cc_auto[cc_num].items()))
        self._emit(f"  ✓ CC{cc_num} on '{pat_name}': {kf_str}")

    # ── MIDI ──────────────────────────────────────────────────────────────

    @command(
        "cc",
        "midi",
        "send control change",
        usage="cc <ch> <cc#> <val>",
        hint_args=["<channel>", "<cc#>", "<value>"],
    )
    def cmd_cc(self, args: str) -> None:
        self._require_args(args, 3)
        parts = args.split()
        ch = self._parse_channel(parts[0])
        cc = self._parse_controller(parts[1])
        val = self._parse_cc_value(parts[2])
        self.seq._send(mido.Message("control_change", channel=ch, control=cc, value=val))
        self._emit(f"  ✓ CC {cc}={val} on ch {ch}")

    @command(
        "pc",
        "midi",
        "send program change",
        usage="pc <ch> <program>",
        hint_args=["<channel>", "<program>"],
    )
    def cmd_pc(self, args: str) -> None:
        self._require_args(args, 2)
        parts = args.split()
        ch = self._parse_channel(parts[0])
        prog = parse_whole_number(parts[1], "program", 0, MAX_MIDI_DATA)
        self.seq._send(mido.Message("program_change", channel=ch, program=prog))
        self._emit(f"  ✓ Program {prog} on ch {ch}")

    @command("panic", "midi", "all notes off")
    def cmd_panic(self, args: str) -> None:
        self.seq._all_notes_off()
        self._emit("  ✓ All notes off")

    @command("ports", "midi", "list available MIDI ports")
    def cmd_ports(self, args: str) -> None:
        self._emit("  Output ports:")
        # mido installs get_output_names at import time via set_backend(), invisible to ty.
        for p in mido.get_output_names():  # ty: ignore[missing-attribute]
            self._emit(f"    {p}")

    @command(
        "tap",
        "midi",
        "play a single note",
        usage="tap <note> [vel] [track|ch]",
        hint_args=["<note>", "[vel=100]", "[track|ch]"],
    )
    def cmd_tap(self, args: str) -> None:
        parts = args.split()
        if not parts:
            self._emit("Usage: tap <note> [velocity] [track|channel]")
            return
        note = self._parse_notes(parts[0])[0]
        vel = self._parse_velocity(parts[1]) if len(parts) > 1 else 100

        target = parts[2] if len(parts) > 2 else None
        track = self._default_tap_track(note) if target is None else self.seq.tracks.get(target)
        if track:
            ch, target_label = track.patch.get("channel", 0), f" → {track.name}"
        elif target is None:
            ch, target_label = 0, ""
        elif target.isdigit():
            ch = self._parse_channel(target)
            target_label = f" → channel {ch}"
        else:
            self._emit(f"  Track '{target}' not found")
            return

        self._play_briefly(note, vel, ch, track)
        self._emit(f"  ✓ {self._note_name(note)} v{vel}{target_label}")
        self.seq._notify(
            {
                "type": "midi_out",
                "pattern": "tap",
                "step": -1,
                "notes": [
                    {"note": note, "name": self._note_name(note), "vel": vel, "gate": 1, "ch": ch}
                ],
            }
        )

    def _default_tap_track(self, note: int) -> Track | None:
        """Return the track being edited, else an audio track that can play `note`."""
        synth_track = self._synth_context[0] if self._synth_context else None
        for focused_name in (synth_track, self._rack_track):
            # The focus can name a track that a session load has removed
            if focused_name in self.seq.tracks:
                return self.seq.tracks[focused_name]
        track = None
        for t in self.seq.tracks.values():
            if not t.sends_audio or not t.instrument:
                continue
            if t.instrument != "drum":
                track = t
            elif find_kit_sound(note, t.patch) is not None:
                return t
        return track

    def _play_briefly(self, note: int, velocity: int, channel: int, track: Track | None) -> None:
        """Start a note and release it after TAP_SECONDS; without a track it is MIDI only."""
        releases: list[Callable[[], None]] = []
        if track is None or track.sends_midi:
            self.seq._send(mido.Message("note_on", note=note, channel=channel, velocity=velocity))
            note_off = mido.Message("note_off", note=note, channel=channel, velocity=0)
            releases.append(partial(self.seq._send, note_off))
        # A silent tap starts no voice, so its note-off would end a note of the pattern
        plays_audio = track and track.sends_audio and track.instrument and velocity > 0
        if track and plays_audio and self.seq.audio:
            self.seq.audio.note_on(note, velocity, track.name, patch=dict(track.patch))
            releases.append(partial(self.seq.audio.note_off, note, track.name))
        for release in releases:
            threading.Timer(TAP_SECONDS, release).start()

    @command(
        "octave",
        "midi",
        "set note naming convention",
        usage="octave <element|yamaha|ableton>",
        hint_args=["<preset>"],
    )
    def cmd_octave(self, args: str) -> None:
        if not args:
            preset = next(
                (k for k, v in OCTAVE_PRESETS.items() if v == self.seq.octave_offset), "custom"
            )
            self._emit(f"  Current: {preset} (offset {self.seq.octave_offset})")
            self._emit("  Presets: " + ", ".join(OCTAVE_PRESETS.keys()))
            return
        key = args.strip().lower()
        if key not in OCTAVE_PRESETS:
            self._emit(f"  Unknown preset '{key}'. Use: {', '.join(OCTAVE_PRESETS.keys())}")
            return
        self.seq.octave_offset = OCTAVE_PRESETS[key]
        settings = _load_settings()
        settings["octave_offset"] = self.seq.octave_offset
        _save_settings(settings)
        self._emit(f"  ✓ Octave naming → {key} (MIDI 60 = {self._note_name(60)})")

    # ── Tracks ────────────────────────────────────────────────────────────

    @command(
        "mktrack",
        "patterns",
        "create a track",
        usage="mktrack <n> [midi|audio|both]",
        hint_args=["<n>", "[midi|audio|both]"],
    )
    def cmd_mktrack(self, args: str) -> None:
        parts = args.split()
        if not parts:
            self._emit("Usage: mktrack <n> [midi|audio|both]")
            return
        name = parts[0]
        output = parts[1].lower() if len(parts) > 1 else "midi"
        if output not in VALID_OUTPUTS:
            self._emit(f"  output must be one of: {', '.join(VALID_OUTPUTS)}")
            return
        self.seq.tracks[name] = Track(name=name, output=output)
        self._emit(f"  ✓ Track '{name}' created (output={output})")

    @command("tracks", "patterns", "list all tracks")
    def cmd_tracks(self, args: str) -> None:
        if not self.seq.tracks:
            self._emit("  No tracks yet. Use: mktrack <n>")
            return
        for t in self.seq.tracks.values():
            pats = [p.name for p in self.seq.patterns.values() if p.track == t.name]
            self._emit(
                f"  {t.name:14s} output={t.output:5s}  "
                f"instrument={t.instrument or '—':16s}  "
                f"patterns=[{', '.join(pats) or 'none'}]"
            )

    @command(
        "assign",
        "patterns",
        "assign a pattern to a track",
        usage="assign <pattern> <track>",
        hint_args=["<pattern>", "<track>"],
    )
    def cmd_assign(self, args: str) -> None:
        parts = args.split()
        if len(parts) < 2:
            self._emit("Usage: assign <pattern> <track>")
            return
        pat_name, track_name = parts[0], parts[1]
        if pat_name not in self.seq.patterns:
            self._emit(f"  Pattern '{pat_name}' not found")
            return
        if track_name not in self.seq.tracks:
            self._emit(f"  Track '{track_name}' not found. Create with: mktrack {track_name}")
            return
        self.seq.patterns[pat_name].track = track_name
        self._emit(f"  ✓ Pattern '{pat_name}' → track '{track_name}'")

    @command(
        "output",
        "patterns",
        "set track output routing",
        usage="output <track> <midi|audio|both>",
        hint_args=["<track>", "<midi|audio|both>"],
    )
    def cmd_output(self, args: str) -> None:
        parts = args.split()
        if len(parts) < 2:
            self._emit("Usage: output <track> <midi|audio|both>")
            return
        track_name, mode = parts[0], parts[1].lower()
        if track_name not in self.seq.tracks:
            self._emit(f"  Track '{track_name}' not found")
            return
        if mode not in VALID_OUTPUTS:
            self._emit(f"  output must be one of: {', '.join(VALID_OUTPUTS)}")
            return
        self.seq.tracks[track_name].output = mode
        self._emit(f"  ✓ Track '{track_name}' output → {mode}")

    @command(
        "instrument",
        "patterns",
        "assign a voice to a track",
        usage="instrument <track> <voice>",
        hint_args=["<track>", "<voice>"],
    )
    def cmd_instrument(self, args: str) -> None:
        parts = args.split()
        if len(parts) < 2:
            self._emit(
                f"Usage: instrument <track> <voice>  "
                f"— available: {', '.join(sorted(VOICE_REGISTRY.keys()))}"
            )
            return
        track_name, voice_name = parts[0], parts[1].lower()
        if track_name not in self.seq.tracks:
            self._emit(f"  Track '{track_name}' not found. Create with: mktrack {track_name}")
            return
        voice_cls = get_voice(voice_name)
        if voice_cls is None:
            self._emit(
                f"  Unknown voice '{voice_name}'. "
                f"Available: {', '.join(sorted(VOICE_REGISTRY.keys()))}"
            )
            return
        self.seq.tracks[track_name].instrument = voice_name
        # Auto-populate drum kit if assigning "drum" to a track with no kit data
        if voice_name == "drum":
            existing_patch = self.seq.tracks[track_name].patch
            if not existing_patch or not any(isinstance(v, dict) for v in existing_patch.values()):
                self.seq.tracks[track_name].patch = copy.deepcopy(DEFAULT_808_KIT)
        if self.seq.audio is not None:
            self.seq.audio.register(track_name, voice_cls)
        self._emit(f"  ✓ Track '{track_name}' instrument → {voice_name}")

    @command("instruments", "patterns", "list available voice types")
    def cmd_instruments(self, args: str) -> None:
        if not VOICE_REGISTRY:
            self._emit("  No voice types registered")
            return
        self._emit("  Available instruments:")
        for name, cls in sorted(VOICE_REGISTRY.items()):
            doc = cls.__doc__.splitlines()[0].strip() if cls.__doc__ else ""
            self._emit(f"    {name:16s} {doc}")

    # ── Synth mode ────────────────────────────────────────────────────────

    @command(
        "synth",
        "patterns",
        "enter synth edit mode for a track",
        usage="synth <track>",
        hint_args=["<track>"],
    )
    def cmd_synth(self, args: str) -> None:
        track_name = args.strip()
        if not track_name:
            if self._synth_context:
                t, s = self._synth_context
                self._emit(f"  Synth mode: track='{t}' synth=@{s}")
            else:
                self._emit("  Not in synth mode. Usage: synth <track>")
            return
        track = self.seq.tracks.get(track_name)
        if track is None:
            self._emit(f"  Track '{track_name}' not found")
            return
        if not track.instrument:
            self._emit(
                f"  Track '{track_name}' has no instrument. Use: instrument {track_name} <voice>"
            )
            return
        self._synth_context = (track_name, track.instrument)
        # Solo patterns on this track and start playback
        for _n, p in self.seq.patterns.items():
            p.muted = p.track != track_name
        if not self.seq.playing:
            self.seq.play()
        self.seq._notify({"type": "ui", "synth_focus": track_name, "patch": dict(track.patch)})
        self._emit(f"  ✓ Synth mode → '{track_name}' (@{track.instrument})")
        self._emit("  Commands: set <param> <val>  params  preset save|load <n>  exit")

    @command("exit", "other", "exit synth mode", aliases=["q"])
    def cmd_exit(self, args: str) -> None:
        if self._synth_context is None:
            self._emit("  Not in synth mode")
            return
        self._synth_context = None
        for p in self.seq.patterns.values():
            p.muted = False
        self.seq.stop()
        self.seq._notify({"type": "ui", "synth_focus": None})
        self._emit("  ✓ Exited synth mode")

    # ── Macros ────────────────────────────────────────────────────────────

    @command(
        "macro",
        "other",
        "define/manage reusable command sequences",
        usage="macro <def|list|show|delete|global|local|edit> ...",
        hint_args=["<subcommand>", "..."],
    )
    def cmd_macro(self, args: str) -> None:
        if not args:
            self._emit("Usage: macro <def|import|list|show|delete|global|local|edit> ...")
            return
        sub, _, rest = args.partition(" ")
        dispatch = {
            "def": self._macro_def,
            "import": self._macro_import,
            "list": lambda _: self._macro_list(),
            "show": self._macro_show,
            "delete": self._macro_delete,
            "global": self._macro_global,
            "local": self._macro_local,
            "edit": self._macro_edit,
        }
        if sub.lower() in dispatch:
            dispatch[sub.lower()](rest.strip())
        else:
            self._emit(f"  Unknown macro subcommand: {sub}")

    def _macro_def(self, rest: str) -> None:
        if not rest:
            self._emit("Usage: macro def <n> cmd1; cmd2; cmd3")
            return
        name, _, cmd_str = rest.partition(" ")
        if not cmd_str:
            self._emit("Usage: macro def <n> cmd1; cmd2; cmd3")
            return
        if name in self._commands:
            self._emit(f"  '{name}' is a built-in command")
            return
        if name_error := macro_name_error(name):
            self._emit(f"  {name_error}")
            return
        commands = [c.strip() for c in cmd_str.split(";") if c.strip()]
        params = self._extract_params(commands)
        self._macros[name] = Macro(name=name, commands=commands, params=params, scope="project")
        self._emit(
            f"  ✓ Defined macro '{name}' ({len(commands)} commands)"
            + (f" (params: {', '.join(params)})" if params else "")
        )

    def _macro_import(self, rest: str) -> None:
        parts = rest.split(None, 1)
        if len(parts) < 2:
            self._emit("Usage: macro import <n> <file.txt>")
            return
        name, filepath = parts
        if name in self._commands:
            self._emit(f"  '{name}' is a built-in command")
            return
        if name_error := macro_name_error(name):
            self._emit(f"  {name_error}")
            return
        path = Path(filepath)
        if not path.exists():
            self._emit(f"  File not found: {filepath}")
            return
        commands = [
            line.strip()
            for line in path.read_text().splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        if not commands:
            self._emit(f"  No commands found in {filepath}")
            return
        params = self._extract_params(commands)
        self._macros[name] = Macro(name=name, commands=commands, params=params, scope="project")
        self._emit(f"  ✓ Imported macro '{name}' ({len(commands)} commands)")

    def _macro_list(self) -> None:
        if not self._macros:
            self._emit("  No macros defined.")
            return
        for macro in self._macros.values():
            self._emit(
                f"  {macro.name:16s} [{macro.scope:7s}]  "
                f"params: {', '.join(macro.params) or 'none'}"
            )

    def _macro_show(self, name: str) -> None:
        macro = self._macros.get(name)
        if not macro:
            self._emit(f"  Macro '{name}' not found")
            return
        self._emit(f"  Macro: {macro.name}  [{macro.scope}]")
        if macro.params:
            self._emit(f"  Params: {', '.join(macro.params)}")
        for i, cmd in enumerate(macro.commands, 1):
            self._emit(f"    {i}. {cmd}")

    def _macro_delete(self, name: str) -> None:
        macro = self._macros.get(name)
        if not macro:
            self._emit(f"  Macro '{name}' not found")
            return
        if macro.scope == "global":
            self._delete_global_macro(name)
        del self._macros[name]
        self._emit(f"  ✓ Deleted macro '{name}'")

    def _macro_global(self, name: str) -> None:
        macro = self._macros.get(name)
        if not macro:
            self._emit(f"  Macro '{name}' not found")
            return
        self._save_global_macro(replace(macro, scope="global"))
        # Only after the write: sessions leave out global macros, so a failed one would be lost.
        macro.scope = "global"
        self._emit(f"  ✓ Macro '{name}' saved to global macros/")

    def _macro_local(self, name: str) -> None:
        macro = self._macros.get(name)
        if macro:
            macro.scope = "project"
            self._emit(f"  ✓ Macro '{name}' is now project-scoped")
        else:
            self._emit(f"  Macro '{name}' not found")

    def _macro_edit(self, name: str) -> None:
        if name_error := macro_name_error(name):
            self._emit(f"  {name_error}")
            return
        macro = self._macros.get(name)
        self.seq._notify(
            {
                "type": "ui",
                "macro_edit": name,
                "commands": macro.commands if macro else [],
                "params": macro.params if macro else [],
            }
        )
        self._emit(f"  Opening editor for macro '{name}'")

    # ── Undo / Redo / History ─────────────────────────────────────────────

    @command("undo", "other", "undo last command")
    def cmd_undo(self, args: str) -> None:
        if not self._undo_stack:
            self._emit("  Nothing to undo")
            return
        hist_id, snapshot = self._undo_stack.pop()
        self._redo_stack.append((hist_id, self._snapshot()))
        self._restore(snapshot)
        self._emit(f"  ✓ Undid command #{hist_id}")

    @command("redo", "other", "redo last undone command")
    def cmd_redo(self, args: str) -> None:
        if not self._redo_stack:
            self._emit("  Nothing to redo")
            return
        hist_id, snapshot = self._redo_stack.pop()
        self._undo_stack.append((hist_id, self._snapshot()))
        self._restore(snapshot)
        self._emit(f"  ✓ Redid command #{hist_id}")

    @command(
        "history",
        "other",
        "view/edit command history",
        usage="history <view|delete|copy|paste> [args]",
        hint_args=["<subcommand>", "[args]"],
    )
    def cmd_history(self, args: str) -> None:
        if not args:
            self._emit("Usage: history <view|delete|copy|paste> [args]")
            return
        sub, _, rest = args.partition(" ")
        dispatch = {
            "view": self._history_view,
            "delete": self._history_delete,
            "copy": self._history_copy,
            "paste": self._history_paste,
        }
        if sub.lower() in dispatch:
            dispatch[sub.lower()](rest.strip())
        else:
            self._emit(f"  Unknown history subcommand: {sub}")

    def _parse_history_range(self, spec: str) -> list[int]:
        spec = spec.strip()
        if "-" in spec:
            m = re.match(r"(\d+)-(\d+)", spec)
            if m:
                return list(range(int(m.group(1)), int(m.group(2)) + 1))
        return [int(spec)] if spec.isdigit() else []

    def _history_view(self, rest: str) -> None:
        if not self._history:
            self._emit("  No command history")
            return
        if not rest:
            for hid, line in self._history:
                self._emit(f"  #{hid} {line}")
        else:
            ids = set(self._parse_history_range(rest))
            found = False
            for hid, line in self._history:
                if hid in ids:
                    self._emit(f"  #{hid} {line}")
                    found = True
            if not found:
                self._emit(f"  No history entries matching '{rest}'")

    def _history_delete(self, rest: str) -> None:
        if not rest:
            self._emit("Usage: history delete <id|range>")
            return
        ids = set(self._parse_history_range(rest))
        before = len(self._history)
        self._history = [(hid, line) for hid, line in self._history if hid not in ids]
        self._emit(f"  ✓ Deleted {before - len(self._history)} history entry(ies)")

    def _history_copy(self, rest: str) -> None:
        ids = set(self._parse_history_range(rest))
        commands = [line for hid, line in self._history if hid in ids]
        if commands:
            self._clipboard = commands
            self._emit(f"  ✓ Copied {len(commands)} command(s)")
        else:
            self._emit(f"  No history entries matching '{rest}'")

    def _history_paste(self, rest: str) -> None:
        if not self._clipboard:
            self._emit("  Clipboard is empty")
            return
        for cmd_line in self._clipboard:
            self._run_nested(cmd_line)

    # ── Other commands ────────────────────────────────────────────────────

    @command("drums", "other", "show drum name → note mapping")
    def cmd_drums(self, args: str) -> None:
        self._emit("  Drum aliases:")
        for name, note in sorted(DRUM_MAP.items(), key=lambda x: x[1]):
            self._emit(f"    {name:10s} → {note} ({self._note_name(note)})")

    @command(
        "drummap",
        "other",
        "edit drum name mappings",
        usage="drummap <n> <note> | reset",
        hint_args=["<n>", "<note>", "| reset"],
    )
    def cmd_drummap(self, args: str) -> None:
        parts = args.split()
        if not parts:
            self._emit("Usage: drummap <n> <note>  or  drummap reset")
            return
        if parts[0] == "reset":
            old_map = dict(DRUM_MAP)
            DRUM_MAP.clear()
            DRUM_MAP.update(_GM_DRUM_DEFAULTS)
            self._emit("  ✓ Drum map reset to GM defaults")
            self._report_moved_hits(self._move_drum_hits(old_map, leftover_moves={}))
            return
        if len(parts) == 1:
            name = parts[0].lower()
            if name in DRUM_MAP:
                self._emit(f"  {name} → {DRUM_MAP[name]} ({self._note_name(DRUM_MAP[name])})")
            else:
                self._emit(f"  '{name}' not in drum map")
            return
        name = parts[0].lower()
        try:
            new_note = (
                int(parts[1])
                if parts[1].isdigit()
                else note_name_to_midi(parts[1], self.seq.octave_offset)
            )
        except ValueError as e:
            self._emit(f"  Error: {e}")
            return
        if not 0 <= new_note <= MAX_MIDI_NOTE:
            self._emit(f"  Error: note {new_note} is outside 0-{MAX_MIDI_NOTE}")
            return
        old_map = dict(DRUM_MAP)
        DRUM_MAP[name] = new_note
        leftover_moves = {}
        gm_note = _GM_DRUM_DEFAULTS.get(name)
        if gm_note is not None and gm_note != new_note and gm_note not in old_map.values():
            leftover_moves[gm_note] = new_note
        self._emit(f"  ✓ {name} → {new_note} ({self._note_name(new_note)})")
        self._report_moved_hits(self._move_drum_hits(old_map, leftover_moves))

    def _report_moved_hits(self, moved_hits: int) -> None:
        if moved_hits:
            self._emit(f"    Updated {moved_hits} hit(s) in drum patterns")

    def _move_drum_hits(self, old_map: dict[str, int], leftover_moves: dict[int, int]) -> int:
        """Move hits written under `old_map` to the current drum map; return the hit count.

        `leftover_moves` adds moves for notes that no sound in `old_map` uses.
        """
        moved_hits = 0
        for pat in self.seq.patterns.values():
            kit = self._drum_kit(pat)
            if kit is None and pat.channel != 9:
                continue
            owners = old_map if kit is None else drop_silent_sharers(old_map, kit)
            moved_hits += pat.move_notes(leftover_moves | drum_note_moves(owners, DRUM_MAP))
        return moved_hits

    def _drum_kit(self, pat: Pattern) -> dict | None:
        """Return the kit that plays `pat`, or None if its track is not a drum track.

        The kit is empty when the track sends only MIDI, because its slots are not heard.
        """
        track = self.seq.tracks.get(pat.track) if pat.track else None
        if track is None or track.instrument != "drum":
            return None
        return track.patch if track.sends_audio else {}

    @command("describe", "other", "show compact song overview")
    def cmd_describe(self, args: str) -> None:
        self._emit(self.seq.describe())

    @command("dump", "other", "show full song state as JSON")
    def cmd_dump(self, args: str) -> None:
        state = self.seq.get_state()
        state.pop("type", None)
        self._emit(json.dumps(state, indent=2))

    @command("save", "other", "save session", usage="save [file]", hint_args=["[file.json]"])
    def cmd_save(self, args: str) -> None:
        filepath = args if args else "session.json"
        path = self.seq.save(filepath)
        project_macros = {n: m.to_dict() for n, m in self._macros.items() if m.scope == "project"}
        if project_macros:
            with open(path) as f:
                data = json.load(f)
            data["macros"] = project_macros
            with open(path, "w") as f:
                json.dump(data, f, indent=2)
        self._emit(f"  ✓ Saved to {path}")

    @command(
        "load", "other", "load session from file", usage="load <file>", hint_args=["<file.json>"]
    )
    def cmd_load(self, args: str) -> None:
        if not args:
            self._emit("Usage: load <file.json>")
            return
        if not args.endswith(".json"):
            self._emit("  load expects a .json file. Did you mean: run " + args)
            return
        path = self.seq.load(args)
        with open(args) as f:
            data = json.load(f)
        if "macros" in data:
            for name, mdata in data["macros"].items():
                macro = Macro.from_dict(mdata)
                macro.scope = "project"
                self._macros[name] = macro
        self.seq.sync_audio()
        self._emit(
            f"  ✓ Loaded from {path} ({len(self.seq.patterns)} patterns, {self.seq.bpm} BPM)"
        )

    @command("run", "other", "run a command script", usage="run <file>", hint_args=["<file.txt>"])
    def cmd_run(self, args: str) -> None:
        if not args:
            self._emit("Usage: run <file.txt>")
            return
        path = Path(args)
        if not path.exists():
            self._emit(f"  File not found: {args}")
            return
        count = 0
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            self._run_nested(line)
            count += 1
        self._emit(f"  ✓ Ran {count} commands from {path}")

    @command(
        "select",
        "patterns",
        "switch detail view to named pattern",
        usage="select <pattern>",
        hint_args=["<pattern>"],
        aliases=["focus"],
    )
    def cmd_select(self, args: str) -> None:
        if not args:
            self._emit("Usage: select <pattern>")
            return
        if args in self.seq.patterns:
            self._select_pattern(args)
            self._emit(f"  ✓ Selected '{args}'")
            return
        # If target is a track name, switch to rack mode and focus it
        if args in self.seq.tracks:
            self._mode = "rack"
            self.seq._notify({"type": "mode", "mode": "rack"})
            self._rack_focus(args)
            return
        self._emit(f"  Pattern '{args}' not found")

    @command("up", "other", "scroll detail view up")
    def cmd_up(self, args: str) -> None:
        self.seq._notify({"type": "ui", "scroll": "up"})

    @command("down", "other", "scroll detail view down", aliases=["dn"])
    def cmd_down(self, args: str) -> None:
        self.seq._notify({"type": "ui", "scroll": "down"})

    @command(
        "fold", "other", "collapse pattern display", usage="fold <pattern>", hint_args=["<pattern>"]
    )
    def cmd_fold(self, args: str) -> None:
        if not args or args not in self.seq.patterns:
            self._emit(f"  Pattern '{args}' not found" if args else "Usage: fold <pattern>")
            return
        self.seq._notify({"type": "ui", "fold": args})

    @command(
        "unfold",
        "other",
        "expand pattern display",
        usage="unfold <pattern>",
        hint_args=["<pattern>"],
    )
    def cmd_unfold(self, args: str) -> None:
        if not args or args not in self.seq.patterns:
            self._emit(f"  Pattern '{args}' not found" if args else "Usage: unfold <pattern>")
            return
        self.seq._notify({"type": "ui", "unfold": args})

    @command("tab", "other", "switch log tab", aliases=["t"])
    def cmd_tab(self, args: str) -> None:
        self.seq._notify({"type": "ui", "tab": args.strip().lower() or "toggle"})

    @command(
        "width",
        "other",
        "set layout width",
        usage="width <compact|normal|wide|full>",
        hint_args=["<compact|normal|wide|full>"],
        aliases=["w"],
    )
    def cmd_width(self, args: str) -> None:
        presets = {"compact": "960px", "normal": "1200px", "wide": "1600px", "full": "none"}
        label = args.strip().lower()
        if label not in presets:
            self._emit(f"  Unknown width '{args}'. Use: compact, normal, wide, full")
            return
        self.seq._notify({"type": "ui", "width": presets[label]})
        self._emit(f"  ✓ Layout width → {label} ({presets[label]})")

    @command("midi", "other", "toggle MIDI monitor")
    def cmd_midi_toggle(self, args: str) -> None:
        self.seq._notify({"type": "ui", "toggle": "midi"})

    @command(
        "explain",
        "other",
        "detailed command help",
        usage="explain <command>",
        hint_args=["<command>"],
    )
    def cmd_explain(self, args: str) -> None:
        if not args:
            available = ", ".join(sorted(_COMMAND_DETAILS.keys()))
            self._emit(f"  Usage: explain <command>  Available: {available}")
            return
        cmd_def = self._commands.get(args.strip().lower())
        if not cmd_def:
            self._emit(f"  Unknown command '{args}'. Try: help")
            return
        detail = _COMMAND_DETAILS.get(cmd_def.name)
        if not detail:
            self._emit(f"  {cmd_def.name}: {cmd_def.description}")
            self._emit(f"  Usage: {cmd_def.usage or cmd_def.name}")
            self._emit("  (No detailed explanation available)")
            return
        lines = [
            "",
            f"  EXPLAIN: {cmd_def.name}",
            "  " + "─" * 40,
            *[f"  {line}" for line in detail.splitlines()],
            "",
        ]
        for line in lines:
            self._emit(line)
        self.seq._notify({"type": "ui", "explain": True, "lines": lines})

    @command("cls", "other", "clear the log view")
    def cmd_cls(self, args: str) -> None:
        self.seq._notify({"type": "ui", "clear_log": True})

    @command("help", "other", "show commands", aliases=["?"])
    def cmd_help(self, args: str) -> None:
        self.seq._notify({"type": "ui", "toggle": "help"})
        self._emit("\n  MIDI Chat Sequencer — Commands")
        self._emit("  " + "─" * 50)
        by_cat: dict[str, list[CommandDef]] = {}
        for cmd_def in _command_registry:
            if not cmd_def.hidden:
                by_cat.setdefault(cmd_def.category, []).append(cmd_def)
        for cat in CATEGORY_ORDER:
            cmds = by_cat.get(cat, [])
            if not cmds:
                continue
            self._emit(f"\n  {cat.upper()}")
            for c in cmds:
                name = c.usage if c.usage else c.name
                aliases = f" (alias: {', '.join(c.aliases)})" if c.aliases else ""
                self._emit(f"    {name:36s} {c.description}{aliases}")
        if self._macros:
            self._emit("\n  MACROS")
            for macro in self._macros.values():
                params = " ".join(f"{p}=<val>" for p in macro.params)
                usage = f"{macro.name} {params}" if params else macro.name
                desc = macro.description or f"[{macro.scope}] {len(macro.commands)} commands"
                self._emit(f"    {usage:36s} {desc}")
        self._emit("")

    @command("back", "other", "go back one level in rack view", usage="back")
    def cmd_back(self, args: str) -> None:
        # Only meaningful in rack mode — handled by _handle_rack via modal dispatch
        self._emit("  Nothing to go back from")

    @command("view", "other", "switch active view", usage="view pattern|arranger|rack")
    def cmd_view(self, args: str) -> None:
        mode = args.strip().lower()
        if mode not in ("pattern", "arranger", "rack"):
            self._emit("  Usage: view pattern|arranger|rack")
            return
        self._mode = mode
        self.seq._notify({"type": "mode", "mode": mode})
        self._emit(f"  ✓ View → {mode}")

    @command("reset", "other", "clear everything and start fresh")
    def cmd_reset(self, args: str) -> None:
        if self.seq.playing:
            self.seq.stop()
        self.seq.patterns.clear()
        self.seq.tracks.clear()
        self._history.clear()
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._clipboard.clear()
        self._next_id = 1
        self._synth_context = None
        self._mode = "pattern"
        self._rack_track = None
        self._rack_sound = None
        self._macros = {n: m for n, m in self._macros.items() if m.scope == "global"}
        self.seq._notify({"type": "mode", "mode": self._mode})
        self.seq._notify({"type": "rack_focus", "track": None, "sound": None})
        self._emit("  ✓ Reset — all patterns, tracks, history, and project macros cleared")

    @command("clip", "arranger", "edit clip property", usage="clip <track> <bar> <prop> <value>")
    def cmd_clip(self, args: str) -> None:
        """Edit a clip property (vol, pan, start, end, sig)."""
        if self._mode != "arranger":
            self._emit("  'clip' is an Arranger mode command. Type 'view arranger' first.")
            return
        parts = args.split()
        if len(parts) < 4:
            self._emit("  Usage: clip <track> <bar> <prop> <value>")
            return
        track, bar_str, prop, value = parts[0], parts[1], parts[2], parts[3]
        if not bar_str.isdigit():
            self._emit(f"  Invalid bar number: {bar_str}")
            return
        bar = int(bar_str)
        measure_clips = self.seq.arrangement.clips.get(bar, {})
        clip = measure_clips.get(track)
        if clip is None:
            self._emit(f"  No clip at {track} bar {bar}")
            return
        if prop == "vol":
            clip.volume = max(0.0, min(2.0, parse_decimal(value, "vol")))
        elif prop == "pan":
            clip.pan = max(-1.0, min(1.0, parse_decimal(value, "pan")))
        elif prop == "start":
            clip.start = max(0, parse_whole_number(value, "start"))
        elif prop == "end":
            clip.end = max(0, parse_whole_number(value, "end"))
        elif prop == "sig":
            clip.time_sig = value
        else:
            self._emit(f"  Unknown clip property: {prop}. Valid: vol, pan, start, end, sig")
            return
        self._emit(f"  \u2713 {track} bar {bar} {prop} \u2192 {value}")

    @command("loop", "arranger", "set arrangement loop bracket", usage="loop <start-bar> <end-bar>")
    def cmd_loop(self, args: str) -> None:
        """Set the arrangement loop start/end bars."""
        if self._mode != "arranger":
            self._emit("  'loop' is an Arranger mode command. Type 'view arranger' first.")
            return
        parts = args.split()
        if len(parts) < 2:
            self._emit("  Usage: loop <start-bar> <end-bar>")
            return
        if not parts[0].isdigit() or not parts[1].isdigit():
            self._emit("  Bar numbers must be integers")
            return
        start, end = int(parts[0]), int(parts[1])
        self.seq.arrangement.loop_start = start
        self.seq.arrangement.loop_end = end
        self.seq._notify({"type": "ui", "loop_start": start, "loop_end": end})
        self._emit(f"  \u2713 Loop: bars {start}\u2013{end}")

    @command("goto", "arranger", "scroll arranger to bar", usage="goto <bar>")
    def cmd_goto(self, args: str) -> None:
        """Scroll the arranger viewport to a specific bar."""
        if self._mode != "arranger":
            self._emit("  'goto' is an Arranger mode command. Type 'view arranger' first.")
            return
        bar_str = args.strip()
        if not bar_str.isdigit():
            self._emit("  Usage: goto <bar>")
            return
        bar = int(bar_str)
        self.seq._notify({"type": "ui", "arranger_goto": bar})
        self._emit(f"  \u2713 Scrolled to bar {bar}")

    @command(
        "fork", "patterns", "duplicate pattern under new name", usage="fork <pattern> as <name>"
    )
    def cmd_fork(self, args: str) -> None:
        """Duplicate a pattern and store it under a new name."""
        parts = args.split()
        # Support "fork <pattern> as <name>" and "fork <pattern> <name>"
        if len(parts) == 3 and parts[1].lower() == "as":
            source, target = parts[0], parts[2]
        elif len(parts) == 2:
            source, target = parts[0], parts[1]
        else:
            self._emit("  Usage: fork <pattern> as <name>")
            return
        if source not in self.seq.patterns:
            self._emit(f"  Pattern '{source}' not found")
            return
        if target in self.seq.patterns:
            self._emit(f"  Pattern '{target}' already exists")
            return
        original = self.seq.patterns[source]
        self.seq.patterns[target] = Pattern.from_dict(original.to_dict())
        self.seq.patterns[target].name = target
        self._emit(f"  \u2713 Forked '{source}' \u2192 '{target}'")

    @command("quit", "other", "shutdown")
    def cmd_quit(self, args: str) -> bool:
        self.seq.close()
        self._emit("Bye!")
        return False

    # ── Modal dispatch helpers ───────────────────────────────────────────

    def _handle_rack(self, cmd: str, args: str) -> bool:
        """Handle commands that have Rack-mode overrides.

        Returns True if the command was consumed, False to fall through.
        """
        if self._rack_track is None:
            # No track selected — only 'focus' makes sense without context
            if cmd == "focus":
                self._rack_focus(args.strip())
                return True
            return False  # fall through to pattern-mode for unselected rack

        track_name = self._rack_track

        if cmd == "back":
            if self._rack_sound:
                # Drill up from sound → track kit overview
                self._rack_sound = None
                self._emit(f"  ✓ Back to {track_name} kit")
                self.seq._notify({"type": "rack_focus", "track": track_name, "sound": None})
            else:
                # Drill up from track → no focus
                self._rack_track = None
                self._emit("  ✓ Rack focus cleared")
                self.seq._notify({"type": "rack_focus", "track": None, "sound": None})
            return True

        if cmd in ("set", "params", "preset", "reset", "kit"):
            if self._rack_sound and cmd == "set":
                # Route set to the focused sound: kit <sound> <param> <value>
                self._output.extend(
                    self._synth_dispatcher.dispatch(
                        track_name, f"kit {self._rack_sound} {args}".strip()
                    )
                )
            else:
                self._output.extend(
                    self._synth_dispatcher.dispatch(track_name, f"{cmd} {args}".strip())
                )
            return True
        if cmd == "focus":
            self._rack_focus(args.strip())
            return True
        if cmd == "show":
            self.seq._notify({"type": "ui", "rack_show": args.strip()})
            return True
        if cmd == "hide":
            self.seq._notify({"type": "ui", "rack_hide": args.strip()})
            return True
        return False

    def _rack_focus(self, target: str) -> None:
        """Focus a track or drill into a kit sound."""
        # Check if target is a sound in the current kit
        if self._rack_track:
            track = self.seq.tracks.get(self._rack_track)
            if (
                track
                and track.instrument == "drum"
                and isinstance(track.patch, dict)
                and target in track.patch
                and isinstance(track.patch[target], dict)
            ):
                self._rack_sound = target
                self._emit(f"  ✓ Rack focus → {self._rack_track} → {target}")
                self.seq._notify({"type": "rack_focus", "track": self._rack_track, "sound": target})
                return

        # Otherwise treat as a track name
        self._rack_track = target
        self._rack_sound = None
        self._emit(f"  ✓ Rack focus → {target}")
        self.seq._notify({"type": "rack_focus", "track": target, "sound": None})

    def _handle_arranger(self, cmd: str, args: str) -> bool:
        """Handle commands that have Arranger-mode overrides.

        Returns True if the command was consumed, False to fall through.
        """

        if cmd == "put":
            parts = args.split()
            if len(parts) < 3:
                self._emit("  Usage: put <track> <bars> <pattern>")
                return True
            track, bars_str, pattern_name = parts[0], parts[1], parts[2]
            if track not in self.seq.tracks:
                self._emit(f"  Track '{track}' not found")
                return True
            if pattern_name not in self.seq.patterns:
                self._emit(f"  Pattern '{pattern_name}' not found")
                return True
            bars = self._parse_bars(bars_str)
            for bar in bars:
                self.seq.arrangement.set_clip(bar, track, Clip(pattern=pattern_name))
            self._emit(f"  \u2713 {pattern_name} \u2192 {track} bars {bars_str}")
            return True

        if cmd == "clear":
            parts = args.split()
            if len(parts) < 2:
                self._emit("  Usage: clear <track> <bars|all>")
                return True
            track, bars_str = parts[0], parts[1]
            if track not in self.seq.tracks:
                self._emit(f"  Track '{track}' not found")
                return True
            if bars_str == "all":
                cleared = 0
                for measure in list(self.seq.arrangement.clips.keys()):
                    if track in self.seq.arrangement.clips.get(measure, {}):
                        self.seq.arrangement.clear_clip(measure, track)
                        cleared += 1
                self._emit(f"  \u2713 Cleared {cleared} clips from {track}")
            else:
                bars = self._parse_bars(bars_str)
                for bar in bars:
                    self.seq.arrangement.clear_clip(bar, track)
                self._emit(f"  \u2713 Cleared {track} bars {bars_str}")
            return True

        if cmd == "mute":
            parts = args.split()
            if not parts:
                self._emit("  Usage: mute <track> [bars]")
                return True
            track_name = parts[0]
            if track_name not in self.seq.tracks:
                self._emit(f"  Track '{track_name}' not found")
                return True
            if len(parts) == 1:
                # Track-level mute — fall through to cmd_mute
                return False
            bars_str = parts[1]
            bars = self._parse_bars(bars_str)
            toggled = 0
            for bar in bars:
                measure_clips = self.seq.arrangement.clips.get(bar, {})
                clip = measure_clips.get(track_name)
                if clip:
                    clip.muted = not clip.muted
                    toggled += 1
            self._emit(f"  \u2713 Toggled mute on {toggled} clip(s) in {track_name}")
            return True

        if cmd == "solo":
            # Track-level solo — fall through to cmd_solo
            return False

        if cmd in ("show", "hide"):
            if not args:
                self._emit(f"  Usage: {cmd} <track>")
            elif args not in self.seq.tracks:
                self._emit(f"  Track '{args}' not found")
            else:
                self._set_track_visibility(args, cmd)
            return True

        if cmd == "focus":
            if not args:
                self._emit("  Usage: focus <bar>")
                return True
            bar = parse_whole_number(args, "bar", minimum=0)
            self.seq._notify({"type": "ui", "arranger_goto": bar})
            return True

        return False

    def _set_track_visibility(self, track_name: str, command_name: str) -> None:
        if command_name == "hide":
            self._hidden_tracks.add(track_name)
        else:
            self._hidden_tracks.discard(track_name)
        self.seq._notify({"type": "ui", f"arranger_{command_name}": track_name})
        outcome = "hidden" if command_name == "hide" else "shown"
        self._emit(f"  \u2713 Track '{track_name}' {outcome}")

    def _parse_bars(self, text: str) -> list[int]:
        """Parse bar specifier (same syntax as parse_steps, without wrapping)."""
        # An arrangement from an older session file can have later bars
        last_bar = max([MAX_BAR, *self.seq.arrangement.clips])
        return parse_number_ranges(text, "bars", last_bar)

    # ── Dispatcher ────────────────────────────────────────────────────────

    def handle(self, line: str) -> tuple[bool, list[str]]:
        with self._lock:
            should_continue, output = self._handle_locked(line)
            self.replace_missing_selection()
            self.forget_deleted_tracks()
            return should_continue, output

    def _handle_locked(self, line: str) -> tuple[bool, list[str]]:
        self._output = []
        line = line.strip()
        if not line:
            return True, []

        should_continue = True
        try:
            should_continue = self._dispatch(line)
        except MissingArgumentsError:
            cmd = line.split()[0].lower()
            self._emit(f"Usage: {self._commands[cmd].usage}")
        except InvalidArgumentError as e:
            self._emit(f"  Error: {e}")
        except Exception as e:
            logger.error("Command error: %s", line, exc_info=True)
            self._emit(f"  Error: {e}")
        return should_continue, self._output

    def _dispatch(self, line: str) -> bool:
        """Run one command; return False if it ends the session."""
        # ── @ prefix: track-first synth commands ─────────────────────────
        if line.startswith("@"):
            token, _, rest = line[1:].partition(" ")
            track_name = token.lower()
            self._output.extend(self._synth_dispatcher.dispatch(track_name, rest.strip()))
            self._notify_state()
            return True

        cmd, _, args = line.partition(" ")
        cmd = cmd.lower()
        args = args.strip()

        # ── Synth mode shorthand ──────────────────────────────────────────
        # In synth mode, bare commands route to the active synth dispatcher
        SYNTH_MODE_CMDS = {"set", "params", "preset", "reset", "kit"}
        if self._synth_context and cmd in SYNTH_MODE_CMDS:
            track_name, _synth_name = self._synth_context
            self._output.extend(
                self._synth_dispatcher.dispatch(track_name, f"{cmd} {args}".strip())
            )
            self._notify_state()
            return True

        # ── Modal re-routing ─────────────────────────────────────────────
        # Commands whose meaning depends on self._mode.
        _MODAL = {
            "put",
            "clear",
            "mute",
            "show",
            "hide",
            "set",
            "params",
            "preset",
            "reset",
            "focus",
            "back",
        }
        if cmd in _MODAL:
            if self._mode == "arranger":
                handled = self._handle_arranger(cmd, args)
                if handled:
                    self._notify_state()
                    return True
                # fall through to pattern behaviour
            elif self._mode == "rack":
                handled = self._handle_rack(cmd, args)
                if handled:
                    self._notify_state()
                    return True
                # fall through for unimplemented rack commands

        logger.debug("cmd: %s %s", cmd, args)

        PATTERN_COMMANDS = {
            "put",
            "show",
            "clear",
            "euclid",
            "arp",
            "vel",
            "remove",
            "swing",
            "auto",
            "replace",
            "transpose",
            "mute",
            "unmute",
            "solo",
            "fold",
            "unfold",
            "select",
        }
        is_meta = cmd in self._META_COMMANDS

        if not is_meta:
            snapshot = self._snapshot()

        cmd_def = self._commands.get(cmd)
        if cmd_def is not None:
            result = getattr(self, cmd_def.handler)(args)
            if result is False:
                return False
        elif cmd in self._macros:
            self._run_macro(self._macros[cmd], args)
        else:
            self._emit(f"  Unknown command: {cmd}. Type 'help' for commands.")

        if not is_meta:
            hist_id = self._next_id
            self._next_id += 1
            self._history.append((hist_id, line))
            self._undo_stack.append((hist_id, snapshot))
            self._redo_stack.clear()
            if len(self._undo_stack) > self._max_undo:
                self._undo_stack = self._undo_stack[-self._max_undo :]

        if cmd in PATTERN_COMMANDS and args:
            pat_name = args.split()[0]
            if pat_name in self.seq.patterns:
                self._select_pattern(pat_name)

        self._notify_state()

        return True

    def run(self) -> None:
        print("\n🎹 MIDI Chat Sequencer")
        print("   Type 'help' for commands, 'quit' to exit.\n")
        try:
            while True:
                try:
                    line = input("♪ ")
                except EOFError:
                    break
                cont, output = self.handle(line)
                for ln in output:
                    print(ln)
                if not cont:
                    break
        except KeyboardInterrupt:
            print()
            self.seq.close()
