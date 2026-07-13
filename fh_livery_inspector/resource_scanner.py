from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from .parser import (
    ParseError,
    decompress_c_group,
    decompress_c_livery,
    parse_gyvl_metadata,
    parse_header_file,
    parse_vlrc_metadata,
    resolve_save_resource,
)


RESOURCE_CORE_FILES = {"livery": "C_livery", "layergroup": "C_group"}
RESOURCE_NAME_PATTERNS = {
    "livery": re.compile(r"^Livery(?:_|$)", re.IGNORECASE),
    "layergroup": re.compile(r"^LayerGroup(?:_|$)", re.IGNORECASE),
}
SCAN_SKIP_DIRECTORIES = {".git", ".venv", "__pycache__", "node_modules"}
TIMESTAMP_PATTERN = re.compile(r"(?<!\d)(\d{14})(?!\d)")


@dataclass(frozen=True)
class ResourceRecord:
    kind: str
    folder: Path
    source: Path
    core: Path
    bundle_name: str
    name: str
    author: str | None
    created_at: str | None
    game_version: str
    details: str
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def stable_id(self) -> str:
        return f"{self.kind}:{self.core.resolve()}"


def scan_save_root(
    root: Path,
    kinds: Iterable[str] = RESOURCE_CORE_FILES,
    *,
    max_depth: int = 8,
) -> list[ResourceRecord]:
    root = root.expanduser().resolve()
    if not root.is_dir():
        raise ParseError(f"save root is not a directory: {root}")
    requested = tuple(kind for kind in kinds if kind in RESOURCE_CORE_FILES)
    records: list[ResourceRecord] = []
    seen: set[tuple[str, Path]] = set()
    for current_text, directories, filenames in os.walk(root, followlinks=False):
        current = Path(current_text)
        try:
            depth = len(current.relative_to(root).parts)
        except ValueError:
            continue
        directories[:] = [
            name for name in directories if name not in SCAN_SKIP_DIRECTORIES and not name.startswith(".")
        ]
        if depth >= max_depth:
            directories[:] = []
        names = {name.lower(): name for name in filenames}
        found_folder_resource = False
        for kind in requested:
            core_name = RESOURCE_CORE_FILES[kind]
            actual_core_name = names.get(core_name.lower())
            if actual_core_name is not None and resource_name_matches(kind, current.name):
                key = (kind, (current / actual_core_name).resolve())
                if key not in seen:
                    seen.add(key)
                    records.append(inspect_resource(current, kind))
                    found_folder_resource = True

            suffix = f".{core_name}".lower()
            for filename in filenames:
                if not filename.lower().endswith(suffix):
                    continue
                bundle_name = filename[: -len(suffix)]
                if not resource_name_matches(kind, bundle_name):
                    continue
                core = current / filename
                key = (kind, core.resolve())
                if key in seen:
                    continue
                seen.add(key)
                records.append(inspect_resource(core, kind))
        if found_folder_resource:
            directories[:] = []
    return sorted(records, key=lambda item: (item.kind, item.created_at or "", item.name))


def inspect_resource(source: Path, kind: str) -> ResourceRecord:
    resource = resolve_save_resource(source, RESOURCE_CORE_FILES[kind], {"header": ("header",)})
    folder = Path(resource["folder"])
    core = Path(resource["core"])
    header_path = resource.get("header")
    bundle_name = str(resource["resource_name"])
    header: dict[str, Any] = {}
    if header_path is not None:
        try:
            header = parse_header_file(header_path)
        except (OSError, ParseError):
            pass
    name = str(header.get("candidate_name") or bundle_name)
    author = header.get("candidate_creator_gamertag")
    created_at = timestamp_from_name(bundle_name)
    metadata: dict[str, Any] = {"header_format_version": header.get("format_version")}
    path_game = infer_game_from_path(source)
    try:
        if kind == "livery":
            container = parse_vlrc_metadata(decompress_c_livery(core))
            metadata.update(container)
            format_version = container.get("format_version")
            if format_version == 2:
                game_version = "FH6"
            elif format_version == 1:
                game_version = path_game if path_game in {"FH4", "FH5"} else "FH4/FH5"
            else:
                game_version = path_game or "Unknown"
            car_id = container.get("car_id")
            details = f"Car {car_id}" if car_id is not None else ""
        else:
            container = parse_gyvl_metadata(decompress_c_group(core))
            metadata.update(container)
            game_version = path_game or "FH4/FH5/FH6"
            child_count = container.get("direct_child_count")
            details = f"Root children: {child_count}" if child_count is not None else ""
    except (OSError, ParseError, ValueError) as exc:
        game_version = path_game or "Unknown"
        metadata["scan_error"] = str(exc)
        details = str(exc)
    if created_at is None:
        created_at = filesystem_date(core)
        metadata["date_source"] = "file_modified_time" if created_at else None
    else:
        metadata["date_source"] = "resource_name_timestamp"
    return ResourceRecord(
        kind=kind,
        folder=folder.resolve(),
        source=source.resolve(),
        core=core.resolve(),
        bundle_name=bundle_name,
        name=name,
        author=str(author) if author else None,
        created_at=created_at,
        game_version=game_version,
        details=details,
        metadata=metadata,
    )


def default_scan_roots() -> list[Path]:
    candidates: list[Path] = []
    for variable in ("FORZA_SAVE_DIR", "FH4_SAVE_DIR", "FH5_SAVE_DIR", "FH6_SAVE_DIR"):
        value = os.environ.get(variable)
        if value:
            candidates.append(Path(value))
    system_drive = Path((os.environ.get("SystemDrive") or "C:") + "\\")
    candidates.extend(xbox_save_roots(system_drive))
    home = Path.home()
    candidates.extend((home / "Documents" / "My Games", home / ".local" / "share" / "Steam" / "userdata"))
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        packages = Path(local_app_data) / "Packages"
        if packages.is_dir():
            try:
                candidates.extend(
                    child
                    for child in packages.iterdir()
                    if child.is_dir()
                    and any(token in child.name.lower() for token in ("forza", "sunrise", "624f8b84b80"))
                )
            except OSError:
                pass
    for variable in ("PROGRAMFILES(X86)", "PROGRAMFILES"):
        base = os.environ.get(variable)
        if base:
            candidates.append(Path(base) / "Steam" / "userdata")
    unique: list[Path] = []
    seen: set[Path] = set()
    for candidate in candidates:
        try:
            resolved = candidate.expanduser().resolve()
        except OSError:
            continue
        if resolved.is_dir() and resolved not in seen:
            seen.add(resolved)
            unique.append(resolved)
    return unique


def xbox_save_roots(drive_root: Path) -> list[Path]:
    roots: list[Path] = []
    for folder_name in ("XboxGames", "XboxGame"):
        game_save = drive_root / folder_name / "GameSave"
        pgs = game_save / "pgs"
        if pgs.is_dir():
            roots.append(pgs)
        elif game_save.is_dir():
            roots.append(game_save)
    return roots


def default_output_root(category: str = "Visual") -> Path:
    documents = Path.home() / "Documents"
    base = documents if documents.is_dir() else Path.home()
    return base / "FH Livery Inspector Exports" / category


def timestamp_from_name(name: str) -> str | None:
    matches = TIMESTAMP_PATTERN.findall(name)
    if not matches:
        return None
    try:
        return datetime.strptime(matches[-1], "%Y%m%d%H%M%S").strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def filesystem_date(path: Path) -> str | None:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
    except OSError:
        return None


def infer_game_from_path(path: Path) -> str | None:
    text = path.as_posix().lower().replace("_", "").replace("-", "")
    tokens = {
        "FH4": ("forzahorizon4", "1293830", "sunrisebasegame", "地平线4"),
        "FH5": ("forzahorizon5", "1551360", "624f8b84b80", "地平线5"),
        "FH6": ("forzahorizon6", "地平线6"),
    }
    for game, values in tokens.items():
        if any(value in text for value in values):
            return game
    return None


def resource_name_matches(kind: str, name: str) -> bool:
    pattern = RESOURCE_NAME_PATTERNS.get(kind)
    return bool(pattern and pattern.match(name))
