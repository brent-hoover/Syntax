# Syntax — Command Reference

**Design rules:** commands are ≤ 3 words, lowercase, consistent structure. The UI is read-only — everything is driven through the command bar or macros. This file is the single source of truth for command design.

Status: ✅ implemented · 🔲 planned · ⚠️ planned redesign/rename

---

## Syntax Conventions

### Step specifiers
```
0           single step
0,4,8       comma list
0-15        range (inclusive)
0-15:2      range with stride (every other)
```

### Note specifiers
```
C3          note name (octave convention set by `octave` command)
60          MIDI number
kick        drum alias (see `drums`)
C3,E3,G3   chord — places all notes at each step
```

### Mode context
Some commands change meaning depending on the active view (Pattern / Arranger / Rack). The current mode is shown in the transport bar badge. See the [Modal Command Table](#modal-command-table) at the end of this file.

---

## Transport

| Command | Syntax | Description | Status |
|---------|--------|-------------|--------|
| `play` | `play` | Start playback | ✅ |
| `stop` | `stop` | Stop playback | ✅ |
| `bpm` | `bpm <N>` | Set tempo | ✅ |
| `view` | `view pattern\|arranger\|rack` | Switch active view | ✅ |

**Keyboard shortcuts:** `Ctrl+P` pattern · `Ctrl+A` arranger · `Ctrl+R` rack

---

## Pattern Management

| Command | Syntax | Description | Status |
|---------|--------|-------------|--------|
| `new` | `new <name> [steps=16] [channel=0]` | Create pattern | ✅ |
| `delete` | `delete <pattern>` | Remove pattern | ✅ |
| `list` | `list` | List all patterns with status | ✅ |
| `rename` | `rename <old> <new>` | Rename a pattern or track | 🔲 |
| `copy` | `copy <pattern> <new-name>` | Duplicate a pattern | 🔲 |
| `fork` | `fork <pattern> as <new-name>` | Copy pattern and assign to new name (diverge from original) | 🔲 |
| `mute` | `mute <pattern> [note]` | Toggle mute on pattern or individual note | ✅ |
| `unmute` | `unmute [pattern\|all]` | Unmute pattern, note, or all | ✅ |
| `solo` | `solo <pattern> [note]` | Solo pattern or note (toggle) | ✅ |
| `assign` | `assign <pattern> <track>` | Assign pattern to a track | ✅ |
| `describe` | `describe` | Compact song overview | ✅ |
| `dump` | `dump` | Full session state as JSON | ✅ |

---

## Track Management

| Command | Syntax | Description | Status |
|---------|--------|-------------|--------|
| `mktrack` | `mktrack <name> [midi\|audio\|both]` | Create a track | ✅ |
| `tracks` | `tracks` | List all tracks | ✅ |
| `output` | `output <track> <midi\|audio\|both>` | Set track output routing | ✅ |
| `instrument` | `instrument <track> <voice>` | Assign a voice type to a track | ✅ |
| `instruments` | `instruments` | List available voice types | ✅ |
| `order` | `order <track> <N>` | Set display order of a track (1 = top) | 🔲 |

---

## Step Editing

| Command | Syntax | Description | Status | Aliases |
|---------|--------|-------------|--------|---------|
| `put` | `put <pattern> <steps> <notes> [vel=100] [gate=1]` | Place notes at steps | ✅ | |
| `clear` | `clear <pattern> [steps] [note]` | Clear steps, or entire pattern | ✅ | |
| `remove` | `remove <pattern> <steps> <note>` | Remove specific note from steps | ✅ | |
| `replace` | `replace <pattern> <old> <new>` | Swap all instances of a note | ✅ | |
| `transpose` | `transpose <pattern> [note] <+/-N>` | Shift notes by semitones | ✅ | `tp` |
| `vel` | `vel <pattern> <steps> <note> <velocity>` | Change velocity of existing hits | ✅ | |
| `volume` | `volume <pattern> <+/-N or N%>` | Scale all velocities up/down | ✅ | `vol` |
| `swing` | `swing <pattern> <0-100> [note]` | Set swing amount (0 = straight) | ✅ | |
| `show` | `show <pattern\|track>` | Make item visible in the HCW | 🔲 ⚠️ | replaces ASCII log cmd |
| `hide` | `hide <pattern\|track\|all>` | Remove item from HCW display | 🔲 | |

> ⚠️ **Migration:** the existing `show <pattern>` ASCII log-output command is being dropped. The ASCII visualization was a debug aid; `describe` covers the overview use case. `show`/`hide` become the HCW visibility pair. The old implementation in `cmd_show` should be removed.

---

## Generators

| Command | Syntax | Description | Status |
|---------|--------|-------------|--------|
| `euclid` | `euclid <pattern> <hits> [notes=C3] [vel=100]` | Euclidean rhythm distribution | ✅ |
| `arp` | `arp <pattern> <notes> <up\|down\|updown\|random>` | Fill steps with arpeggio | ✅ |

---

## CC Automation

| Command | Syntax | Description | Status |
|---------|--------|-------------|--------|
| `auto` | `auto <pattern> cc<N> <step:val ...>` | Set CC keyframes | ✅ |
| `auto interp` | `auto <pattern> cc<N> interp <linear\|step\|exp>` | Set interpolation mode | ✅ |
| `auto clear` | `auto <pattern> cc<N> clear` | Remove CC lane | ✅ |
| `auto list` | `auto <pattern> list` | Show all CC lanes | ✅ |

---

## Synth Parameters

The `@` prefix addresses a **track** by name. The synth type is derived from the track's assigned instrument.

```
@<track> set <param> <value> [<param> <value> ...]
@<track> params
@<track> reset
@<track> preset save|load|list [<name>]
```

In Rack mode with a track selected, the `@<track>` prefix can be dropped:
```
set <param> <value>
params
preset save|load|list [<name>]
reset
```

### Synth mode (existing, precursor to Rack mode)
| Command | Syntax | Description | Status |
|---------|--------|-------------|--------|
| `synth` | `synth <track>` | Enter synth mode — solos track, starts playback | ✅ |
| `set` | `set <param> <value> ...` | (synth mode) Set one or more params | ✅ |
| `params` | `params` | (synth mode) List all params with ranges | ✅ |
| `preset` | `preset save\|load\|list [<name>]` | (synth mode) Manage presets | ✅ |
| `reset` | `reset` | (synth mode) Restore all params to defaults | ✅ |
| `exit` | `exit` | Exit synth mode | ✅ | `q` |

---

## HCW — Human Context Window

Commands that manipulate what is visible and how it is arranged in the main workspace. Some overlap with existing commands (`fold`/`unfold`); new ones extend the model to all views.

| Command | Syntax | Description | Status | Notes |
|---------|--------|-------------|--------|-------|
| `show` | `show <pattern\|track>` | Make item visible in the HCW | 🔲 | |
| `hide` | `hide <pattern\|track\|all>` | Remove item from HCW display | 🔲 | |
| `select` | `select <pattern>` | Scroll detail view to pattern, highlight it | ✅ | Pattern mode only |
| `focus` | `focus <pattern\|track\|bar>` | Bring item into focus across all modes | 🔲 | Generalizes `select` |
| `pin` | `pin <pattern>` | Keep pinned in view even when focus moves | 🔲 | |
| `fold` | `fold <pattern>` | Collapse pattern block to header only | ✅ | |
| `unfold` | `unfold <pattern>` | Expand collapsed pattern block | ✅ | |
| `zoom` | `zoom +1\|-1\|0` | Step cell size larger/smaller/reset | 🔲 | `[` and `]` as shortcuts |
| `goto` | `goto <bar>` | Jump arranger viewport to bar N | 🔲 | Arranger mode |
| `order` | `order <track> <N>` | Set track display position | 🔲 | |
| `up` | `up` | Scroll detail view up | ✅ | |
| `down` | `down` | Scroll detail view down | ✅ | `dn` |
| `width` | `width <compact\|normal\|wide\|full>` | Set overall layout width | ✅ | `w` |
| `tab` | `tab [command\|ai]` | Switch command/AI log tab | ✅ | `t` |
| `midi` | `midi` | Toggle MIDI monitor | ✅ | |
| `cls` | `cls` | Clear the command log | ✅ | |
| `view` | `view pattern\|arranger\|rack` | Switch active view | ✅ | |

**Keyboard shortcuts (planned):**
```
Ctrl+P      switch to Pattern view
Ctrl+A      switch to Arranger view
Ctrl+R      switch to Rack view
[  ]        zoom out / zoom in
Tab         cycle focus to next item
Shift+Tab   cycle focus to previous item
Space       fold/unfold focused item
Ctrl+F      open focus prompt
```

---

## Arranger

All arranger commands operate in Arranger mode. `put`, `clear`, and `mute` change meaning in this mode (see Modal Command Table).

| Command | Syntax | Description | Status |
|---------|--------|-------------|--------|
| `put` | `put <track> <bars> <pattern>` | Place pattern in arrangement | 🔲 |
| `clear` | `clear <track> <bars>` | Remove clips from bars | 🔲 |
| `mute` | `mute <track> <bars>` | Mute clips in bars | 🔲 |
| `clip` | `clip <track> <bar> <prop> <value>` | Edit clip property (vol, pan, start, end, sig) | 🔲 |
| `loop` | `loop <start-bar> <end-bar>` | Set loop bracket | 🔲 |
| `goto` | `goto <bar>` | Jump viewport to bar | 🔲 |
| `fork` | `fork <pattern> as <name>` | Duplicate pattern for independent editing | 🔲 |

Clip properties for `clip` command: `vol`, `pan`, `start` (step), `end` (step), `sig` (time sig e.g. `4/4`)

---

## Session & File

| Command | Syntax | Description | Status |
|---------|--------|-------------|--------|
| `save` | `save [file.json]` | Save session | ✅ |
| `load` | `load <file.json>` | Load session | ✅ |
| `run` | `run <file.txt>` | Execute a command script file | ✅ |

---

## MIDI Utilities

| Command | Syntax | Description | Status |
|---------|--------|-------------|--------|
| `tap` | `tap <note> [vel=100] [track\|ch]` | Play a single note immediately | ✅ |
| `cc` | `cc <channel> <cc#> <value>` | Send a CC message | ✅ |
| `pc` | `pc <channel> <program>` | Send a program change | ✅ |
| `panic` | `panic` | All notes off on all channels | ✅ |
| `ports` | `ports` | List available MIDI output ports | ✅ |
| `octave` | `octave <element\|yamaha\|ableton>` | Set note naming convention | ✅ |
| `drums` | `drums` | Show drum name → MIDI note mapping | ✅ |
| `drummap` | `drummap <name> <note> \| reset` | Edit drum alias mapping | ✅ |

---

## History, Undo & Macros

| Command | Syntax | Description | Status | Aliases |
|---------|--------|-------------|--------|---------|
| `undo` | `undo` | Undo last command | ✅ | |
| `redo` | `redo` | Redo last undone command | ✅ | |
| `history view` | `history view [id\|range]` | View command history | ✅ | |
| `history delete` | `history delete <id\|range>` | Remove entries | ✅ | |
| `history copy` | `history copy <id\|range>` | Copy commands to clipboard | ✅ | |
| `history paste` | `history paste` | Re-run clipboard commands | ✅ | |
| `macro def` | `macro def <name> cmd1; cmd2; cmd3` | Define a macro | ✅ | |
| `macro import` | `macro import <name> <file.txt>` | Import macro from file | ✅ | |
| `macro list` | `macro list` | List all macros | ✅ | |
| `macro show` | `macro show <name>` | Show macro commands | ✅ | |
| `macro delete` | `macro delete <name>` | Remove a macro | ✅ | |
| `macro global` | `macro global <name>` | Promote macro to global scope | ✅ | |
| `macro local` | `macro local <name>` | Scope macro to project only | ✅ | |
| `macro edit` | `macro edit <name>` | Open macro in editor | ✅ | |

Macro parameters use `${param}` substitution: `macro def drop put ${pat} 0-15:2 kick`

---

## Help

| Command | Syntax | Description | Status | Aliases |
|---------|--------|-------------|--------|---------|
| `help` | `help` | Show all commands | ✅ | `?` |
| `explain` | `explain <command>` | Detailed help for one command | ✅ | |

---

## Modal Command Table

Commands that change meaning based on the active view.

| Command | Pattern mode | Arranger mode | Rack mode |
|---------|-------------|---------------|-----------|
| `put` | Place notes at steps in a pattern | Place a pattern into clip slots at bars | Set param value (= `set`) |
| `clear` | Clear steps in a pattern | Remove clips from bars | Reset param to default |
| `mute` | Toggle mute on a pattern or note | Mute clips in specified bars | — |
| `show` | Make pattern visible in HCW | Make track visible in arranger | Make track visible in rack sidebar |
| `hide` | Remove pattern from HCW | Remove track from arranger view | Remove track from rack sidebar |
| `select` / `focus` | Scroll to & highlight pattern | Scroll to & highlight track/bar | Select track in sidebar |
| `set` | — | — | Set synth param(s) on selected track |
| `params` | — | — | List params for selected track |
| `preset` | — | — | Save/load/list presets for selected track |
| `zoom` | Resize step grid cells | Resize bar columns | — |
| `goto` | — | Jump viewport to bar | — |

---

## Emerging Patterns & Conventions

Patterns in the command set worth maintaining as we add commands:

1. **Noun-first for content, verb-first for actions.** `new`, `delete`, `rename` operate on named objects. `play`, `stop`, `save`, `load` are pure actions.

2. **Optional args always have sensible defaults.** `new bass` (16 steps, ch0). `save` (→ session.json). `euclid bass 5` (→ C3, vel 100).

3. **Subcommands for complex domains.** `auto`, `macro`, `history`, `@<track>` all use a verb-noun or prefix-subcommand pattern rather than spawning many top-level names.

4. **`all` as a wildcard target.** `unmute all`, `hide all`. Extend this to new commands where it makes sense.

5. **Step ranges are universal.** Any command taking `<steps>` accepts single, comma-list, range, and stride. Don't special-case.

6. **Mode-context shorthand.** When a view establishes context (Rack mode = track selected, Synth mode = track + synth), the repeated argument is dropped. `set attack 0.05` not `set bass attack 0.05`.

7. **`@<track>` prefix for synth scope.** Anything targeting audio parameters routes through `@<track>`. This keeps audio editing cleanly separated from pattern/arrangement commands.
