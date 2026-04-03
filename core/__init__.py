"""Core package — re-exports for convenience."""

from core.constants import (
    CATEGORY_ORDER,
    DRUM_MAP,
    NOTE_NAMES,
    OCTAVE_PRESETS,
    SCALE_INTERVALS,
    _GM_DRUM_DEFAULTS,
)
from core.engine import Sequencer
from core.helpers import (
    MACROS_DIR,
    SETTINGS_FILE,
    _load_settings,
    _save_settings,
    configure_logging,
    midi_to_note_name,
    note_name_to_midi,
    parse_note_list,
)
from core.interface import (
    CommandDef,
    CommandInterface,
    Macro,
    _command_registry,
)
from core.pattern import Pattern, remap_drum_notes
from core.tracks import Track, VALID_OUTPUTS

__all__ = [
    "CATEGORY_ORDER",
    "DRUM_MAP",
    "NOTE_NAMES",
    "OCTAVE_PRESETS",
    "SCALE_INTERVALS",
    "_GM_DRUM_DEFAULTS",
    "Sequencer",
    "MACROS_DIR",
    "SETTINGS_FILE",
    "_load_settings",
    "_save_settings",
    "configure_logging",
    "midi_to_note_name",
    "note_name_to_midi",
    "parse_note_list",
    "CommandDef",
    "CommandInterface",
    "Macro",
    "_command_registry",
    "Pattern",
    "remap_drum_notes",
    "Track",
    "VALID_OUTPUTS",
]
