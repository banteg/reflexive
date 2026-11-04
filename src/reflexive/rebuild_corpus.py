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

from . import unwrap
from .extract_rutracker_installer import extract_installer, normalize_title
from .source_layout import repo_root


def file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def tree_digest(tree: Path) -> dict:
    """Hash relative paths and content, independent of timestamps and macOS filename normalization."""
    entries = []
    for base, directories, files in os.walk(tree, onerror=raise_walk_error):
        for name in directories + files:
            if (Path(base) / name).is_symlink():
                raise ValueError(f"unexpected symbolic link in restored tree: {Path(base) / name}")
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


def publish(tree: Path, target: Path):
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise ValueError(f"unexpected destination: {target}")
    if not target.exists():
        tree.rename(target)
        return
    libc = ctypes.CDLL(None, use_errno=True)
    swap = libc.renamex_np
    swap.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
    swap.restype = ctypes.c_int
    if swap(os.fsencode(tree), os.fsencode(target), 2):  # Darwin RENAME_SWAP
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(target))
    # tree now points at the old copy inside our private TemporaryDirectory.


def load_jobs(snapshot: Path, sweep: Path):
    data = json.loads(sweep.read_text())
    titles = {Path(row["root"]).parts[0] for row in data["ok_roots"] + data["unsupported_roots"]}
    names = {normalize_title(title): title for title in titles}
    records = json.loads(snapshot.read_text())["records"]
    keys = [normalize_title(row["file_name"]) for row in records]
    if len(keys) != len(set(keys)) or len(names) != len(titles) or set(keys) != set(names):
        raise ValueError("installer names and historical title roots must map one-to-one")
    for record, key in zip(records, keys, strict=True):
        name = record["file_name"]
        if Path(name).name != name or names[key] in {".", ".."}:
            raise ValueError("unexpected manifest path")
        yield {"file_name": name, "root": names[key], "installer_sha256": record["sha256"]}


def rebuild_one(job, source: Path, destination: Path):
    installer = source / job["file_name"]
    state = dict(job, outputs=[])
    try:
        if file_digest(installer) != job["installer_sha256"]:
            raise ValueError("installer SHA-256 mismatch")
        with tempfile.TemporaryDirectory(prefix=".reflexive-rebuild-", dir=destination.parent) as temp:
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
            records = sorted(unwrap.effective_records(inventory), key=lambda r: len(Path(r["root"]).parts))
            if not records:
                raise ValueError("no effective wrapper roots")
            prepared = []
            unsupported = []
            for index, record in enumerate(records):
                rel = Path(record["root"])
                parent = work / f"ready-{index}"
                result = unwrap.materialize_record(record, raw, parent, force=False)
                if result["status"] == "unsupported":
                    unsupported.append({"root": str(rel), "reason": result["reason"]})
                    continue
                if result["status"] != "ok":
                    raise ValueError(f"unexpected materialization result: {result}")
                game_exe = Path(result["output_executable"])
                exe = (parent / rel) / game_exe.name
                if not exe.is_file() or exe.stat().st_size == 0:
                    raise ValueError(f"missing game executable {rel / game_exe.name}")
                state["outputs"].append({"rel_path": (rel / game_exe.name).as_posix(),
                                         "sha256": file_digest(exe), "strategy": result["strategy"]})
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
                if file_digest(raw / entry["rel_path"]) != entry["sha256"]:
                    raise ValueError(f"game missing after composing nested roots: {entry['rel_path']}")
            state.update(tree_digest(raw))
            publish(raw, destination / job["root"])
            state["status"] = "published"
    except Exception as exc:
        state.update(status="failed", error=str(exc))
    return state


def previous_results(journal: Path):
    rows = {}
    if journal.exists():
        with journal.open() as stream:
            for line in stream:
                row = json.loads(line)
                rows[row["file_name"]] = row
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--journal", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--resume", action="store_true",
                        help="validate and skip published trees already recorded by this run, retry failures")
    args = parser.parse_args()
    source = args.source.resolve(strict=True)
    destination = args.destination.resolve(strict=True)
    if sys.platform != "darwin" or not source.is_dir() or not destination.is_dir():
        parser.error("requires macOS, an installer directory and an existing output directory")
    if source.is_relative_to(destination) or destination.is_relative_to(source):
        parser.error("source and destination directories must be separate")
    if not 1 <= args.workers <= 16:
        parser.error("--workers must be between 1 and 16")
    report_dir = repo_root() / "docs/generated/rutracker"
    jobs = list(load_jobs(report_dir / "installer_snapshot.json", report_dir / "unwrapper_sweep.json"))
    extras = {p.name for p in source.glob("*.exe")} - {j["file_name"] for j in jobs}
    if extras:
        parser.error(f"installer directory contains unmanifested executables: {sorted(extras)}")
    journal = args.journal.resolve()
    if journal.is_relative_to(destination) or journal.is_relative_to(source):
        parser.error("--journal must be outside the installer and published game directories")
    journal.parent.mkdir(parents=True, exist_ok=True)
    lock_path = destination.parent / f".{destination.name}.rebuild.lock"
    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if journal.exists() and not args.resume:
            parser.error("journal exists; use --resume or choose a fresh journal")
        completed = previous_results(journal)
        counts = Counter()
        pending = []
        for job in jobs:
            prior = completed.get(job["file_name"], {})
            if prior.get("installer_sha256") == job["installer_sha256"] and prior.get("root") == job["root"]:
                if prior["status"] == "published":
                    existing = destination / job["root"]
                    if existing.is_dir() and tree_digest(existing)["tree_sha256"] == prior["tree_sha256"]:
                        counts["published"] += 1
                        continue
                elif prior["status"] == "unsupported" and file_digest(source / job["file_name"]) == job["installer_sha256"]:
                    counts["unsupported"] += 1
                    continue
            pending.append(job)
        with journal.open("a", encoding="utf-8") as output, ProcessPoolExecutor(args.workers) as pool:
            futures = [pool.submit(rebuild_one, job, source, destination) for job in pending]
            for future in as_completed(futures):
                row = future.result()
                output.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n")
                output.flush()
                os.fsync(output.fileno())
                counts[row["status"]] += 1
                n = sum(counts.values())
                if n % 25 == 0 or row["status"] == "failed":
                    print(f"{n}/{len(jobs)} {dict(counts)} {row['root']}: {row.get('error', row['status'])}", flush=True)
        print(f"Final counts: {dict(counts)}. Journal: {journal}", flush=True)
        return int(bool(counts["failed"]))


if __name__ == "__main__":
    raise SystemExit(main())
