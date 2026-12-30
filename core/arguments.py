"""Conversion of command argument text to checked numbers."""

import math


class InvalidArgumentError(ValueError):
    """A command argument has a value that the command cannot use."""


def parse_whole_number(
    text: str, name: str, minimum: int | None = None, maximum: int | None = None
) -> int:
    """Convert `text` to an int, raising InvalidArgumentError if it is not one or out of range."""
    try:
        number = int(text)
    except ValueError:
        number = None
    if number is None or not _is_within(number, minimum, maximum):
        raise InvalidArgumentError(
            f"{name} must be a whole number{_describe_range(minimum, maximum)}, got {text!r}"
        )
    return number


def parse_decimal(
    text: str, name: str, minimum: float | None = None, maximum: float | None = None
) -> float:
    """Convert `text` to a finite float, raising InvalidArgumentError if it is not in range."""
    try:
        number = float(text)
    except ValueError:
        number = math.nan
    if not math.isfinite(number) or not _is_within(number, minimum, maximum):
        raise InvalidArgumentError(
            f"{name} must be a number{_describe_range(minimum, maximum)}, got {text!r}"
        )
    return number


def _is_within(number: float, minimum: float | None, maximum: float | None) -> bool:
    if minimum is not None and number < minimum:
        return False
    return maximum is None or number <= maximum


def _describe_range(minimum: float | None, maximum: float | None) -> str:
    if minimum is not None and maximum is not None:
        return f" from {minimum} to {maximum}"
    if minimum is not None:
        return f" of at least {minimum}"
    if maximum is not None:
        return f" of at most {maximum}"
    return ""
