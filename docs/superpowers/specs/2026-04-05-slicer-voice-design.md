# Slicer Voice — ReCycle-Style Loop Sampler

## Goal

Add a loop slicer instrument that loads a WAV file, divides it into equal slices, and maps each slice to a MIDI note — enabling ReCycle-style chop-and-rearrange via the step sequencer.

## Architecture

A new `SlicerVoice` subclass of `Voice`, registered as `"slicer"` in the voice registry. Follows the same pattern as FM, pluck, and wavetable voices: `SYNTH_NAME`, `PARAMS` dict, `SEMANTIC_PARAMS`, `apply_semantic()`, and `render()`. No changes to the audio engine, synth dispatcher, or command interface.

## Sample Loading & Slice Computation

When a file is assigned via `@<track> set file <path>`, the voice class loads and caches the audio data using the same class-level cache pattern as `SamplerVoice` (soundfile library, resampled to engine sample rate, downmixed to mono).

Slice boundaries are computed from the file length and `slices` param:
- For a file with `N` samples and `slices=S`, each slice is `N/S` samples long
- Slice `i` spans samples `i * (N/S)` to `(i+1) * (N/S) - 1`
- Computed at voice instantiation time from the cached audio + patch params

Note mapping: `root_note` param (default 36/C2) sets which MIDI note triggers slice 0. Notes map linearly — note `root_note + i` triggers slice `i`. Notes outside the valid range (below root or above root + slices - 1) produce silence.

## Playback

Each slice plays as a one-shot: trigger it, it plays to the end of that slice and stops. One `SlicerVoice` instance per note-on (standard voice lifecycle).

Pitch shifting uses playback-rate adjustment (same as `SamplerVoice`): the `pitch` param in semitones changes the playhead increment. `pitch=12` = octave up at double speed, `pitch=-12` = octave down at half speed.

Reverse mode (`reverse=on`) negates the playback increment, starting from the end of the slice.

Short attack/release fades prevent clicks at slice boundaries.

## Parameters

### Raw Params

| Param | Default | Range | Description |
|-------|---------|-------|-------------|
| `file` | `""` | string | Path to WAV file |
| `slices` | `16` | 2–128 | Number of equal divisions |
| `root_note` | `36` | 0–127 | MIDI note for slice 0 |
| `pitch` | `0.0` | -24 to +24 semitones | Pitch shift (all slices) |
| `reverse` | `off` | off/on | Play slices backwards |
| `attack` | `0.002` | 0.0–0.1s | Click-prevention fade-in |
| `release` | `0.01` | 0.0–1.0s | Fade-out on note-off or slice end |
| `volume` | `0.8` | 0.0–1.0 | Output level |

### Semantic Params

| Param | Type | Maps to | Description |
|-------|------|---------|-------------|
| `speed` | 0.0–1.0 | `pitch` (-12 to +12) | Playback speed. 0.5 = normal. |
| `chop` | choices: 4, 8, 16, 32, 64 | `slices` | Quick slice count shortcut |

## Command Workflow

```
# Setup
mktrack break audio
instrument break slicer
@break set file samples/my_loop.wav
@break set slices 16

# Program slices in a pattern (notes C2-D#3 = slices 0-15)
new break_chop 16
put break_chop 0 C2       # slice 0
put break_chop 4 D2        # slice 2
put break_chop 8 C2        # slice 0 again
put break_chop 12 E2       # slice 4

# Tweak
@break set pitch -2        # slow it down slightly
@break set reverse on      # play backwards
@break set chop 32         # re-slice into 32 pieces

# View
@break params
```

## File Structure

- `audio/synths/slicer.py` — `SlicerVoice` class (all logic)
- `audio/registry.py` — add `register_voice("slicer", SlicerVoice)`
- `presets/slicer/` — preset directory
- `tests/test_slicer.py` — unit tests
- `examples/demo_song.json` — add slicer track with breakbeat loop

## What Changes

- `audio/registry.py` — one import + one `register_voice` call
- Nothing else. The existing synth dispatcher, command interface, and audio engine handle everything via the standard voice/param/semantic patterns.

## What's Deliberately Out of Scope (v1)

- Per-slice settings (individual pitch/volume per slice)
- Loop mode within a slice
- Filter (LP/HP with envelope)
- Pitch envelope
- Transient detection slicing (equal-division only for now)
- SFZ/other format import (future converter tool)
- The multi-note chromatic sampler (separate future instrument)

## Test Plan

- Renders stereo float32 output
- Produces audio when file is loaded
- Produces silence for notes outside slice range
- Different slices produce different audio
- Pitch param changes playback speed
- Reverse plays backwards
- Release deactivates voice
- Volume scales output
- Registration in voice registry
- Semantic params: speed maps to pitch, chop maps to slices
- All semantic presets valid

## Demo Song Integration

Add a `break` track using the slicer with the 150 BPM breakbeat WAV (`samples/150-bpm-raw-acoustic-breakbeat-loop-punchy-kick-crisp-snare/150-bpm-raw-acoustic-breakbeat-loop-punchy-kick-crisp-snare.wav`), sliced into 16 pieces with a chopped pattern in the arrangement.
