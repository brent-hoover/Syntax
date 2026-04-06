"""Tests for core.theory — pytheory bridge functions."""

from core.theory import chord_notes, scale_notes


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
