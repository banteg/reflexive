"""Read wrapper metadata from an extracted game without writing a game tree."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from . import unwrap


def inspect_root(directory: Path, record: dict[str, Any]) -> dict[str, Any]:
    root = directory / record["root"]
    strategy = unwrap.choose_strategy(record, root)
    child = unwrap.choose_child_payload(root)
    config = unwrap.choose_config_path(root)
    result = {
        "root": str(root),
        "strategy": strategy.kind,
        "reason": strategy.reason,
        "child_payload": str(child) if child else None,
        "config_path": str(config) if config else None,
        "config": None,
    }
    if config is not None and not config.stat().st_size:
        result["config"] = {}
    elif strategy.kind == "static" and config is not None and child is not None:
        material = unwrap.derive_seed_material(config, child, root, strategy.wrapper_binary)
        result["config"] = unwrap.parse_config(material.decrypted_config)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Locate game payloads and decode RAW_002 settings as JSON without writing files."
    )
    parser.add_argument("directory", type=Path, help="Extracted game directory including its wrapper files")
    directory = parser.parse_args(argv).directory.resolve()
    if not directory.is_dir():
        parser.error(f"expected an extracted game directory: {directory}")
    try:
        records = unwrap.effective_records(unwrap.build_scan(directory)["roots"])
        if not records:
            parser.error("no wrapper found; use the original extracted directory before unwrapping")
        report = [inspect_root(directory, record) for record in records]
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))
    return 0
