import hashlib
import json
import sys

import pytest

from reflexive import rebuild_corpus as rebuild


def test_interrupted_journal_preserves_valid_records_and_retries_incomplete_title(
    tmp_path,
):
    journal = tmp_path / "results.jsonl"
    row = {"file_name": "GameSetup.exe", "status": "published"}
    valid = json.dumps(row).encode()
    journal.write_bytes(valid + b'\n{"file_name":')
    assert rebuild.previous_results(journal) == {row["file_name"]: row}
    assert journal.read_bytes() == valid + b"\n"
    journal.write_bytes(valid)
    assert rebuild.previous_results(journal) == {row["file_name"]: row}
    assert journal.read_bytes() == valid + b"\n"
    journal.write_bytes(b"invalid\n" + valid)
    with pytest.raises(json.JSONDecodeError):
        rebuild.previous_results(journal)


@pytest.mark.skipif(
    sys.platform != "darwin", reason="publishing uses atomic Darwin directory exchange"
)
def test_failed_bare_game_keeps_existing_tree_and_retains_fresh_raw_separately(
    tmp_path, monkeypatch
):
    source = tmp_path / "installers"
    source.mkdir()
    (source / "GameSetup.exe").write_bytes(b"installer")
    final = tmp_path / "unwrapped"
    (final / "Game").mkdir(parents=True)
    (final / "Game" / "old.exe").write_bytes(b"old game")
    raw = tmp_path / "extracted"
    (raw / "Game").mkdir(parents=True)
    (raw / "Game" / "old-file").touch()
    job = {
        "file_name": "GameSetup.exe",
        "root": "Game",
        "installer_sha256": hashlib.sha256(b"installer").hexdigest(),
    }

    def extract(_installer, target, *, force):
        target.mkdir()
        (target / "game.exe").write_bytes(b"original installed game")

    monkeypatch.setattr(rebuild, "extract_installer", extract)
    monkeypatch.setattr(rebuild.unwrap, "build_scan", lambda _path: {"roots": []})
    result = rebuild.rebuild_one(job, source, final)
    assert result["status"] == "failed"
    assert (final / "Game" / "old.exe").read_bytes() == b"old game"
    kept = rebuild.retain_raw(job, source, raw, result)
    assert kept["status"] == "failed"
    assert kept["extracted"]["status"] == "published"
    assert (
        kept["extracted"]["tree_sha256"]
        == rebuild.tree_digest(raw / "Game")["tree_sha256"]
    )
    assert (raw / "Game" / "game.exe").read_bytes() == b"original installed game"
    assert not (raw / "Game" / "old-file").exists()
    assert rebuild.verify_receipt(job, source, final, kept) is None
    (raw / "Game" / "game.exe").write_bytes(b"changed bytes")
    assert "tree no longer matches" in rebuild.verify_receipt(job, source, final, kept)


def test_checksum_failure_cannot_replace_existing_game(tmp_path):
    game = tmp_path / "games" / "Game"
    game.mkdir(parents=True)
    (game / "still-playable").touch()
    (tmp_path / "GameSetup.exe").write_bytes(b"unexpected installer")
    result = rebuild.rebuild_one(
        {"file_name": "GameSetup.exe", "root": "Game", "installer_sha256": "0" * 64},
        tmp_path,
        game.parent,
    )
    assert result["status"] == "failed"
    assert (game / "still-playable").exists()


@pytest.mark.skipif(
    sys.platform != "darwin", reason="quarantine uses an exclusive Darwin rename"
)
def test_quarantine_follows_verified_raw_and_refuses_existing_target(tmp_path):
    active = tmp_path / "unwrapped"
    raw = tmp_path / "extracted" / "Game"
    archive = tmp_path / "quarantine"
    raw.mkdir(parents=True)
    (raw / "installed.exe").write_bytes(b"fresh")
    (active / "Game").mkdir(parents=True)
    (active / "Game" / "old.exe").write_bytes(b"previous")
    (archive / "Game").mkdir(parents=True)
    job = {"root": "Game", "file_name": "GameSetup.exe"}
    row = dict(
        job,
        status="failed",
        extracted={"status": "published", "root": str(raw), **rebuild.tree_digest(raw)},
    )
    journal = tmp_path / "move.jsonl"
    with journal.open("a") as stream:
        with pytest.raises(FileExistsError):
            rebuild.quarantine_old(job, row, active, archive, stream)
        assert (active / "Game" / "old.exe").exists()
        (archive / "Game").rmdir()
        assert (
            rebuild.quarantine_old(job, row, active, archive, stream) == "quarantined"
        )
    entries = [json.loads(line) for line in journal.read_text().splitlines()]
    assert [r["legacy_unwrapped"]["status"] for r in entries] == [
        "pending",
        "quarantined",
    ]
    assert not (active / "Game").exists()
    assert (archive / "Game" / "old.exe").read_bytes() == b"previous"
    with journal.open("a") as stream:
        assert (
            rebuild.quarantine_old(job, entries[0], active, archive, stream)
            == "quarantined"
        )


@pytest.mark.parametrize(
    "mismatch", [None, "title", "rel_path", "sha256", "size", "pe_timestamp"]
)
def test_archive_reference_requires_a_distinct_build_hash_and_matching_metadata(
    tmp_path, mismatch
):
    other = {"rel_path": "Game.exe", "sha256": "a" * 64, "size": 124, "pe_timestamp": 3}
    old = dict(other, sha256="b" * 64)
    row = {
        "rutracker_root": "Game",
        "archive_root": "Reflexive Arcade G/Game",
        "archive_primary": other,
        "rutracker_primary": old,
    }
    if mismatch == "title":
        row["archive_root"] = "Reflexive Arcade G/Other"
    elif mismatch == "rel_path":
        old["rel_path"] = "editor.exe"
    elif mismatch == "sha256":
        old["sha256"] = other["sha256"]
    elif mismatch in {"size", "pe_timestamp"}:
        old[mismatch] += 1
    manifest = tmp_path / "comparisons.json"
    manifest.write_text(json.dumps({"shared_records": [row]}))
    refs = rebuild.archive_references(manifest)
    assert bool(refs) == (mismatch is None)


@pytest.mark.parametrize("digest", rebuild.integrated.WRAPPED_LOADERS)
def test_retry_incomplete_detects_decrypted_children_that_still_use_the_sdk(digest):
    output = {"strategy": "static", "sha256": digest}
    row = {"status": "published", "outputs": [output]}
    assert rebuild.incomplete_recovery(row)
    output["sha256"] = "0" * 64
    assert not rebuild.incomplete_recovery(row)


def test_retry_incomplete_selects_unsupported_and_old_launcher_only_receipts(
    tmp_path, monkeypatch
):
    from concurrent.futures import ThreadPoolExecutor

    source, dest = tmp_path / "src", tmp_path / "ready"
    source.mkdir()
    dest.mkdir()
    journal = tmp_path / "runs.jsonl"
    jobs = [
        {"file_name": name + "Setup.exe", "root": name, "installer_sha256": "a" * 64}
        for name in ("Old", "Missing", "Chooser", "Failed")
    ]
    direct = {"strategy": "direct", "sha256": rebuild.integrated.RECHARGE_LAUNCHER}
    rows = [
        dict(jobs[0], status="published", outputs=[dict(direct, sha256="b" * 64)]),
        dict(
            jobs[1],
            status="unsupported",
            extracted={"status": "published", "root": "raw"},
        ),
        dict(jobs[2], status="published", outputs=[direct], tree_sha256="f" * 64),
        dict(jobs[3], status="failed", error="earlier failure"),
    ]
    journal.write_text("".join(json.dumps(row) + "\n" for row in rows))
    called = []

    def recover(job, *args):
        called.append(job["root"])
        return dict(
            job, status="published", outputs=[dict(direct, strategy="integrated")]
        )

    monkeypatch.setattr(rebuild.sys, "platform", "darwin")
    monkeypatch.setattr(
        rebuild.sys,
        "argv",
        [
            "rebuild",
            str(source),
            str(dest),
            "--journal",
            str(journal),
            "--workers",
            "1",
            "--retry-incomplete",
        ],
    )
    monkeypatch.setattr(rebuild, "load_jobs", lambda *_: iter(jobs))
    monkeypatch.setattr(rebuild, "ProcessPoolExecutor", ThreadPoolExecutor)
    monkeypatch.setattr(rebuild, "rebuild_one", recover)
    (dest / "Chooser").mkdir()
    with pytest.raises(SystemExit):
        rebuild.main()
    assert not called
    (dest / "Chooser").rmdir()
    assert rebuild.main() == 1  # The unrelated failed installer is still reported.
    assert called == ["Missing", "Chooser"]
    latest = rebuild.previous_results(journal, repair=False)
    assert latest["OldSetup.exe"] == rows[0]
    assert latest["FailedSetup.exe"] == rows[3]
    assert latest["MissingSetup.exe"]["extracted"] == rows[1]["extracted"]
    assert latest["ChooserSetup.exe"]["outputs"][0]["strategy"] == "integrated"
    assert rebuild.main() == 1
    assert called == ["Missing", "Chooser"]
