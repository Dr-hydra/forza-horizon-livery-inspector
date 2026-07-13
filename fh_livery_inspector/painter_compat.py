from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any

from .gyvl import Affine, TYPE_CODE_BASE, decompose_for_painter, transform_matrix
from .parser import ParseError


TRIANGLE_WORD = 0x0067
TRIANGLE_TYPE = TYPE_CODE_BASE + TRIANGLE_WORD
RECTANGLE_WORD = 0x0065
PREVIEW_COVER_AREA_RATIO = 16.0
FONT_RESOURCE_BASES = (
    (0x076D, "Upper_Letters_1"),
    (0x07D1, "Lower_Letters_1"),
    (0x0515, "Upper_Letters_2"),
    (0x0579, "Lower_Letters_2"),
    (0x05DD, "Upper_Letters_3"),
    (0x0641, "Lower_Letters_3"),
    (0x06A5, "Upper_Letters_4"),
    (0x0709, "Lower_Letters_4"),
    (0x09C5, "Upper_Letters_5"),
    (0x0A29, "Lower_Letters_5"),
    (0x0A8D, "Upper_Letters_6"),
    (0x0AF1, "Lower_Letters_6"),
    (0x0B55, "Upper_Letters_7"),
    (0x0BB9, "Lower_Letters_7"),
    (0x0C1D, "Upper_Letters_8"),
    (0x0C81, "Lower_Letters_8"),
    (0x0CE5, "Upper_Letters_9"),
    (0x0D49, "Lower_Letters_9"),
    (0x0DAD, "Upper_Letters_10"),
    (0x0E11, "Lower_Letters_10"),
    (0x0E75, "Upper_Letters_11"),
    (0x0ED9, "Lower_Letters_11"),
)
SPECIAL_FONT_RESOURCES = {
    0x07D0: ("Lower_Letters_1", 1),
    0x0BB8: ("Lower_Letters_7", 1),
}


def default_vinyl_resource_root() -> Path:
    return Path(__file__).resolve().parent / "assets" / "fh6_vinyl_resources" / "Vinyls"


def remove_preview_cover_shapes(
    shapes: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    measured = [(index, preview_shape_area(shape)) for index, shape in enumerate(shapes)]
    rectangle_areas = [
        area
        for (index, area) in measured
        if area > 0.0 and shape_type_word(shapes[index]) == RECTANGLE_WORD
    ]
    if not rectangle_areas:
        return list(shapes), preview_framing_report([])

    largest = max(rectangle_areas)
    cover_cluster = {
        index
        for index, area in measured
        if shape_type_word(shapes[index]) == RECTANGLE_WORD and area >= largest * 0.95
    }
    reference_areas = [area for index, area in measured if index not in cover_cluster and area > 0.0]
    if not reference_areas or largest < max(reference_areas) * PREVIEW_COVER_AREA_RATIO:
        return list(shapes), preview_framing_report([])

    removed = [shapes[index] for index in sorted(cover_cluster)]
    kept = [shape for index, shape in enumerate(shapes) if index not in cover_cluster]
    return kept, preview_framing_report(removed)


def preview_shape_area(shape: dict[str, Any]) -> float:
    data = list(shape.get("data") or [])
    if len(data) < 4:
        return 0.0
    try:
        area = abs(float(data[2]) * float(data[3]))
    except (TypeError, ValueError):
        return 0.0
    return area if math.isfinite(area) else 0.0


def shape_type_word(shape: dict[str, Any]) -> int | None:
    value = shape.get("type_word")
    if value is None:
        try:
            value = int(shape.get("type")) - TYPE_CODE_BASE
        except (TypeError, ValueError):
            return None
    try:
        return int(value) & 0xFFFF
    except (TypeError, ValueError):
        return None


def preview_framing_report(removed: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "strategy": "exclude_dominant_full_surface_rectangles_when_detail_layers_exist",
        "cover_area_ratio_threshold": PREVIEW_COVER_AREA_RATIO,
        "excluded_shape_count": len(removed),
        "excluded_offsets": [shape.get("gyvl_offset") for shape in removed if shape.get("gyvl_offset")],
    }


def expand_reverse_winding_glyphs(
    shapes: list[dict[str, Any]],
    resource_root: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    root = resource_root or default_vinyl_resource_root()
    candidates = [shape for shape in shapes if font_resource(shape.get("type")) is not None]
    if not candidates or not root.is_dir():
        return list(shapes), {
            "resource_root_available": root.is_dir(),
            "expanded_glyph_count": 0,
            "generated_triangle_count": 0,
        }

    base_triangles = load_centered_triangles(root / "Primitives" / "3")
    if len(base_triangles) != 1:
        raise ParseError(f"Painter triangle resource must contain one triangle: {root / 'Primitives' / '3'}")

    expanded: list[dict[str, Any]] = []
    expanded_glyphs = 0
    generated_triangles = 0
    for shape in shapes:
        resolved = font_resource(shape.get("type"))
        if resolved is None:
            expanded.append(shape)
            continue
        family, index = resolved
        triangles = load_centered_triangles(root / family / str(index))
        forward = [triangle for triangle in triangles if signed_area2(triangle) > 1e-9]
        reverse = [triangle for triangle in triangles if signed_area2(triangle) < -1e-9]
        if not reverse:
            expanded.append(shape)
            continue
        for triangle_index, triangle in enumerate(forward):
            expanded.append(triangle_shape(shape, base_triangles[0], triangle, triangle_index))
        expanded_glyphs += 1
        generated_triangles += len(forward)
    return expanded, {
        "resource_root_available": True,
        "expanded_glyph_count": expanded_glyphs,
        "generated_triangle_count": generated_triangles,
    }


def gradient_subdivision(triangle_count: int) -> int:
    if triangle_count <= 4:
        return 8
    if triangle_count <= 32:
        return 3
    return 1


def subdivide_gradient_triangle(
    triangle: tuple[tuple[tuple[float, float], int], ...],
    subdivision: int,
) -> list[tuple[tuple[tuple[float, float], ...], float]]:
    def sample(u: float, v: float) -> tuple[tuple[float, float], float]:
        weights = (1.0 - u - v, u, v)
        x = sum(triangle[index][0][0] * weight for index, weight in enumerate(weights))
        y = sum(triangle[index][0][1] * weight for index, weight in enumerate(weights))
        alpha = sum(triangle[index][1] * weight for index, weight in enumerate(weights))
        return (x, y), alpha

    pieces: list[tuple[tuple[tuple[float, float], ...], float]] = []
    for row in range(subdivision):
        for column in range(subdivision - row):
            a = sample(row / subdivision, column / subdivision)
            b = sample((row + 1) / subdivision, column / subdivision)
            c = sample(row / subdivision, (column + 1) / subdivision)
            pieces.append(((a[0], b[0], c[0]), (a[1] + b[1] + c[1]) / 3.0))
            if column < subdivision - row - 1:
                d = sample((row + 1) / subdivision, (column + 1) / subdivision)
                pieces.append(((b[0], d[0], c[0]), (b[1] + d[1] + c[1]) / 3.0))
    return pieces


def font_resource(value: Any) -> tuple[str, int] | None:
    try:
        word = int(value) - TYPE_CODE_BASE
    except (TypeError, ValueError):
        return None
    special = SPECIAL_FONT_RESOURCES.get(word)
    if special is not None:
        return special
    for base, family in FONT_RESOURCE_BASES:
        index = word - base + 1
        if 1 <= index <= 80:
            return family, index
    return None


@lru_cache(maxsize=256)
def load_centered_triangles(path: Path) -> tuple[tuple[tuple[float, float], ...], ...]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ParseError(f"cannot read Painter vinyl resource {path}: {exc}") from exc
    vertices = payload.get("Vertices") or []
    indices = payload.get("Indices") or []
    try:
        points = [(float(vertex["X"]), float(vertex["Y"])) for vertex in vertices]
    except (KeyError, TypeError, ValueError) as exc:
        raise ParseError(f"invalid Painter vinyl vertices in {path}") from exc
    if not points:
        raise ParseError(f"Painter vinyl resource has no vertices: {path}")
    center_x = (min(x for x, _ in points) + max(x for x, _ in points)) / 2.0
    center_y = (min(y for _, y in points) + max(y for _, y in points)) / 2.0
    centered = [(x - center_x, y - center_y) for x, y in points]
    triangles = []
    for offset in range(0, len(indices) - 2, 3):
        try:
            triangles.append(tuple(centered[int(indices[offset + step])] for step in range(3)))
        except (IndexError, TypeError, ValueError) as exc:
            raise ParseError(f"invalid Painter vinyl indices in {path}") from exc
    return tuple(triangles)


def signed_area2(triangle: tuple[tuple[float, float], ...]) -> float:
    (x0, y0), (x1, y1), (x2, y2) = triangle
    return (x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0)


def triangle_shape(
    source: dict[str, Any],
    base: tuple[tuple[float, float], ...],
    glyph: tuple[tuple[float, float], ...],
    triangle_index: int,
) -> dict[str, Any]:
    data = list(source.get("data") or [])
    if len(data) < 6:
        raise ParseError("Painter glyph shape has fewer than six transform values")
    x, y, sx, sy, rotation, skew = (float(value) for value in data[:6])
    linear = transform_matrix(0.0, 0.0, sx, sy, rotation, skew)
    preview = Affine(linear.a, linear.b, linear.c, linear.d, x, -y)
    target = tuple(preview.point(px, py) for px, py in glyph)
    matrix = triangle_affine(base, target)
    out_sx, out_sy, out_rotation, out_skew = decompose_for_painter(matrix)
    mask = bool(source.get("mask") or (len(data) >= 7 and data[6]))
    result = dict(source)
    result.update(
        {
            "type": TRIANGLE_TYPE,
            "type_word": TRIANGLE_WORD,
            "type_word_hex": f"0x{TRIANGLE_WORD:04x}",
            "data": [matrix.tx, -matrix.ty, out_sx, out_sy, out_rotation, out_skew, int(mask)],
            "mask": mask,
            "source_type": source.get("type"),
            "source_type_word": source.get("type_word"),
            "source_triangle_index": triangle_index,
        }
    )
    return result


def triangle_affine(
    source: tuple[tuple[float, float], ...],
    target: tuple[tuple[float, float], ...],
) -> Affine:
    (p0x, p0y), (p1x, p1y), (p2x, p2y) = source
    (q0x, q0y), (q1x, q1y), (q2x, q2y) = target
    p00, p01 = p1x - p0x, p2x - p0x
    p10, p11 = p1y - p0y, p2y - p0y
    determinant = p00 * p11 - p01 * p10
    if math.isclose(determinant, 0.0, abs_tol=1e-12):
        raise ParseError("Painter triangle resource is degenerate")
    inv00, inv01 = p11 / determinant, -p01 / determinant
    inv10, inv11 = -p10 / determinant, p00 / determinant
    q00, q01 = q1x - q0x, q2x - q0x
    q10, q11 = q1y - q0y, q2y - q0y
    a = q00 * inv00 + q01 * inv10
    b = q00 * inv01 + q01 * inv11
    c = q10 * inv00 + q11 * inv10
    d = q10 * inv01 + q11 * inv11
    return Affine(a, b, c, d, q0x - a * p0x - b * p0y, q0y - c * p0x - d * p0y)
