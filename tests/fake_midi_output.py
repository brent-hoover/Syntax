"""In-memory MIDI output that records what the sequencer sends."""

import mido


class FakeMidiOutput:
    """Stands in for a mido output port so tests never open a real one."""

    def __init__(self) -> None:
        self.sent: list[mido.Message] = []
        self.is_closed = False

    def send(self, message: mido.Message, /) -> None:
        self.sent.append(message)

    def close(self) -> None:
        self.is_closed = True

    def sent_of_type(self, message_type: str) -> list[mido.Message]:
        return [message for message in self.sent if message.dict()["type"] == message_type]
