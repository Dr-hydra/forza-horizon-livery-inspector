from __future__ import annotations

import json
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from .gyvl import (
    GyvlTreeParser,
    LEGACY_LIVERY_SURFACE_NAMES,
    LIVERY_SURFACE_NAMES,
    LiveryGyvlParser,
    extract_livery_gyvl,
    layergroup_to_painter_json,
    livery_to_surface_json,
)
from .painter_compat import expand_reverse_winding_glyphs
from .parser import (
    ParseError,
    decompress_c_group,
    decompress_c_livery,
    livery_vlrc_layout,
    parse_header_file,
    parse_layergroup_header_tail,
    parse_vlrc_metadata,
    resolve_save_resource,
    sha256_file,
)


PROVENANCE_FORMAT = "fh_visual_provenance_v1"
LIVERY_MANIFEST_FORMAT = "fh_livery_surface_manifest_v1"
LAYERGROUP_MANIFEST_FORMAT = "fh_layergroup_manifest_v1"
DEFAULT_MAX_SHAPES_PER_FILE = 3000
TIMESTAMP_PATTERN = re.compile(r"(?<!\d)(\d{14})(?!\d)")


def write_json(value: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def export_livery(
    source: Path,
    output_dir: Path,
    *,
    max_shapes_per_file: int = DEFAULT_MAX_SHAPES_PER_FILE,
) -> dict[str, Any]:
    if max_shapes_per_file <= 0:
        raise ParseError("max shapes per file must be greater than zero")
    resource = resolve_save_resource(source, "C_livery", {"header": ("header",)})
    ensure_separate_output(resource["folder"], output_dir)
    core = resource["core"]
    if not core.is_file():
        raise ParseError(f"C_livery file not found: {core}")

    design = livery_to_surface_json(core)
    provenance = build_livery_provenance(resource, design)
    output_dir.mkdir(parents=True, exist_ok=True)
    remove_previous_export_files(output_dir)
    surfaces_dir = output_dir / "surfaces"
    surfaces_dir.mkdir(parents=True, exist_ok=True)

    files: list[str] = []
    surfaces: list[dict[str, Any]] = []
    minimal = minimal_provenance(provenance, "../manifest.json", "../provenance.json")
    for surface in design["surfaces"]:
        shapes = list(surface.get("shapes") or [])
        chunks = [
            shapes[start : start + max_shapes_per_file]
            for start in range(0, len(shapes), max_shapes_per_file)
        ]
        surface_entry: dict[str, Any] = {
            "index": int(surface["index"]),
            "name": str(surface["name"]),
            "shape_count": len(shapes),
            "files": [],
        }
        for chunk_index, chunk_shapes in enumerate(chunks):
            if len(chunks) == 1:
                filename = f"{surface['index']:02d}_{surface['name']}.json"
            else:
                filename = (
                    f"{surface['index']:02d}_{surface['name']}"
                    f"_part{chunk_index + 1:02d}.json"
                )
            relative = f"surfaces/{filename}"
            payload = {
                "format": "fh_livery_surface_v1",
                "compatibility": "fh-painter shapes JSON",
                "provenance": minimal,
                "surface": {"index": surface["index"], "name": surface["name"]},
                "surface_chunk": {
                    "number": chunk_index + 1,
                    "count": len(chunks),
                    "source_shape_start": chunk_index * max_shapes_per_file,
                    "source_shape_end_exclusive": chunk_index * max_shapes_per_file + len(chunk_shapes),
                },
                "coordinate_space": surface.get("coordinate_space"),
                "shape_count": len(chunk_shapes),
                "surface_shape_count": len(shapes),
                "shapes": chunk_shapes,
            }
            write_json(payload, surfaces_dir / filename)
            files.append(relative)
            surface_entry["files"].append(relative)
        surfaces.append(surface_entry)

    manifest = {
        "format": LIVERY_MANIFEST_FORMAT,
        "resource_type": "livery",
        "source_game": provenance["source_game"],
        "vehicle_id": provenance["vehicle_id"],
        "surface_count": design["surface_count"],
        "shape_count": design["shape_count"],
        "coordinate_scope": design.get("preview_scope"),
        "provenance_file": "provenance.json",
        "split": {
            "max_shapes_per_file": max_shapes_per_file,
            "preserves_source_order": True,
        },
        "files": files,
        "surfaces": surfaces,
    }
    write_json(provenance, output_dir / "provenance.json")
    write_json(manifest, output_dir / "manifest.json")
    return manifest


def export_layergroup(source: Path, output_dir: Path) -> dict[str, Any]:
    resource = resolve_save_resource(source, "C_group", {"header": ("header",)})
    ensure_separate_output(resource["folder"], output_dir)
    core = resource["core"]
    if not core.is_file():
        raise ParseError(f"LayerGroup C_group file not found: {core}")

    painter = layergroup_to_painter_json(core)
    painter["shapes"], compatibility = expand_reverse_winding_glyphs(painter["shapes"])
    painter["source_shape_count"] = painter["shape_count"]
    painter["shape_count"] = len(painter["shapes"])
    painter["preview_compatibility"] = compatibility
    provenance = build_layergroup_provenance(resource)
    output_dir.mkdir(parents=True, exist_ok=True)
    remove_previous_export_files(output_dir)

    payload = {
        **painter,
        "format": "fh_layergroup_shapes_v1",
        "source": "forza_horizon_layergroup_gyvl",
        "compatibility": "fh-painter shapes JSON",
        "provenance": minimal_provenance(provenance, "manifest.json", "provenance.json"),
    }
    manifest = {
        "format": LAYERGROUP_MANIFEST_FORMAT,
        "resource_type": "layergroup",
        "source_game": provenance["source_game"],
        "shape_count": payload["shape_count"],
        "provenance_file": "provenance.json",
        "files": ["layergroup.json"],
    }
    write_json(payload, output_dir / "layergroup.json")
    write_json(provenance, output_dir / "provenance.json")
    write_json(manifest, output_dir / "manifest.json")
    return manifest


def build_livery_provenance(resource: dict[str, Any], design: dict[str, Any]) -> dict[str, Any]:
    core = Path(resource["core"])
    header = resource.get("header")
    payload = decompress_c_livery(core)
    metadata = parse_vlrc_metadata(payload)
    format_version = int(metadata.get("format_version") or 0)
    layout = livery_vlrc_layout(format_version)
    if layout is None:
        raise ParseError(f"unsupported vlrc format version {format_version}")

    owners: list[str] = []
    owner_offset = int(layout["owner_offset"])
    if owner_offset + 8 <= len(payload):
        add_xuid(owners, int.from_bytes(payload[owner_offset : owner_offset + 8], "little"))
    parser = LiveryGyvlParser(extract_livery_gyvl(core))
    surface_names = LEGACY_LIVERY_SURFACE_NAMES if int(layout["surface_count"]) == 6 else LIVERY_SURFACE_NAMES
    parser.parse_surfaces(surface_names)
    for record in parser.owner_records:
        add_xuid(owners, record.get("xuid"))

    header_info = read_public_header(header)
    lock_value = int(design.get("lock_state") or 0)
    return {
        "format": PROVENANCE_FORMAT,
        "sensitive": True,
        "resource_type": "livery",
        "source_game": game_from_livery_version(format_version, Path(resource["input"])),
        "creator_gamertag": header_info.get("creator_gamertag"),
        "observed_owner_xuids": owners,
        "content_guid": None,
        "original_lock_state": {
            "value": lock_value,
            "label": {0: "editable", 1: "locked_or_external"}.get(lock_value, "unknown"),
        },
        "vehicle_id": design.get("car_id"),
        "created_at": timestamp_from_name(str(resource["resource_name"])),
        "source_content_sha256": sha256_file(core),
        "header_sha256": header_info.get("sha256"),
    }


def build_layergroup_provenance(resource: dict[str, Any]) -> dict[str, Any]:
    core = Path(resource["core"])
    header = resource.get("header")
    payload = decompress_c_group(core)
    tree = GyvlTreeParser(payload)
    tree.parse_painter_json()
    owners: list[str] = []
    for record in tree.owner_records:
        add_xuid(owners, record.get("xuid"))

    header_info = read_public_header(header, include_layergroup_guid=True)
    owner_present = bool(owners)
    return {
        "format": PROVENANCE_FORMAT,
        "sensitive": True,
        "resource_type": "layergroup",
        "source_game": infer_game_from_path(Path(resource["input"])) or "Unknown",
        "creator_gamertag": header_info.get("creator_gamertag"),
        "observed_owner_xuids": owners,
        "content_guid": header_info.get("content_guid"),
        "original_lock_state": {
            "value": 1 if owner_present else 0,
            "label": "locked_or_external" if owner_present else "editable",
        },
        "vehicle_id": None,
        "created_at": timestamp_from_name(str(resource["resource_name"])),
        "source_content_sha256": sha256_file(core),
        "header_sha256": header_info.get("sha256"),
    }


def read_public_header(path: Path | None, *, include_layergroup_guid: bool = False) -> dict[str, Any]:
    if path is None or not path.is_file():
        return {}
    data = path.read_bytes()
    parsed = parse_header_file(path)
    result: dict[str, Any] = {
        "sha256": parsed.get("sha256"),
        "creator_gamertag": parsed.get("candidate_creator_gamertag"),
    }
    if include_layergroup_guid:
        tail = parse_layergroup_header_tail(data)
        if tail.get("state") == "parsed":
            offset = int(tail["guid_offset"])
            if offset + 16 <= len(data):
                result["content_guid"] = str(uuid.UUID(bytes_le=data[offset : offset + 16]))
    return result


def minimal_provenance(
    provenance: dict[str, Any],
    manifest_reference: str,
    provenance_reference: str,
) -> dict[str, Any]:
    return {
        "format": PROVENANCE_FORMAT,
        "creator_gamertag": provenance.get("creator_gamertag"),
        "observed_owner_xuids": provenance.get("observed_owner_xuids", []),
        "original_lock_state": provenance.get("original_lock_state"),
        "source_content_sha256": provenance.get("source_content_sha256"),
        "manifest": manifest_reference,
        "full_provenance": provenance_reference,
    }


def add_xuid(values: list[str], value: Any) -> None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return
    text = str(number)
    if number and text not in values:
        values.append(text)


def timestamp_from_name(name: str) -> str | None:
    matches = TIMESTAMP_PATTERN.findall(name)
    if not matches:
        return None
    try:
        return datetime.strptime(matches[-1], "%Y%m%d%H%M%S").isoformat(timespec="seconds")
    except ValueError:
        return None


def game_from_livery_version(format_version: int, source: Path) -> str:
    if format_version == 2:
        return "FH6"
    inferred = infer_game_from_path(source)
    return inferred if inferred in {"FH4", "FH5"} else "FH4/FH5"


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


def ensure_separate_output(source_folder: Path, output_dir: Path) -> None:
    source = source_folder.resolve()
    output = output_dir.expanduser().resolve()
    if output == source or source in output.parents:
        raise ParseError("output directory must be outside the selected save resource")


def remove_previous_export_files(output_dir: Path) -> None:
    manifest_path = output_dir / "manifest.json"
    try:
        previous = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    candidates = list(previous.get("files") or []) + ["manifest.json", "provenance.json"]
    for value in candidates:
        if not isinstance(value, str):
            continue
        relative = Path(value)
        if relative.is_absolute() or ".." in relative.parts or relative.suffix.lower() != ".json":
            continue
        target = output_dir / relative
        try:
            target.unlink(missing_ok=True)
        except OSError as exc:
            raise ParseError(f"cannot replace previous export file {relative}: {exc}") from exc
