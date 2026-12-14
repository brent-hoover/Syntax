"""Music theory bridge — wraps pytheory, returns MIDI integers."""

from pytheory import Chord, Key, Tone, TonedScale


def chord_notes(symbol: str, octave: int = 3) -> list[int]:
    """Parse a chord symbol and return its MIDI note numbers.

    >>> chord_notes("Cm7", octave=3)
    [48, 51, 55, 58]
    """
    chord = Chord.from_symbol(symbol, octave=octave)
    return [_tone_midi(tone) for tone in chord.tones]


def scale_notes(root: str, scale_name: str, octave: int = 3) -> list[int]:
    """Return one octave of scale tones as MIDI note numbers (no octave repeat).

    >>> scale_notes("C", "major", octave=4)
    [60, 62, 64, 65, 67, 69, 71]
    """
    ts = TonedScale(tonic=f"{root}{octave}")
    scale = ts[scale_name]
    midi = [_tone_midi(tone) for tone in scale.tones]
    # pytheory includes the octave repeat — trim it
    if len(midi) > 1 and midi[-1] == midi[0] + 12:
        midi = midi[:-1]
    return midi


def identify_notes(midi_notes: list[int]) -> str | None:
    """Identify a chord from MIDI note numbers.

    >>> identify_notes([60, 64, 67])
    'C major'
    """
    if not midi_notes:
        return None
    chord = Chord.from_midi_message(*midi_notes)
    return chord.identify()


def degree_to_midi(degrees: list[int], root: str, scale_name: str, octave: int = 3) -> list[int]:
    """Convert 1-indexed scale degrees to MIDI note numbers.

    >>> degree_to_midi([1, 3, 5], "C", "major", octave=4)
    [60, 64, 67]
    """
    notes = scale_notes(root, scale_name, octave)
    return [notes[(d - 1) % len(notes)] for d in degrees]


def snap_to_scale(note: int, root: str, scale_name: str) -> int:
    """Quantize a MIDI note to the nearest pitch in the given scale."""
    octave = note // 12
    scale_pitches: set[int] = set()
    for oct in range(max(0, octave - 1), min(10, octave + 2)):
        for midi in scale_notes(root, scale_name, oct):
            scale_pitches.add(midi)
    if not scale_pitches:
        return note
    return min(scale_pitches, key=lambda p: abs(p - note))


def available_scales() -> list[str]:
    """Return all scale names supported by pytheory."""
    ts = TonedScale(tonic="C4")
    return list(ts.scales)


def progression_chords(numerals: str, key_str: str, octave: int = 3) -> list[list[int]]:
    """Generate a chord progression from Roman numerals.

    key_str format: "<root><maj|min>" e.g. "Cmaj", "F#min"
    numerals format: "I-IV-V-I" (dash-separated)

    >>> progression_chords("I-IV-V-I", "Cmaj")
    [[48, 52, 55], [53, 57, 60], [55, 59, 62], [48, 52, 55]]
    """
    if key_str.endswith("min"):
        root, mode = key_str[:-3], "minor"
    elif key_str.endswith("maj"):
        root, mode = key_str[:-3], "major"
    else:
        root, mode = key_str, "major"
    key = Key(root, mode)
    numeral_list = [n.strip() for n in numerals.split("-")]
    chords = key.progression(*numeral_list)
    result = []
    for chord in chords:
        midi_notes = [tone.midi for tone in chord.tones]
        # pytheory defaults to octave 4 — shift to requested octave
        if midi_notes:
            offset = (octave - 4) * 12
            midi_notes = [n + offset for n in midi_notes]
        result.append(midi_notes)
    return result


def _tone_midi(tone: Tone) -> int:
    """Return the tone's MIDI number; pytheory returns None only for a tone without an octave."""
    if tone.midi is None:
        raise ValueError(f"Tone {tone} has no octave, so it has no MIDI note number")
    return tone.midi
