# Drum Synth / Sampler — Design Spec

## Overview

A drum kit voice for the MIDI Chat Sequencer that combines 808-style analog synthesis with simple sample playback. Each drum sound is produced by a small, swappable synthesis engine. A shared signal chain applies envelope, filter, pan, and volume on top. Multiple independent drum kit instances are supported via separate tracks.

## Architecture

### Modular Engine Design

`DrumVoice` is a standard `Voice` subclass registered as `"drum"`. It delegates per-sound synthesis to small **engine** classes, each implementing a single synthesis algorithm. The voice itself handles the shared signal chain.

```
MIDI note 36 (kick)
  -> DrumVoice.__init__ receives full kit as patch
  -> Reverse-maps MIDI note -> drum name via DRUM_MAP
  -> Instantiates PitchSweepEngine with slot params
  -> Per frame: engine.render() -> attack/decay envelope -> biquad LP filter -> pan -> stereo out
```

### File Layout

```
audio/synths/drum/
    __init__.py          # DrumVoice class + default 808 kit + registration
    engines/
        __init__.py      # DrumEngine base class + engine registry
        pitch_sweep.py   # Bass drum, toms, congas
        tone_noise.py    # Snare drum
        metallic.py      # Hi-hats, cymbal
        noise_burst.py   # Hand clap, maracas
        dual_osc.py      # Cowbell
        ping.py          # Rim shot, claves
        sample.py        # User-loaded .wav files
```

### Engine Base Class

```python
class DrumEngine:
    """Base for a drum synthesis algorithm."""

    def __init__(self, note: int, velocity: int, params: dict):
        """Receives the slot's param dict at note-on time."""

    def render(self, frames: int) -> np.ndarray:
        """Return mono (frames,) float32 raw sound.
        DrumVoice handles envelope, filter, pan, stereo."""

    @property
    def is_done(self) -> bool:
        """True when engine output has gone silent."""
```

Engines produce **mono raw output only**. They are intentionally simple and stateless beyond their own synthesis needs.

### Engine Registry

A dict mapping engine name string to class. Resolved at note-on time from the kit slot's `"engine"` field.

```python
ENGINE_REGISTRY = {
    "pitch_sweep": PitchSweepEngine,
    "tone_noise": ToneNoiseEngine,
    "metallic": MetallicEngine,
    "noise_burst": NoiseBurstEngine,
    "dual_osc": DualOscEngine,
    "ping": PingEngine,
    "sample": SampleEngine,
}
```

### Shared Signal Chain (DrumVoice)

Applied to every engine's output, per frame:

1. **Attack/Decay envelope** — one-shot, no sustain/release. Attack ramps up, decay ramps down to zero.
2. **Biquad low-pass filter** — cutoff + resonance params. Bypassed when cutoff >= 20000.
3. **Pan** — equal-power panning, -1.0 (left) to +1.0 (right).
4. **Volume** — per-slot volume multiplied with velocity amplitude.

The voice sets `self.active = False` when both the engine is done and the decay envelope has completed.

## Data Model

### Kit as Track Patch

The kit is stored in `track.patch` as a nested dict. No changes to the `Track` dataclass.

```python
# track.patch for a drum kit track:
{
    "kick": {
        "engine": "pitch_sweep",
        "file": "",
        "pitch": -12.0,
        "volume": 1.0,
        "pan": 0.0,
        "attack": 0.001,
        "decay": 0.4,
        "cutoff": 20000.0,
        "resonance": 0.0,
        # Engine-specific params:
        "sweep_range": 105.0,   # Hz drop from start to end
        "sweep_time": 0.08,     # seconds
        "click": 0.5,           # transient click amount
    },
    "snare": { ... },
    ...
}
```

### Shared Params (every slot)

| Param | Type | Default | Range | Description |
|-------|------|---------|-------|-------------|
| engine | str | varies | engine registry keys | Synthesis algorithm |
| file | str | "" | path | Sample file (for sample engine) |
| pitch | float | 0.0 | -24..+24 semitones | Pitch offset |
| volume | float | 1.0 | 0.0..1.0 | Slot volume |
| pan | float | 0.0 | -1.0..+1.0 | Stereo pan |
| attack | float | 0.001 | 0.0..1.0 s | Attack time |
| decay | float | 0.3 | 0.01..5.0 s | Decay time |
| cutoff | float | 20000.0 | 20..20000 Hz | LP filter cutoff |
| resonance | float | 0.0 | 0.0..0.99 | LP filter resonance |

### Engine-Specific Params

Each engine may define additional params in its slot dict. These are documented per engine and settable via the `kit` command. The shared signal chain ignores unknown keys — they're passed through to the engine.

### MIDI Note to Slot Mapping

DrumVoice reverse-maps the incoming MIDI note to a drum name using the existing `DRUM_MAP` (e.g., 36 -> "kick", 38 -> "snare"). If no slot exists for that note, the voice produces silence.

### Multiple Instances

Each track with `instrument` set to `"drum"` gets its own independent `patch` (kit). Creating a second drum kit:

```
mktrack perc audio
instrument perc drum       # auto-populates perc.patch with default 808 kit
@perc kit cowbell pitch 3  # edits only the perc track's cowbell
```

## Default 808 Kit

| Sound | Kit Slot Name | MIDI Note | Engine | Key Defaults |
|-------|--------------|-----------|--------|-------------|
| Bass Drum | kick | 36 | pitch_sweep | pitch: -12, decay: 0.4, sweep 150->45 Hz |
| Snare Drum | snare | 38 | tone_noise | decay: 0.2, noise_mix: 0.6, cutoff: 5000 |
| Low Tom | tom3 | 43 | pitch_sweep | pitch: -5, decay: 0.25 |
| Mid Tom | tom2 | 45 | pitch_sweep | pitch: 0, decay: 0.2 |
| Hi Tom | tom1 | 48 | pitch_sweep | pitch: 5, decay: 0.18 |
| Rim Shot | rimshot | 37 | ping | pitch: 12, decay: 0.05 |
| Hand Clap | clap | 39 | noise_burst | decay: 0.15, bursts: 3 |
| Cow Bell | cowbell | 56 | dual_osc | freq1: 560, freq2: 845, decay: 0.3 |
| Cymbal | crash | 49 | metallic | decay: 1.2, band: high |
| Open Hi-Hat | ohh | 46 | metallic | decay: 0.5, band: high |
| Closed Hi-Hat | hihat | 42 | metallic | decay: 0.08, band: high |
| High Conga | hiconga | 62 | pitch_sweep | pitch: 7, decay: 0.12 |
| Mid Conga | midconga | 63 | pitch_sweep | pitch: 2, decay: 0.15 |
| Low Conga | loconga | 64 | pitch_sweep | pitch: -3, decay: 0.2 |
| Maracas | maracas | 70 | noise_burst | decay: 0.03, bursts: 1, highpass |
| Claves | claves | 75 | ping | pitch: 17, decay: 0.03 |

Kit slot names reuse existing DRUM_MAP names where available (kick, snare, clap, hihat, ohh, tom1-3, crash, cowbell, rimshot). New DRUM_MAP entries needed: hiconga (62), midconga (63), loconga (64), maracas (70), claves (75). These use standard GM drum note assignments.

## Synthesis Engine Details

### PitchSweepEngine
Used by: kick, toms, congas.
Sine oscillator with frequency sweep from `start_freq` to `end_freq` over `sweep_time`. Optional transient click (short noise burst at onset). Pitch param offsets the base frequency.

Engine-specific params: `sweep_range` (Hz), `sweep_time` (s), `click` (0.0-1.0).

### ToneNoiseEngine
Used by: snare.
Two components mixed together: a sine/triangle tone oscillator (body) and filtered white noise (snap). `noise_mix` controls the blend.

Engine-specific params: `noise_mix` (0.0-1.0), `tone_freq` (Hz), `noise_cutoff` (Hz).

### MetallicEngine
Used by: open hi-hat, closed hi-hat, cymbal.
Multiple detuned square oscillators ring-modulated together, band-pass filtered. The "metallic" character comes from inharmonic frequency ratios.

Engine-specific params: `num_oscs` (int), `freq_base` (Hz), `freq_spread` (float), `bp_freq` (Hz), `bp_q` (float).

### NoiseBurstEngine
Used by: hand clap, maracas.
One or more short noise bursts with optional pre-delay between them. High-pass filtered for brightness. Clap uses multiple bursts with slight delays; maracas uses a single very short burst.

Engine-specific params: `bursts` (int), `burst_gap` (s), `hp_freq` (Hz).

### DualOscEngine
Used by: cowbell.
Two detuned square wave oscillators at fixed frequencies, mixed and shaped by the decay envelope. Produces the characteristic metallic "ding".

Engine-specific params: `freq1` (Hz), `freq2` (Hz), `mix` (0.0-1.0).

### PingEngine
Used by: rim shot, claves.
Very short sine oscillator burst, optionally mixed with a click transient. Produces sharp percussive "tick" sounds.

Engine-specific params: `click_mix` (0.0-1.0).

### SampleEngine
User-loaded .wav file playback. Reuses the sample loading and caching pattern from the existing `SamplerVoice`. Pitch param shifts playback speed. One-shot only (no looping).

Engine-specific params: inherits `file` from shared params.

## Command Interface

### Kit Commands (via SynthDispatcher)

```
@<track> kit                              # List all sounds in kit
@<track> kit <sound>                      # Show params for one sound
@<track> kit <sound> <param> <value>      # Set a per-sound param
@<track> kit <sound> engine <name>        # Switch synthesis engine
@<track> kit <sound> file <path>          # Load sample (sets engine to "sample")
```

### Synth Mode

Inside `synth <track>` mode, the `@<track>` prefix is dropped:

```
kit kick decay 0.5
kit snare cutoff 4000
kit                                       # list all sounds
```

### Global Track Params

Existing `@<track> set` works for track-level params:

```
@drums set volume 0.8                     # master kit volume
```

DrumVoice defines a small set of PARAMS for track-level controls (master volume at minimum).

### Presets

Kit presets save/load the entire patch (kit) dict. Uses existing preset infrastructure:

```
@drums preset save my808
@drums preset load my808
@drums preset list
```

## Integration Points

### No Track Model Changes
Kit data lives in `track.patch`. The nested dict structure is transparent to serialization — `to_dict()` / `from_dict()` already handle dicts.

### Instrument Assignment
When `instrument <track> drum` is executed, `track.patch` is auto-populated with the default 808 kit if the patch is empty or flat (non-kit).

### Note Firing
No changes to `_fire_notes`. It already passes `dict(track.patch)` to the voice constructor.

### Voice Registration
`register_voice("drum", DrumVoice)` in `audio/registry.py`'s `_register_builtins()`.

### SynthDispatcher
New `kit` subcommand routing in `SynthDispatcher`. When it detects `@<track> kit ...`, it validates the sound name against the kit keys and the param against shared + engine-specific params.

### Save/Load/Autosave
No changes needed. The nested patch dict serializes to JSON naturally.

### Rack View (UI)
Future work. The current rack view shows a flat param list. For drum tracks, it should display the kit sounds with per-sound params. This is a separate task and does not block the audio implementation.

## Extensibility

The design supports future extension in several ways:

- **New engines**: add a file to `engines/`, register in the engine registry. No other changes needed.
- **New shared params**: add to the shared signal chain in DrumVoice and to the default kit template. Existing saved kits that lack the param will get the default.
- **Per-slot effects**: the signal chain in DrumVoice can be extended with additional processing stages (distortion, reverb send, etc.) without touching engines.
- **Kit mapping editor**: a future command could remap which MIDI notes trigger which kit slots, independent of DRUM_MAP.
