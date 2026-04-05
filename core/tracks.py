"""Track — named instrument assignment that patterns route through."""

from __future__ import annotations

from dataclasses import dataclass, field

VALID_OUTPUTS = {"midi", "audio", "both"}


@dataclass
class Track:
    """A named output channel that one or more patterns can be assigned to.

    Attributes:
        name:       Unique track name.
        output:     Routing mode — "midi", "audio", or "both".
        instrument: Voice class name registered in AudioEngine, or None.
        patch:      Current parameter values for the assigned instrument.
        color:      Optional UI hint for the display panel.
    """

    name: str
    output: str = "midi"
    instrument: str | None = None
    patch: dict = field(default_factory=dict)
    color: str | None = None
    muted: bool = False

    def __post_init__(self) -> None:
        if self.output not in VALID_OUTPUTS:
            raise ValueError(f"output must be one of {VALID_OUTPUTS}, got '{self.output}'")

    # ── Routing helpers ───────────────────────────────────────────────────

    @property
    def sends_midi(self) -> bool:
        return self.output in ("midi", "both")

    @property
    def sends_audio(self) -> bool:
        return self.output in ("audio", "both")

    # ── Serialisation ─────────────────────────────────────────────────────

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "output": self.output,
            "instrument": self.instrument,
            "patch": self.patch,
            "color": self.color,
            "muted": self.muted,
        }

    @classmethod
    def from_dict(cls, d: dict) -> Track:
        return cls(
            name=d["name"],
            output=d.get("output", "midi"),
            instrument=d.get("instrument"),
            patch=d.get("patch", {}),
            color=d.get("color"),
            muted=d.get("muted", False),
        )

    def __repr__(self) -> str:
        inst = f", instrument={self.instrument}" if self.instrument else ""
        return f"Track('{self.name}', output={self.output}{inst})"
