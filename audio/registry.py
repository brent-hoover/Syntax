"""Voice registry — maps instrument names to Voice subclasses.

Add new voice types here. The name used here is what the user types
in the `instrument` command (e.g. `instrument bass sine`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from audio.voice import Voice

# Populated at module import. Maps lowercase name → Voice subclass.
VOICE_REGISTRY: dict[str, type[Voice]] = {}


def register_voice(name: str, cls: type[Voice]) -> None:
    """Register a Voice subclass under a user-facing name."""
    VOICE_REGISTRY[name.lower()] = cls


def get_voice(name: str) -> type[Voice] | None:
    """Look up a Voice subclass by name, or None if not found."""
    return VOICE_REGISTRY.get(name.lower())


# ── Built-in registrations ────────────────────────────────────────────────────
# Import here so the registry is populated as soon as audio is imported.


def _register_builtins() -> None:
    from audio.synths.sampler import SamplerVoice
    from audio.synths.sine import SineVoice
    from audio.synths.subtr import SubtractiveVoice

    register_voice("sine", SineVoice)
    register_voice("subtr", SubtractiveVoice)
    register_voice("sampler", SamplerVoice)

    from audio.synths.drum import DrumVoice
    from audio.synths.fm import FMVoice
    from audio.synths.pluck import PluckVoice
    from audio.synths.slicer import SlicerVoice
    from audio.synths.wavetable import WavetableVoice

    register_voice("drum", DrumVoice)
    register_voice("fm", FMVoice)
    register_voice("pluck", PluckVoice)
    register_voice("wave", WavetableVoice)
    register_voice("slicer", SlicerVoice)


_register_builtins()
