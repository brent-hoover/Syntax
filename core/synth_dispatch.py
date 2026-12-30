"""SynthDispatcher — handles @<track> commands for synth parameter editing."""

from __future__ import annotations

import copy
import json
import logging
import math
import re
from pathlib import Path
from typing import TYPE_CHECKING

from audio.synths.drum import DEFAULT_808_KIT, KIT_PARAMS

if TYPE_CHECKING:
    from audio.params import Param
    from core.engine import Sequencer

logger = logging.getLogger(__name__)

PRESETS_DIR = Path(__file__).parent.parent / "presets"

# One filename component: no separators, and no leading dot, which rules out "..".
# 60 characters of up to 4 UTF-8 bytes, plus ".json", stay below the usual 255-byte limit.
_PRESET_NAME = re.compile(r"[\w-][\w.-]{0,59}")


class SynthDispatcher:
    """Routes @<track> commands to the appropriate voice class handler.

    Called by CommandInterface.handle() when the command starts with '@'.
    The prefix is the track name; the synth type is derived from the track's instrument.
    Handles: set, params, reset, preset save/load/list.
    """

    def __init__(self, sequencer: Sequencer) -> None:
        self._seq = sequencer

    def dispatch(self, track_name: str, rest: str) -> list[str]:
        """Entry point. track_name is the part after '@', rest is the remainder."""
        output: list[str] = []
        parts = rest.split()
        if not parts:
            output.append(f"  Usage: @{track_name} <set|params|reset|preset|kit> ...")
            return output

        sub = parts[0].lower()
        args = parts[1:]

        if sub == "set":
            output.extend(self._set(track_name, args))
        elif sub == "params":
            output.extend(self._params(track_name))
        elif sub == "reset":
            output.extend(self._reset(track_name))
        elif sub == "preset":
            output.extend(self._preset(track_name, args))
        elif sub == "kit":
            output.extend(self._kit(track_name, args))
        else:
            output.append(
                f"  Unknown @{track_name} subcommand '{sub}'. Use: set, params, reset, preset, kit"
            )
        return output

    # ── Helpers ───────────────────────────────────────────────────────────

    def _resolve(self, track_name: str) -> tuple[tuple | None, list[str]]:
        """Return (track, voice_class, params) or (None, errors)."""
        from audio.registry import get_voice

        track = self._seq.tracks.get(track_name)
        if track is None:
            return None, [f"  Track '{track_name}' not found"]
        synth_name = track.instrument
        if not synth_name:
            return None, [f"  Track '{track_name}' has no instrument assigned"]
        voice_cls = get_voice(synth_name)
        if voice_cls is None:
            return None, [f"  Unknown synth '{synth_name}' on track '{track_name}'"]
        return (track, voice_cls, voice_cls.PARAMS), []

    # ── set ───────────────────────────────────────────────────────────────

    def _set(self, track_name: str, args: list[str]) -> list[str]:
        """@<track> set <param> <value> [<param> <value> ...]"""
        if len(args) < 2 or len(args) % 2 != 0:
            return [f"  Usage: @{track_name} set <param> <value> [<param> <value> ...]"]
        result, err = self._resolve(track_name)
        if result is None:
            return err
        track, voice_cls, params = result
        # Check for semantic params (e.g. brightness, character)
        semantic = getattr(voice_cls, "SEMANTIC_PARAMS", {})

        output: list[str] = []
        for i in range(0, len(args), 2):
            param_name, raw_val = args[i], args[i + 1]

            # Try semantic param first
            if param_name in semantic:
                try:
                    desc, changed = voice_cls.apply_semantic(param_name, raw_val, track.patch)
                    output.append(f"  ✓ {track_name}.{param_name} → {desc}")
                except ValueError as e:
                    output.append(f"  Error setting '{param_name}': {e}")
                continue

            param = params.get(param_name)
            if param is None:
                output.append(f"  Unknown param '{param_name}'. Use @{track_name} params")
                continue
            try:
                value = param.validate(raw_val)
                track.patch[param_name] = value
                output.append(f"  ✓ {track_name}.{param_name} → {param.display(value)}")
            except ValueError as e:
                output.append(f"  Error setting '{param_name}': {e}")
        if output:
            self._seq._notify({"type": "ui", "synth_patch": track_name, "patch": dict(track.patch)})
        return output

    # ── params ────────────────────────────────────────────────────────────

    def _params(self, track_name: str) -> list[str]:
        """@<track> params  — list all params with current values."""
        result, err = self._resolve(track_name)
        if result is None:
            return err
        track, voice_cls, params = result
        synth_name = track.instrument
        output = [f"  {synth_name} params for track '{track_name}':"]
        for name, param in params.items():
            current = track.patch.get(name, param.default)
            rng = ""
            if param.choices:
                rng = f"[{' | '.join(param.choices)}]"
            elif param.min is not None and param.max is not None:
                rng = f"[{param.min:.4g}–{param.max:.4g}{' ' + param.unit if param.unit else ''}]"
            output.append(f"    {name:16s} {param.display(current):12s} {rng}")

        # Show semantic params if any
        semantic = getattr(voice_cls, "SEMANTIC_PARAMS", {})
        if semantic:
            output.append("  Shortcuts:")
            for sname, sdef in semantic.items():
                choices = sdef.get("choices")
                if choices:
                    rng = f"[{' | '.join(choices)}]"
                else:
                    rng = f"[{sdef.get('min', 0):.4g}–{sdef.get('max', 1):.4g}]"
                output.append(f"    {sname:16s} {'':12s} {rng}  {sdef.get('help', '')}")
        return output

    # ── reset ─────────────────────────────────────────────────────────────

    def _reset(self, track_name: str) -> list[str]:
        """@<track> reset  — restore all params to defaults."""
        result, err = self._resolve(track_name)
        if result is None:
            return err
        track, voice_cls, params = result
        default_patch = {k: p.default for k, p in params.items()}
        if track.instrument == "drum":
            default_patch.update(copy.deepcopy(DEFAULT_808_KIT))
        # Assigned once, complete: the playback thread may read track.patch at any time.
        track.patch = default_patch
        self._seq._notify({"type": "ui", "synth_patch": track_name, "patch": dict(track.patch)})
        return [f"  ✓ '{track_name}' reset to defaults"]

    # ── preset ────────────────────────────────────────────────────────────

    def _preset(self, track_name: str, args: list[str]) -> list[str]:
        """@<track> preset save <name> | load <name> | list"""
        if not args:
            return [f"  Usage: @{track_name} preset save|load|list [<name>]"]
        sub = args[0].lower()

        # Resolve track to get synth name for preset directory
        result, err = self._resolve(track_name)
        if result is None:
            return err
        track, voice_cls, params = result
        synth_name = track.instrument
        preset_dir = PRESETS_DIR / synth_name
        preset_dir.mkdir(parents=True, exist_ok=True)

        if sub == "list":
            files = sorted(preset_dir.glob("*.json"))
            if not files:
                return [f"  No presets for {synth_name}"]
            return [f"  {synth_name} presets: {', '.join(f.stem for f in files)}"]

        if len(args) != 2:
            return [f"  Usage: @{track_name} preset {sub} <name> (one word)"]
        preset_name = args[1]
        preset_path = _preset_path(preset_dir, preset_name)
        if preset_path is None:
            return [
                f"  Invalid preset name '{preset_name}'. "
                "Use up to 60 letters, digits, '_', '-' and '.', not starting with '.'"
            ]

        if sub == "save":
            patch, errors = _validate_preset(synth_name, params, track.patch)
            if errors:
                return _preset_errors(preset_name, "saved", errors)
            preset_path.write_text(json.dumps(patch, indent=2))
            return [f"  ✓ Saved preset '{preset_name}' for {synth_name}"]

        if sub == "load":
            if not preset_path.exists():
                return [f"  Preset '{preset_name}' not found"]
            try:
                data = json.loads(preset_path.read_text())
            except ValueError as e:
                return _preset_errors(preset_name, "loaded", [f"invalid JSON: {e}"])
            if not isinstance(data, dict):
                return _preset_errors(preset_name, "loaded", ["expected a JSON object"])
            patch, errors = _validate_preset(synth_name, params, data)
            if errors:
                return _preset_errors(preset_name, "loaded", errors)
            track.patch = patch
            self._seq._notify({"type": "ui", "synth_patch": track_name, "patch": dict(track.patch)})
            return [f"  ✓ Loaded preset '{preset_name}' into '{track_name}'"]

        return [f"  Unknown preset subcommand '{sub}'. Use: save, load, list"]

    # ── kit ───────────────────────────────────────────────────────────────

    def _kit(self, track_name: str, args: list[str]) -> list[str]:
        """@<track> kit [<sound> [<param> <value>]]"""
        track = self._seq.tracks.get(track_name)
        if track is None:
            return [f"  Track '{track_name}' not found"]
        if track.instrument != "drum":
            return [f"  Track '{track_name}' is not a drum kit (instrument={track.instrument})"]

        kit = track.patch
        if not isinstance(kit, dict) or not kit:
            return [f"  Track '{track_name}' has no kit data"]

        # No args: list all sounds
        if not args:
            output = [f"  Kit for '{track_name}':"]
            for name, slot in sorted(kit.items()):
                if isinstance(slot, dict):
                    engine = slot.get("engine", "?")
                    output.append(f"    {name:12s} engine={engine}")
            return output

        sound_name = args[0].lower()
        if sound_name not in kit or not isinstance(kit[sound_name], dict):
            return [
                f"  Sound '{sound_name}' not found in kit. "
                f"Available: {', '.join(k for k, v in kit.items() if isinstance(v, dict))}"
            ]

        slot = kit[sound_name]

        # One arg: show params for that sound
        if len(args) == 1:
            output = [f"  {sound_name} ({slot.get('engine', '?')}):"]
            for param, value in sorted(slot.items()):
                output.append(f"    {param:16s} {value}")
            return output

        # Two+ args: set param(s)
        if len(args) % 2 == 0:
            return [
                f"  Usage: @{track_name} kit {sound_name} <param> <value> [<param> <value> ...]"
            ]

        output: list[str] = []
        i = 1
        while i < len(args) - 1:
            param_name = args[i]
            raw_val = args[i + 1]

            # Special handling for 'engine'
            if param_name == "engine":
                from audio.synths.drum.engines import ENGINE_REGISTRY

                if raw_val not in ENGINE_REGISTRY:
                    output.append(
                        f"  Unknown engine '{raw_val}'. "
                        f"Available: {', '.join(sorted(ENGINE_REGISTRY.keys()))}"
                    )
                else:
                    slot["engine"] = raw_val
                    output.append(f"  {track_name}.{sound_name}.engine = {raw_val}")
                i += 2
                continue

            # Special handling for 'file'
            if param_name == "file":
                slot["file"] = raw_val
                slot["engine"] = "sample"
                output.append(f"  {track_name}.{sound_name}.file = {raw_val} (engine -> sample)")
                i += 2
                continue

            # Numeric params
            i += 2
            param = KIT_PARAMS.get(param_name)
            if param is None:
                output.append(
                    f"  Unknown param '{param_name}'. Available: {', '.join(sorted(KIT_PARAMS))}"
                )
                continue
            try:
                slot[param_name] = param.validate(raw_val)
                output.append(f"  {track_name}.{sound_name}.{param_name} = {slot[param_name]}")
            except ValueError as e:
                output.append(f"  Error setting '{param_name}': {e}")

        self._seq._notify({"type": "ui", "synth_patch": track_name, "patch": dict(track.patch)})
        return output


def _preset_path(preset_dir: Path, preset_name: str) -> Path | None:
    """Return the file for `preset_name`, or None if it is not inside `preset_dir`."""
    if _PRESET_NAME.fullmatch(preset_name) is None:
        return None
    preset_path = preset_dir / f"{preset_name}.json"
    # A valid name can still be a symlink that leads out of the directory.
    if preset_path.resolve().parent != preset_dir.resolve():
        return None
    return preset_path


def _preset_errors(preset_name: str, action: str, errors: list[str]) -> list[str]:
    """Format why a preset was not `action` ("saved" or "loaded")."""
    return [f"  Preset '{preset_name}' not {action}:", *(f"    {error}" for error in errors)]


def _validate_preset(
    instrument: str, params: dict[str, Param], stored: dict
) -> tuple[dict, list[str]]:
    """Return (patch, errors) for preset values, including drum kit slots."""
    patch, errors = _validate_stored_values(params, stored)
    if instrument != "drum":
        return patch, errors

    for name, slot in stored.items():
        if isinstance(slot, dict):
            patch[name], slot_errors = _validate_stored_values(KIT_PARAMS, slot)
            errors.extend(f"{name}.{error}" for error in slot_errors)
        elif name in DEFAULT_808_KIT:
            errors.append(f"{name}: expected a kit slot, got {slot!r}")
    return patch, errors


def _validate_stored_values(params: dict[str, Param], stored: dict) -> tuple[dict, list[str]]:
    """Return a validated copy of `stored` and one error per invalid value.

    Names without a Param are kept, since voices ignore them, but must not be NaN or
    infinite: the state broadcast would then be invalid JSON for the browser.
    """
    validated = dict(stored)
    errors: list[str] = []
    for name, value in stored.items():
        param = params.get(name)
        if param is None:
            if isinstance(value, float) and not math.isfinite(value):
                errors.append(f"{name}: expected a finite number, got {value}")
            continue
        # bool is an int subclass, so it would otherwise pass as a number.
        if isinstance(value, bool) or not isinstance(value, int | float | str):
            errors.append(f"{name}: expected a number or text, got {value!r}")
            continue
        try:
            validated[name] = param.validate(str(value))
        except ValueError as e:
            errors.append(f"{name}: {e}")
    return validated, errors
