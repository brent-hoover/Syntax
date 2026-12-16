# py-chat-midi — Test Plan (Web UI focus)

Owner: Darryl (QA). Risk input and kata coverage check: Frank.
Status: owner decisions recorded (§10). Date: 2026-12-14.
Line numbers refer to commit `2827285`.

## 1. Purpose

The owner reports the Web UI is "very buggy" and fixes do not converge. Fixes that do not
converge usually mean that no test reproduces the bug before the fix, and no test keeps
it fixed after. The owner says that the bugs were mostly the UI not showing the current
state correctly, so state display (§5.1) comes first. This plan defines:

1. A reliable UI test harness (today it is not reliable; see §3).
2. Which layer tests each risk, so most behavior is tested below the browser.
3. Given/When/Then scenarios for each Web UI risk area.
4. Coverage of every open kata issue (§7).
5. The triage loop for `gq7h` (§8).

Out of scope: audio synthesis quality, the AI translation quality (`/api/ai`), and the
desktop wrapper (`desktop.py`).

## 2. Baseline

From Frank's review (2026-12-13), not re-measured by me:

| Check | Result |
|---|---|
| `pytest` (excluding UI) | 418 passed |
| `tests/test_ui.py` | 10 errors — Chromium not installed (`j7fa`) |
| Coverage | 82% total; `core/engine.py` 59%, `core/interface.py` 74% |

Existing assets:

- `tests/test_ui.py` — 10 Playwright tests (mute, velocity, transport, grid, overview, command input).
- `tests/test_server.py` — HTTP + WebSocket contract tests with FastAPI's test client.
- `TEST_PLAN.md` — 380-line manual checklist, 16 sections. Stays as the exploratory script (§6).
- CI (`.github/workflows/ci.yml`) already has a Playwright job (`playwright install --with-deps chromium`).

## 3. Harness problems — fix before writing new UI tests

Found by reading `tests/conftest.py`, `tests/test_ui.py`, `server.py`, and `core/interface.py`.
Each one makes test results untrustworthy, which feeds the "fixes don't converge" loop.

| # | Problem | Evidence | Effect | Fix | kata |
|---|---|---|---|---|---|
| H1 | One server for the whole UI test session | `server` fixture is `scope="session"` | State leaks between tests: BPM, key, snap, arrangement, drum map, undo history, project macros. `reset` does not help: it keeps BPM, key, snap, arrangement and drum map (`cmd_reset`, `core/interface.py:1908`), and it is mode-routed, so in rack/synth mode it can reset synth parameters instead. `POST /api/session` keeps history, undo stacks and project macros. | A fresh server process per test, each with its own persistence directory. Process reuse is allowed only after a complete function-scoped reset exists (earliest: after `wgq1` gives one complete `from_session`). Per-module reuse is not enough: all UI tests are in one module. | `n6s4` |
| H2 | Tests read and write the developer's real files | `AUTOSAVE_PATH = Path(__file__).parent / ".autosave.json"`; `_autoload()` runs on import; `atexit` autosave. `SETTINGS_FILE` (`settings.json`, tracked in git) is written by commands such as `octave` (`_save_settings`, `core/helpers.py:34`). | Two paths: (a) `tests/test_server.py` imports `server` at collection time, so the pytest process autoloads the developer's session and autosaves test state to it at exit; (b) the UI subprocess does the same. Both can also change `settings.json`, and later servers read it back. | Autosave and settings paths from env vars, set before the first `server` import (e.g. in `conftest.py` at module level) and in the UI subprocess env. They must stay in force through shutdown. Each test starts from a settings file with the same baseline as the tracked one (`octave_offset: -1`); existing transpose tests depend on it. | `y2zm` |
| H3 | Fixed sleeps | `page.wait_for_timeout(500)` after every command | Slow → flaky false failures; fast → hides races. A generic "state arrived" wait is not enough: a command can emit `state` twice (`_notify_state()` at `core/interface.py:2320`, then `server.py:170`), so a stale second message can satisfy the next wait. A log wait can match the local `> line` echo. | (1) Before the first command, wait for the initial `state` message. (2) After each command, wait for that command's own visible result (the DOM change or its output line). If that is not possible, the server sends an ack that carries a client-supplied command id. | `4whe` |
| H4 | Real MIDI port in tests | `_mock_midi_port` is skipped when `server` is used. `tests/test_server.py` imports `server` at collection time, which builds a `Sequencer` and opens a real port before any autouse fixture runs. | Port exhaustion on macOS; fails on Linux CI without ALSA, even at collection. | Fake output port, injected before the first `server` import in the pytest process and in the UI subprocess. | `4ar7` |
| H5 | Alpine.js from CDN, floating major | `alpinejs@3` from jsdelivr in `index.html` | UI tests need network access; an Alpine release can change behavior with no change in the repo. | Vendor a pinned Alpine into `static/` (owner approved). | `z9vm` |
| H6 | Browser state carries over | `log`, `aiLog`, `commandHistory`, `layoutWidth` are kept in `localStorage` | Stale log lines from older sessions look like current output. | New browser context per test (confirm the pytest-playwright default); manual `[FRESH]` already covers it. | `amax` |
| H7 | Real audio device in UI tests | `server.py:134` starts `AudioEngine`, which opens `sounddevice.OutputStream` (`audio/engine.py:133`) | Startup can fail on a headless runner with no audio output. | Disable or fake the audio engine in the test server. Verify startup with no MIDI and no audio hardware. | `fsp3` |

Exit check for this section:
- `tests/test_ui.py` passes 10 times in a row in random order (`pytest-random-order`, `p1nh`).
- The mtimes of `.autosave.json` and `settings.json` in the repo do not change after a full `pytest` run.

## 4. Test layers

The UI is mostly read-only (CLAUDE.md design rule 4): commands go in over the WebSocket,
and `state` messages come back. So most UI bugs are one of three kinds:

1. The server sends the wrong state.
2. The UI renders correct state wrongly.
3. The message flow (order, reconnect, multiple tabs) is wrong.

Test each at the cheapest layer that can see it:

| Layer | Tool | Tests | Speed |
|---|---|---|---|
| L1 Unit | pytest | engine, patterns, commands, session round trip, MIDI messages on a fake port | ms |
| L2 Server contract | pytest + FastAPI `TestClient` (WebSocket) | message types and fields, `/api/session`, broadcast to all clients, concurrency | ms |
| L3 UI render | Playwright, real server, fake MIDI and audio | the DOM matches a known `state`; user flows | s |
| L4 Exploratory | `TEST_PLAN.md`, manual | look and feel, timing, DAW connection | min |

Rule: a UI bug gets an L3 repro. If the root cause is in kind 1, it also gets an L1/L2
test, and the fix lands there.

## 5. Web UI risk areas

"Reproduced" items were seen in Chromium on `develop` at `ec22da2`, with MIDI and audio
faked. "Suspected" items come from reading the code. Each one becomes a bug issue
related to `gq7h` only after a browser repro (§8).

### 5.1 State sync (server → UI) — first priority

Code: `onMessage` in `static/app.js:102`; `Sequencer.get_state` in `core/engine.py:349`.

Rule to test: a new tab, a reload, and a reconnect show the same state as a tab that was
open the whole time. A new connection receives only `get_state`, so state that is sent only
as a one-time event is lost.

Reproduced:
- The selected pattern and the view are lost on reload. A new tab also selects the first pattern (`x9g1`).
- `reset` in rack view sets the server mode to pattern, but the UI stays on rack (`attv`).
- The key is not shown after `key C minor` (`r07p`).

Suspected:
- Rack focus and synth focus are also one-time events, so they are lost in the same way (`x9g1`).
- `snap_enabled` is sent in `state`, but the UI never reads it (`r07p`).
- `drummap reset` restores `DRUM_MAP` but returns before it remaps the notes already in patterns (`core/interface.py:1633`). Existing hits keep the old note. Other paths call `remap_drum_notes`.

Scenarios:
```gherkin
Scenario Outline: A new connection shows the current state      # bpm and mute rows should pass today; the rest fail (x9g1, r07p)
  Given patterns "drums" (selected) and "bass" (not muted), and an instrument track "lead"
  And the pattern view, no synth context, key "C major", BPM 120
  And tab 1 ran "<command>" once and shows <state>
  When <connection>
  Then that tab also shows <state>
  Examples: each state with each connection (tab 1 reloads | tab 2 opens)
    | command       | state                       |
    | select bass   | "bass" selected             |
    | view arranger | the arranger view           |
    | select lead   | the rack view, "lead" focus |
    | synth lead    | synth context "lead"        |
    | key C minor   | key "C minor"               |
    | bpm 140       | BPM 140                     |
    | mute bass     | "bass" muted                |

Scenario Outline: A reconnect shows state that changed while disconnected
  Given the same start state as above, and tab 1 does not show <state>
  When tab 1's WebSocket is closed
  And a second client runs "<command>" once
  And tab 1 reconnects
  Then tab 1 shows <state>
  Examples: the same command and state rows as above

Scenario: Reset returns the UI to the pattern view              # fails today (attv)
  Given pattern "drums" exists, with no synth context
  And I ran "view rack", the rack view is visible, and no track is focused
  When I run "reset"
  Then the pattern view is visible and no patterns are shown
  # With a focused track, "reset" resets synth parameters instead. That is by design.

Scenario: Key and snap are visible                              # fails today (r07p)
  When I run "key C minor" and turn snap on
  Then the UI shows key "C minor" and snap on, outside the log

Scenario: Every state field the server sends is rendered or deliberately ignored
  Given the server sends a state message with every field from get_state
  Then a contract test lists the fields the UI consumes
  And any field that is not consumed is listed as intentionally ignored

Scenario: Deleting the selected pattern selects another one
  Given patterns "drums" and "bass" with "bass" selected
  When I run "delete bass"
  Then "drums" is selected
  And no console error is logged

Scenario: Undo of a key change updates the UI
  Given the key is "C major"
  When I run "key C minor" and then "undo"
  Then the state message reports key "C major"        # fails today (kxcd)
  And the UI shows key "C major"                      # needs r07p

Scenario Outline: Drum names stay correct
  Given drum pattern "drums" with a note on row "kick"
  And "drummap kick 35" was run, so the row shows "kick" for note 35
  When I run "<action>"
  Then the "drums" grid row for note <note> exists and shows "<label>"
  Examples:
    | action                                          | note | label |
    | save; drummap kick 36 (row moves); load file    | 35   | kick  |
    | drummap kick 36                                 | 36   | kick  |
    | drummap reset                                   | 36   | kick  |
```
Expected to fail today: the `drummap reset` row (suspected bug above).

```gherkin
Scenario: Undo keeps drum hits on the current drum map          # fails today (kxcd)
  Given "new drums 16 9" and "put drums 1 kick" were run
  And "put drums 5 snare" and then "drummap kick 40" were run
  When I run "undo"
  # The restored snapshot is older than the drummap change, so the kick must be remapped.
  Then step 5 of "drums" is empty
  And the grid shows the step 1 hit on the row for note 40, labeled "kick"

Scenario Outline: Undo of a synth edit updates the rack view    # fails today (kxcd)
  Given a track "lead" with the "subtr" instrument, and the rack view shows its cutoff
  And I set up <route>, and then changed BPM from 120 to 140
  When I run the edit, and the rack view shows cutoff 500
  And I run "undo"
  Then the rack view shows the cutoff from before the edit
  And BPM is still 140, so "undo" reverted only the synth edit
  Examples: "@lead set cutoff 500" | "set cutoff 500" after "synth lead" | "set cutoff 500" after "select lead"
```
The three routes are separate code paths that return before the undo snapshot
(`_handle_locked`).

### 5.2 Command input and WebSocket lifecycle

Code: `sendCommand` (`app.js:240`), `connect` (`app.js:74`).

Suspected:
- `sendCommand` puts `> line` in the log before `ws.send`. While the socket reconnects, `send` either throws (CONNECTING) or drops the data silently (CLOSED). The log then shows a command that never ran.
- `onerror` is empty, and nothing shows the connection status.

Scenarios:
```gherkin
Scenario: Command sent while disconnected is not silently lost
  Given the UI is connected
  When the server restarts
  And I submit "bpm 150" before the reconnect completes
  Then either the command runs after reconnect
  Or the log shows that it was not sent

Scenario: Reconnect loads state that changed while disconnected
  Given tab 1 shows pattern "drums" with a kick on step 0
  When tab 1's WebSocket is closed
  And a second client runs "put drums 4 kick 100"
  And tab 1 reconnects
  Then tab 1 shows a kick on step 4

Scenario: Bad arguments show usage, not a Python error
  When I run "mute" with no arguments
  Then the log shows the usage line for "mute"
  And the log does not contain "list index out of range"    # fails today (g6c0)
```
The reconnect scenario changes state through another client because the UI keeps its
old patterns while disconnected. An unchanged grid proves nothing.

### 5.3 Multiple tabs

Code: `broadcast` in `server.py:113`. Command output and state go to all clients. The
`> line` echo is local only. `macro_save` has two error paths: the built-in-name
rejection goes only to the sender; the empty-macro error is broadcast to all clients
(`server.py:203`).

```gherkin
Scenario: A second tab sees changes made in the first
  Given two browser tabs are open
  When tab 1 runs "new beat 16 9"
  Then tab 2 shows pattern "beat" without a reload

Scenario: Listener-only events reach every tab
  Given patterns "drums" and "bass" exist and two tabs are open
  And both tabs show "drums" selected and "bass" not selected
  When tab 1 runs "select bass"
  Then "bass" is selected in tab 1 and tab 2

Scenario: Command output appears in every tab
  Given pattern "drums" exists and two tabs are open
  When tab 1 runs "list"
  Then the logs of tab 1 and tab 2 show the "list" output

Scenario Outline: Macro save errors appear in every tab
  Given two tabs are open
  When tab 1 saves <macro>
  Then the logs of tab 1 and tab 2 show the error
  Examples: a macro named "play" (fails today, dyr7) | a macro with no commands
```
The second scenario covers `60qm`: `select` reaches the UI only through the sequencer
listener (`on_sequencer_event`). The first scenario also passes through the direct
`broadcast` after each command, so it cannot detect a broken listener.
The owner decided that other tabs show command output.

### 5.4 Session Save / Load

Code: `saveSession`/`loadSession` (`app.js:602`), `GET`/`POST /api/session` (`server.py:253`).

Suspected (shared with `wgq1`):
- `GET /api/session` leaves out `arrangement`, `song_mode`, key, snap, and octave. `POST` resets the arrangement when the field is missing. So Save → Load through the buttons erases the arrangement.
- `POST` does not touch key, snap, and octave. So a Save → Load into the same session can look correct even when those fields are missing from the file.
- `POST` merges macros (it never clears them) but replaces patterns. Old project macros survive a load.
- A malformed file (valid JSON without `bpm`) gives a 500 error. The UI then shows a JSON parse error, not the cause.
- `get_state` sends `drum_map` inverted (`{note: name}`); `save` writes `{name: note}`. One serializer must define one shape (`wgq1`).
- `POST /api/session` clears and refills `chat.seq.patterns` without any lock, while the playback thread reads patterns (Frank). The command lock alone would not fix it: the playback step (`_run_pattern_step`) does not take that lock.

Reproduced by Frank on `ec22da2`:
- `put drums 1 kick`, `put drums 1 snare`, `undo` leaves both notes (`kxcd`).
- `drummap kick 40`, `drummap snare 36`, then save and load moves the snare hits to note 40 (`wgq1`).
- A failed `load` removes all patterns and adds no undo entry (`wgq1`, `kxcd`).

Round trips — every path must keep every session field (`wgq1`):

| Path | Layer |
|---|---|
| UI Save button → UI Load button | L3 |
| `GET /api/session` → `POST /api/session` | L2 |
| `save` command → `load` command | L1 |
| autosave → autoload (server restart) | L1/L2 |
| undo snapshot → restore | L1 (`kxcd`) |

```gherkin
Scenario: Save then Load through the UI restores the saved session
  Given a session with patterns, tracks, an arrangement, song mode on,
    key "D dorian", snap on, a non-default octave, and project macro "fill"
  And a global macro "build"
  When I click Save
  And I change every one of those values
  And I change the commands of "fill" and add a project macro "extra"
  And I load the downloaded file with Load
  Then every session field equals the value at Save time
  And "fill" has its commands from Save time, and "extra" does not exist
  And "build" is still available as a global macro

Scenario: Undo removes only the last note added to a step       # L1, fails today (kxcd)
  Given an empty drum pattern "drums"
  When I run "put drums 1 kick", "put drums 1 snare", and "undo"
  Then step 1 of "drums" has the kick and not the snare

Scenario: Swapped drum notes survive save and load              # L1, fails today (wgq1)
  Given "drummap kick 40" and "drummap snare 36" were run
  And pattern "drums" (channel 9: "new drums 16 9") has a kick on step 0 (note 40)
    and a snare on step 4 (note 36)
  When I save, run "reset" and "drummap reset", and load the file
  Then step 0 has only note 40, labeled "kick"
  And step 4 has only note 36, labeled "snare"

Scenario: A failed load command changes nothing                 # L1, fails today (wgq1)
  Given a session with pattern "drums"
  When I run "load" on a JSON file that has "bpm" but a pattern without "steps",
    so the load fails after the old patterns are cleared
  Then the log shows an error
  And the session equals the session before the command

Scenario: Loading a file without bpm shows a clear error
  When I load a JSON file that has no "bpm" field
  Then the log names the missing field
  And the current session is unchanged

Scenario: Session upload during a playback step is safe        # L2
  Given playback is running with three patterns that all have a note on step 0
  And the fake port pauses the playback thread on the first note of step 0
  When a session is posted in a background task, with one different pattern,
    a different BPM, different tracks, and a non-empty arrangement
  And the upload has replaced the pattern dictionary, or is waiting on the playback lock
  And the playback thread resumes
  Then both finish within a timeout (no deadlock)
  And the POST returns success
  And the session equals the uploaded one, including BPM, tracks, and arrangement
  And step 0 sent all three old notes
  And later steps play only the new pattern
  And no exception is logged by the playback thread
```
The first scenario changes the values between Save and Load so that a field missing from
the file cannot pass by accident.

### 5.5 Transport, playhead, and MIDI output

Code: `transport` and `playhead` messages; `scrollPlayheadIntoView`; playback loop in
`core/engine.py`.

```gherkin
Scenario: Stop clears the playhead
  Given a 16-step pattern with notes, and playback is running
  And a grid cell shows the playhead
  When I run "stop"
  Then no grid cell has the playhead class

Scenario: Playhead follows the step sent by the server
  Given a fake MIDI port and a 4-step pattern with notes at 120 BPM
  When playback runs for one bar
  Then the UI showed steps 0,1,2,3 in order

Scenario: Playback sends the pattern's notes to the MIDI port   # L1, 4ar7
  Given a fake MIDI port that records messages
  And pattern "bass" on channel 0 with note C3 velocity 100 on step 0
  When the sequencer plays one bar
  Then the port received note_on C3, channel 0, velocity 100
  And a matching note_off

Scenario: Stop releases notes that are still sounding            # L1, 4ar7
  Given a fake MIDI port that records messages
  And pattern "pad" with note C3 on step 0 and a gate of 16 steps
  And playback has reached step 4, so C3 is still active
  When I stop playback
  Then the port received note_off C3
  And no notes are active
```
A pattern needs notes for the playhead tests: an empty pattern renders no grid rows
(`getGridNotes`, `app.js:793`). Timing accuracy is an L4 (manual) check.

### 5.6 Views and modes

Code: `view` command (`cmd_view`, `core/interface.py:1897`) accepts only `pattern`,
`arranger`, `rack` and sends a `mode` message. Synth is not a view: `synth <track>` sets
a separate context and sends `{"type": "ui", "synth_focus": …}` (`core/interface.py:1368`).

Suspected:
- `app.js` has no handler for `synth_focus` (no match in `app.js`), so the UI does not show that synth context is active. The owner wants it shown (`r07p`).

```gherkin
Scenario Outline: Each view command switches the view
  When I run "view <view>"
  Then the "<view>" view is visible
  And the other views are hidden
  Examples: pattern | arranger | rack

Scenario: Synth context entry and exit
  Given a track "lead" with an instrument
  When I run "synth lead"
  Then synth shorthand commands apply to "lead"
  And the UI shows synth context "lead"               # fails today (r07p)
  When I exit synth context
  Then shorthand commands are no longer routed to the synth
  And the UI shows no synth context
```
Apart from the steps marked "fails today", these are the characterization tests that must pass before and after the `interface.py`
split (`kc76`). The L1 part checks command routing per mode; the L3 part checks the views.

### 5.7 UI-only controls

Layout width presets and Ctrl+1–4, tabs, help toggle, history (Up/Down), Tab completion,
hints, fold/unfold, macro editor, explain pager, MIDI monitor. Today `TEST_PLAN.md` §12
covers these manually. Automate one happy path per control; keep the rest manual.

## 6. Test design rules

1. One test, one behavior. The name states the behavior.
2. No `wait_for_timeout`. Wait on that command's own result (H3).
3. Each test starts from a known state (H1, H2, H6).
4. Bug fix = failing test first, in the same PR, then the fix.
5. Stable selectors: add `data-testid` where the CSS classes are styling-only. Add them in the same change as the test that needs them.
6. `TEST_PLAN.md` stays as the L4 script. When a section is automated, mark it with the test name. Do not delete it.

## 7. kata coverage

| Issue | Risk area | Covered by | Layer |
|---|---|---|---|
| wgq1 | Session save/load, all paths; one `drum_map` shape; session writes under the lock | §5.4 round-trip table and scenarios; Frank's L1 scenarios | L1, L2, L3 |
| kxcd | Undo/redo completeness | Frank's design + §5.1 undo scenarios (key, drum map, synth) + §5.4 undo-note scenario | L1, L3 |
| 4ar7 | MIDI output / playback loop | H4 + §5.5 MIDI-port scenario (L1) + playhead scenarios (L3) | L1, L3 |
| g6c0 | Missing/bad args | Parametrized L1 test over all registered commands + §5.2 usage scenario | L1, L3 |
| 60qm | Private access; events still reach UI | §5.3 listener-only scenario | L2, L3 |
| n2ek | DRUM_MAP global state | §5.1 drum-name outline (load, drummap edit, drummap reset) + undo scenario | L1, L3 |
| y2zm | Startup/shutdown autosave | H2 + restart scenario: restart restores last session; shutdown autosaves to the configured path; tests never touch the repo `.autosave.json` or `settings.json` | L2 |
| kc76 | Dispatch + mode routing | §5.6, run before and after the split | L1, L3 |
| r5d5 | Coverage measures core/ and audio/ | Check: the coverage report lists `core/` and `audio/` | tooling |
| kx39 | Type errors | `ty check` clean | tooling |
| zp9e | Local imports | No behavior change; the existing suite must stay green | tooling |
| j7fa | Playwright runs | §3 exit check | L3 |
| jcnz | Docs location | n/a | — |
| gq7h | Web UI bugs | §5 + §8 loop | L3 |

Harness issues `n6s4` (H1), `4whe` (H3), `amax` (H6), `fsp3` (H7), `z9vm` (H5) and `p1nh` (random order)
are owned by Deborah.
Web UI issues from this plan: `x9g1`, `attv`, `r07p` (§5.1), `dyr7` (§5.3).
Frank confirmed that the 14 original issues are mapped.

## 8. `gq7h` triage loop

For each Web UI bug:

1. Reproduce it in a browser (L4) from a `[FRESH]` start. Write down the exact commands.
2. File an issue related to `gq7h`: steps, expected, actual, screenshot.
3. Write a failing Playwright test (L3) named after the behavior.
4. Find the layer of the root cause (§4). If it is server-side, add a failing L1/L2 test.
5. Fix. All tests pass. Roborev passes.
6. Close the issue with a link to the test.

Start with the §5.1 state display items, then the other "Suspected" items in §5. Each one is either confirmed and filed, or dropped
with a note.

## 9. Order of work

1. `j7fa` (done) + H1–H7 — the harness. Nothing in §5 is trusted before this.
2. §5 characterization tests for current behavior that is correct (they protect the refactor).
3. Phase 1 (`wgq1`, `kxcd`, `4ar7`, `g6c0`): add failing scenarios from §5.1, §5.2, §5.4, §5.5 with Frank's designs.
4. `kc76`: §5.6 must be green before and after the split.
5. `gq7h`: the §8 loop, state display (§5.1) first.

## 10. Owner decisions

Decided 2026-12-14:

1. Vendor a pinned Alpine.js: yes (`z9vm`).
2. Add a random-order plugin: yes (`p1nh`).
3. Other tabs show command output and `macro_save` errors: yes (§5.3, `dyr7`).
4. The UI shows key, snap, and synth context: yes (§5.1, §5.6, `r07p`).
5. Remembered bugs: mostly the UI not showing the current state correctly. §5.1 goes first.

Decided 2026-12-16 (`wgq1`, `kxcd`; received through Frank):

6. Undo after `drummap`: restored drum hits use the current drum map. Undo does not change the drum map.
7. Load removes the old project macros. Global macros stay.
8. Undo covers synth edits.
