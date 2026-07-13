from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .exporter import DEFAULT_MAX_SHAPES_PER_FILE, export_layergroup, export_livery
from .parser import ParseError
from .resource_scanner import scan_save_root


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fh-livery-inspector",
        description="Read-only FH4/FH5/FH6 livery and vinyl-group inspector.",
    )
    subcommands = parser.add_subparsers(dest="command", required=True)

    livery = subcommands.add_parser("livery", help="export one Livery resource by projection surface")
    livery.add_argument("source", type=Path, help="Livery folder or flat *.C_livery file")
    livery.add_argument("-o", "--output", type=Path, required=True, help="new or existing export directory")
    livery.add_argument(
        "--max-shapes-per-file",
        type=int,
        default=DEFAULT_MAX_SHAPES_PER_FILE,
        help=f"split large surfaces while preserving order (default: {DEFAULT_MAX_SHAPES_PER_FILE})",
    )

    group = subcommands.add_parser("layergroup", help="export one LayerGroup resource")
    group.add_argument("source", type=Path, help="LayerGroup folder or flat *.C_group file")
    group.add_argument("-o", "--output", type=Path, required=True, help="new or existing export directory")

    scan = subcommands.add_parser("scan", help="list Livery and LayerGroup resources below a save root")
    scan.add_argument("root", type=Path)
    scan.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    return parser


def run(args: argparse.Namespace) -> dict[str, Any] | list[dict[str, Any]]:
    if args.command == "livery":
        return export_livery(
            args.source,
            args.output,
            max_shapes_per_file=args.max_shapes_per_file,
        )
    if args.command == "layergroup":
        return export_layergroup(args.source, args.output)
    if args.command == "scan":
        records = scan_save_root(args.root)
        return [
            {
                "kind": record.kind,
                "name": record.name,
                "author": record.author,
                "created_at": record.created_at,
                "game_version": record.game_version,
                "details": record.details,
                "path": str(record.source),
            }
            for record in records
        ]
    raise ParseError(f"unsupported command: {args.command}")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = run(args)
    except (OSError, ParseError, ValueError) as exc:
        parser.exit(2, f"error: {exc}\n")
    if args.command == "scan" and not args.json:
        assert isinstance(result, list)
        for item in result:
            print(
                "\t".join(
                    str(item.get(key) or "")
                    for key in ("kind", "game_version", "created_at", "name", "path")
                )
            )
    else:
        json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
