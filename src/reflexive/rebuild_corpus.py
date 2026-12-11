"""Re-extract the pinned RuTracker installers and atomically replace each verified game tree (macOS)."""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import fcntl
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unicodedata
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import pefile

from . import integrated, unwrap
from .extract_rutracker_installer import extract_installer, normalize_title
from .source_layout import repo_root


def incomplete_recovery(row: dict) -> bool:
    """Identify old launcher-only trees and decrypted games that still use the SDK."""
    if row["status"] == "unsupported":
        return True
    return row["status"] == "published" and any(
        (
            item["strategy"] == "direct"
            and item["sha256"] in {integrated.RECHARGE_LAUNCHER, integrated.VOID_WAR_LAUNCHER}
        )
        or (item["strategy"] == "static" and item["sha256"] in integrated.WRAPPED_LOADERS)
        for item in row["outputs"]
    )


def file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def tree_digest(tree: Path) -> dict:
    """Hash relative paths and content, independent of timestamps and macOS filename normalization."""
    entries = []
    for base, directories, files in os.walk(tree, onerror=raise_walk_error):
        for name in directories + files:
            if (Path(base) / name).is_symlink():
                raise ValueError(
                    f"unexpected symbolic link in restored tree: {Path(base) / name}"
                )
        for name in files:
            if name == ".DS_Store" or name.startswith("._"):
                continue
            path = Path(base) / name
            relative = unicodedata.normalize("NFC", path.relative_to(tree).as_posix())
            entries.append((relative, path))
    digest = hashlib.sha256()
    size = 0
    for relative, path in sorted(entries):
        size += path.stat().st_size
        digest.update(relative.encode() + b"\0" + bytes.fromhex(file_digest(path)))
    return {"files": len(entries), "bytes": size, "tree_sha256": digest.hexdigest()}


def raise_walk_error(error: OSError):
    raise error


def rename_with_flags(tree: Path, target: Path, flags: int):
    libc = ctypes.CDLL(None, use_errno=True)
    swap = libc.renamex_np
    swap.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
    swap.restype = ctypes.c_int
    if swap(os.fsencode(tree), os.fsencode(target), flags):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(target))


def publish(tree: Path, target: Path):
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise ValueError(f"unexpected destination: {target}")
    # Darwin RENAME_SWAP leaves the previous tree in the private staging directory.
    # For a new directory RENAME_EXCL refuses concurrent creation at the destination.
    rename_with_flags(tree, target, 2 if target.exists() else 4)


def load_jobs(snapshot: Path, sweep: Path):
    data = json.loads(sweep.read_text())
    titles = {
        Path(row["root"]).parts[0]
        for row in data["ok_roots"] + data["unsupported_roots"]
    }
    names = {normalize_title(title): title for title in titles}
    records = json.loads(snapshot.read_text())["records"]
    keys = [normalize_title(row["file_name"]) for row in records]
    if (
        len(keys) != len(set(keys))
        or len(names) != len(titles)
        or set(keys) != set(names)
    ):
        raise ValueError(
            "installer names and historical title roots must map one-to-one"
        )
    for record, key in zip(records, keys, strict=True):
        name = record["file_name"]
        if Path(name).name != name or names[key] in {".", ".."}:
            raise ValueError("unexpected manifest path")
        yield {
            "file_name": name,
            "root": names[key],
            "installer_sha256": record["sha256"],
        }


def archive_references(comparisons: Path):
    eligible = {}
    for row in json.loads(comparisons.read_text())["shared_records"]:
        old, other = row["rutracker_primary"], row["archive_primary"]
        title = row["rutracker_root"]
        if (
            not old
            or not other
            or normalize_title(title) != normalize_title(Path(row["archive_root"]).name)
        ):
            continue
        if (
            old["rel_path"].casefold() != other["rel_path"].casefold()
            or old["sha256"] == other["sha256"]
            or old["size"] != other["size"]
            or other["pe_timestamp"] is None
            or old["pe_timestamp"] != other["pe_timestamp"]
        ):
            continue
        eligible[title] = {
            key: other[key] for key in ("rel_path", "sha256", "size", "pe_timestamp")
        }
        eligible[title]["archive_root"] = row["archive_root"]
    return eligible


def materialize_verified(record, raw, parent, reference):
    try:
        return unwrap.materialize_record(record, raw, parent, force=False)
    except RuntimeError as exc:
        if not reference or "entrypoint code is not plausible x86" not in str(exc):
            raise
        rel = Path(record["root"])
        strategy = unwrap.choose_strategy(record, raw / rel)
        if (
            strategy.kind != "static"
            or not strategy.output_executable_name
            or not strategy.child_payload
            or (rel / strategy.output_executable_name).as_posix().casefold()
            != reference["rel_path"].casefold()
            or strategy.child_payload.stat().st_size != reference["size"]
        ):
            raise
        with pefile.PE(str(strategy.child_payload), fast_load=True) as image:
            if image.FILE_HEADER.TimeDateStamp != reference["pe_timestamp"]:
                raise
        return unwrap.materialize_record(
            record, raw, parent, force=False, reference_sha256=reference["sha256"]
        )


def rebuild_one(job, source: Path, destination: Path, reference=None):
    installer = source / job["file_name"]
    state = dict(job, outputs=[])
    try:
        if file_digest(installer) != job["installer_sha256"]:
            raise ValueError("installer SHA-256 mismatch")
        with tempfile.TemporaryDirectory(
            prefix=".reflexive-rebuild-", dir=destination.parent
        ) as temp:
            work = Path(temp).resolve()
            raw = work / "raw"
            # Keep innoextract's scratch on the destination filesystem; no cross-volume move of assets.
            previous_tmp = tempfile.tempdir
            try:
                tempfile.tempdir = str(work)
                with open(os.devnull, "w") as sink, contextlib.redirect_stdout(sink):
                    extract_installer(installer, raw, force=False)
            finally:
                tempfile.tempdir = previous_tmp
            inventory = unwrap.build_scan(raw)["roots"]
            records = sorted(
                unwrap.effective_records(inventory),
                key=lambda r: len(Path(r["root"]).parts),
            )
            if not records:
                raise ValueError("no effective wrapper roots")
            prepared = []
            unsupported = []
            for index, record in enumerate(records):
                rel = Path(record["root"])
                parent = work / f"ready-{index}"
                result = materialize_verified(record, raw, parent, reference)
                if result["status"] == "unsupported":
                    unsupported.append({"root": str(rel), "reason": result["reason"]})
                    continue
                if result["status"] != "ok":
                    raise ValueError(f"unexpected materialization result: {result}")
                game_exe = Path(result["output_executable"])
                exe = (parent / rel) / game_exe.name
                if not exe.is_file() or exe.stat().st_size == 0:
                    raise ValueError(f"missing game executable {rel / game_exe.name}")
                state["outputs"].append(
                    {
                        "rel_path": (rel / game_exe.name).as_posix(),
                        "sha256": file_digest(exe),
                        "strategy": result["strategy"],
                    }
                )
                method = result.get("code_check_method")
                if method:
                    state["outputs"][-1]["validation"] = method
                if result.get("game_binaries"):
                    state["outputs"][-1]["game_binaries"] = {
                        (rel / name).as_posix(): file_digest(parent / rel / name)
                        for name in result["game_binaries"]
                    }
                if method == "reference_sha256":
                    if state["outputs"][-1]["sha256"] != reference["sha256"]:
                        raise ValueError(
                            "materialized output differs from independent reference"
                        )
                    state["outputs"][-1]["archive_reference"] = reference
                prepared.append((rel, parent / rel))
            if unsupported:
                return dict(state, status="unsupported", unsupported=unsupported)
            # Retain installer assets above/beside nested wrapper roots. For overlapping roots the
            # parent is installed first so the nested game is replaced with its own verified output.
            for rel, clean in prepared:
                place = raw / rel
                shutil.rmtree(place)
                clean.rename(place)
            effective = {rel for rel, _ in prepared}
            for record in inventory:
                rel = Path(record["root"])
                support = raw / rel / "ReflexiveArcade"
                if rel not in effective and support.is_dir():
                    shutil.rmtree(support)
            for entry in state["outputs"]:
                binaries = {entry["rel_path"]: entry["sha256"], **entry.get("game_binaries", {})}
                for path, digest in binaries.items():
                    if file_digest(raw / path) != digest:
                        raise ValueError(f"game missing after composing nested roots: {path}")
            state.update(tree_digest(raw))
            publish(raw, destination / job["root"])
            state["status"] = "published"
    except Exception as exc:  # noqa: BLE001 -- isolate one installer failure from the remaining corpus
        if state.get("status") == "published":
            state["cleanup_warning"] = str(exc)
        else:
            state.update(status="failed", error=str(exc))
    return state


def previous_results(journal: Path, *, repair=True):
    rows = {}
    if journal.exists():
        with journal.open("r+b" if repair else "rb") as stream:
            while True:
                start = stream.tell()
                line = stream.readline()
                if not line:
                    break
                if line.endswith(b"\n") or not repair:
                    row = json.loads(line)
                else:
                    # Only an interrupted final write can be discarded. Earlier corruption is fatal.
                    try:
                        row = json.loads(line)
                    except (json.JSONDecodeError, UnicodeDecodeError):
                        stream.truncate(start)
                        break
                    stream.write(b"\n")
                rows[row["file_name"]] = row
    return rows


def retain_raw(job, source, root, prior):
    """Preserve the normal extracted installation for a game without a validated bare executable."""
    row = dict(prior)
    row.pop("extracted", None)
    try:
        installer = source / job["file_name"]
        if file_digest(installer) != job["installer_sha256"]:
            raise ValueError("installer SHA-256 mismatch")
        with tempfile.TemporaryDirectory(
            prefix=".reflexive-extracted-", dir=root.parent
        ) as scratch:
            raw = Path(scratch).resolve() / "raw"
            with open(os.devnull, "w") as sink, contextlib.redirect_stdout(sink):
                extract_installer(installer, raw, force=False)
            verified = tree_digest(raw)
            publish(raw, root / job["root"])
            row["extracted"] = {
                "status": "published",
                "root": str(root / job["root"]),
                **verified,
            }
    except Exception as exc:  # noqa: BLE001 -- isolate one installer failure from the remaining corpus
        if row.get("extracted", {}).get("status") == "published":
            row["extracted"]["cleanup_warning"] = str(exc)
        else:
            row["extracted"] = {"status": "failed", "error": str(exc)}
    return row


def finish_retention(args, jobs, source, destination, journal, completed):
    target = args.retain_exceptions.resolve()
    for other in (source, destination):
        if target.is_relative_to(other) or other.is_relative_to(target):
            raise ValueError("raw extracted installations require a separate directory")
    if set(completed) != {job["file_name"] for job in jobs}:
        raise ValueError(
            "raw retention requires a completed attempt for every installer"
        )
    target.mkdir(parents=True, exist_ok=True)
    pending = []
    for job in jobs:
        prior = completed[job["file_name"]]
        if (
            prior["installer_sha256"] != job["installer_sha256"]
            or prior["root"] != job["root"]
        ):
            raise ValueError(f"journal mismatch for {job['file_name']}")
        if prior["status"] == "published":
            continue
        old = prior.get("extracted", {})
        existing = target / job["root"]
        if (
            old.get("status") == "published"
            and old.get("root") == str(existing)
            and existing.is_dir()
            and tree_digest(existing)["tree_sha256"] == old["tree_sha256"]
        ):
            continue
        pending.append((job, prior))
    errors = 0
    with (
        journal.open("a", encoding="utf-8") as output,
        ProcessPoolExecutor(args.workers) as pool,
    ):
        futures = [
            pool.submit(retain_raw, job, source, target, prior)
            for job, prior in pending
        ]
        for future in as_completed(futures):
            row = future.result()
            record_result(output, row)
            if row["extracted"]["status"] != "published":
                errors += 1
                print(
                    f"failed to retain {row['root']}: {row['extracted']['error']}",
                    flush=True,
                )
    print(f"Raw retention: {len(pending) - errors} fresh, {errors} failures")
    return int(bool(errors))


def record_result(output, row):
    output.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n")
    output.flush()
    os.fsync(output.fileno())


def quarantine_old(job, prior, active, quarantine, journal):
    if prior["status"] == "published":
        raise ValueError("refusing to move a verified active game")
    raw = prior.get("extracted") or {}
    if (
        raw.get("status") != "published"
        or tree_digest(Path(raw["root"]))["tree_sha256"] != raw["tree_sha256"]
    ):
        raise ValueError(f"{job['root']} has no verified raw replacement")
    original = active / job["root"]
    away = quarantine / job["root"]
    if original.is_symlink() or away.is_symlink():
        raise ValueError("refusing to quarantine symbolic links")
    receipt = prior.get("legacy_unwrapped")
    if receipt and (
        receipt["original_path"] != str(original)
        or receipt.get("path", str(away)) != str(away)
    ):
        raise ValueError("prior quarantine receipt points elsewhere")
    if not receipt and away.exists():
        raise FileExistsError(f"quarantine target already exists: {away}")
    if not receipt and not original.exists():
        record_result(
            journal,
            dict(
                prior,
                legacy_unwrapped={"status": "absent", "original_path": str(original)},
            ),
        )
        return "absent"
    if not receipt:
        receipt = {
            "status": "pending",
            "original_path": str(original),
            "path": str(away),
            **tree_digest(original),
        }
        record_result(journal, dict(prior, legacy_unwrapped=receipt))
    if receipt["status"] == "absent":
        if original.exists() or away.exists():
            raise FileExistsError(f"new content appeared at {original} or {away}")
        return "absent"
    if original.exists():
        if (
            receipt["status"] != "pending"
            or away.exists()
            or tree_digest(original)["tree_sha256"] != receipt["tree_sha256"]
        ):
            raise ValueError(f"quarantine conflict for {job['root']}")
        rename_with_flags(original, away, 4)  # RENAME_EXCL, same-volume move
    if tree_digest(away)["tree_sha256"] != receipt["tree_sha256"]:
        raise ValueError(f"quarantine digest mismatch: {away}")
    if receipt["status"] != "quarantined":
        record_result(
            journal, dict(prior, legacy_unwrapped=dict(receipt, status="quarantined"))
        )
    return "quarantined"


def verify_receipt(job, source, destination, prior):
    try:
        if (
            prior["installer_sha256"] != job["installer_sha256"]
            or prior["root"] != job["root"]
        ):
            raise ValueError("receipt does not match the pinned source manifest")
        if file_digest(source / job["file_name"]) != job["installer_sha256"]:
            raise ValueError(
                "source installer SHA-256 differs from the pinned snapshot"
            )
        published = prior["status"] == "published"
        checks = []
        if published:
            tree = destination / job["root"]
            for game in prior["outputs"]:
                if file_digest(tree / game["rel_path"]) != game["sha256"]:
                    raise ValueError(f"game executable has changed: {game['rel_path']}")
            checks.append((tree, prior))
        raw = prior.get("extracted", {})
        if raw.get("status") == "published":
            checks.append((Path(raw["root"]), raw))
        elif not published:
            raise ValueError("no verified raw installation for this exceptional title")
        legacy = prior.get("legacy_unwrapped")
        if legacy:
            if (not published and (destination / job["root"]).exists()) or legacy[
                "status"
            ] not in {"absent", "quarantined"}:
                raise ValueError(
                    "legacy output still active or its move was interrupted"
                )
            if legacy["status"] == "quarantined":
                checks.append((Path(legacy["path"]), legacy))
        for tree, expected in checks:
            if tree_digest(tree) != {
                k: expected[k] for k in ("tree_sha256", "bytes", "files")
            }:
                raise ValueError(f"tree no longer matches the receipt: {tree}")
        return None
    except (KeyError, OSError, ValueError) as exc:
        return f"{job['root']}: {exc}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--journal", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument(
        "--archive-reference",
        type=Path,
        metavar="COMPARISON_JSON",
        help="on a rejected entrypoint, allow exact matching bytes from an independently inventoried Archive build",
    )
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--resume",
        action="store_true",
        help="validate and skip published trees already recorded by this run, retry failures",
    )
    modes.add_argument(
        "--retry-failed",
        action="store_true",
        help="retry just the failed installers from a completed pass after fixing an extractor",
    )
    modes.add_argument(
        "--retry-incomplete",
        action="store_true",
        help="retry unsupported installers, launcher-only trees and games that still use the embedded SDK",
    )
    modes.add_argument(
        "--verify",
        action="store_true",
        help="read back and verify all installers and resulting unwrapped or retained raw trees",
    )
    modes.add_argument(
        "--retain-exceptions",
        type=Path,
        metavar="EXTRACTED_ROOT",
        help="use a completed journal to publish full original installations for exceptional titles",
    )
    modes.add_argument(
        "--quarantine-old",
        type=Path,
        metavar="QUARANTINE_ROOT",
        help="move unverified prior trees out of the active collection after raw retention",
    )
    args = parser.parse_args()
    source = args.source.resolve(strict=True)
    destination = args.destination.resolve(strict=True)
    if sys.platform != "darwin" or not source.is_dir() or not destination.is_dir():
        parser.error(
            "requires macOS, an installer directory and an existing output directory"
        )
    if source.is_relative_to(destination) or destination.is_relative_to(source):
        parser.error("source and destination directories must be separate")
    if not 1 <= args.workers <= 16:
        parser.error("--workers must be between 1 and 16")
    report_dir = repo_root() / "docs/generated/rutracker"
    jobs = list(
        load_jobs(
            report_dir / "installer_snapshot.json", report_dir / "unwrapper_sweep.json"
        )
    )
    extras = {p.name for p in source.glob("*.exe")} - {j["file_name"] for j in jobs}
    if extras:
        parser.error(
            f"installer directory contains unmanifested executables: {sorted(extras)}"
        )
    journal = args.journal.resolve()
    if journal.is_relative_to(destination) or journal.is_relative_to(source):
        parser.error(
            "--journal must be outside the installer and published game directories"
        )
    journal.parent.mkdir(parents=True, exist_ok=True)
    lock_path = destination.parent / f".{destination.name}.rebuild.lock"
    with lock_path.open("r" if args.verify else "a") as lock:
        mode = fcntl.LOCK_SH if args.verify else fcntl.LOCK_EX
        fcntl.flock(lock, mode | fcntl.LOCK_NB)
        if journal.exists() and not (
            args.resume
            or args.retry_failed
            or args.retry_incomplete
            or args.retain_exceptions
            or args.quarantine_old
            or args.verify
        ):
            parser.error("journal exists; use --resume or choose a fresh journal")
        completed = previous_results(journal, repair=not args.verify)
        if args.retain_exceptions:
            return finish_retention(args, jobs, source, destination, journal, completed)
        if (args.retry_failed or args.retry_incomplete or args.quarantine_old or args.verify) and set(
            completed
        ) != {job["file_name"] for job in jobs}:
            parser.error("this mode requires a completed attempt for every installer")
        if args.quarantine_old:
            quarantine = args.quarantine_old.resolve()
            for other in (source, destination):
                if quarantine.is_relative_to(other) or other.is_relative_to(quarantine):
                    parser.error(
                        "quarantine must be separate from installers and active outputs"
                    )
            quarantine.mkdir(parents=True, exist_ok=True)
            counts = Counter()
            with journal.open("a", encoding="utf-8") as output:
                for job in jobs:
                    row = completed[job["file_name"]]
                    if row["status"] == "published":
                        continue
                    if (
                        row["root"] != job["root"]
                        or row["installer_sha256"] != job["installer_sha256"]
                    ):
                        raise ValueError(
                            "quarantine receipt does not match pinned manifest"
                        )
                    counts[
                        quarantine_old(job, row, destination, quarantine, output)
                    ] += 1
            print(f"Legacy unwrapped outputs: {dict(counts)}")
            return 0
        if args.verify:
            with ProcessPoolExecutor(args.workers) as pool:
                checks = [
                    pool.submit(
                        verify_receipt,
                        job,
                        source,
                        destination,
                        completed[job["file_name"]],
                    )
                    for job in jobs
                ]
                errors = [
                    failure
                    for future in as_completed(checks)
                    if (failure := future.result())
                ]
            for failure in sorted(errors):
                print(failure, file=sys.stderr)
            print(
                f"Verified {len(jobs) - len(errors)}/{len(jobs)} installer and output trees"
            )
            return int(bool(errors))
        counts = Counter()
        pending = []
        for job in jobs:
            prior = completed.get(job["file_name"], {})
            if args.retry_incomplete:
                if any(prior.get(key) != value for key, value in job.items()):
                    parser.error(f"journal does not match pinned job: {job['file_name']}")
                if incomplete_recovery(prior):
                    existing = destination / job["root"]
                    if existing.exists() and (
                        prior["status"] != "published"
                        or tree_digest(existing)["tree_sha256"] != prior["tree_sha256"]
                    ):
                        parser.error(f"refusing to replace an unverified tree: {existing}")
                    pending.append(job)
                else:
                    counts[prior["status"]] += 1
                continue
            if (
                prior.get("installer_sha256") == job["installer_sha256"]
                and prior.get("root") == job["root"]
            ):
                if args.retry_failed and prior["status"] in {
                    "published",
                    "unsupported",
                }:
                    counts[prior["status"]] += 1
                    continue
                if prior["status"] == "published":
                    existing = destination / job["root"]
                    if (
                        existing.is_dir()
                        and tree_digest(existing)["tree_sha256"] == prior["tree_sha256"]
                    ):
                        counts["published"] += 1
                        continue
                elif (
                    prior["status"] == "unsupported"
                    and file_digest(source / job["file_name"])
                    == job["installer_sha256"]
                ):
                    counts["unsupported"] += 1
                    continue
            pending.append(job)
        with (
            journal.open("a", encoding="utf-8") as output,
            ProcessPoolExecutor(args.workers) as pool,
        ):
            references = (
                archive_references(args.archive_reference)
                if args.archive_reference
                else {}
            )
            futures = [
                pool.submit(
                    rebuild_one, job, source, destination, references.get(job["root"])
                )
                for job in pending
            ]
            for future in as_completed(futures):
                row = future.result()
                older = completed.get(row["file_name"], {})
                for key in ("extracted", "legacy_unwrapped"):
                    if key in older:
                        row[key] = older[key]
                record_result(output, row)
                counts[row["status"]] += 1
                n = sum(counts.values())
                if n % 25 == 0 or row["status"] == "failed":
                    print(
                        f"{n}/{len(jobs)} {dict(counts)} {row['root']}: {row.get('error', row['status'])}",
                        flush=True,
                    )
        print(f"Final counts: {dict(counts)}. Journal: {journal}", flush=True)
        return int(bool(counts["failed"]))


if __name__ == "__main__":
    raise SystemExit(main())
