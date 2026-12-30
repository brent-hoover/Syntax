"""Tests for core/arguments.py — conversion of command argument text to numbers."""

import pytest

from core.arguments import (
    InvalidArgumentError,
    parse_decimal,
    parse_number_ranges,
    parse_whole_number,
)


class TestParseWholeNumber:
    @pytest.mark.parametrize(("text", "number"), [("0", 0), ("127", 127), ("+5", 5)])
    def test_accepts_numbers_in_range(self, text, number):
        assert parse_whole_number(text, "velocity", 0, 127) == number

    @pytest.mark.parametrize("text", ["-1", "128", "x", "1.5", ""])
    def test_rejects_other_text(self, text):
        with pytest.raises(InvalidArgumentError) as error:
            parse_whole_number(text, "velocity", 0, 127)
        assert str(error.value) == f"velocity must be a whole number from 0 to 127, got {text!r}"

    def test_describes_a_range_with_one_end(self):
        with pytest.raises(InvalidArgumentError, match="of at least 1, got '0'"):
            parse_whole_number("0", "degree", minimum=1)
        with pytest.raises(InvalidArgumentError, match="of at most 5, got '6'"):
            parse_whole_number("6", "degree", maximum=5)

    def test_has_no_limits_by_default(self):
        assert parse_whole_number("-500", "semitones") == -500
        with pytest.raises(InvalidArgumentError, match="must be a whole number, got 'x'"):
            parse_whole_number("x", "semitones")


class TestParseDecimal:
    def test_accepts_numbers_in_range(self):
        assert parse_decimal("120.5", "tempo", 1, 999) == 120.5

    @pytest.mark.parametrize("text", ["0", "-5", "1000", "nan", "inf", "x"])
    def test_rejects_other_text(self, text):
        with pytest.raises(InvalidArgumentError) as error:
            parse_decimal(text, "tempo", 1, 999)
        assert str(error.value) == f"tempo must be a number from 1 to 999, got {text!r}"

    @pytest.mark.parametrize("text", ["nan", "inf", "-inf"])
    def test_rejects_non_finite_numbers_without_limits(self, text):
        with pytest.raises(InvalidArgumentError, match="must be a number, got"):
            parse_decimal(text, "pan")


class TestParseNumberRanges:
    @pytest.mark.parametrize(
        ("text", "numbers"),
        [
            ("4", [4]),
            ("0,4,8", [0, 4, 8]),
            ("0, 4,", [0, 4]),
            ("2-5", [2, 3, 4, 5]),
            ("3-3", [3]),
            ("0-6:2,9", [0, 2, 4, 6, 9]),
        ],
    )
    def test_expands_numbers_and_ranges(self, text, numbers):
        assert parse_number_ranges(text, "steps", 4095) == numbers

    @pytest.mark.parametrize("part", ["x", "-1", "0-", "0-15:0", "0-15:x", "0-15z", "8-4", "1.5"])
    def test_rejects_a_malformed_part(self, part):
        with pytest.raises(InvalidArgumentError, match="steps must be like") as error:
            parse_number_ranges(f"0,{part}", "steps", 4095)
        assert str(error.value).endswith(f"got {part!r}")

    @pytest.mark.parametrize("text", ["", ","])
    def test_rejects_text_without_numbers(self, text):
        with pytest.raises(InvalidArgumentError, match="no steps in"):
            parse_number_ranges(text, "steps", 4095)

    @pytest.mark.parametrize("text", ["4096", "0-1000000000", "0-1000000000,x"])
    def test_rejects_numbers_above_the_maximum(self, text):
        with pytest.raises(InvalidArgumentError, match="steps must be at most 4095, got"):
            parse_number_ranges(text, "steps", 4095)
