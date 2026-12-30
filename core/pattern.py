"""Pattern — a named step sequence on a single MIDI channel."""

from collections import defaultdict

from core.constants import _GM_DRUM_DEFAULTS, DRUM_MAP


class Pattern:
    """A fixed-length step sequence on a single MIDI channel."""

    def __init__(self, name: str, steps: int = 16, channel: int = 0) -> None:
        self.name = name
        self.steps = steps
        self.channel = channel
        # Each step: list of (note, velocity, gate_steps)
        self.data: dict[int, list[tuple[int, int, int]]] = defaultdict(list)
        self.muted = False
        self.muted_notes: set[int] = set()
        self.swing = 0  # 0-100, applies to whole pattern
        self.swing_notes: dict[int, int] = {}  # note -> swing%, overrides pattern swing
        self.cc_auto: dict[int, dict[int, int]] = {}  # {cc_number: {step: value}}
        self.cc_interp: dict[int, str] = {}  # {cc_number: "linear"|"step"|"exp"}
        self.track: str | None = None  # track name this pattern is assigned to

    def set_step(self, step: int, note: int, velocity: int = 100, gate: int = 1) -> None:
        step = step % self.steps
        self.data[step].append((note, velocity, gate))

    def clear_step(self, step: int) -> None:
        step = step % self.steps
        self.data[step] = []

    def clear(self) -> None:
        self.data.clear()

    def move_notes(self, note_moves: dict[int, int]) -> int:
        """Move hits, mutes and swing to new notes; return the number of hits moved.

        All moves happen at once, so two sounds can swap notes without merging.
        """
        moved_hits = 0
        for step, hits in list(self.data.items()):
            moved_hits += sum(1 for note, _, _ in hits if note in note_moves)
            self.data[step] = [(note_moves.get(n, n), v, g) for n, v, g in hits]
        self.muted_notes = {note_moves.get(n, n) for n in self.muted_notes}
        moved_swing = {note_moves[n]: s for n, s in self.swing_notes.items() if n in note_moves}
        kept_swing = {n: s for n, s in self.swing_notes.items() if n not in note_moves}
        self.swing_notes = kept_swing | moved_swing
        return moved_hits

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "steps": self.steps,
            "channel": self.channel,
            "muted": self.muted,
            "muted_notes": list(self.muted_notes),
            "swing": self.swing,
            "swing_notes": {str(k): v for k, v in self.swing_notes.items()},
            "cc_auto": {
                str(k): {str(s): v for s, v in kf.items()} for k, kf in self.cc_auto.items()
            },
            "cc_interp": {str(k): v for k, v in self.cc_interp.items()},
            "track": self.track,
            "data": {str(k): v for k, v in self.data.items()},
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Pattern":
        pat = cls(d["name"], d["steps"], d["channel"])
        pat.muted = d.get("muted", False)
        pat.muted_notes = set(d.get("muted_notes", []))
        pat.swing = d.get("swing", 0)
        pat.swing_notes = {int(k): v for k, v in d.get("swing_notes", {}).items()}
        pat.cc_auto = {
            int(k): {int(s): v for s, v in kf.items()} for k, kf in d.get("cc_auto", {}).items()
        }
        pat.cc_interp = {int(k): v for k, v in d.get("cc_interp", {}).items()}
        pat.track = d.get("track")
        for step_str, notes in d["data"].items():
            pat.data[int(step_str)] = [tuple(n) for n in notes]
        return pat

    def __repr__(self) -> str:
        active = sorted(self.data.keys())
        return f"Pattern('{self.name}', ch={self.channel}, steps={self.steps}, active={active})"


def drum_note_moves(old_map: dict[str, int], new_map: dict[str, int]) -> dict[int, int]:
    """Return {old note: new note} for hits written under `old_map`.

    A note shared by several sounds does not move while one of them still uses it.
    If they all moved, the last one in `old_map` wins, as it does on playback.
    """
    kept_notes = {note for name, note in old_map.items() if new_map.get(name) == note}
    return {
        old_note: new_map[name]
        for name, old_note in old_map.items()
        if name in new_map and old_note not in kept_notes
    }


def drop_silent_sharers(drum_map: dict[str, int], kit: dict) -> dict[str, int]:
    """Return `drum_map` without names that share a kit sound's note but have no kit slot."""
    kit_notes = {note for name, note in drum_map.items() if isinstance(kit.get(name), dict)}
    return {
        name: note
        for name, note in drum_map.items()
        if note not in kit_notes or isinstance(kit.get(name), dict)
    }


def remap_drum_notes(patterns: dict) -> None:
    """Remap notes in ch9 patterns where GM defaults differ from current DRUM_MAP."""
    for pat in patterns.values():
        if pat.channel != 9:
            continue
        for name, new_note in DRUM_MAP.items():
            gm_note = _GM_DRUM_DEFAULTS.get(name)
            if gm_note is not None and gm_note != new_note:
                for step in list(pat.data.keys()):
                    pat.data[step] = [
                        (new_note, v, g) if n == gm_note else (n, v, g)
                        for n, v, g in pat.data[step]
                    ]
