"""AI chat interface for the MIDI sequencer (Syntax)."""

import logging
import os
from pathlib import Path

import anthropic
from anthropic.types import MessageParam, ToolParam, ToolResultBlockParam, ToolUseBlock
from pydantic import BaseModel

from core.constants import DRUM_MAP, SCALE_INTERVALS
from core.interface import CommandInterface, _command_registry

logger = logging.getLogger(__name__)

_CONTEXT_DIR = Path(__file__).parent / "context"
_AI_MODEL = "claude-sonnet-4-20250514"

_AI_EXCLUDED_COMMANDS = {
    "quit",
    "exit",
    "help",
    "ports",
    "midi",
    "fold",
    "unfold",
    "undo",
    "redo",
    "history",
    "reset",
    # These read or write files: a path chosen by the model could overwrite the user's
    # files or send their contents to the API. `macro` is excluded whole because a macro
    # can contain any of the others, and `octave` because it rewrites settings.json.
    "save",
    "load",
    "run",
    "macro",
    "octave",
}


def _load_context_file(name: str) -> str:
    """Load a context markdown file, returning empty string if missing."""
    path = _CONTEXT_DIR / name
    if not path.exists():
        logger.warning("AI context file not found: %s", path)
        return ""
    return path.read_text().strip()


class UIContext(BaseModel):
    selectedPattern: str | None = None
    playing: bool = False
    bpm: float = 120
    patternNames: list[str] = []
    recentCommands: list[str] = []


class AIRequest(BaseModel):
    message: str
    context: UIContext | None = None


class ChatInterface:
    """AI conversational interface — translates natural language into sequencer commands.

    Wraps the Anthropic API with tool use, executing commands via a CommandInterface.
    Maintains no persistent conversation state between requests (stateless per call).
    """

    def __init__(self, command_interface: CommandInterface) -> None:
        self.cmd = command_interface
        self._tools = ChatInterface._build_tool_definitions()
        self._offered_tool_names = {tool["name"] for tool in self._tools}

    @staticmethod
    def _build_tool_definitions() -> list[ToolParam]:
        """Generate Anthropic tool definitions from the command registry."""
        tools: list[ToolParam] = []
        for cmd_def in _command_registry:
            if cmd_def.hidden or cmd_def.name in _AI_EXCLUDED_COMMANDS:
                continue
            desc = cmd_def.description
            if cmd_def.usage:
                desc += f"\nUsage: {cmd_def.usage}"
            if cmd_def.hint_args:
                desc += f"\nArguments: {' '.join(cmd_def.hint_args)}"
            tools.append(
                {
                    "name": f"seq_{cmd_def.name}",
                    "description": desc,
                    "input_schema": {
                        "type": "object",
                        "properties": {
                            "args": {
                                "type": "string",
                                "description": (
                                    "The command arguments as you would type them. "
                                    "For example, for 'put': 'drums 0,4,8,12 kick 100'"
                                ),
                            }
                        },
                        "required": [],
                    },
                }
            )
        return tools

    @staticmethod
    def _build_system_prompt() -> str:
        """Build the system prompt, interpolating drum/scale names into context files."""
        sorted_drums = sorted(DRUM_MAP.items(), key=lambda x: x[1])
        drum_names = ", ".join(f"{name}={note}" for name, note in sorted_drums)
        scale_names = ", ".join(SCALE_INTERVALS.keys())
        template_vars = {"drum_names": drum_names, "scale_names": scale_names}

        sections = []
        for filename in ("AGENT.md", "PROJECT.md", "BACKGROUND.md", "USER.md"):
            content = _load_context_file(filename)
            if content:
                try:
                    sections.append(content.format(**template_vars))
                except KeyError:
                    sections.append(content)
        return "\n\n".join(sections)

    def _build_context_block(self, ui_ctx: UIContext | None) -> str:
        """Build the dynamic song state block appended to the system prompt."""
        parts = []
        song_desc = self.cmd.seq.describe()
        if song_desc.strip():
            parts.append("CURRENT SONG STATE:\n" + song_desc)
        if ui_ctx:
            ui_lines = []
            if ui_ctx.selectedPattern:
                ui_lines.append(f"User is viewing pattern: {ui_ctx.selectedPattern}")
            if ui_ctx.recentCommands:
                recent = ui_ctx.recentCommands[-10:]
                ui_lines.append("Recent commands:\n  " + "\n  ".join(recent))
            if ui_lines:
                parts.append("UI CONTEXT:\n" + "\n".join(ui_lines))
        if self.cmd.seq.key_root and self.cmd.seq.key_scale:
            snap_str = "on" if self.cmd.seq.snap_enabled else "off"
            parts.append(
                f"Key: {self.cmd.seq.key_root} {self.cmd.seq.key_scale} (snap: {snap_str})"
            )
        return "\n\n".join(parts)

    @staticmethod
    def _refuse_tool(block: ToolUseBlock, refusal_text: str) -> ToolResultBlockParam:
        """Build the error result for a tool that was not offered.

        The model can name any tool, and handle() on the command interface would run it,
        so leaving a command out of the tool list is not enough to keep it from the AI.
        """
        logger.warning("Refused AI tool that was not offered: %s", block.name)
        return {
            "type": "tool_result",
            "tool_use_id": block.id,
            "content": refusal_text,
            "is_error": True,
        }

    def handle(self, req: AIRequest) -> dict:
        """Process a natural language request, execute sequencer commands, return results.

        Returns dict with keys: commands, comments, output.
        Does NOT broadcast state — caller is responsible for that.
        """
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            logger.warning("ANTHROPIC_API_KEY not set")
            raise ValueError("ANTHROPIC_API_KEY not set")

        system = ChatInterface._build_system_prompt()
        context_block = self._build_context_block(req.context)
        if context_block:
            system = system + "\n\n" + context_block

        logger.info("AI request: %s", req.message[:80])
        client = anthropic.Anthropic(api_key=api_key)
        messages: list[MessageParam] = [{"role": "user", "content": req.message}]

        commands: list[str] = []
        comments: list[str] = []
        all_output: list[str] = []

        for round_num in range(10):
            response = client.messages.create(
                model=_AI_MODEL,
                max_tokens=1024,
                system=system,
                tools=self._tools,
                messages=messages,
            )
            logger.debug(
                "AI round %d: stop_reason=%s, %d blocks",
                round_num,
                response.stop_reason,
                len(response.content),
            )

            tool_results: list[ToolResultBlockParam] = []
            for block in response.content:
                if block.type == "text" and block.text.strip():
                    comments.append(block.text.strip())
                elif block.type == "tool_use":
                    if block.name not in self._offered_tool_names:
                        refusal_text = f"  '{block.name}' is not available to the AI"
                        all_output.append(refusal_text)
                        tool_results.append(self._refuse_tool(block, refusal_text))
                        continue
                    cmd_name = block.name.removeprefix("seq_")
                    args = block.input.get("args", "")
                    cmd_line = f"{cmd_name} {args}".strip() if args else cmd_name
                    commands.append(cmd_line)
                    _cont, output = self.cmd.handle(cmd_line)
                    all_output.extend(output)
                    tool_results.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": "\n".join(output) if output else "OK",
                        }
                    )

            if response.stop_reason == "end_turn" or not tool_results:
                break

            messages.append({"role": "assistant", "content": response.content})
            messages.append({"role": "user", "content": tool_results})

        return {"commands": commands, "comments": comments, "output": all_output}


# ── Backward-compat shim for server.py ───────────────────────────────────────


def handle_ai_request(cmd: CommandInterface, req: AIRequest) -> dict:
    """Module-level shim — server.py calls this directly.

    Constructs a ChatInterface on demand and delegates to handle().
    """
    return ChatInterface(cmd).handle(req)


# ── Module-level shims for test backward compatibility ────────────────────────


def build_tool_definitions() -> list[ToolParam]:
    return ChatInterface._build_tool_definitions()


def build_system_prompt() -> str:
    return ChatInterface._build_system_prompt()


def build_ai_context(cmd: CommandInterface, ui_ctx: UIContext | None) -> str:
    return ChatInterface(cmd)._build_context_block(ui_ctx)
