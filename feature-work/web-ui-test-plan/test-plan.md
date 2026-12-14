# py-chat-midi — Test Plan (Web UI focus)

Owner: Darryl (QA). Risk input and kata coverage check: Frank.
Status: draft for review. Date: 2026-12-14.

## 1. Purpose

The owner reports the Web UI is "very buggy" and fixes do not converge. Fixes that do not
converge usually mean that no test reproduces the bug before the fix, and no test keeps
it fixed after. This plan defines:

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
- `TEST_PLAN.md` — 380-line manual checklist, 16 sections. Stays as the exploratory script (§6.4).
- CI (`.github/workflows/ci.yml`) already has a Playwright job (`playwright install --with-deps chromium`).

## 3. Harness problems — fix before writing new UI tests

Found by reading `tests/conftest.py`, `tests/test_ui.py`, and `server.py`. Each one makes
UI results untrustworthy, which feeds the "fixes don't converge" loop.

| # | Problem | Evidence | Effect | Fix |
|---|---|---|---|---|
| H1 | One server for the whole test session | `server` fixture is `scope="session"` | State leaks between tests. `test_velocity…` and `test_new_pattern_shows_filled_cells` both run `new test 8 9` + `put test …` on the same server, so the filled-cell counts depend on test order. | Reset state per test: a test-only reset (e.g. a `reset` command or `POST /api/session` with an empty session) in a function-scoped fixture. |
| H2 | Tests read and write the developer's real autosave | `AUTOSAVE_PATH = Path(__file__).parent / ".autosave.json"`; `_autoload()` runs on import; `atexit` autosave | The test server starts with the developer's last session. On shutdown it most likely overwrites that session with test data (uvicorn exits cleanly on SIGTERM, so `atexit` runs — to confirm). | Make the autosave path configurable (env var); the fixture points it to `tmp_path`. Ties to `y2zm`. |
| H3 | Fixed sleeps | `page.wait_for_timeout(500)` after every command | Slow → flaky false failures; fast → hides races. | Wait on a condition: a log line, or a `data-state-version` attribute that the UI bumps on each `state` message. |
| H4 | Real MIDI port in UI tests | `_mock_midi_port` is skipped when `server` is used | Port exhaustion on macOS; fails on Linux CI without ALSA. | Fake output port, injected (`4ar7`). |
| H5 | Alpine.js from CDN, floating major | `alpinejs@3` from jsdelivr in `index.html` | UI tests need network access; an Alpine release can change behavior with no change in the repo. | Vendor a pinned Alpine into `static/` (needs owner OK — it is a dependency change). |
| H6 | Browser state carries over | `log`, `aiLog`, `commandHistory`, `layoutWidth` are kept in `localStorage` | Stale log lines from older sessions look like current output. | New browser context per test (pytest-playwright default — confirm); manual `[FRESH]` already covers it. |

Exit check for this section: `tests/test_ui.py` passes 10 times in a row in random order
(`pytest -p random_order` or `--count` — tool choice is a new dependency, ask first).

## 4. Test layers

The UI is mostly read-only (CLAUDE.md design rule 4): commands go in over the WebSocket,
and `state` messages come back. So most UI bugs are one of three kinds:

1. The server sends the wrong state.
2. The UI renders correct state wrongly.
3. The message flow (order, reconnect, multiple tabs) is wrong.

Test each at the cheapest layer that can see it:

| Layer | Tool | Tests | Speed |
|---|---|---|---|
| L1 Unit | pytest | engine, patterns, commands, session round trip | ms |
| L2 Server contract | pytest + FastAPI `TestClient` (WebSocket) | message types and fields, `/api/session`, broadcast to all clients | ms |
| L3 UI render | Playwright, real server, fake MIDI | the DOM matches a known `state`; user flows | s |
| L4 Exploratory | `TEST_PLAN.md`, manual | look and feel, timing, DAW connection | min |

Rule: a UI bug gets an L3 repro. If the root cause is in kind 1, it also gets an L1/L2
test, and the fix lands there.

## 5. Web UI risk areas

"Suspected" items come from reading the code. They are not reproduced yet. Each one
becomes a `gq7h` child issue only after a browser repro (§8).

### 5.1 State sync (server → UI)

Code: `onMessage` in `static/app.js:102`; `Sequencer.get_state` in `core/engine.py:349`.

Suspected:
- `key_root`, `key_scale`, and `snap_enabled` are sent in `state` but the UI never reads them (no match in `app.js` or `index.html`). If the UI should show the key, that is a gap.
- `drum_map` is sent inverted (`{note: name}`); `save` writes `{name: note}`. The UI must agree with the wire format (Frank's finding 2, `n2ek`).

Scenarios:
```gherkin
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
```

### 5.2 Command input and WebSocket lifecycle

Code: `sendCommand` (`app.js:241`), `connect` (`app.js:74`).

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

Scenario: Reconnect restores the current state
  Given a pattern "drums" exists
  When the WebSocket closes and reopens
  Then the grid shows "drums" with the same steps

Scenario: Bad arguments show usage, not a Python error
  When I run "mute" with no arguments
  Then the log shows the usage line for "mute"
  And the log does not contain "list index out of range"    # fails today (g6c0)
```

### 5.3 Multiple tabs

Code: `broadcast` in `server.py:113`. Command output and state go to all clients. The
`> line` echo is local only. `macro_save` errors go only to the sender.

```gherkin
Scenario: A second tab sees changes made in the first
  Given two browser tabs are open
  When tab 1 runs "new beat 16 9"
  Then tab 2 shows pattern "beat" without a reload

Scenario: Output in the other tab is attributable
  Given two tabs are open
  When tab 1 runs "list"
  Then tab 2 shows the output with the command that caused it, or no output
```
The second scenario needs an owner decision: should other tabs show output at all?

### 5.4 Session Save / Load buttons

Code: `saveSession`/`loadSession` (`app.js:602`), `GET`/`POST /api/session` (`server.py:253`).

Suspected (shared with `wgq1`; Frank adds the L1 round-trip scenario):
- `GET /api/session` leaves out `arrangement`, `song_mode`, key, snap, and octave. `POST` resets the arrangement when the field is missing. So Save → Load through the buttons erases the arrangement.
- `POST` merges macros (it never clears them) but replaces patterns. Old project macros survive a load.
- A malformed file (valid JSON without `bpm`) gives a 500 error. The UI then shows a JSON parse error, not the cause.

```gherkin
Scenario: Save then Load through the UI keeps the whole session
  Given a session with patterns, tracks, an arrangement, song mode on, key "D dorian"
  When I click Save and then load the downloaded file with Load
  Then every session field equals the value before Save

Scenario: Loading a file without bpm shows a clear error
  When I load a JSON file that has no "bpm" field
  Then the log names the missing field
  And the current session is unchanged
```

### 5.5 Transport and playhead

Code: `transport` and `playhead` messages; `scrollPlayheadIntoView`.

```gherkin
Scenario: Stop clears the playhead
  Given playback is running
  When I run "stop"
  Then no grid cell has the playhead class

Scenario: Playhead follows the step sent by the server
  Given a fake MIDI port and a 4-step pattern at 120 BPM
  When playback runs for one bar
  Then the UI showed steps 0,1,2,3 in order
```
Timing accuracy is an L4 (manual) check, not an L3 assertion.

### 5.6 Views and modes (pattern / arranger / rack / synth)

Code: `mode` message sets `activeView`; mode routing in `_handle_locked` (`kc76`).

```gherkin
Scenario Outline: Each mode command switches the view
  When I run "<command>"
  Then the "<view>" view is visible
  And the other views are hidden
  Examples: (fill in from the command registry: one row per mode)
```
These are the characterization tests that must pass before and after the `interface.py`
split (`kc76`).

### 5.7 UI-only controls

Layout width presets and Ctrl+1–4, tabs, help toggle, history (Up/Down), Tab completion,
hints, fold/unfold, macro editor, explain pager, MIDI monitor. Today `TEST_PLAN.md` §12
covers these manually. Automate one happy path per control; keep the rest manual.

## 6. Test design rules

1. One test, one behavior. The name states the behavior.
2. No `wait_for_timeout`. Wait on a visible condition.
3. Each test starts from a known state (H1, H2, H6).
4. Bug fix = failing test first, in the same PR, then the fix.
5. Stable selectors: add `data-testid` where the CSS classes are styling-only. Add them in the same change as the test that needs them.
6. `TEST_PLAN.md` stays as the L4 script. When a section is automated, mark it with the test name. Do not delete it.

## 7. kata coverage

| Issue | Risk area | Covered by | Layer |
|---|---|---|---|
| wgq1 | Session save/load, all paths | Frank's round-trip scenarios + §5.4 button flow | L1, L2, L3 |
| kxcd | Undo/redo completeness | Frank's design + §5.1 undo-key scenario | L1, L3 |
| 4ar7 | MIDI output / playback loop | Fake port (H4) + §5.5 | L1, L3 |
| g6c0 | Missing/bad args | Parametrized L1 test over all registered commands + §5.2 usage scenario | L1, L3 |
| 60qm | Private access; events still reach UI | §5.1 + §5.3 (events arrive in every tab) | L2, L3 |
| n2ek | DRUM_MAP global | §5.1 drum_map format; drum names after load/edit/reset/undo | L1, L3 |
| y2zm | Startup/shutdown autosave | H2 (configurable path) + restart scenario: restart restores last session | L2 |
| kc76 | Dispatch + mode routing | §5.6 characterization outline, run before and after the split | L1, L3 |
| r5d5 | Coverage measures core/ and audio/ | Check: the coverage report lists `core/` and `audio/` | tooling |
| kx39 | Type errors | `ty check` clean | tooling |
| zp9e | Local imports | No behavior change; the existing suite must stay green | tooling |
| j7fa | Playwright runs | §3 exit check | L3 |
| jcnz | Docs location | n/a | — |
| gq7h | Web UI bugs | §5 + §8 loop | L3 |

All 14 issues are mapped. Frank to confirm.

## 8. `gq7h` triage loop

For each Web UI bug:

1. Reproduce it in a browser (L4) from a `[FRESH]` start. Write down the exact commands.
2. File a child issue of `gq7h`: steps, expected, actual, screenshot.
3. Write a failing Playwright test (L3) named after the behavior.
4. Find the layer of the root cause (§4). If it is server-side, add a failing L1/L2 test.
5. Fix. All tests pass. Roborev passes.
6. Close the issue with a link to the test.

Start with the "Suspected" items in §5. Each one is either confirmed and filed, or dropped
with a note.

## 9. Order of work

1. `j7fa` + H1–H4, H6 — the harness. Nothing in §5 is trusted before this.
2. §5 characterization tests for current behavior that is correct (they protect the refactor).
3. Phase 1 (`wgq1`, `kxcd`, `4ar7`, `g6c0`): add failing scenarios from §5.1, §5.2, §5.4 with Frank's designs.
4. `kc76`: §5.6 must be green before and after the split.
5. `gq7h`: the §8 loop.

## 10. Open questions for the owner

1. OK to vendor a pinned Alpine.js (H5)?
2. OK to add a random-order / repeat plugin for the flakiness check (§3)?
3. Should other tabs show command output (§5.3)?
4. Should the UI show key and snap state (§5.1)?
5. Can you list the Web UI bugs you remember? They go first in §8.
