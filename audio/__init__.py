"""Audio package — real-time synthesis and sample playback."""

from audio.engine import BLOCK_SIZE, MAX_VOICES, SAMPLE_RATE, AudioEngine, NoteEvent
from audio.registry import VOICE_REGISTRY, get_voice, register_voice
from audio.voice import Voice

__all__ = [
    "AudioEngine",
    "NoteEvent",
    "Voice",
    "SAMPLE_RATE",
    "BLOCK_SIZE",
    "MAX_VOICES",
    "VOICE_REGISTRY",
    "get_voice",
    "register_voice",
]
