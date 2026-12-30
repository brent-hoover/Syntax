"""Tests for synth parameter validation, from Param up to the @<track> commands."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import core.synth_dispatch
from audio.params import Param
from audio.synths.sampler import SamplerVoice
from core.interface import CommandInterface
from tests.fake_midi_output import FakeMidiOutput

SHIPPED_PRESETS = sorted(core.synth_dispatch.PRESETS_DIR.glob("*/*.json"))


def _interface_with_track(track_name: str, instrument: str) -> CommandInterface:
    interface = CommandInterface(FakeMidiOutput())
    interface.handle(f"mktrack {track_name} audio")
    interface.handle(f"instrument {track_name} {instrument}")
    return interface


@pytest.fixture()
def presets_dir(tmp_path, monkeypatch) -> Path:
    monkeypatch.setattr(core.synth_dispatch, "PRESETS_DIR", tmp_path)
    return tmp_path


def _write_preset(presets_dir: Path, instrument: str, name: str, text: str) -> None:
    preset_path = presets_dir / instrument / f"{name}.json"
    preset_path.parent.mkdir(exist_ok=True)
    preset_path.write_text(text)


class TestNumberParams:
    @pytest.mark.parametrize("raw", ["nan", "inf", "-inf"])
    def test_validate_rejects_non_finite_numbers(self, raw):
        with pytest.raises(ValueError, match="finite"):
            Param(default=0.0).validate(raw)

    def test_set_nan_keeps_previous_value(self):
        interface = _interface_with_track("bass", "sine")
        interface.handle("@bass set attack 0.5")
        _, output = interface.handle("@bass set attack nan")
        assert "Error setting 'attack'" in "\n".join(output)
        assert interface.seq.tracks["bass"].patch["attack"] == pytest.approx(0.5)


class TestFileParams:
    def test_validate_returns_path_unchanged(self):
        assert SamplerVoice.PARAMS["file"].validate("Loops/Break.WAV") == "Loops/Break.WAV"

    @pytest.mark.parametrize("instrument", ["sampler", "slicer"])
    def test_set_file(self, instrument):
        interface = _interface_with_track("break", instrument)
        _, output = interface.handle("@break set file Loops/Break.WAV")
        assert interface.seq.tracks["break"].patch["file"] == "Loops/Break.WAV"
        assert "Loops/Break.WAV" in "\n".join(output)

    @pytest.mark.parametrize("instrument", ["sampler", "slicer"])
    def test_params_lists_file(self, instrument):
        interface = _interface_with_track("break", instrument)
        interface.handle("@break set file Loops/Break.WAV")
        _, output = interface.handle("@break params")
        assert "Loops/Break.WAV" in "\n".join(output)


class TestPresetLoad:
    @pytest.mark.parametrize("bad_value", ['"loud"', "NaN", "-1", "null", "true", "[1]"])
    def test_invalid_value_leaves_patch_unchanged(self, presets_dir, bad_value):
        interface = _interface_with_track("bass", "sine")
        interface.handle("@bass set attack 0.5")
        before = dict(interface.seq.tracks["bass"].patch)
        _write_preset(presets_dir, "sine", "broken", f'{{"attack": 0.1, "volume": {bad_value}}}')

        _, output = interface.handle("@bass preset load broken")

        assert interface.seq.tracks["bass"].patch == before
        text = "\n".join(output)
        assert "volume" in text
        assert "Loaded" not in text

    @pytest.mark.parametrize(
        ("slot_param", "bad_value"),
        [("volume", "bad"), ("hp_freq", 0), ("engine", "bogus"), ("engine", ["ping"])],
    )
    def test_invalid_kit_slot_leaves_kit_unchanged(self, presets_dir, slot_param, bad_value):
        interface = _interface_with_track("drums", "drum")
        kit = json.loads(json.dumps(interface.seq.tracks["drums"].patch))
        broken_kit = {**kit, "clap": {**kit["clap"], slot_param: bad_value}}
        _write_preset(presets_dir, "drum", "broken", json.dumps(broken_kit))

        _, output = interface.handle("@drums preset load broken")

        assert interface.seq.tracks["drums"].patch == kit
        assert f"clap.{slot_param}" in "\n".join(output)

    def test_sound_that_is_not_a_slot_is_rejected(self, presets_dir):
        interface = _interface_with_track("drums", "drum")
        _write_preset(presets_dir, "drum", "broken", '{"kick": 5}')
        _, output = interface.handle("@drums preset load broken")
        assert "kick" in "\n".join(output)
        assert isinstance(interface.seq.tracks["drums"].patch["kick"], dict)

    @pytest.mark.parametrize("text", ["{not json", "null", "[]"])
    def test_file_that_is_not_a_json_object_is_reported(self, presets_dir, text):
        interface = _interface_with_track("bass", "sine")
        interface.handle("@bass set attack 0.5")
        _write_preset(presets_dir, "sine", "broken", text)
        _, output = interface.handle("@bass preset load broken")
        assert "'broken' not loaded" in "\n".join(output)
        assert interface.seq.tracks["bass"].patch == {"attack": 0.5}

    def test_nan_under_unknown_name_is_rejected(self, presets_dir):
        """A NaN anywhere in the patch makes the state broadcast invalid JSON for the browser."""
        interface = _interface_with_track("bass", "sine")
        _write_preset(presets_dir, "sine", "broken", '{"volum": NaN}')
        _, output = interface.handle("@bass preset load broken")
        assert "volum" in "\n".join(output)
        assert interface.seq.tracks["bass"].patch == {}

    def test_save_refuses_values_the_instrument_cannot_load(self, presets_dir):
        """Changing instrument keeps the patch, so it can hold values from another synth."""
        interface = _interface_with_track("lead", "wave")
        interface.handle("@lead set detune 5")
        interface.handle("@lead preset save mine")
        interface.handle("instrument lead subtr")
        interface.handle("@lead set detune -10")
        interface.handle("instrument lead wave")

        _, output = interface.handle("@lead preset save mine")

        assert "detune" in "\n".join(output)
        saved_preset = json.loads((presets_dir / "wave" / "mine.json").read_text())
        assert saved_preset["detune"] == pytest.approx(5.0)

    def test_drum_preset_round_trip(self, presets_dir):
        interface = _interface_with_track("drums", "drum")
        interface.handle("@drums kit kick decay 0.9")
        interface.handle("@drums set volume 0.5")
        saved_kit = json.loads(json.dumps(interface.seq.tracks["drums"].patch))
        interface.handle("@drums preset save mine")
        interface.handle("@drums reset")

        interface.handle("@drums preset load mine")

        assert interface.seq.tracks["drums"].patch == saved_kit

    @pytest.mark.parametrize("preset", SHIPPED_PRESETS, ids=lambda p: f"{p.parent.name}/{p.stem}")
    def test_shipped_presets_load(self, preset):
        interface = _interface_with_track("lead", preset.parent.name)
        _, output = interface.handle(f"@lead preset load {preset.stem}")
        assert "Loaded" in "\n".join(output)
        assert interface.seq.tracks["lead"].patch == json.loads(preset.read_text())


class TestPresetNames:
    OUTSIDE_NAMES = ["../escaped", "sub/escaped", "..", ".hidden", "a\\b", "a\0b"]

    @pytest.fixture()
    def bass(self, presets_dir) -> CommandInterface:
        (presets_dir / "sine" / "sub").mkdir(parents=True)
        interface = _interface_with_track("bass", "sine")
        interface.handle("@bass set attack 0.5")
        return interface

    @pytest.mark.parametrize("name", OUTSIDE_NAMES)
    def test_save_rejects_name_that_is_not_one_plain_component(self, bass, presets_dir, name):
        _, output = bass.handle(f"@bass preset save {name}")
        assert "Invalid preset name" in "\n".join(output)
        assert list(presets_dir.rglob("*.json")) == []

    @pytest.mark.parametrize("name", OUTSIDE_NAMES)
    def test_load_rejects_name_that_is_not_one_plain_component(self, bass, name):
        _, output = bass.handle(f"@bass preset load {name}")
        assert "Invalid preset name" in "\n".join(output)

    def test_absolute_path_is_rejected_on_save_and_load(self, bass, presets_dir):
        outside = presets_dir / "outside"
        bass.handle(f"@bass preset save {outside}")
        assert not outside.with_suffix(".json").exists()

        outside.with_suffix(".json").write_text('{"attack": 0.1}')
        bass.handle(f"@bass preset load {outside}")
        assert bass.seq.tracks["bass"].patch["attack"] == pytest.approx(0.5)

    def test_symlink_out_of_the_preset_directory_is_not_followed(self, bass, presets_dir):
        outside = presets_dir / "outside.json"
        outside.write_text('{"attack": 0.1}')
        (presets_dir / "sine" / "link.json").symlink_to(outside)

        bass.handle("@bass preset load link")
        assert bass.seq.tracks["bass"].patch["attack"] == pytest.approx(0.5)

        bass.handle("@bass preset save link")
        assert json.loads(outside.read_text()) == {"attack": 0.1}

    @pytest.mark.parametrize("name", ["warm_keys", "Lead-2", "v1.2", "808", "größe"])
    def test_plain_name_round_trips(self, bass, name):
        bass.handle(f"@bass preset save {name}")
        bass.handle("@bass set attack 0.01")
        _, output = bass.handle(f"@bass preset load {name}")
        assert "Loaded" in "\n".join(output)
        assert bass.seq.tracks["bass"].patch["attack"] == pytest.approx(0.5)

    @pytest.mark.parametrize("action", ["save", "load"])
    def test_name_with_a_space_is_rejected(self, bass, presets_dir, action):
        """Using only the first word would overwrite or load a different preset."""
        warm = presets_dir / "sine" / "warm.json"
        warm.write_text('{"attack": 0.1}')
        _, output = bass.handle(f"@bass preset {action} warm keys")
        assert "Usage" in "\n".join(output)
        assert json.loads(warm.read_text()) == {"attack": 0.1}
        assert bass.seq.tracks["bass"].patch["attack"] == pytest.approx(0.5)

    @pytest.mark.parametrize("name", ["a" * 251, "\U00020000" * 61])
    def test_name_too_long_for_the_filesystem_is_rejected(self, bass, name):
        _, output = bass.handle(f"@bass preset save {name}")
        assert "Invalid preset name" in "\n".join(output)

    @pytest.mark.parametrize("name", ["a" * 60, "\U00020000" * 60])
    def test_longest_name_can_be_saved(self, bass, name):
        _, output = bass.handle(f"@bass preset save {name}")
        assert "Saved" in "\n".join(output)
