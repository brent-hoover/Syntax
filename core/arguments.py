"""Conversion of command argument text to checked numbers."""

import math
import re

# "4", "0-15" or "0-15:2"
_NUMBER_RANGE = re.compile(r"(?P<start>\d+)(?:-(?P<end>\d+)(?::(?P<stride>\d+))?)?")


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


def parse_number_ranges(text: str, name: str, maximum: int) -> list[int]:
    """Expand comma-separated numbers and ranges, such as "0,4" or "0-15:2", in written order.

    `maximum` also stops a mistyped range from filling the memory.
    """
    parts = [part.strip() for part in text.split(",") if part.strip()]
    if not parts:
        raise InvalidArgumentError(f"no {name} in {text!r}")
    return [number for part in parts for number in _expand_range(part, name, maximum)]


def _expand_range(part: str, name: str, maximum: int) -> range:
    match = _NUMBER_RANGE.fullmatch(part)
    if match:
        start = int(match["start"])
        end = int(match["end"] or start)
        stride = int(match["stride"] or 1)
        if end > maximum:
            raise InvalidArgumentError(f"{name} must be at most {maximum}, got {part!r}")
        if stride > 0 and start <= end:
            return range(start, end + 1, stride)
    raise InvalidArgumentError(f"{name} must be like 0,4,8 or 0-15 or 0-15:2, got {part!r}")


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
