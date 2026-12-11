from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from reflexive.extract_rutracker_installer import (
    SKIPPED_EXISTING,
    UNWRAPPED_REUSED_EXTRACTED,
    canonical_title,
    extract_and_optionally_unwrap,
)
import reflexive.extract_rutracker_installer as extract_rutracker_installer


def test_skip_existing_extracted_root_avoids_reextract(tmp_path: Path, monkeypatch) -> None:
    installer_path = tmp_path / "AlienSkySetup.exe"
    installer_path.write_bytes(b"setup")
    extracted_root = tmp_path / "Alien Sky"
    extracted_root.mkdir()

    called = {"extract": False}

    def fake_extract_installer(*args, **kwargs):
        called["extract"] = True
        raise AssertionError("extract_installer should not run")

    monkeypatch.setattr(extract_rutracker_installer, "extract_installer", fake_extract_installer)

    status = extract_and_optionally_unwrap(
        installer_path,
        extracted_root,
        force=False,
        skip_existing=True,
        archive_titles={},
        metadata_titles={},
        unwrap_after=False,
        keep_extracted=False,
        unwrapped_output_root=None,
    )

    assert status == SKIPPED_EXISTING
    assert called["extract"] is False


def test_canonical_title_prefers_metadata_titles() -> None:
    title = canonical_title(
        Path("Around3DSetup.exe"),
        archive_titles={"around3d": "Around 3 D"},
        metadata_titles={"around3d": "Around 3D"},
    )

    assert title == "Around 3D"


def test_skip_existing_reuses_extracted_tree_for_unwrap(tmp_path: Path, monkeypatch) -> None:
    installer_path = tmp_path / "AlienSkySetup.exe"
    installer_path.write_bytes(b"setup")
    extracted_root = tmp_path / "Alien Sky"
    extracted_root.mkdir()
    unwrapped_root = tmp_path / "unwrapped" / "Alien Sky"

    called = {"extract": False, "unwrap": False}

    def fake_extract_installer(*args, **kwargs):
        called["extract"] = True
        raise AssertionError("extract_installer should not run")

    def fake_unwrap_extracted_tree(source_root: Path, output_root: Path, *, force: bool, skip_existing: bool):
        called["unwrap"] = True
        assert source_root == extracted_root
        assert output_root == unwrapped_root
        assert force is False
        assert skip_existing is True
        return SimpleNamespace(ok_roots=("game",), unsupported_roots=(), skipped_roots=())

    monkeypatch.setattr(extract_rutracker_installer, "extract_installer", fake_extract_installer)
    monkeypatch.setattr(extract_rutracker_installer, "unwrap_extracted_tree", fake_unwrap_extracted_tree)

    status = extract_and_optionally_unwrap(
        installer_path,
        extracted_root,
        force=False,
        skip_existing=True,
        archive_titles={},
        metadata_titles={},
        unwrap_after=True,
        keep_extracted=False,
        unwrapped_output_root=unwrapped_root,
    )

    assert status == UNWRAPPED_REUSED_EXTRACTED
    assert called["extract"] is False
    assert called["unwrap"] is True


def test_skip_existing_reuses_extracted_tree_with_nested_skips(tmp_path: Path, monkeypatch) -> None:
    installer_path = tmp_path / "GekkoMahjongSetup.exe"
    installer_path.write_bytes(b"setup")
    extracted_root = tmp_path / "Gekko Mahjong"
    extracted_root.mkdir()
    unwrapped_root = tmp_path / "unwrapped" / "Gekko Mahjong"

    seen: dict[str, object] = {}

    def fake_unwrap_extracted_tree(source_root: Path, output_root: Path, *, force: bool, skip_existing: bool):
        seen["source_root"] = source_root
        seen["output_root"] = output_root
        seen["force"] = force
        seen["skip_existing"] = skip_existing
        return SimpleNamespace(ok_roots=(), unsupported_roots=(), skipped_roots=(".", "Data/System"))

    monkeypatch.setattr(extract_rutracker_installer, "unwrap_extracted_tree", fake_unwrap_extracted_tree)

    status = extract_and_optionally_unwrap(
        installer_path,
        extracted_root,
        force=False,
        skip_existing=True,
        archive_titles={},
        metadata_titles={},
        unwrap_after=True,
        keep_extracted=True,
        unwrapped_output_root=unwrapped_root,
    )

    assert status == SKIPPED_EXISTING
    assert seen == {
        "source_root": extracted_root.resolve(),
        "output_root": unwrapped_root.resolve(),
        "force": False,
        "skip_existing": True,
    }


def test_nested_game_preserves_assets_above_wrapper_and_omits_outer_support(tmp_path, monkeypatch):
    from reflexive import unwrap
    from reflexive.unwrap_installer_tree import unwrap_extracted_tree

    source = tmp_path / "raw"
    output = tmp_path / "ready"
    (source / "bin").mkdir(parents=True)
    (source / "bin/game.exe").write_bytes(b"game")
    (source / "data/levels").mkdir(parents=True)
    (source / "data/levels/one").write_bytes(b"level")
    (source / "ReflexiveArcade").mkdir()
    (source / "ReflexiveArcade/unins000.exe").touch()
    monkeypatch.setattr(unwrap, "build_scan", lambda _: {"roots": [direct_record(source, "bin")]})

    result = unwrap_extracted_tree(source, output, force=False)
    assert result.ok_roots == ("bin",)
    assert (output / "data/levels/one").read_bytes() == b"level"
    assert (output / "bin/game.exe").read_bytes() == b"game"
    assert not (output / "ReflexiveArcade").exists()


def direct_record(source, root):
    return {
        "root": root,
        "layout_label": "other",
        "primary_wrapper_binary": None,
        "binary_candidates": [
            {"role": "top_level_exe", "looks_like_wrapper_binary": False, "path": str(source / root / "game.exe")}
        ],
    }


def test_parent_and_nested_game_avoid_treating_fresh_files_as_existing(tmp_path, monkeypatch):
    from reflexive import unwrap
    from reflexive.unwrap_installer_tree import unwrap_extracted_tree

    source = tmp_path / "raw"
    output = tmp_path / "ready"
    (source / "Data/System/ReflexiveArcade").mkdir(parents=True)
    (source / "Data/System/ReflexiveArcade/Arcade.dat").touch()
    (source / "Data/System/game.exe").write_bytes(b"inner")
    (source / "game.exe").write_bytes(b"outer")
    records = [direct_record(source, "Data/System"), direct_record(source, ".")]
    # As in Gekko Mahjong, the outer wrapper has a helper and an existing EXE.
    records[1]["primary_wrapper_binary"] = {"role": "support_exe"}
    monkeypatch.setattr(unwrap, "build_scan", lambda _: {"roots": records})
    result = unwrap_extracted_tree(source, output, force=False)
    assert result.ok_roots == (".", "Data/System")
    assert (output / "game.exe").read_bytes() == b"outer"
    assert (output / "Data/System/game.exe").read_bytes() == b"inner"
    assert not (output / "Data/System/ReflexiveArcade").exists()
    repeated = unwrap_extracted_tree(source, output, force=False, skip_existing=True)
    assert repeated.skipped_roots == result.ok_roots


def test_directory_names_preserve_variants_and_keep_display_titles():
    from reflexive.extract_rutracker_installer import installer_directory

    titles = {"zuma": "Zuma", "zumadeluxe": "Zuma", "elf": "Elf 1/7: The Last Insult?"}
    assert installer_directory(Path("ZumaSetup.exe"), {}, titles) == "Zuma"
    assert installer_directory(Path("ZumaDeluxeSetup.exe"), {}, titles) == "Zuma Deluxe"
    assert installer_directory(Path("ElfSetup.exe"), {}, titles) == "Elf 1-7 - The Last Insult"
    assert canonical_title(Path("ElfSetup.exe"), {}, titles) == titles["elf"]


def test_batch_checks_for_destination_collisions_before_extraction(tmp_path):
    import pytest

    installers = tmp_path / "src"
    installers.mkdir()
    for name in ("AbSetup.exe", "CdSetup.exe"):
        (installers / name).touch()
    with pytest.raises(ValueError, match="same game directory"):
        extract_rutracker_installer.extract_all_installers(
            installers,
            tmp_path / "raw",
            force=True,
            skip_existing=False,
            archive_titles={},
            metadata_titles={"ab": "Title?", "cd": "Title"},
            unwrap_after=True,
            keep_extracted=False,
            unwrapped_root=tmp_path / "ready",
        )
    assert not (tmp_path / "ready").exists()


def test_repack_outer_assets_are_scoped_to_recovered_titles(tmp_path, monkeypatch):
    from reflexive import unwrap
    from reflexive.unwrap_installer_tree import unwrap_extracted_tree

    source, output = tmp_path / "bundle", tmp_path / "output"
    (source / "Title/bin").mkdir(parents=True)
    (source / "Title/bin/game.exe").write_bytes(b"game")
    (source / "Title/levels.dat").write_bytes(b"levels")
    (source / "Other").mkdir()
    (source / "Other/unrelated").touch()
    monkeypatch.setattr(unwrap, "build_scan", lambda _: {"roots": [direct_record(source, "Title/bin")]})
    result = unwrap_extracted_tree(source, output, force=False, bundle=True)
    assert result.ok_roots == ("Title/bin",)
    assert (output / "Title/levels.dat").read_bytes() == b"levels"
    assert not (output / "Other").exists()


def test_skip_existing_unwrapped_root_without_kept_install(tmp_path):
    output = tmp_path / "output"
    output.mkdir()
    (output / "game.exe").write_bytes(b"previous")
    result = extract_and_optionally_unwrap(
        tmp_path / "GameSetup.exe",
        tmp_path / "raw",
        force=False,
        skip_existing=True,
        archive_titles={},
        metadata_titles={},
        unwrap_after=True,
        keep_extracted=False,
        unwrapped_output_root=output,
    )
    assert result == SKIPPED_EXISTING
    assert (output / "game.exe").read_bytes() == b"previous"
