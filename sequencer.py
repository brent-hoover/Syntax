"""CLI entry point: run the command interface in the terminal."""

import sys

from core.helpers import configure_logging
from core.interface import CommandInterface
from core.midi_output import open_midi_output

if __name__ == "__main__":
    configure_logging("DEBUG" if "--debug" in sys.argv else "INFO")
    CommandInterface(open_midi_output()).run()
