"""Tests for core.theory — pytheory bridge functions."""

import pytest
from pytheory import Tone

from core.arguments import InvalidArgumentError
from core.theory import (
    _tone_midi,
    available_scales,
    chord_notes,
    degree_to_midi,
    identify_notes,
    parse_key_root,
    progression_chords,
    scale_notes,
    snap_to_scale,
)


class TestChordNotes:
    def test_c_major_triad(self):
        notes = chord_notes("C", octave=4)
        # C4=60, E4=64, G4=67
        assert notes == [60, 64, 67]

    def test_c_minor_seventh(self):
        notes = chord_notes("Cm7", octave=3)
        # C3=48, Eb3=51, G3=55, Bb3=58
        assert notes == [48, 51, 55, 58]

    def test_default_octave_is_3(self):
        notes = chord_notes("C")
        assert notes[0] == 48  # C3

    def test_sharp_root(self):
        notes = chord_notes("F#m")
        # F#3=54, A3=57, C#4=61
        assert notes == [54, 57, 61]


class TestScaleNotes:
    def test_c_major(self):
        notes = scale_notes("C", "major", octave=4)
        # C4 D4 E4 F4 G4 A4 B4 (7 notes, no octave repeat)
        assert notes == [60, 62, 64, 65, 67, 69, 71]

    def test_c_minor(self):
        notes = scale_notes("C", "minor", octave=3)
        # C3 D3 Eb3 F3 G3 Ab3 Bb3
        assert notes == [48, 50, 51, 53, 55, 56, 58]

    def test_dorian(self):
        notes = scale_notes("D", "dorian", octave=3)
        # D3 E3 F3 G3 A3 B3 C4
        assert notes == [50, 52, 53, 55, 57, 59, 60]


class TestIdentifyNotes:
    def test_c_major_triad(self):
        result = identify_notes([60, 64, 67])
        assert result is not None
        assert "major" in result.lower() or "C" in result

    def test_unknown_cluster(self):
        result = identify_notes([60, 61, 62])
        assert result is None or isinstance(result, str)

    def test_empty_list(self):
        assert identify_notes([]) is None


class TestDegreeToMidi:
    def test_c_major_1_3_5(self):
        notes = degree_to_midi([1, 3, 5], "C", "major", octave=4)
        assert notes == [60, 64, 67]  # C4, E4, G4

    def test_c_minor_1_3_5(self):
        notes = degree_to_midi([1, 3, 5], "C", "minor", octave=3)
        assert notes == [48, 51, 55]  # C3, Eb3, G3

    def test_single_degree(self):
        notes = degree_to_midi([1], "C", "major", octave=4)
        assert notes == [60]


class TestSnapToScale:
    def test_in_scale_unchanged(self):
        assert snap_to_scale(60, "C", "major") == 60

    def test_snap_sharp_down_or_up(self):
        # C#4 (61) should snap to C4 (60) or D4 (62) in C major
        result = snap_to_scale(61, "C", "major")
        assert result in (60, 62)

    def test_snap_preserves_octave_range(self):
        # G#4 (68) should snap to G4 (67) or A4 (69) in C major
        result = snap_to_scale(68, "C", "major")
        assert result in (67, 69)

    @pytest.mark.parametrize("root", ["C", "F", "F#", "Bb", "B"])
    def test_snap_moves_to_the_nearest_scale_note(self, root):
        pitch_classes = {note % 12 for note in scale_notes(root, "major")}
        for note in range(128):
            snapped = snap_to_scale(note, root, "major")
            nearest = min(abs(n - note) for n in range(128) if n % 12 in pitch_classes)
            assert snapped % 12 in pitch_classes
            assert 0 <= snapped <= 127
            assert abs(snapped - note) == nearest

    def test_snap_prefers_the_lower_of_two_equally_near_notes(self):
        assert snap_to_scale(61, "C", "major") == 60


class TestParseKeyRoot:
    @pytest.mark.parametrize(
        ("text", "root"),
        [
            ("C", "C"),
            ("c", "C"),
            ("f#", "F#"),
            ("Bb", "Bb"),
            ("bb", "Bb"),
            ("F♯", "F#"),
            ("B♭", "Bb"),
        ],
    )
    def test_accepts_note_names(self, text, root):
        assert parse_key_root(text) == root

    @pytest.mark.parametrize("text", ["H", "C4", "Am", "", "C##", "#", "♭"])
    def test_rejects_other_text(self, text):
        with pytest.raises(InvalidArgumentError) as error:
            parse_key_root(text)
        assert str(error.value) == f"key root must be like C, F# or Bb, got {text!r}"


class TestAvailableScales:
    def test_returns_list(self):
        scales = available_scales()
        assert isinstance(scales, list)
        assert len(scales) > 7

    def test_includes_common_scales(self):
        scales = available_scales()
        for name in ("major", "minor", "dorian", "mixolydian"):
            assert name in scales, f"Missing scale: {name}"


class TestProgressionChords:
    def test_I_IV_V_I_major(self):
        chords = progression_chords("I-IV-V-I", "Cmaj")
        assert len(chords) == 4
        assert all(isinstance(c, list) for c in chords)
        assert all(isinstance(n, int) for c in chords for n in c)
        # First and last should be the same (both I)
        assert chords[0] == chords[3]

    def test_minor_key(self):
        chords = progression_chords("i-iv-VII", "Cmin")
        assert len(chords) == 3

    def test_ii_V_I(self):
        chords = progression_chords("ii-V-I", "Cmaj")
        assert len(chords) == 3

    def test_octave_shift(self):
        chords_3 = progression_chords("I", "Cmaj", octave=3)
        chords_4 = progression_chords("I", "Cmaj", octave=4)
        # Octave 3 root should be 12 semitones below octave 4
        assert chords_3[0][0] == chords_4[0][0] - 12


class TestToneMidi:
    def test_tone_with_octave(self):
        assert _tone_midi(Tone.from_string("C4")) == 60

    def test_tone_without_octave_raises(self):
        with pytest.raises(ValueError, match="has no octave"):
            _tone_midi(Tone.from_string("C"))
