"""
sequencer.py — backward-compatible shim + CLI entry point.

All logic has moved to core/. Import from core.* directly in new code.
ChatInterface is kept as an alias for CommandInterface for backward compatibility
with server.py, ai.py, and tests. It will be replaced by the AI ChatInterface
in a future refactor.
"""

import sys

from core.constants import (  # noqa: F401
    _FLAT_TO_SHARP,
    _GM_DRUM_DEFAULTS,
    CATEGORY_ORDER,
    DRUM_MAP,
    NOTE_NAMES,
    OCTAVE_PRESETS,
    SCALE_INTERVALS,
)
from core.engine import Sequencer  # noqa: F401
from core.helpers import (  # noqa: F401
    MACROS_DIR,
    SETTINGS_FILE,
    _load_settings,
    _save_settings,
    configure_logging,
    midi_to_note_name,
    note_name_to_midi,
    parse_note_list,
)
from core.interface import (  # noqa: F401
    _COMMAND_DETAILS,
    CommandDef,
    CommandInterface,
    Macro,
    _command_registry,
    command,
)
from core.pattern import Pattern, remap_drum_notes  # noqa: F401

# Backward-compat alias — server.py, ai.py, and tests import ChatInterface from here.
# The AI chat interface already exists as handle_ai_request() in ai.py.
# ChatInterface here refers to the command dispatcher, not the AI chat.
ChatInterface = CommandInterface

if __name__ == "__main__":
    configure_logging("DEBUG" if "--debug" in sys.argv else "INFO")
    CommandInterface().run()
