"""Tests for the AI integration module."""

import json
from unittest.mock import MagicMock, patch

import pytest

from ai import (
    AIRequest,
    UIContext,
    build_ai_context,
    build_system_prompt,
    build_tool_definitions,
    handle_ai_request,
)
from core.interface import CommandInterface
from tests.fake_midi_output import FakeMidiOutput


@pytest.fixture()
def chat():
    return CommandInterface(FakeMidiOutput())


class TestToolDefinitions:
    def test_tools_are_generated(self):
        tools = build_tool_definitions()
        assert isinstance(tools, list)
        assert len(tools) > 0

    def test_tools_have_seq_prefix(self):
        tools = build_tool_definitions()
        for tool in tools:
            assert tool["name"].startswith("seq_")

    def test_excluded_commands_not_in_tools(self):
        tools = build_tool_definitions()
        names = [t["name"] for t in tools]
        assert "seq_quit" not in names
        assert "seq_help" not in names
        assert "seq_undo" not in names

    def test_tools_have_schema(self):
        tools = build_tool_definitions()
        for tool in tools:
            assert "input_schema" in tool
            assert "description" in tool


FILE_COMMANDS = ("save", "load", "run", "macro", "octave")


@pytest.mark.parametrize("command_name", FILE_COMMANDS)
def test_file_command_is_not_offered_as_tool(command_name):
    offered = {tool["name"] for tool in build_tool_definitions()}
    assert f"seq_{command_name}" not in offered


def request_tool(chat, tool_name, args):
    """Run one AI request in which the model asks for a single tool, then stops.

    Returns the request result and the tool result sent back to the model.
    """
    tool_block = MagicMock(type="tool_use", input={"args": args}, id="tool_1")
    tool_block.name = tool_name  # `name` is reserved by the MagicMock constructor
    client = MagicMock()
    client.messages.create.side_effect = [
        MagicMock(content=[tool_block], stop_reason="tool_use"),
        MagicMock(content=[MagicMock(type="text", text="Done")], stop_reason="end_turn"),
    ]
    with (
        patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}),
        patch("ai.anthropic.Anthropic", return_value=client),
    ):
        result = handle_ai_request(chat, AIRequest(message="test"))
    final_messages = client.messages.create.call_args.kwargs["messages"]
    return result, final_messages[-1]["content"][0]


class TestFileAccessRefused:
    """The model may name any tool, so refusal must hold at execution, not only in the offer."""

    def test_run_does_not_send_file_text_to_model(self, chat, tmp_path):
        private_file = tmp_path / "private.txt"
        private_file.write_text("private-content")

        result, tool_result = request_tool(chat, "seq_run", str(private_file))

        assert "private-content" not in tool_result["content"]
        assert tool_result["is_error"] is True
        assert result["commands"] == []

    def test_macro_import_does_not_read_file(self, chat, tmp_path):
        private_file = tmp_path / "private.txt"
        private_file.write_text("private-content")

        request_tool(chat, "seq_macro", f"import leaked {private_file}")

        assert "leaked" not in chat._macros

    def test_save_does_not_overwrite_file(self, chat, tmp_path):
        existing_file = tmp_path / "existing.json"
        existing_file.write_text("original")

        request_tool(chat, "seq_save", str(existing_file))

        assert existing_file.read_text() == "original"

    def test_load_does_not_replace_session(self, chat, tmp_path):
        session_file = tmp_path / "session.json"
        session_file.write_text(json.dumps({"bpm": 77, "patterns": {}}))

        request_tool(chat, "seq_load", str(session_file))

        assert chat.seq.bpm != 77

    def test_octave_does_not_write_settings(self, chat, tmp_path):
        settings_file = tmp_path / "settings.json"

        with patch("core.helpers.SETTINGS_FILE", settings_file):
            request_tool(chat, "seq_octave", "yamaha")

        assert not settings_file.exists()

    def test_existing_macro_cannot_run_file_command(self, chat, tmp_path):
        target_file = tmp_path / "from_macro.json"
        chat.handle(f"macro def backup save {target_file}")

        request_tool(chat, "seq_backup", "")

        assert not target_file.exists()

    @pytest.mark.parametrize("tool_name", ["seq_preset", "seq_@lead"])
    def test_preset_cannot_be_saved(self, chat, tmp_path, tool_name):
        chat.handle("mktrack lead audio")
        chat.handle("instrument lead sine")
        # Rack focus routes a bare `preset` to the track, as synth mode does, without playback.
        chat.handle("view rack")
        chat.handle("focus lead")

        with patch("core.synth_dispatch.PRESETS_DIR", tmp_path):
            args = "save stolen" if tool_name == "seq_preset" else "preset save stolen"
            request_tool(chat, tool_name, args)

        assert not (tmp_path / "sine" / "stolen.json").exists()

    def test_excluded_reset_is_refused(self, chat):
        chat.handle("new drums 16 9")

        request_tool(chat, "seq_reset", "")

        assert "drums" in chat.seq.patterns


class TestSystemPrompt:
    def test_builds_without_error(self):
        prompt = build_system_prompt()
        assert isinstance(prompt, str)

    def test_includes_context_files(self):
        prompt = build_system_prompt()
        # Should have some content from the context files if they exist
        assert len(prompt) > 0


class TestAIContext:
    def test_empty_state(self, chat):
        ctx = build_ai_context(chat, None)
        assert "CURRENT SONG STATE" in ctx

    def test_with_ui_context(self, chat):
        chat.handle("new drums 16 9")
        ui = UIContext(
            selectedPattern="drums",
            recentCommands=["new drums 16 9"],
        )
        ctx = build_ai_context(chat, ui)
        assert "drums" in ctx
        assert "UI CONTEXT" in ctx

    def test_no_ui_context(self, chat):
        ctx = build_ai_context(chat, None)
        assert "UI CONTEXT" not in ctx


class TestHandleAIRequest:
    def test_missing_api_key(self, chat):
        with (
            patch.dict("os.environ", {}, clear=True),
            pytest.raises(ValueError, match="ANTHROPIC_API_KEY"),
        ):
            handle_ai_request(chat, AIRequest(message="test"))

    def test_single_tool_call(self, chat):
        """Mock the Anthropic API to return a tool call, verify command executes."""
        mock_tool_block = MagicMock()
        mock_tool_block.type = "tool_use"
        mock_tool_block.name = "seq_new"
        mock_tool_block.input = {"args": "drums 16 9"}
        mock_tool_block.id = "tool_123"

        mock_response = MagicMock()
        mock_response.content = [mock_tool_block]
        mock_response.stop_reason = "end_turn"

        mock_client = MagicMock()
        mock_client.messages.create.return_value = mock_response

        with (
            patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}),
            patch("ai.anthropic.Anthropic", return_value=mock_client),
        ):
            result = handle_ai_request(chat, AIRequest(message="create a drum pattern"))

        assert "new drums 16 9" in result["commands"]
        assert "drums" in chat.seq.patterns

    def test_text_response(self, chat):
        """Mock the API to return a text comment."""
        mock_text_block = MagicMock()
        mock_text_block.type = "text"
        mock_text_block.text = "Here's your pattern!"

        mock_response = MagicMock()
        mock_response.content = [mock_text_block]
        mock_response.stop_reason = "end_turn"

        mock_client = MagicMock()
        mock_client.messages.create.return_value = mock_response

        with (
            patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}),
            patch("ai.anthropic.Anthropic", return_value=mock_client),
        ):
            result = handle_ai_request(chat, AIRequest(message="hello"))

        assert "Here's your pattern!" in result["comments"]
        assert result["commands"] == []

    def test_multi_round_tool_calls(self, chat):
        """Mock the API for a multi-round conversation with tool calls."""
        # Round 1: tool call
        mock_tool_block = MagicMock()
        mock_tool_block.type = "tool_use"
        mock_tool_block.name = "seq_new"
        mock_tool_block.input = {"args": "beat 16 9"}
        mock_tool_block.id = "tool_1"

        mock_response_1 = MagicMock()
        mock_response_1.content = [mock_tool_block]
        mock_response_1.stop_reason = "tool_use"

        # Round 2: text response (done)
        mock_text = MagicMock()
        mock_text.type = "text"
        mock_text.text = "Done!"

        mock_response_2 = MagicMock()
        mock_response_2.content = [mock_text]
        mock_response_2.stop_reason = "end_turn"

        mock_client = MagicMock()
        mock_client.messages.create.side_effect = [mock_response_1, mock_response_2]

        with (
            patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}),
            patch("ai.anthropic.Anthropic", return_value=mock_client),
        ):
            result = handle_ai_request(chat, AIRequest(message="make a beat"))

        assert len(result["commands"]) == 1
        assert "Done!" in result["comments"]
        assert mock_client.messages.create.call_count == 2


class TestKeyContext:
    def test_ai_context_includes_key(self, chat):
        chat.seq.key_root = "C"
        chat.seq.key_scale = "minor"
        chat.seq.snap_enabled = True
        ctx = build_ai_context(chat, UIContext())
        assert "C" in ctx and "minor" in ctx
        assert "snap" in ctx.lower()

    def test_ai_context_no_key(self, chat):
        ctx = build_ai_context(chat, UIContext())
        assert "Key:" not in ctx
