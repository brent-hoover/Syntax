"""Parameter descriptor for synth voice parameters."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Union

ParamValue = Union[float, str]


@dataclass
class Param:
    """Descriptor for a single synth parameter.

    Attributes:
        default:  Default value (float for continuous, str for enum).
        min:      Minimum value (continuous params only).
        max:      Maximum value (continuous params only).
        scale:    "lin" or "log" — hint for UI rendering and interpolation.
        unit:     Display unit string (e.g. "Hz", "s", "dB").
        choices:  Valid string values for enum params. If set, min/max ignored.
        label:    Human-readable name. Defaults to the key name.
    """

    default: ParamValue
    min: float | None = None
    max: float | None = None
    scale: str = "lin"
    unit: str = ""
    choices: list[str] | None = None
    label: str = ""

    def validate(self, raw: str) -> ParamValue:
        """Parse and validate a string value from user input."""
        if self.choices is not None:
            v = raw.lower()
            if v not in self.choices:
                raise ValueError(f"must be one of: {', '.join(self.choices)}")
            return v
        try:
            v = float(raw)
        except ValueError:
            raise ValueError(f"expected a number, got '{raw}'")
        if self.min is not None and v < self.min:
            raise ValueError(f"minimum is {self.min}")
        if self.max is not None and v > self.max:
            raise ValueError(f"maximum is {self.max}")
        return v

    def display(self, value: ParamValue) -> str:
        """Format a value for display."""
        if self.choices is not None:
            return str(value)
        if self.unit:
            return f"{value:.4g} {self.unit}"
        return f"{value:.4g}"

    def to_dict(self) -> dict:
        return {
            "default": self.default,
            "min": self.min,
            "max": self.max,
            "scale": self.scale,
            "unit": self.unit,
            "choices": self.choices,
            "label": self.label,
        }
