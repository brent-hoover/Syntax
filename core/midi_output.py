"""Opening of the MIDI output port that the sequencer plays through."""

import logging
import sys
from typing import Protocol

import mido

logger = logging.getLogger(__name__)

PORT_NAME = "Chat Sequencer"


class MidiOutput(Protocol):
    """The part of a mido output port that the sequencer uses."""

    def send(self, message: mido.Message, /) -> None: ...

    def close(self) -> None: ...


def open_midi_output() -> MidiOutput:
    """Open the virtual port, or an existing port of that name where virtual ports fail.

    Exits the process when neither is available.
    """
    # mido installs open_output/get_output_names at import time via set_backend(),
    # so ty cannot see them.
    try:
        virtual_port = mido.open_output(PORT_NAME, virtual=True)  # ty: ignore[missing-attribute]
    except Exception:
        return _connect_to_existing_port()
    logger.info("Opened virtual MIDI port: %s", PORT_NAME)
    print(f"✓ Virtual MIDI port '{PORT_NAME}' created.")
    print(f"  → In your Synth software : set MIDI input to '{PORT_NAME}'")
    return virtual_port


def _connect_to_existing_port() -> MidiOutput:
    available = mido.get_output_names()  # ty: ignore[missing-attribute]
    matching_names = [name for name in available if PORT_NAME.lower() in name.lower()]
    if not matching_names:
        logger.error("Could not create virtual MIDI port. Available: %s", available)
        print("✗ Could not create virtual port. Available ports:")
        for name in available:
            print(f"    {name}")
        print(f"  On Windows, install loopMIDI and create a port named '{PORT_NAME}'.")
        sys.exit(1)

    existing_port = mido.open_output(matching_names[0])  # ty: ignore[missing-attribute]
    logger.info("Connected to existing MIDI port: %s", matching_names[0])
    print(f"✓ Connected to existing port '{matching_names[0]}'")
    return existing_port
