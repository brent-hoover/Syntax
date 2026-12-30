"""Playwright UI tests.

Run with: uv run pytest tests/test_ui.py --headed  (to see the browser)
"""

import re

import pytest
from playwright.sync_api import expect


def send_command(page, cmd):
    """Type a command and press Enter, wait for the response."""
    input_el = page.locator("input[placeholder='direct command...']")
    input_el.fill(cmd)
    input_el.press("Enter")
    # Wait for WebSocket state update to propagate
    page.wait_for_timeout(500)


def wait_until_connected(page):
    """Wait until the page has an open WebSocket, so commands are not dropped."""
    page.wait_for_function("Alpine.$data(document.querySelector('main')).ws?.readyState === 1")


def run_command(page, command_line, expected_output):
    """Submit a command and wait for the output line that this command adds to the log."""
    matching_lines = page.locator(".log-container").first.locator(
        ".log-entry", has_text=expected_output
    )
    lines_before = matching_lines.count()
    command_input = page.locator("input[placeholder='direct command...']")
    command_input.fill(command_line)
    command_input.press("Enter")
    expect(matching_lines).to_have_count(lines_before + 1)


@pytest.fixture
def fresh_page(server, page):
    """Open the UI on an empty session in pattern view.

    The server is shared by all UI tests, so the session is also emptied afterwards:
    a leftover view or synth context changes what `reset` does in the next test.
    """
    page.goto(server)
    wait_until_connected(page)
    empty_session(page)
    yield page
    empty_session(page)


def empty_session(page):
    """Leave synth context and rack view first, because both re-route `reset`."""
    run_command(page, "exit", "synth mode")
    run_command(page, "view pattern", "View → pattern")
    run_command(page, "reset", "Reset —")


class TestMuteDoesNotHidePatterns:
    def test_mute_bass_keeps_drums_visible(self, server, page):
        page.goto(server)
        page.wait_for_timeout(500)

        send_command(page, "load examples/example.json")

        # Both patterns should be visible in the detail view
        detail_blocks = page.locator(".detail-pattern-block")
        expect(detail_blocks).to_have_count(2)

        # Get pattern names shown in detail view
        names = detail_blocks.locator(".pattern-name")
        expect(names.nth(0)).to_have_text("drums")
        expect(names.nth(1)).to_have_text("bass")

        # Mute bass
        send_command(page, "mute bass")

        # Both patterns should STILL be visible
        expect(detail_blocks).to_have_count(2)
        expect(names.nth(0)).to_have_text("drums")
        expect(names.nth(1)).to_have_text("bass")

    def test_mute_shows_indicator_in_overview(self, server, page):
        page.goto(server)
        page.wait_for_timeout(500)

        send_command(page, "load examples/example.json")
        send_command(page, "mute bass")

        # Bass should have .muted class in overview
        bass_item = page.locator(".pattern-list-item", has_text="bass")
        expect(bass_item).to_have_class(re.compile(r"muted"))

        # Drums should NOT have .muted class
        drums_item = page.locator(".pattern-list-item", has_text="drums")
        expect(drums_item).not_to_have_class(re.compile(r"muted"))


class TestVelocityBrightness:
    def test_different_velocities_have_different_opacity(self, server, page):
        page.goto(server)
        page.wait_for_timeout(500)

        send_command(page, "new test 8 9")
        send_command(page, "put test 0 kick 127")
        send_command(page, "put test 1 kick 30")

        # Find filled cells in the test pattern
        filled = page.locator(
            ".detail-pattern-block:has(.pattern-name:text('test')) .grid-cell.filled"
        )
        expect(filled).to_have_count(2)

        # High velocity cell should have higher opacity than low velocity
        loud_opacity = float(filled.nth(0).evaluate("el => getComputedStyle(el).opacity"))
        quiet_opacity = float(filled.nth(1).evaluate("el => getComputedStyle(el).opacity"))
        assert loud_opacity > quiet_opacity, (
            f"Loud ({loud_opacity}) should be brighter than quiet ({quiet_opacity})"
        )
        assert quiet_opacity >= 0.3, f"Quiet cell too dim: {quiet_opacity}"


class TestTransportUI:
    def test_play_button_toggles(self, server, page):
        page.goto(server)
        page.wait_for_timeout(500)

        send_command(page, "new beat 16 9")

        # Click play button
        play_btn = page.locator("button", has_text="Play")
        play_btn.click()
        page.wait_for_timeout(500)

        # Should show Stop now
        stop_btn = page.locator("button", has_text="Stop")
        expect(stop_btn).to_be_visible()

        # Click stop
        stop_btn.click()
        page.wait_for_timeout(500)
        expect(page.locator("button", has_text="Play")).to_be_visible()

    def test_bpm_display_updates(self, server, page):
        page.goto(server)
        page.wait_for_timeout(500)

        send_command(page, "bpm 140")

        # BPM is shown in an input within the transport bar
        bpm_input = page.locator(".transport-bpm input[type='number']")
        expect(bpm_input).to_have_value("140")


class TestPatternGridUI:
    def test_pattern_appears_in_detail_and_overview(self, server, page):
        page.goto(server)
        page.wait_for_timeout(500)

        send_command(page, "new drums 16 9")
        send_command(page, "put drums 0 kick 100")

        # Pattern should appear in detail view
        detail_block = page.locator(".detail-pattern-block", has_text="drums")
        expect(detail_block).to_be_visible()

        # Pattern should appear in overview
        overview_item = page.locator(".pattern-list-item", has_text="drums")
        expect(overview_item).to_be_visible()

    def test_new_pattern_shows_filled_cells(self, server, page):
        page.goto(server)
        page.wait_for_timeout(500)

        send_command(page, "new test 8 9")
        send_command(page, "put test 0,2,4,6 kick 100")

        filled = page.locator(
            ".detail-pattern-block:has(.pattern-name:text('test')) .grid-cell.filled"
        )
        expect(filled).to_have_count(4)


class TestOverviewUI:
    def test_select_command_highlights_pattern(self, server, page):
        page.goto(server)
        page.wait_for_timeout(500)

        send_command(page, "load examples/example.json")
        send_command(page, "select bass")

        # Bass should have the selected class after select command
        bass_item = page.locator(".pattern-list-item", has_text="bass")
        expect(bass_item).to_have_class(re.compile(r"selected"))


class TestCommandUI:
    def test_command_input_clears_after_submit(self, server, page):
        page.goto(server)
        page.wait_for_timeout(500)

        input_el = page.locator("input[placeholder='direct command...']")
        input_el.fill("new test 8 9")
        input_el.press("Enter")
        page.wait_for_timeout(300)

        # Input should be cleared after submission
        expect(input_el).to_have_value("")

    def test_command_output_appears_in_log(self, server, page):
        page.goto(server)
        page.wait_for_timeout(500)

        send_command(page, "new test 8 9")

        # Output should appear in the log container
        log = page.locator(".log-container").first
        expect(log).to_contain_text("Created")


class TestResetView:
    def test_reset_returns_ui_to_pattern_view(self, fresh_page):
        run_command(fresh_page, "new drums 16 9", "Created pattern 'drums'")
        run_command(fresh_page, "view rack", "View → rack")
        expect(fresh_page.locator(".rack-view")).to_be_visible()

        run_command(fresh_page, "reset", "Reset —")

        expect(fresh_page.locator(".split-container")).to_be_visible()
        expect(fresh_page.locator(".rack-view")).to_be_hidden()
        expect(fresh_page.locator(".pattern-list-item")).to_have_count(0)

    def test_reset_clears_rack_focus(self, fresh_page):
        run_command(fresh_page, "mktrack lead", "'lead'")
        run_command(fresh_page, "select lead", "Rack focus → lead")
        expect(fresh_page.locator(".rack-track-row.selected")).to_contain_text("lead")
        run_command(fresh_page, "view pattern", "View → pattern")

        run_command(fresh_page, "reset", "Reset —")
        run_command(fresh_page, "mktrack lead", "'lead'")
        run_command(fresh_page, "view rack", "View → rack")

        expect(fresh_page.locator(".rack-track-row")).to_have_count(1)
        expect(fresh_page.locator(".rack-track-row.selected")).to_have_count(0)


def reload_page(page):
    page.reload()
    wait_until_connected(page)
    return page


def open_second_tab(page):
    second_tab = page.context.new_page()
    second_tab.goto(page.url)
    wait_until_connected(second_tab)
    return second_tab


NEW_CONNECTIONS = [
    pytest.param(reload_page, id="reload"),
    pytest.param(open_second_tab, id="second-tab"),
]


@pytest.mark.parametrize("connect", NEW_CONNECTIONS)
class TestNewConnectionShowsViewState:
    def test_selected_pattern(self, fresh_page, connect):
        run_command(fresh_page, "new drums 16 9", "Created pattern 'drums'")
        run_command(fresh_page, "new bass 16 0", "Created pattern 'bass'")
        run_command(fresh_page, "select bass", "Selected 'bass'")

        connected_page = connect(fresh_page)

        selected = connected_page.locator(".pattern-list-item.selected")
        expect(selected).to_have_count(1)
        expect(selected).to_contain_text("bass")

    @pytest.mark.parametrize(
        ("view", "view_selector"), [("arranger", ".arranger-view"), ("rack", ".rack-view")]
    )
    def test_active_view(self, fresh_page, connect, view, view_selector):
        run_command(fresh_page, f"view {view}", f"View → {view}")

        connected_page = connect(fresh_page)

        expect(connected_page.locator(view_selector)).to_be_visible()
        expect(connected_page.locator(".split-container")).to_be_hidden()

    def test_rack_track_focus(self, fresh_page, connect):
        run_command(fresh_page, "mktrack lead", "'lead'")
        run_command(fresh_page, "select lead", "Rack focus → lead")

        connected_page = connect(fresh_page)

        expect(connected_page.locator(".rack-view")).to_be_visible()
        expect(connected_page.locator(".rack-track-row.selected")).to_contain_text("lead")

    def test_rack_sound_focus(self, fresh_page, connect):
        run_command(fresh_page, "mktrack beat", "'beat'")
        run_command(fresh_page, "instrument beat drum", "instrument → drum")
        run_command(fresh_page, "select beat", "Rack focus → beat")
        run_command(fresh_page, "focus kick", "Rack focus → beat → kick")

        connected_page = connect(fresh_page)

        expect(connected_page.locator(".rack-params-title")).to_have_text("beat › kick")


class TestArrangerTrackVisibility:
    def test_hide_and_show_a_track(self, fresh_page):
        run_command(fresh_page, "mktrack lead", "Track 'lead' created")
        run_command(fresh_page, "mktrack bass", "Track 'bass' created")
        run_command(fresh_page, "view arranger", "View → arranger")
        headers = fresh_page.locator(".arr-track-row .arr-tname")
        timeline_rows = fresh_page.locator(".arr-rows .arr-row")
        expect(headers).to_contain_text(["lead", "bass"])

        run_command(fresh_page, "hide lead", "Track 'lead' hidden")
        expect(headers).to_have_count(1)
        expect(headers).to_contain_text(["bass"])
        expect(timeline_rows).to_have_count(1)

        run_command(fresh_page, "show lead", "Track 'lead' shown")
        expect(headers).to_contain_text(["lead", "bass"])
        expect(timeline_rows).to_have_count(2)

    def test_a_hidden_track_is_hidden_in_a_new_tab(self, fresh_page):
        run_command(fresh_page, "mktrack lead", "Track 'lead' created")
        run_command(fresh_page, "mktrack bass", "Track 'bass' created")
        run_command(fresh_page, "view arranger", "View → arranger")
        run_command(fresh_page, "hide lead", "Track 'lead' hidden")

        second_tab = open_second_tab(fresh_page)

        expect(second_tab.locator(".arr-track-row .arr-tname")).to_have_count(1)
        expect(second_tab.locator(".arr-track-row .arr-tname")).to_contain_text(["bass"])

    def test_hiding_a_track_closes_the_details_of_its_clip(self, fresh_page):
        run_command(fresh_page, "new beat 16 9", "Created pattern 'beat'")
        run_command(fresh_page, "mktrack lead", "Track 'lead' created")
        run_command(fresh_page, "view arranger", "View → arranger")
        run_command(fresh_page, "put lead 0 beat", "beat → lead bars 0")
        fresh_page.locator(".arr-rows .clip").click()
        clip_detail = fresh_page.locator(".clip-detail")
        expect(clip_detail).to_be_visible()

        run_command(fresh_page, "hide lead", "Track 'lead' hidden")

        expect(clip_detail).to_be_hidden()

    def test_a_new_track_is_not_hidden_by_a_deleted_one(self, fresh_page):
        run_command(fresh_page, "mktrack lead", "Track 'lead' created")
        run_command(fresh_page, "view arranger", "View → arranger")
        run_command(fresh_page, "hide lead", "Track 'lead' hidden")
        run_command(fresh_page, "reset", "Reset —")

        run_command(fresh_page, "mktrack lead", "Track 'lead' created")
        run_command(fresh_page, "view arranger", "View → arranger")

        expect(fresh_page.locator(".arr-track-row .arr-tname")).to_contain_text(["lead"])


class TestReconnectShowsViewState:
    def test_view_and_selection_changed_while_disconnected(self, fresh_page):
        run_command(fresh_page, "new drums 16 9", "Created pattern 'drums'")
        run_command(fresh_page, "new bass 16 0", "Created pattern 'bass'")
        run_command(fresh_page, "select drums", "Selected 'drums'")
        second_tab = open_second_tab(fresh_page)
        # Hold the reconnect until the second tab has changed the state.
        fresh_page.evaluate(
            """() => {
                const ui = Alpine.$data(document.querySelector('main'));
                ui.ws.onclose = null;
                ui.ws.close();
            }"""
        )

        run_command(second_tab, "select bass", "Selected 'bass'")
        run_command(second_tab, "view arranger", "View → arranger")
        expect(fresh_page.locator(".split-container")).to_be_visible()
        fresh_page.evaluate("Alpine.$data(document.querySelector('main')).connect()")
        wait_until_connected(fresh_page)

        expect(fresh_page.locator(".arranger-view")).to_be_visible()
        run_command(fresh_page, "view pattern", "View → pattern")
        expect(fresh_page.locator(".pattern-list-item.selected")).to_contain_text("bass")


class TestDeletedSelection:
    def test_open_tab_shows_the_replacement_a_reload_shows(self, fresh_page):
        # Browsers list integer-like keys first, so "1" is first here but not on the server.
        run_command(fresh_page, "new drums 16 9", "Created pattern 'drums'")
        run_command(fresh_page, "new 1 16 0", "Created pattern '1'")
        run_command(fresh_page, "new bass 16 0", "Created pattern 'bass'")
        selected = fresh_page.locator(".pattern-list-item.selected .pattern-name")

        run_command(fresh_page, "delete bass", "Deleted 'bass'")

        expect(selected).to_have_text("drums")
        reload_page(fresh_page)
        expect(selected).to_have_text("drums")


def session_with_patterns(*names):
    return {
        "bpm": 120,
        "patterns": {
            name: {"name": name, "steps": 16, "channel": 0, "muted": False, "data": {}}
            for name in names
        },
    }


class TestUploadedSessionSelection:
    def test_every_tab_selects_the_same_pattern(self, server, fresh_page):
        run_command(fresh_page, "new bass 16 0", "Created pattern 'bass'")
        second_tab = open_second_tab(fresh_page)

        # Browsers list "1" first, the server lists "lead" first.
        fresh_page.request.post(f"{server}/api/session", data=session_with_patterns("lead", "1"))

        third_tab = open_second_tab(fresh_page)
        for tab in (fresh_page, second_tab, third_tab):
            expect(tab.locator(".pattern-list-item")).to_have_count(2)
            expect(tab.locator(".pattern-list-item.selected .pattern-name")).to_have_text("lead")

    @pytest.mark.parametrize("order", [("select", "state"), ("state", "select")])
    def test_select_and_state_may_arrive_in_either_order(self, fresh_page, order):
        run_command(fresh_page, "new bass 16 0", "Created pattern 'bass'")
        state = {"type": "state", "playing": False, **session_with_patterns("lead", "1")}
        messages = {"select": {"type": "ui", "select": "lead"}, "state": state}

        for name in order:
            fresh_page.evaluate(
                "msg => Alpine.$data(document.querySelector('main')).onMessage(msg)",
                messages[name],
            )

        expect(fresh_page.locator(".pattern-list-item")).to_have_count(2)
        expect(fresh_page.locator(".pattern-list-item.selected .pattern-name")).to_have_text("lead")
