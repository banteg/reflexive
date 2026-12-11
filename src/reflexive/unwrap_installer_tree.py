from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import unwrap


@dataclass(frozen=True)
class UnwrapTreeResult:
    ok_roots: tuple[str, ...]
    unsupported_roots: tuple[str, ...]
    skipped_roots: tuple[str, ...]


def load_unwrapper_module() -> Any:
    return unwrap


def unwrap_extracted_tree(
    extracted_tree: Path,
    output_root: Path,
    *,
    force: bool,
    skip_existing: bool = False,
    bundle: bool = False,
) -> UnwrapTreeResult:
    extracted_tree = extracted_tree.resolve()
    output_root = output_root.resolve()
    unwrap.validate_output_root(extracted_tree, output_root)

    module = load_unwrapper_module()
    inventory = module.build_scan(extracted_tree)
    records = module.effective_records(inventory["roots"])
    if not records:
        raise RuntimeError(f"no effective wrapper roots found under {extracted_tree}")

    ok_roots: list[str] = []
    unsupported_roots: list[str] = []
    skipped_roots: list[str] = []
    roots = {extracted_tree / record["root"] for record in records}
    for record in sorted(records, key=lambda item: len(Path(item["root"]).parts)):
        summary = module.materialize_record(
            record,
            extracted_tree,
            output_root,
            force=force,
            skip_existing=skip_existing,
            roots=roots,
            single_title=not bundle,
        )
        if summary["status"] == "unsupported":
            unsupported_roots.append(str(record["root"]))
            continue
        if summary["status"] == "skipped_existing":
            skipped_roots.append(str(record["root"]))
            continue
        ok_roots.append(str(record["root"]))

    return UnwrapTreeResult(
        ok_roots=tuple(ok_roots),
        unsupported_roots=tuple(unsupported_roots),
        skipped_roots=tuple(skipped_roots),
    )
