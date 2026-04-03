"""Utility functions and settings helpers."""

import json
import logging
import re
from pathlib import Path

from core.constants import DRUM_MAP, NOTE_NAMES, _FLAT_TO_SHARP

MACROS_DIR = Path(__file__).parent.parent / "macros"
SETTINGS_FILE = Path(__file__).parent.parent / "settings.json"


def configure_logging(level: str = "INFO") -> None:
    """Configure root logger. Call from entry points only."""
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )


def _load_settings() -> dict:
    if SETTINGS_FILE.exists():
        try:
            return json.loads(SETTINGS_FILE.read_text())
        except (json.JSONDecodeError, OSError):
            logging.getLogger(__name__).error(
                "Failed to load settings from %s", SETTINGS_FILE, exc_info=True
            )
    return {}


def _save_settings(settings: dict) -> None:
    SETTINGS_FILE.write_text(json.dumps(settings, indent=2))


def note_name_to_midi(name: str, octave_offset: int = 0) -> int:
    """Convert e.g. 'C4', 'F#3', 'Bb5' to MIDI note number."""
    name = name.strip()
    for flat, sharp in _FLAT_TO_SHARP.items():
        if name.upper().startswith(flat.upper()):
            name = sharp + name[2:]
            break
    match = re.match(r"^([A-G]#?)(-?\d+)$", name, re.IGNORECASE)
    if not match:
        raise ValueError(f"Invalid note name: {name}")
    pitch, octave = match.group(1).upper(), int(match.group(2))
    return NOTE_NAMES.index(pitch) + (octave - octave_offset) * 12


def midi_to_note_name(midi_num: int, octave_offset: int = 0) -> str:
    """Convert MIDI note number to note name string."""
    octave = midi_num // 12 + octave_offset
    return f"{NOTE_NAMES[midi_num % 12]}{octave}"


def parse_note_list(text: str, octave_offset: int = 0) -> list[int]:
    """Parse a space/comma separated list of note names or MIDI numbers."""
    tokens = re.split(r"[\s,]+", text.strip())
    notes = []
    for t in tokens:
        if not t:
            continue
        if t.isdigit():
            notes.append(int(t))
        elif t.lower() in DRUM_MAP:
            notes.append(DRUM_MAP[t.lower()])
        else:
            notes.append(note_name_to_midi(t, octave_offset))
    return notes
