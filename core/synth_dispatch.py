"""SynthDispatcher — handles @synth_name commands for synth parameter editing."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.engine import Sequencer

logger = logging.getLogger(__name__)

PRESETS_DIR = Path(__file__).parent.parent / "presets"


class SynthDispatcher:
    """Routes @synth_name commands to the appropriate voice class handler.

    Called by CommandInterface.handle() when the command starts with '@'.
    Handles: set, params, reset, preset save/load/list.
    """

    def __init__(self, sequencer: "Sequencer") -> None:
        self._seq = sequencer

    def dispatch(self, synth_name: str, rest: str) -> list[str]:
        """Entry point. synth_name is the part after '@', rest is the remainder."""
        output: list[str] = []
        parts = rest.split()
        if not parts:
            output.append(f"  Usage: @{synth_name} <set|params|reset|preset> <track> ...")
            return output

        sub = parts[0].lower()
        args = parts[1:]

        if sub == "set":
            output.extend(self._set(synth_name, args))
        elif sub == "params":
            output.extend(self._params(synth_name, args))
        elif sub == "reset":
            output.extend(self._reset(synth_name, args))
        elif sub == "preset":
            output.extend(self._preset(synth_name, args))
        else:
            output.append(f"  Unknown @{synth_name} subcommand '{sub}'."
                          f" Use: set, params, reset, preset")
        return output

    # ── Helpers ───────────────────────────────────────────────────────────

    def _resolve(self, synth_name: str, track_name: str) -> tuple | None:
        """Return (track, voice_class, params) or None on error (errors emitted)."""
        from audio.registry import get_voice
        output = []
        track = self._seq.tracks.get(track_name)
        if track is None:
            return None, [f"  Track '{track_name}' not found"]
        voice_cls = get_voice(synth_name)
        if voice_cls is None:
            return None, [f"  Unknown synth '@{synth_name}'"]
        if track.instrument != synth_name:
            return None, [f"  Track '{track_name}' uses '{track.instrument}', not '{synth_name}'"]
        return (track, voice_cls, voice_cls.PARAMS), []

    # ── set ───────────────────────────────────────────────────────────────

    def _set(self, synth_name: str, args: list[str]) -> list[str]:
        """@synth set <track> <param> <value> [<param> <value> ...]"""
        if len(args) < 3 or len(args) % 2 == 0:
            return [f"  Usage: @{synth_name} set <track> <param> <value> [<param> <value> ...]"]
        track_name = args[0]
        result, err = self._resolve(synth_name, track_name)
        if err:
            return err
        track, voice_cls, params = result
        output = []
        pairs = args[1:]
        for i in range(0, len(pairs), 2):
            param_name, raw_val = pairs[i], pairs[i + 1]
            param = params.get(param_name)
            if param is None:
                output.append(f"  Unknown param '{param_name}'."
                               f" Use @{synth_name} params {track_name}")
                continue
            try:
                value = param.validate(raw_val)
                track.patch[param_name] = value
                output.append(f"  ✓ {track_name}.{param_name} → {param.display(value)}")
            except ValueError as e:
                output.append(f"  Error setting '{param_name}': {e}")
        if output:
            self._seq._notify({"type": "ui", "synth_patch": track_name,
                                "patch": dict(track.patch)})
        return output

    # ── params ────────────────────────────────────────────────────────────

    def _params(self, synth_name: str, args: list[str]) -> list[str]:
        """@synth params <track>  — list all params with current values."""
        if not args:
            return [f"  Usage: @{synth_name} params <track>"]
        track_name = args[0]
        result, err = self._resolve(synth_name, track_name)
        if err:
            return err
        track, voice_cls, params = result
        output = [f"  {synth_name} params for track '{track_name}':"]
        for name, param in params.items():
            current = track.patch.get(name, param.default)
            label = param.label or name
            rng = ""
            if param.choices:
                rng = f"[{' | '.join(param.choices)}]"
            elif param.min is not None and param.max is not None:
                rng = f"[{param.min:.4g}–{param.max:.4g}{' ' + param.unit if param.unit else ''}]"
            output.append(f"    {name:16s} {param.display(current):12s} {rng}")
        return output

    # ── reset ─────────────────────────────────────────────────────────────

    def _reset(self, synth_name: str, args: list[str]) -> list[str]:
        """@synth reset <track>  — restore all params to defaults."""
        if not args:
            return [f"  Usage: @{synth_name} reset <track>"]
        track_name = args[0]
        result, err = self._resolve(synth_name, track_name)
        if err:
            return err
        track, voice_cls, params = result
        track.patch = {k: p.default for k, p in params.items()}
        self._seq._notify({"type": "ui", "synth_patch": track_name, "patch": dict(track.patch)})
        return [f"  ✓ '{track_name}' reset to defaults"]

    # ── preset ────────────────────────────────────────────────────────────

    def _preset(self, synth_name: str, args: list[str]) -> list[str]:
        """@synth preset <track> save <name> | load <name> | list"""
        if len(args) < 2:
            return [f"  Usage: @{synth_name} preset <track> save|load|list [<name>]"]
        track_name, sub = args[0], args[1].lower()
        preset_dir = PRESETS_DIR / synth_name
        preset_dir.mkdir(parents=True, exist_ok=True)

        if sub == "list":
            files = sorted(preset_dir.glob("*.json"))
            if not files:
                return [f"  No presets for @{synth_name}"]
            return [f"  @{synth_name} presets: {', '.join(f.stem for f in files)}"]

        if len(args) < 3:
            return [f"  Usage: @{synth_name} preset <track> {sub} <name>"]
        preset_name = args[2]
        preset_path = preset_dir / f"{preset_name}.json"

        if sub == "save":
            result, err = self._resolve(synth_name, track_name)
            if err:
                return err
            track, _, _ = result
            preset_path.write_text(json.dumps(track.patch, indent=2))
            return [f"  ✓ Saved preset '{preset_name}' for @{synth_name}"]

        if sub == "load":
            result, err = self._resolve(synth_name, track_name)
            if err:
                return err
            track, voice_cls, params = result
            if not preset_path.exists():
                return [f"  Preset '{preset_name}' not found"]
            data = json.loads(preset_path.read_text())
            # Validate each value against the param schema
            for k, v in data.items():
                if k in params:
                    try:
                        data[k] = params[k].validate(str(v))
                    except ValueError:
                        pass  # keep raw value if validation fails
            track.patch = data
            self._seq._notify({"type": "ui", "synth_patch": track_name,
                                "patch": dict(track.patch)})
            return [f"  ✓ Loaded preset '{preset_name}' into '{track_name}'"]

        return [f"  Unknown preset subcommand '{sub}'. Use: save, load, list"]
