"""Fixed grid of samples since note-on, for decisions that must not depend on block sizes."""

from __future__ import annotations

from collections.abc import Iterator

# Equal to the audio engine's block size: a note that starts with a block then sounds
# exactly as it did when these decisions were made once per block.
GRID_SAMPLES = 256


def split_at_grid(position: int, frames: int) -> Iterator[tuple[int, int]]:
    """Yield (start, stop) offsets in a block, cut wherever the grid falls inside it.

    `position` is the number of samples rendered before the block.
    """
    start = 0
    while start < frames:
        stop = min(frames, start + GRID_SAMPLES - (position + start) % GRID_SAMPLES)
        yield start, stop
        start = stop
