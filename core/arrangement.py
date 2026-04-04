"""Arrangement — data model for the arranger view (clips placed on a timeline)."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


@dataclass
class Clip:
    """One pattern placed at a measure/track position in the arrangement."""

    pattern: str
    start: int = 0
    end: int | None = None
    volume: float = 1.0
    pan: float = 0.0
    time_sig: str = "4/4"
    muted: bool = False

    def to_dict(self) -> dict:
        """Serialize to a JSON-safe dict."""
        return {
            "pattern": self.pattern,
            "start": self.start,
            "end": self.end,
            "volume": self.volume,
            "pan": self.pan,
            "time_sig": self.time_sig,
            "muted": self.muted,
        }

    @classmethod
    def from_dict(cls, d: dict) -> Clip:
        """Deserialize from a dict."""
        return cls(
            pattern=d["pattern"],
            start=d.get("start", 0),
            end=d.get("end"),
            volume=d.get("volume", 1.0),
            pan=d.get("pan", 0.0),
            time_sig=d.get("time_sig", "4/4"),
            muted=d.get("muted", False),
        )


@dataclass
class AutomationPoint:
    """A single automation point on a timeline."""

    measure: int
    step: int
    value: float

    def to_dict(self) -> dict:
        """Serialize to a JSON-safe dict."""
        return {
            "measure": self.measure,
            "step": self.step,
            "value": self.value,
        }

    @classmethod
    def from_dict(cls, d: dict) -> AutomationPoint:
        """Deserialize from a dict."""
        return cls(
            measure=d["measure"],
            step=d["step"],
            value=d["value"],
        )


@dataclass
class AutomationTrack:
    """An automation track targeting a specific track + param."""

    name: str
    target_track: str
    target_param: str
    points: list[AutomationPoint] = field(default_factory=list)

    def to_dict(self) -> dict:
        """Serialize to a JSON-safe dict."""
        return {
            "name": self.name,
            "target_track": self.target_track,
            "target_param": self.target_param,
            "points": [p.to_dict() for p in self.points],
        }

    @classmethod
    def from_dict(cls, d: dict) -> AutomationTrack:
        """Deserialize from a dict."""
        return cls(
            name=d["name"],
            target_track=d["target_track"],
            target_param=d["target_param"],
            points=[AutomationPoint.from_dict(p) for p in d.get("points", [])],
        )


@dataclass
class Arrangement:
    """The full arrangement: clips[measure][track] = Clip.

    ``measure`` is a 0-indexed bar number.  All tracks share the same
    ``measure_steps`` width.
    """

    measure_steps: int = 16
    clips: dict[int, dict[str, Clip]] = field(default_factory=dict)
    loop_start: int | None = None
    loop_end: int | None = None

    def set_clip(self, measure: int, track: str, clip: Clip) -> None:
        """Place a clip at the given measure/track position."""
        if measure not in self.clips:
            self.clips[measure] = {}
        self.clips[measure][track] = clip

    def clear_clip(self, measure: int, track: str) -> None:
        """Remove a clip; clean up the measure dict if it becomes empty."""
        measure_dict = self.clips.get(measure)
        if measure_dict is None:
            return
        measure_dict.pop(track, None)
        if not measure_dict:
            del self.clips[measure]

    def to_dict(self) -> dict:
        """Serialize to a JSON-safe dict (measure keys as strings for JSON compat)."""
        return {
            "measure_steps": self.measure_steps,
            "clips": {
                str(measure): {
                    track: clip.to_dict() for track, clip in tracks.items()
                }
                for measure, tracks in self.clips.items()
            },
            "loop_start": self.loop_start,
            "loop_end": self.loop_end,
        }

    @classmethod
    def from_dict(cls, d: dict) -> Arrangement:
        """Deserialize from a dict."""
        clips: dict[int, dict[str, Clip]] = {}
        for measure_str, tracks in d.get("clips", {}).items():
            measure = int(measure_str)
            clips[measure] = {
                track: Clip.from_dict(clip_d) for track, clip_d in tracks.items()
            }
        return cls(
            measure_steps=d.get("measure_steps", 16),
            clips=clips,
            loop_start=d.get("loop_start"),
            loop_end=d.get("loop_end"),
        )
