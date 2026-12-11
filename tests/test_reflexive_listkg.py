from __future__ import annotations

import json

import pytest

from reflexive.cli import main
from reflexive.keygen import build_message_bytes, generate_for_entry, GeneratedKey, ListkgEntry, parse_product_code
from reflexive.keygen import NumericProductID, render_reg, synthesize_product_code


@pytest.mark.parametrize(("code", "game_id", "channel_id"), [
    ("3186-1100-5068-2039-9784-1", 175, 0),  # Issue #4, Varmintz Deluxe
    ("3079-4776-6401-8453-5563-00", 2067, 0),  # VarmintzSetup.exe, live Already Paid screen
    ("393177098007323726182388026", 417, 4381),  # Navigatris
    ("3639-1100-7323-7261-8238-8022", 196, 0),  # Big Kahuna Reef
    ("3303-6770-9800-5209-2085-1924-5494-5986-8013-2925-583", 2006, 4381),
])
def test_identify_numeric_product_id(code, game_id, channel_id):
    assert parse_product_code(code) == NumericProductID(code.replace("-", ""), game_id, channel_id)


@pytest.mark.parametrize(("code", "title", "game", "channel"), [
    ("A132-0063-4366-1720-0805-9", "Super Collapse 3", 568, 21795),  # Issue #9
    ("A68755189811929774", "Super Collapse 3", 568, 21795),  # Maximum PC DLL, test machine group 1234
    ("a6036698799621261500240", "Magic Match", 465, 4381),
])
def test_identify_legacy_a_product(code, title, game, channel, capsys):
    assert main(["keygen", "--identify", "--json", code]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "family": "A", "game_id": game, "game_name": title, "channel_id": channel,
    }


def test_legacy_a_product_errors(capsys, tmp_path):
    code = "A132-0063-4366-1720-0805-9"
    assert main(["keygen", "--identify", code[:-1] + "8"]) != 0
    assert "checksum mismatch" in capsys.readouterr().err
    destination = tmp_path / "keys.reg"
    assert main(["keygen", code, "--all", "--reg-out", str(destination)]) != 0
    captured = capsys.readouterr()
    assert "A-type product ID for game 568 (Super Collapse 3)" in captured.err
    assert captured.out == ""
    assert not destination.exists()


def test_numeric_identification_checks_checksum_and_catalog(capsys):
    code = "3186-1100-5068-2039-9784-1"
    assert main(["keygen", "--identify", "--json", code]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "family": "numeric-3", "game_id": 175, "game_name": "Varmintz Deluxe", "channel_id": 0,
    }
    assert main(["keygen", "--identify", code[:-1] + "2"]) != 0
    assert "checksum mismatch" in capsys.readouterr().err


def test_numeric_product_id_is_identifiable_without_a_catalog_entry(capsys):
    assert main(["keygen", "--identify", "--json", "3634-2332-2531-5026-0490-6890-3362"]) == 0
    info = json.loads(capsys.readouterr().out)
    assert info["game_id"] == 2123
    assert info["game_name"] is None


def test_numeric_product_id_does_not_write_e_type_registry_material(tmp_path, capsys):
    destination = tmp_path / "keys.reg"
    assert main(["keygen", "3186-1100-5068-2039-9784-1", "--all", "--reg-out", str(destination)]) != 0
    assert "Varmintz Deluxe" in capsys.readouterr().err
    assert not destination.exists()


def test_synthesize_product_code_defaults_to_revision_a() -> None:
    product_code = synthesize_product_code(66, [1, 2, 3, 4, 5])
    assert product_code.startswith("EA")
    product = parse_product_code(product_code)
    assert product.game_id == 66
    assert product.group_values[:5] == [1, 2, 3, 4, 5]


def test_synthesize_product_code_supports_revision_b() -> None:
    product_code = synthesize_product_code(53, [1, 2, 3, 4, 5], revision="B")
    assert product_code.startswith("EB")
    product = parse_product_code(product_code)
    assert product.game_id == 53
    assert product.group_values[:5] == [1, 2, 3, 4, 5]


def test_synthesize_product_code_rejects_invalid_revision() -> None:
    with pytest.raises(ValueError, match="unsupported revision character"):
        synthesize_product_code(53, [1, 2, 3, 4, 5], revision="-")


def test_build_message_bytes_matches_unpacker_for_zuma_registration_code() -> None:
    assert build_message_bytes("4861598").hex() == "35a3811c2c235ffb1c3f83097c8c3aa321031f00"


def test_generate_for_entry_matches_listkg_for_zuma_deluxe_sample() -> None:
    entry = ListkgEntry(
        name="Zuma Deluxe",
        game_id=368,
        modulus_hex="32BB4BD2EF0B240DAAFE90A96F714D0066AF25",
        exponent_hex="D97D1C13AFBA935604FF3EE67E901D6168D01",
    )
    generated = generate_for_entry(entry, [1614])

    assert generated.registration_code == "4861598"
    assert generated.unlock_code == "FAADRAIAALEOE6PI7UV9J4AX69JPFZTIJ"


def test_render_reg_emits_hkcu_and_both_hklm_views() -> None:
    generated = GeneratedKey(
        game_id=368,
        game_name="Zuma Deluxe",
        group_values=[1614],
        registration_body="48615",
        registration_code="4861598",
        unlock_code="FAADRAIAALEOE6PI7UV9J4AX69JPFZTIJ",
    )

    registry_text = render_reg([generated])

    assert "[HKEY_CURRENT_USER\\SOFTWARE\\ReflexiveArcade\\368]" in registry_text
    assert "[HKEY_LOCAL_MACHINE\\SOFTWARE\\Wow6432Node\\ReflexiveArcade\\368]" in registry_text
    assert "[HKEY_LOCAL_MACHINE\\SOFTWARE\\ReflexiveArcade\\368]" in registry_text
    assert registry_text.count("\"RegistrationCode\"=\"4861598\"") == 3
    assert registry_text.count("\"UnlockCode\"=\"FAADRAIAALEOE6PI7UV9J4AX69JPFZTIJ\"") == 3


@pytest.mark.parametrize(("code", "title", "channel"), [
    ("3186-1100-5068-2039-9784-1", "Varmintz Deluxe", 0),
    ("A132-0063-4366-1720-0805-9", "Super Collapse 3", 21795),
])
def test_legacy_id_points_to_installer_recovery(code, title, channel, capsys):
    assert main(["keygen", code]) == 1
    captured = capsys.readouterr()
    assert not captured.out
    assert title in captured.err and f"channel {channel}" in captured.err
    assert "--identify" in captured.err and "--unwrap" in captured.err


def test_identify_preserves_e_type_support(capsys):
    code = synthesize_product_code(175, [1, 2, 3, 4, 5])
    assert main(["keygen", "--identify", "--json", code]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "family": "E", "game_id": 175, "game_name": "Varmintz Deluxe",
    }
