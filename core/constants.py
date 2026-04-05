"""Shared constants for the sequencer."""

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

_FLAT_TO_SHARP = {
    "Cb": "B",
    "Db": "C#",
    "Eb": "D#",
    "Fb": "E",
    "Gb": "F#",
    "Ab": "G#",
    "Bb": "A#",
}

DRUM_MAP: dict[str, int] = {
    "kick": 36,
    "snare": 38,
    "clap": 39,
    "hihat": 42,
    "ohh": 46,
    "tom1": 48,
    "tom2": 45,
    "tom3": 43,
    "crash": 49,
    "ride": 51,
    "cowbell": 56,
    "rimshot": 37,
    "hiconga": 62,
    "midconga": 63,
    "loconga": 64,
    "maracas": 70,
    "claves": 75,
}

_GM_DRUM_DEFAULTS: dict[str, int] = dict(DRUM_MAP)
OCTAVE_PRESETS: dict[str, int] = {
    "element": 0,   # MIDI 60 = C5 (Element, current default)
    "yamaha": -1,   # MIDI 60 = C4 (Yamaha, Roland, Logic)
    "ableton": -2,  # MIDI 60 = C3 (Ableton, Battery, FL Studio)
}

SCALE_INTERVALS: dict[str, list[int]] = {
    "major": [0, 2, 4, 5, 7, 9, 11],
    "minor": [0, 2, 3, 5, 7, 8, 10],
    "dorian": [0, 2, 3, 5, 7, 9, 10],
    "mixolydian": [0, 2, 4, 5, 7, 9, 10],
    "pentatonic": [0, 2, 4, 7, 9],
    "blues": [0, 3, 5, 6, 7, 10],
    "chromatic": list(range(12)),
}

CATEGORY_ORDER: list[str] = [
    "transport",
    "patterns",
    "editing",
    "generators",
    "cc automation",
    "midi",
    "other",
]
