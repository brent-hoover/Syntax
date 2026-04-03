# Python Style Guide

Ruff enforces formatting and lint rules automatically. This doc covers the decisions
ruff cannot enforce — use it to resolve ambiguity between sessions.

## Naming

| Thing | Convention | Example |
|---|---|---|
| Module | `snake_case` | `synth_dispatch.py` |
| Class | `PascalCase` | `SubtractiveVoice` |
| Function / method | `snake_case` | `render_block()` |
| Constant (module-level) | `UPPER_SNAKE` | `SAMPLE_RATE = 48000` |
| Private method | leading `_` | `_build_system_prompt()` |
| Type alias | `PascalCase` | `ParamValue = float \| str` |

Prefer full words over abbreviations. `velocity` not `vel` in code; `vel` is fine
in command strings and user-facing output.

## Docstrings

One-line for anything obvious:
```python
def midi_to_hz(note: int) -> float:
    """Convert MIDI note number to frequency in Hz."""
```

Multi-line only when the *why* or *contract* isn't clear from the signature:
```python
def render(self, frames: int) -> np.ndarray:
    """Render `frames` samples into a (frames, 2) float32 stereo array.

    Must be non-blocking — no I/O, no locks, no Python allocations beyond
    pre-allocated buffers. Called on the PortAudio real-time thread.
    """
```

No docstrings on `__init__` — document the class instead.
No redundant docstrings like `"""Gets the value."""` on a `get_value()` method.

## Type hints

Always on public functions and method signatures. Use built-in generics
(`list[str]`, `dict[str, int]`) not `List`/`Dict` from `typing`.

Use `X | Y` union syntax, not `Union[X, Y]`.

`TYPE_CHECKING` guard for imports only needed for annotations:
```python
from __future__ import annotations
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from audio.voice import Voice
```

## Imports

Order (ruff-enforced, but worth knowing):
1. Standard library
2. Third-party (`numpy`, `mido`, `fastapi`, etc.)
3. Local (`from core.constants import ...`)

Avoid star imports. Avoid `from x import *`.
Lazy imports inside functions are acceptable to avoid circular imports
or to defer heavy loads — use a comment explaining why:
```python
def cmd_instrument(self, args):
    from audio.registry import get_voice  # deferred to avoid circular import
```

## Class structure order

1. Class-level constants / `PARAMS` / `SYNTH_NAME`
2. `__init__`
3. `@classmethod` and `@staticmethod`
4. `@property`
5. Public methods
6. Private methods (`_` prefix)

## Error handling

Raise specific exceptions with messages that include the bad value:
```python
raise ValueError(f"Invalid note name: {name!r}")
```

In command handlers, emit to the user rather than raising:
```python
self._emit(f"  Track '{track_name}' not found")
return
```

Never silence exceptions with bare `except: pass`. Use `except Exception:` with
a `logger.error(..., exc_info=True)` at minimum.

## Comments

Explain *why*, not *what*. The code shows what; comments explain intent:
```python
# Keep phase bounded to avoid float precision drift over long sessions
if self._phase > 2.0 * np.pi:
    self._phase -= 2.0 * np.pi
```

Section dividers in long files use the project's established style:
```python
# ── Section name ──────────────────────────────────────────────────────────
```

## Short functions

If a function needs a comment to explain each block, it should probably be split.
Target: one clear thing per function, fits on one screen without scrolling.

## Dataclasses vs dicts

Use `@dataclass` for structured data with known fields (`Track`, `Pattern`, `Param`).
Use `dict` for open-ended key-value data (patch state, JSON payloads, step data).
