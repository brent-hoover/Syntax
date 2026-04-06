"""Music theory bridge — wraps pytheory, returns MIDI integers."""

from pytheory import Chord, TonedScale


def chord_notes(symbol: str, octave: int = 3) -> list[int]:
    """Parse a chord symbol and return its MIDI note numbers.

    >>> chord_notes("Cm7", octave=3)
    [48, 51, 55, 58]
    """
    chord = Chord.from_symbol(symbol, octave=octave)
    return [tone.midi for tone in chord.tones]


def scale_notes(root: str, scale_name: str, octave: int = 3) -> list[int]:
    """Return one octave of scale tones as MIDI note numbers (no octave repeat).

    >>> scale_notes("C", "major", octave=4)
    [60, 62, 64, 65, 67, 69, 71]
    """
    ts = TonedScale(tonic=f"{root}{octave}")
    scale = ts[scale_name]
    midi = [tone.midi for tone in scale.tones]
    # pytheory includes the octave repeat — trim it
    if len(midi) > 1 and midi[-1] == midi[0] + 12:
        midi = midi[:-1]
    return midi
