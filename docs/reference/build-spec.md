# Syntax (py-chat-midi) — Build Specification

Purpose: enough detail for an agent to rebuild this app from scratch with the **same command language, same behaviour, same wire protocol, and same file formats**. Every item below was taken from the code at `develop` @ `b345c66`, except how playback is timed (§8) and how the AudioEngine builds, times and releases voices (§9), which are as of kata `x4nz`. Where `docs/COMMANDS.md` lists a command as planned (🔲), it is **not** in this spec unless the code implements it.

---

## 1. What the product is

- A step sequencer you drive by typing short commands ("chat-style").
- It sends MIDI to a virtual port named **`Chat Sequencer`** so a DAW or plugin host (Element, Reason, Ableton…) can play it.
- It also has a built-in real-time audio engine with 8 synth voices, so tracks can make sound without a DAW.
- A browser UI shows the state. **The UI is read-only.** Every change goes through a command. The few buttons that exist just send commands.
- An AI assistant ("Frank" 🤖) turns plain English into those same commands, using Claude tool-use.
- The target user is a musician and developer who makes hip-hop and IDM and wants to stay in a state of flow.

### Design rules (non-negotiable)

1. Everything can be changed with a command. The mouse is optional.
2. Commands are short. Aim for 3 words or fewer.
3. Commands have a consistent structure: noun-first for content (`new`, `delete`), verb-first for actions (`play`, `save`). Complex areas use subcommands (`macro def`, `history view`, `auto … interp`, `@track set`).
4. The UI is read-only.
5. The UI layout stays still while the music moves under it, like a window.
6. The UI itself (scroll, fold, width, tabs, view) is controlled by commands.
7. Macros are first-class.

---

## 2. Tech stack (keep these)

| Concern | Choice |
|---|---|
| Language | Python ≥ 3.13, managed with `uv` |
| MIDI | `mido` + `python-rtmidi`, virtual output port |
| Web | FastAPI + uvicorn, a WebSocket at `/ws` |
| Audio | `sounddevice` (PortAudio) + `numpy`, `soundfile` for reading samples |
| Music theory | `pytheory`, hidden behind a thin adapter (`core/theory.py`) |
| AI | `anthropic` SDK, tool-use loop |
| Desktop wrapper | `pywebview`, which loads `http://127.0.0.1:8000` |
| Frontend | One `index.html`, `app.js` (Alpine.js), `style.css`. No build step. Dark theme. |
| Lint | ruff (E, F, W, I, UP, B, SIM; line length 100); eslint, stylelint, prettier for `static/` |
| Tests | pytest (currently 418 non-UI tests pass); pytest-playwright for UI |

Entry points:
- `uv run uvicorn server:app --reload` runs the web UI.
- `uv run python sequencer.py [--debug]` runs the CLI. The prompt is `♪ `.
- `python desktop.py` runs the desktop window. It starts uvicorn in a thread and opens a 1024×768 window.

---

## 3. Package layout

```
core/
  constants.py      NOTE_NAMES, DRUM_MAP, _GM_DRUM_DEFAULTS, OCTAVE_PRESETS, SCALE_INTERVALS, CATEGORY_ORDER
  helpers.py        note_name_to_midi, midi_to_note_name, parse_note_list, settings.json I/O, MACROS_DIR
  pattern.py        Pattern + remap_drum_notes
  tracks.py         Track
  arrangement.py    Clip, AutomationPoint, AutomationTrack, Arrangement
  midi_output.py    open_midi_output (virtual port, or existing port fallback), MidiOutput protocol
  engine.py         Sequencer (playback thread, routing, save/load, get_state, describe)
  interface.py      @command registry, Macro, CommandInterface (every command + dispatcher)
  synth_dispatch.py SynthDispatcher (@<track> set|params|reset|preset|kit)
  theory.py         pytheory adapter; takes and returns MIDI ints and strings only
audio/
  params.py         Param descriptor (validate / display)
  voice.py          Voice base class
  engine.py         AudioEngine (sounddevice stream, per-track voice builder threads, voice pool)
  registry.py       VOICE_REGISTRY, register_voice, get_voice
  synths/           sine, subtr, sampler, fm, pluck, wave(table), slicer, drum/ (+ engines/)
presets/<synth>/<name>.json   synth presets (factory set ships for fm, pluck, sine, slicer, wave)
macros/<name>.json            global macros
context/*.md                  AI system prompt pieces (AGENT, PROJECT, BACKGROUND, USER)
settings.json                 persisted user settings (currently only octave_offset)
server.py, ai.py, desktop.py, sequencer.py (shim + CLI entry)
static/index.html, app.js, style.css
```

---

## 4. Data model

### Pattern
- `name`, `steps` (default 16), `channel` (0–15, default 0; **9 = GM drums**).
- `data: dict[step, list[(note, velocity, gate_steps)]]`. A step can hold several notes. `set_step` **appends** and wraps the step with `step % steps`.
- `muted: bool`, `muted_notes: set[int]`.
- `swing: int 0–100` for the whole pattern. `swing_notes: {note: swing%}` overrides it per note.
- `cc_auto: {cc#: {step: value}}`, `cc_interp: {cc#: "linear"|"step"|"exp"}`.
- `track: str | None`, the track this pattern is assigned to.
- JSON: int keys become strings. Step entries are stored as lists.

### Track (dataclass)
- `name`, `output` ∈ {`midi`, `audio`, `both`} (default `midi`; any other value raises ValueError), `instrument` (voice name or None), `patch: dict`, `color`, `muted`.
- `sends_midi` is true when output is `midi` or `both`. `sends_audio` is true when output is `audio` or `both`.
- For the `drum` instrument, `patch` is a **kit**: `{sound_name: {engine, params…}}`.

### Arrangement (song timeline)
- `measure_steps = 16`, `clips: {measure(0-indexed bar): {track_name: Clip}}`, `loop_start`, `loop_end`.
- `Clip(pattern, start=0, end=None, volume=1.0, pan=0.0, time_sig="4/4", muted=False)`.
- `AutomationTrack` and `AutomationPoint` exist as models. No command uses them yet.

### Global sequencer state
`bpm=120`, `steps_per_beat=4` (16th notes), `playing`, `current_step`, `octave_offset` (loaded from settings.json), `key_root`, `key_scale`, `snap_enabled`, `song_mode=False`, `audio` (an AudioEngine that the server injects).

### Constants
- `DRUM_MAP` (mutable, global): kick 36, rimshot 37, snare 38, clap 39, hihat 42, tom3 43, tom2 45, ohh 46, tom1 48, crash 49, ride 51, cowbell 56, hiconga 62, midconga 63, loconga 64, maracas 70, claves 75. `_GM_DRUM_DEFAULTS` is a frozen copy.
- `OCTAVE_PRESETS`: `element` 0 (MIDI 60 = C5, the default), `yamaha` -1 (60 = C4), `ableton` -2 (60 = C3).
- Note names use sharps internally (`C, C#, … B`). Flats are accepted on input (`Db`→`C#`…).
- Formula: `midi = index(pitch) + (octave − octave_offset) * 12`.
- `SCALE_INTERVALS` (used only for the AI prompt): major, minor, dorian, mixolydian, pentatonic, blues, chromatic.
- `CATEGORY_ORDER` (order of sections in help): transport, patterns, editing, generators, cc automation, midi, other. Commands in the `arranger` category do not appear in `help`.

---

## 5. Input syntax (shared by all commands)

**Step specifiers**: `0` · `0,4,8` · `0-15` (inclusive) · `0-15:2` (stride). Parts can be mixed with commas. Every result is wrapped with `% pattern.steps`.

**Bar specifiers** (arranger): same grammar, without wrapping.

**Note specifiers**, split on commas or spaces:
- note name (`C3`, `D#2`, `Bb1`), read using the current octave preset
- a MIDI number (`60`)
- a drum alias (`kick`), looked up in `DRUM_MAP`
- a list like `C3,E3,G3` places a chord (every note on every step)
- If `snap` is on and a key is set, every parsed note is moved to the nearest note in the scale. Only commands that use the shared note parser get snapped: put, vel, remove, clear, replace, transpose filter, mute/solo note, swing note, tap, euclid and arp with explicit notes.

**Theory keyword**: `scale` can replace the notes in `euclid` and `arp`. It needs a key. It expands to one octave of the key's scale at octave 3.

---

## 6. Command dispatcher (`CommandInterface.handle(line) -> (continue: bool, output_lines: list[str])`)

The CLI, the WebSocket, macros, `run` scripts, `history paste`, and the AI all call this same function. It holds a re-entrant lock, because macros call `handle` recursively and the web and AI threads call it at the same time.

Order of resolution:
1. Empty line: return `(True, [])`.
2. **`@` prefix**: `@<track> <rest>` goes to `SynthDispatcher.dispatch(track_lowercased, rest)`. Then state is broadcast. These commands are **not** recorded in history or undo.
3. Split into `cmd` (lowercased) and `args`.
4. **Synth-mode shorthand**: if synth mode is active and `cmd` ∈ {set, params, preset, reset, kit}, the command goes to the dispatcher for the focused track.
5. **Modal re-routing**: if `cmd` ∈ {put, clear, mute, show, hide, set, params, preset, reset, focus, back}, the active view gets the first chance to handle it:
   - `arranger` → `_handle_arranger`
   - `rack` → `_handle_rack`
   - If that handler does not consume the command, it falls through to normal (pattern) behaviour.
6. Take an undo snapshot first, unless the command is a meta command (`undo`, `redo`, `history`).
7. Look up the registered command or alias, then the user's macros, otherwise print `  Unknown command: X. Type 'help' for commands.`
8. Non-meta commands: append `(id, line)` to history, push the snapshot onto the undo stack (maximum 100), and clear the redo stack. This also happens for commands that only printed a usage error.
9. If `cmd` is a pattern command (put, show, clear, euclid, arp, vel, remove, swing, auto, replace, transpose, mute, unmute, solo, fold, unfold, select) and its first argument names an existing pattern, emit `{"type":"ui","select":<pat>}`.
10. Broadcast the full state.
11. Any exception is logged and shown as `  Error: <msg>`. The dispatcher never crashes.
12. A handler that returns `False` (`quit`) stops the CLI loop.

**Output style**: lines start with two spaces. Success lines start with `✓`. Errors are plain text (`  Pattern 'x' not found`). Usage errors start with `Usage: …`. Tests check these strings, so keep them exactly the same.

**Command registry**: each handler uses the decorator `@command(name, category, description, usage="", aliases=[], hint_args=[], hidden=False)`. This one registry feeds: dispatch, aliases, `help`, `explain`, `GET /api/commands` (tab completion and argument hints in the UI), and the AI tool definitions.

---

## 7. Command reference (complete, as implemented)

Unless noted, a missing pattern prints `  Pattern '<n>' not found` and a missing track prints `  Track '<n>' not found`.

### Transport
| Command | Behaviour |
|---|---|
| `play` | Start the playback thread from step 0. Prints `▶ Playing at N BPM`. Does nothing if already playing. |
| `stop` | Stop the thread, then send note-off for every active note plus CC123 on all 16 channels, and release audio voices. Prints `⏹ Stopped`. |
| `bpm <N>` | Set tempo (float). Prints `  BPM → N`. |
| `view pattern\|arranger\|rack` | Switch the active view (mode). Emits `{"type":"mode"}`. |

### Patterns & tracks (category `patterns`)
| Command | Behaviour |
|---|---|
| `new <name> [steps=16] [ch=0]` | Create or overwrite a pattern. Selects it in the UI. |
| `list` | One line per pattern: name, ch, steps, `[MUTED]`/`[active]`, `→ track`. |
| `delete <name>` | Remove a pattern. |
| `mute <pattern\|track> [note]` | Toggle. A track name (that is not also a pattern name) toggles `track.muted`. With a note, toggles that note in `muted_notes`. |
| `unmute [pattern\|track\|all]` | No argument or `all`: clear every mute (patterns, notes, tracks). A pattern name also clears its note mutes. |
| `solo <pattern\|track> [note]` | Mutes everything except the target. Running it again when already soloed un-solos. With a note: mutes every other note in that pattern (toggles the same way). |
| `fork <pattern> [as] <new>` | Deep-copy a pattern under a new name. Refuses if the target name exists. |
| `select <pattern>` (alias `focus`) | UI select. If the argument is a track name, switches to rack view and focuses that track. |
| `mktrack <name> [midi\|audio\|both]` | Create a track (default `midi`). |
| `tracks` | List tracks with output, instrument, and assigned patterns. |
| `assign <pattern> <track>` | Set `pattern.track`. |
| `output <track> <midi\|audio\|both>` | Set routing. |
| `instrument <track> <voice>` | Set the voice. Registers it with the audio engine. For `drum`, fills `patch` with a deep copy of `DEFAULT_808_KIT` if the patch has no kit yet. |
| `instruments` | List voice names with the first line of each class docstring. |
| `synth <track>` | Enter synth mode. Needs an instrument. Mutes every pattern not on this track, starts playback, and emits `ui.synth_focus` with the patch. With no argument, shows the current synth context. |

### Editing
| Command | Behaviour |
|---|---|
| `put <pat> <steps> <notes> [vel=100] [gate=1]` | Append each note to each step. Gate is the length in steps. Missing pattern: `Pattern 'x' not found. Create it with: new x`. In **arranger** view: `put <track> <bars> <pattern>` places clips. In **rack** view it does not mean `set`. |
| `vel <pat> <steps> <note> <velocity>` | Change velocity on existing hits only. Prints `No X hits found… Use 'put' first.` if there are none. |
| `volume <pat> <+/-N \| +/-N%>` (alias `vol`) | Add N to every velocity, or scale by a percentage. Clamped to 1–127. |
| `remove <pat> <steps> <note>` | Remove one note from the given steps. |
| `clear <pat> [steps] [note]` | No steps: clear the whole pattern. Steps only: empty those steps. Steps and note: remove that note from those steps. In **arranger** view: `clear <track> <bars\|all>`. |
| `replace <pat> <old> <new>` | Swap a note everywhere in the pattern. |
| `transpose <pat> [note] <+/-N>` (alias `tp`) | Shift all notes, or only the given note, by semitones. Clamped to 0–127. |
| `show <pat>` | ASCII grid in the log: rows are notes (highest first), `■`/`·` cells, a step index row, and CC lanes. In **arranger** and **rack** views, `show`/`hide` emit UI visibility events instead. |

### Generators
| Command | Behaviour |
|---|---|
| `euclid <pat> <hits> [notes\|scale=C3] [vel=100]` | **Clears the pattern first**, then places Bjorklund-distributed hits. Prints `Euclidean(h,n) → steps [...]`. |
| `arp <pat> <notes\|scale> <up\|down\|updown\|random>` | **Clears the pattern first**, then fills every step by cycling through the note sequence at vel 100. `updown` = notes followed by reversed(notes[1:-1]). |
| `chord <pat> [steps] <symbol>` | pytheory chord at octave 3, added to the given steps, or to all steps if none are given. The second argument counts as steps if it contains a digit. |
| `degree <pat> <steps> <1,3,5>` | Needs a key. Scale degrees start at 1 and wrap. They are assigned round-robin across the steps. |
| `progression <pat> <I-IV-V-I> <Cmaj\|Amin>` | **Clears the pattern first**, then splits the steps evenly between the chords (the first chords get the leftover steps). Octave 3. |
| `swing <pat> <0-100> [note]` | Swing for the pattern, or for one note (0 removes the per-note override). Must be an integer. |

### Theory / global (category `other`)
| Command | Behaviour |
|---|---|
| `key <root> <scale>` / `key off` / `key` | Set, clear, or show the global key. The scale must be in pytheory's list. |
| `snap on\|off` / `snap` | Snap `put` notes to the scale. Turning it on needs a key. |
| `identify <pat>` | Collect the unique notes in the pattern, then name the chord with pytheory. |

### CC automation
`auto <pat> cc<N> <step:val …>` adds keyframes (merged with existing ones; steps wrap; the default interpolation is linear). Subcommands:
- `auto <pat> cc<N> interp linear|step|exp`
- `auto <pat> cc<N> clear`
- `auto <pat> list`

During playback, every CC lane on a pattern sends a CC on **every step**. The value is interpolated between keyframes and wraps around the end of the pattern. `exp` uses t².

### MIDI utilities
| Command | Behaviour |
|---|---|
| `cc <ch> <cc#> <val>` | Send CC now. |
| `pc <ch> <program>` | Send program change. |
| `panic` | All notes off (same as the cleanup in `stop`). |
| `ports` | List mido output ports. |
| `tap <note> [vel=100] [track]` | Play one note now. Target track, in priority order: the argument, then the synth-mode track, then the rack-focused track, then auto-detect (a drum track whose kit has this sound, else any audio track). MIDI note-off is sent after 0.3 s, on channel `track.patch["channel"]` or 0. Emits `midi_out` with `pattern:"tap"`. |
| `octave <element\|yamaha\|ableton>` / `octave` | Set the naming convention and save it to `settings.json`. |
| `drums` | List drum aliases sorted by note. |
| `drummap <name> <note>` / `drummap <name>` / `drummap reset` | Remap an alias. Also rewrites existing hits, `muted_notes`, and `swing_notes` in every ch-9 pattern and every pattern on a drum-instrument track. Hits on a note another alias uses stay put. `reset` restores the GM defaults and moves hits back. |

### Macros
`macro def <name> cmd1; cmd2; …` · `macro import <name> <file.txt>` · `macro list` · `macro show <name>` · `macro delete <name>` · `macro global <name>` · `macro local <name>` · `macro edit <name>`
- Parameters use `${param}` placeholders, found automatically. To run: `<name> param=value …`. Missing parameters print the usage.
- A macro name cannot be a built-in command name.
- Scope: `project` macros are saved in the session file. `global` macros are saved to `macros/<name>.json` and loaded at startup.
- `macro edit` opens the UI macro editor through `ui.macro_edit`. The editor saves with the WS message `macro_save`.
- Imported files skip blank lines and lines starting with `#`.

### History & undo
- `undo` / `redo` restore a snapshot of **bpm, octave_offset, patterns, tracks**. Arrangement, key, and snap are *not* restored.
- `history view [id|a-b]`, `history delete <id|a-b>`, `history copy <id|a-b>` (to an internal clipboard), `history paste` (re-runs the clipboard).

### Session & scripts
| Command | Behaviour |
|---|---|
| `save [file=session.json]` | Write the session JSON (§10) and add `macros` (project scope). |
| `load <file.json>` | Must end in `.json`, otherwise prints `Did you mean: run …`. Replaces state, loads macros, re-syncs audio instruments. The server also clears the UI log. |
| `run <file.txt>` | Run each line that is not blank and not a comment. Each one is echoed as `  > line`. |
| `describe` | Compact text summary of the song. This is also the AI's view of the song (§12). |
| `dump` | Full `get_state()` as indented JSON. |
| `reset` | Stop, clear patterns, tracks, history, undo, clipboard, modes, and project macros. Global macros are kept. |
| `quit` | Close the port and end the CLI. |

### UI control (category `other`; these mostly just emit UI events)
`up`, `down` (`dn`), `fold <pat>`, `unfold <pat>`, `tab [command|ai]` (`t`; with no argument it toggles), `width compact|normal|wide|full` (`w`; 960px / 1200px / 1600px / none), `midi` (toggle the MIDI monitor), `cls` (clear the log), `help` (`?`; prints the categorised list and toggles the cheatsheet), `explain <cmd>` (detailed help from `_COMMAND_DETAILS`; shown full-screen and paginated in the UI), `back` (rack view: from a kit sound up to the track, then to no focus).

### Arranger (only in arranger view; otherwise prints `'X' is an Arranger mode command. Type 'view arranger' first.`)
- `put <track> <bars> <pattern>`: place a Clip in each bar.
- `clear <track> <bars|all>`
- `mute <track> <bars>`: toggles mute on those clips. `mute <track>` with no bars falls through to a track mute.
- `clip <track> <bar> vol|pan|start|end|sig <value>`: vol is clamped to 0–2, pan to -1..1.
- `loop <start> <end>`, `goto <bar>`, `focus <bar>`, `show`/`hide <track>`.

### Rack view
- `focus <track>`, or `focus <sound>` when the focused track is a drum kit (drills into that sound).
- With a track focused: `set`, `params`, `preset`, `reset`, `kit` route to `@<track>`. With a sound focused, `set p v` becomes `kit <sound> p v`.
- `back`, `show`/`hide`.

### Synth commands (`@<track> …`)
The synth type comes from `track.instrument`.
- `@t set <param> <value> [<param> <value> …]`: validated against the voice's `PARAMS` (range or choices). Semantic shortcuts (§9) are tried first. Emits `ui.synth_patch`.
- `@t params`: table of name, current value, and `[min–max unit]` or `[a | b]`, then the semantic "Shortcuts".
- `@t reset`: set every param back to its default.
- `@t preset save|load|list [name]`: files in `presets/<instrument>/<name>.json`. On load, each value is validated where possible.
- `@t kit`, `@t kit <sound>`, `@t kit <sound> <param> <value> …`: drum kits only. `engine` must be one of the kit engines. Setting `file` also sets `engine=sample`. Other values are stored as floats where possible, otherwise as strings.

---

## 8. Playback engine (`Sequencer`)

- A daemon thread loops once per step. Step time = `60 / (bpm × steps_per_beat)`. Each step is due one step time after the previous one was due, not after it ran, so late wake-ups do not slow the tempo. A tempo change applies from the step being played. If the thread falls a whole step behind, the beat resumes from the current time instead of playing the missed steps at once.
- Each step:
  1. Send note-offs for any MIDI or audio notes whose off-time has passed. These lists are protected by `_notes_lock`.
  2. Fire the step: **pattern (loop) mode** by default, or **song mode** if `song_mode` is set.
  3. Emit `{"type":"playhead","step":n}`. The step counter is global and never resets during playback. Each pattern uses `current_step % pat.steps`, so patterns of different lengths drift against each other (polymeter).
- **Pattern mode**: for each pattern that is not muted, send its CC lanes, then its notes. On **odd** global steps, notes with swing > 0 are due `step_duration × swing/100 × 0.5` after the step, using `threading.Timer`. Notes are grouped by swing value.
- **Song mode**: `measure = step // measure_steps`. For each clip in that measure (skipping muted clips and muted patterns), play pattern step `clip.start + step_in_measure` up to `clip.end`. Playback stops after the last measure that has clips. **No command turns song mode on.** It only comes from loaded files or `POST /api/session`.
- **Routing (`_fire_notes`)**: a muted track plays nothing. A pattern with no track sends MIDI only. MIDI sends note_on on `pat.channel`, with off-time = `due time + step_duration × gate × 0.9`. Audio calls `audio.note_on(note, vel, track.name, patch=copy(track.patch), due_time=due time)` with the same off-time. The audio note-off is due at the step that sends it. `stop` and `panic` call `audio.cancel_scheduled_notes()` and send audio note-offs without a due time, which take effect at once. When a song ends by itself, the last audio note-offs are due at its end. MIDI is sent immediately, so on a track with output `both` the audio is heard later than the MIDI is sent. Notes in `muted_notes` are skipped. Emits `midi_out` with the notes fired.
- **Port**: opens a virtual output `Chat Sequencer`. If that fails, it connects to an existing port whose name contains that text. If none exists, it prints the available ports plus a loopMIDI hint for Windows, and exits.
- Listener system: `add_listener(cb)` / `_notify(event)`. The server bridges these callbacks to async WebSocket broadcasts.

---

## 9. Audio engine & voices

**AudioEngine**: 48 kHz, block size 256, stereo float32, maximum 32 voices. When full, it steals the oldest voice.
- `note_on` and `note_off` queue a `NoteEvent` for the track's **voice builder thread** (one per track, started by the track's first event). `note_on` also copies the patch, including drum kit slots, and records the track's voice class. When the engine is stopped, events are ignored.
- The builder handles its track's events in order. It creates the voice for a note-on, which may load a sample file, then passes the note, with its voice if it is a note-on, to the PortAudio callback through a `SimpleQueue`. A slow load delays only its own track. If creating a voice fails, the error is logged and that note is dropped.
- **Timing**: the device asks for audio in uneven bursts, so starting notes at the next block makes the beat uneven. Instead, a note with a `due_time` (`time.perf_counter()` clock) starts or is released on the exact sample that is heard `HIT_DELAY_SECONDS` (37 ms) plus the output latency after it. That is about 20 ms later than the average without this. The callback finds the sample from `time_info.outputBufferDacTime`. It measures the output latency, together with the difference between the two clocks, once per stream, at the first callback.
  - Notes due in a later block wait in a list that only the callback uses. A block that contains notes is mixed in parts, split at each note.
  - A note that is ready too late starts at the next block.
  - A note without a `due_time` (such as from `tap`) starts at the next block. So does every note if the device reports no time.
  - `cancel_scheduled_notes()` discards waiting note-ons and applies waiting note-offs at once. Notes without a `due_time` are not affected. Stopping the engine discards all waiting notes.
- A note-off releases **all voices with that note number on that track**. Other tracks are not affected.
- The callback mixes voices and drops finished ones (`is_done`), then applies **`tanh` soft-limiting**.
- The callback and `Voice.render()` must never block: no I/O, no locks, no allocations beyond pre-allocated buffers.
- `register(track_name, voice_cls)` maps a track to the class that will create its voices. `Sequencer.sync_audio()` re-registers every track after startup or load.

**Voice contract**: one instance per sounding note, created as `Voice(note, velocity, patch)`. Defaults from `PARAMS` are merged with the patch snapshot, so a parameter change affects the *next* note, not the one already sounding. `render(frames) -> (frames, 2) float32`. `release()` and `is_done`. Optional: `SEMANTIC_PARAMS` with `apply_semantic(name, raw, patch) -> (description, changed)`.

**Param**: `default, min, max, scale (lin|log), unit, choices, label`. `validate(raw)` lowercases choices and checks numeric bounds. Its error text is `must be one of: …`, `expected a number, got 'x'`, `minimum is …`, or `maximum is …`. `display()` uses `.4g` plus the unit.

**Registered voices (names typed in `instrument`)**:

| Name | Class | PARAMS (default) | Semantic shortcuts |
|---|---|---|---|
| `sine` | Sine wave + linear ADSR | attack .01s, decay .05s, sustain .8, release .15s, volume 1 | — |
| `subtr` | Oscillator → biquad LP → dual ADSR | wave saw [saw/square/tri/sine], detune 0 (±100 cents), cutoff 2000 Hz (20–20k log), resonance .3 (0–.99), env_amt .5, attack .01, decay .1, sustain .7, release .2, f_attack .05, f_decay .3, f_sustain .2, volume .8 | — |
| `sampler` | Plays a sample file, pitched from C4 = 60 | file "", pitch 0 (±24 st), start 0, end 1, loop off [off/on], attack .005, release .1, volume 1 | — |
| `fm` | 2-op FM | ratio 1 (.1–16), mod_index 2 (0–15), feedback 0, mod_attack .001, mod_decay .3, mod_sustain .3, mod_release .1, attack .01, decay .3, sustain .6, release .3, volume .7 | character [harmonic, octave, fifth, third, bell, glass, metallic, deep], brightness 0–1, shimmer 0–1, body 0–1 |
| `pluck` | Karplus-Strong | damping .2 (0–.95), brightness .7, stretch 1 (.9–1.1), pick_pos .5 (.02–.98), body 0 (0–.3), volume .8 | material [nylon, steel, glass, muted, bell, rubber], size 0–1, pick 0–1 |
| `wave` | Wavetable with position sweep and detune | position 0, sweep 0 (±1), sweep_time 1s, detune 0 (0–50 cents), attack .01, decay .3, sustain .7, release .3, volume .7 | texture [digital, analog, vocal, glassy, warm, harsh], movement 0–1, warmth 0–1 |
| `slicer` | Loop slicer in the style of ReCycle: equal slices, slice i = note `root_note + i` | file "", slices 16 (2–128), root_note 36, pitch 0 (±24), reverse off, attack .002, release .01, volume .8 | speed 0–1 (.5 = normal), chop [4, 8, 16, 32, 64] |
| `drum` | Kit voice. The note is mapped to a sound name through DRUM_MAP. | volume 1. The real params live in each sound's kit slot. | — |

Envelope time params (attack, decay, release, sweep_time, and similar) use `log` scale, except on `sampler` and `slicer`, where they are `lin`. Copy the exact `PARAMS` tables from each `audio/synths/*.py`.

**Drum kit**: each slot has `engine, file, pitch, volume, pan, attack, decay, cutoff, resonance` plus params specific to its engine. The engines are `pitch_sweep` (sweep_range, sweep_time, click), `tone_noise` (noise_mix, tone_freq, noise_cutoff), `metallic` (num_oscs, freq_base, freq_spread, bp_freq, bp_q), `noise_burst` (bursts, burst_gap, hp_freq), `dual_osc` (freq1, freq2, mix), `ping` (click_mix), and `sample` (file).

`DEFAULT_808_KIT` has slots for: kick, tom1, tom2, tom3, loconga, midconga, hiconga (all pitch_sweep), snare (tone_noise), hihat, ohh, crash (metallic), clap, maracas (noise_burst), cowbell (dual_osc), rimshot, claves (ping). **`ride` has no slot.** Copy the exact default values from `audio/synths/drum/__init__.py`.

Factory presets: fm {bass, bell, brass, epiano, glass, metallic, organ}, pluck {bellstring, guitar, harp, marimba, muted, sitar}, sine {warm}, slicer {default}, wave {digital_lead, evolving_pad, glassy, harsh_stab, sweep_bass, warm_keys}.

---

## 10. Persistence

**Session file** (`save`/`load`):
```json
{ "bpm", "steps_per_beat", "octave_offset",
  "patterns": {name: Pattern.to_dict}, "tracks": {name: Track.to_dict},
  "drum_map": {name: note}, "arrangement": Arrangement.to_dict, "song_mode",
  "key_root", "key_scale", "snap_enabled",
  "macros": {name: {name, commands, params, description, scope}} }
```
On load:
1. Missing keys get defaults.
2. `DRUM_MAP` is replaced by the file's map.
3. `remap_drum_notes` rewrites ch-9 hits whose GM note differs from the current map.

**Autosave**: the server writes `.autosave.json` at exit and restores it at import. It contains bpm, patterns, tracks, drum_map, project macros, **history + next_id**, arrangement, and song_mode. Key and snap are not saved here.

**`GET /api/session`** (Save button) returns bpm, steps_per_beat, patterns, drum_map, macros, tracks.
**`POST /api/session`** (Load button) also accepts arrangement and song_mode, then syncs audio and broadcasts.

There are three load paths: `Sequencer.load`, `_autoload`, and `POST /api/session`. **They must stay consistent with each other.** Ideally, collapse them into one.

`settings.json` holds `octave_offset`.

---

## 11. Server & wire protocol

**HTTP**: `GET /` serves index.html. `/static/*` serves files (the path also resolves inside a PyInstaller bundle through `_MEIPASS`). `GET /api/commands` returns the registry (name, category, description, usage, aliases, hint_args, hidden). `POST /api/ai`. `GET|POST /api/session`. `GET /api/debug` (arrangement summary).

**Startup**: start the AudioEngine, then `sync_audio()`. Register a sequencer listener that calls `run_coroutine_threadsafe(broadcast(event))`. On shutdown: autosave, stop audio, close MIDI.

**WebSocket `/ws`**:
- On connect, the server sends the full `state`.
- Client → server:
  - `{"type":"command","line":"…"}`: runs `chat.handle` in a thread, broadcasts each output line as `output`, then broadcasts `state`. A `load` also sends `ui.clear_log` first.
  - `{"type":"macro_save","name","commands":[…]}`: saves from the editor. Rejects built-in names. Keeps the existing scope. Broadcasts `ui.macro_saved`.
- Server → client (all broadcast):

| type | payload |
|---|---|
| `state` | bpm, playing, octave_offset, patterns, tracks, drum_map `{note: name}`, arrangement, song_mode, key_root, key_scale, snap_enabled |
| `playhead` | `step` (global counter) |
| `transport` | playing, bpm |
| `output` | text (one log line) |
| `mode` | mode: pattern / arranger / rack |
| `midi_out` | pattern, step, notes[{note, name, vel, gate, ch, swing}], optional cc[{cc, value}] |
| `rack_focus` | track, sound |
| `ui` | exactly one of: `select`, `scroll` (up/down), `toggle` (midi/help), `fold`, `unfold`, `tab`, `width`, `clear_log`, `explain`+`lines`, `macro_edit`+`commands`+`params`, `macro_saved`, `synth_focus`(+`patch`), `synth_patch`+`patch`, `loop_start`/`loop_end`, `arranger_goto`, `arranger_show/hide`, `rack_show/hide` |

---

## 12. AI assistant (`ai.py`)

- `POST /api/ai` takes `{message, context?: {selectedPattern, playing, bpm, patternNames, recentCommands}}` and returns `{commands[], comments[], output[]}`. The server then broadcasts state. A missing `ANTHROPIC_API_KEY` returns HTTP 500 with the message `ANTHROPIC_API_KEY not set`.
- **Tools are generated from the command registry**: one tool `seq_<name>` per command. The description is the command's description + `Usage:` + `Arguments:`. The schema has one optional string field `args`, holding the command arguments exactly as a user would type them.
- Excluded from the tools: quit, exit, help, ports, midi, fold, unfold, undo, redo, history, reset, and any hidden command. `@` synth commands are not exposed as tools.
- **System prompt** = `context/AGENT.md` + `PROJECT.md` + `BACKGROUND.md` + `USER.md`. `{drum_names}` and `{scale_names}` are filled in with `str.format`. Then a dynamic block is appended:
  - `CURRENT SONG STATE:` + `describe()`
  - `UI CONTEXT:`: the pattern being viewed and the last 10 commands
  - `Key: X scale (snap: on|off)`
- The loop runs up to 10 rounds. Each `tool_use` block runs `handle("<name> <args>")`, and the joined output (or `OK`) is sent back as the tool_result. The loop stops on `end_turn` or when a round has no tool calls. Text blocks are collected as comments. No conversation state is kept between requests.
- The model is currently hard-coded (`claude-sonnet-4-20250514`, max_tokens 1024). Make it configurable when rebuilding.
- The persona and rules live in the context files. Copy them verbatim: Frank, friendly, knows theory and beatmaking, never prints raw commands as text, prefers musical defaults (kick on 1 & 3, snare on 2 & 4, hats on 8ths), does not clear a pattern unless asked.

---

## 13. Web UI (read-only visualisation)

Vertical stack inside `<main>`, with a configurable max width:

1. **Transport bar**: Play/Stop button, Save/Load (through `/api/session`), Start (quick-start panel), `?` (cheatsheet), width preset select, view tabs Pattern/Arranger/Rack (they send `view …`), mode badge, BPM number input (20–300, sends `bpm N`).
2. **Main area**, which depends on `activeView`. The explain overlay hides it.
   - **Pattern view** = `.split-container`:
     - **Detail view** (left): a stack of pattern blocks. Each block has a header (name, `ch=… · N steps`), can be folded, and contains a grid with rows = notes that are used (drum names on ch 9, otherwise note names in the current octave preset) and columns = steps. Cell opacity shows velocity. The playhead column is highlighted and scrolled into view.
     - **Overview** (right sidebar, 260 px): every pattern with step-density bars. The selected pattern is highlighted.
   - **Arranger view**: a timeline of tracks by bars (80 px per bar) showing clips, a loop bracket, and a playhead.
   - **Rack view**: a sidebar listing tracks (clicking sends `focus <name>`), and a parameter panel with knob arcs (normalised by min/max and log scale), an ADSR envelope drawing, and for drum kits a grid of sound slots that drills into a single sound.
3. **Command view**: a collapsible MIDI monitor (scrolling text built from `midi_out`, maximum 200 lines), log tabs (Command Log / AI Chat), a command hint line (built from `hint_args`, it highlights the argument you are typing), and two inputs (left: command, right: AI). There is also a macro editor (textarea) overlay.
4. **Shortcut bar**: Ctrl+Space Play/Stop · Ctrl+` switch tab · Ctrl+1–4 width · Ctrl+P/A/R view · `/` quick start · `?` help.

Behaviour:
- Command input: **Space on an empty input toggles play/stop**. Tab completes command names, aliases, pattern names, and drum names. Up and Down browse history, which is stored in localStorage.
- These are client-side only and kept in localStorage: selected pattern, folded patterns, scroll index, log, AI log, command history, layout width. Musical state is always owned by the server.
- When it receives a state with no selected pattern, the client auto-selects the first pattern. If the selected pattern was deleted, it clears the selection.
- The WebSocket reconnects every 1 s after it closes.

---

## 14. Acceptance checks for the rebuild

1. Running `examples/quickstart.txt` through `run` (or by typing it) produces a drums pattern on ch 9 and a bass pattern on ch 0. `play` sends the MIDI to `Chat Sequencer`.
2. Every command in §7 accepts the syntax shown and produces the same output strings. Port the existing `tests/` suite (`test_sequencer.py`, `test_arranger_commands.py`, `test_theory.py`, `test_audio.py`, `test_drum.py`, voice tests, `test_ai.py`, `test_server.py`) and use it as the oracle.
3. `GET /api/commands` returns the registry, and the AI tool list is generated from that same registry with no hand-maintained copy.
4. `mktrack bass audio` → `instrument bass subtr` → `assign <pat> bass` → `play` makes audible sound. `@bass set cutoff 500` changes the next note.
5. Save → reset → load round-trips patterns, tracks, arrangement, key/snap, and project macros.
6. The UI never changes state except by sending a command.

---

## 15. Known quirks in the current code (decide whether to keep them)

- `song_mode` has no command to turn it on.
- `undo` does not restore arrangement, key, or snap.
- `@` commands are not recorded in history or undo.
- In arranger view, `focus` means "go to bar". In other views it is an alias for `select`.
- `docs/COMMANDS.md` plans to change `show`/`hide` into visibility commands for the pattern view and to add `rename`, `copy`, `order`, `zoom`, and `pin`. None of these are implemented.
- The three session load paths do not match each other exactly. For example, autosave does not save the key.
