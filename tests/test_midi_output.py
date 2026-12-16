"""Tests for opening the MIDI output port."""

from unittest.mock import MagicMock, patch

import pytest

from core.midi_output import PORT_NAME, open_midi_output


def test_opens_a_virtual_port():
    virtual_port = MagicMock()
    with patch("mido.open_output", return_value=virtual_port) as open_output:
        assert open_midi_output() is virtual_port
    open_output.assert_called_once_with(PORT_NAME, virtual=True)


def test_connects_to_an_existing_port_when_virtual_ports_are_unsupported():
    existing_port = MagicMock()
    existing_name = f"{PORT_NAME.lower()} 1"
    with (
        patch(
            "mido.open_output", side_effect=[OSError("no virtual ports"), existing_port]
        ) as opened,
        patch("mido.get_output_names", return_value=["Other Synth", existing_name]),
    ):
        assert open_midi_output() is existing_port
    opened.assert_called_with(existing_name)


def test_exits_and_lists_ports_when_no_port_can_be_opened(capsys):
    with (
        patch("mido.open_output", side_effect=OSError("no virtual ports")),
        patch("mido.get_output_names", return_value=["Other Synth"]),
        pytest.raises(SystemExit) as exit_info,
    ):
        open_midi_output()
    assert exit_info.value.code == 1
    assert "Other Synth" in capsys.readouterr().out
