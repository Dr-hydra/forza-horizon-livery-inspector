from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import sys
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from .painter_compat import (
    default_vinyl_resource_root,
    gradient_subdivision,
    remove_preview_cover_shapes,
    subdivide_gradient_triangle,
)
from .parser import ParseError


RENDERER_VERSION = "livery-preview-v2"
DEFAULT_PREVIEW_SIZE = (960, 540)
SUPERSAMPLE = 2
RESOURCE_RASTER_SCALE = 4.0
RESOURCE_PADDING = 3
CACHE_DIRECTORY_NAME = "FH-Livery-Inspector-Preview-Cache"
DEFAULT_CACHE_MAX_BYTES = 256 * 1024 * 1024
DEFAULT_CACHE_MAX_AGE_SECONDS = 7 * 24 * 60 * 60

TYPE_BASES = (
    (0x0065, "Primitives"),
    (0x00C9, "Gradient_Shapes"),
    (0x012D, "Stripes"),
    (0x0191, "Tears"),
    (0x01F5, "Racing_Icons"),
    (0x0259, "Flames"),
    (0x02BD, "Paint_Splats"),
    (0x0321, "Tribal"),
    (0x0385, "Nature"),
    (0x0515, "Upper_Letters_2"),
    (0x0579, "Lower_Letters_2"),
    (0x05DD, "Upper_Letters_3"),
    (0x0641, "Lower_Letters_3"),
    (0x06A5, "Upper_Letters_4"),
    (0x0709, "Lower_Letters_4"),
    (0x076D, "Upper_Letters_1"),
    (0x07D1, "Lower_Letters_1"),
    (0x0835, "Community_Vinyls_1"),
    (0x0899, "Community_Vinyls_2"),
    (0x08FD, "Community_Vinyls_3"),
    (0x0961, "Community_Vinyls_4"),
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
SPECIAL_RESOURCES = {
    0x07D0: ("Lower_Letters_1", 1),
    0x0BB8: ("Lower_Letters_7", 1),
}


@dataclass(frozen=True)
class MeshRaster:
    mask: Image.Image
    origin: tuple[float, float]
    bounds: tuple[float, float, float, float]
    fallback: bool
    reverse_triangles_skipped: int
    uses_vertex_alpha: bool


def resource_location(root: Path, word: int) -> Path | None:
    special = SPECIAL_RESOURCES.get(word)
    if special is not None:
        family, index = special
        path = root / family / str(index)
        return path if path.is_file() else None
    for base, family in TYPE_BASES:
        index = word - base + 1
        if 1 <= index <= 80:
            path = root / family / str(index)
            return path if path.is_file() else None
    return None


def fallback_geometry(word: int) -> tuple[list[tuple[float, float]], list[tuple[int, ...]]]:
    base_size = 63.0 if word in (0x0066, 0x0088) else 127.0
    if word in (0x0066, 0x0088):
        points = [
            (
                math.cos(math.tau * index / 48.0) * base_size,
                math.sin(math.tau * index / 48.0) * base_size,
            )
            for index in range(48)
        ]
        return points, [tuple(range(len(points)))]
    half = base_size / 2.0
    if word == 0x0067:
        points = [(0.0, -half), (half, half), (-half, half)]
    else:
        points = [(-half, -half), (half, -half), (half, half), (-half, half)]
    return points, [tuple(range(len(points)))]


@lru_cache(maxsize=192)
def load_mesh(resource_root: str, word: int) -> MeshRaster:
    root = Path(resource_root)
    path = resource_location(root, word)
    reverse_skipped = 0
    uses_vertex_alpha = False
    if path is None:
        points, polygons = fallback_geometry(word)
        alpha_values = bytes([255]) * len(points)
        fallback = True
    else:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            points = [(float(item["X"]), float(item["Y"])) for item in payload.get("Vertices", [])]
            indices = [int(value) for value in payload.get("Indices", [])]
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            raise ParseError(f"cannot read vinyl preview resource {path}: {exc}") from exc
        if not points:
            raise ParseError(f"vinyl preview resource has no vertices: {path}")
        encoded_alpha = payload.get("VerticesAlpha")
        try:
            decoded_alpha = base64.b64decode(encoded_alpha, validate=True) if encoded_alpha else b""
        except (TypeError, ValueError) as exc:
            raise ParseError(f"invalid VerticesAlpha in {path}") from exc
        alpha_values = decoded_alpha if len(decoded_alpha) == len(points) else bytes([255]) * len(points)
        uses_vertex_alpha = len(set(alpha_values)) > 1
        polygons = [tuple(indices[offset : offset + 3]) for offset in range(0, len(indices) - 2, 3)]
        fallback = False

    all_min_x, all_max_x = min(x for x, _ in points), max(x for x, _ in points)
    all_min_y, all_max_y = min(y for _, y in points), max(y for _, y in points)
    center_x = (all_min_x + all_max_x) / 2.0
    center_y = (all_min_y + all_max_y) / 2.0
    centered = [(x - center_x, y - center_y) for x, y in points]

    drawable: list[tuple[tuple[int, ...], tuple[int, ...]]] = []
    used_indices: set[int] = set()
    for polygon in polygons:
        if len(polygon) != 3 or any(index < 0 or index >= len(centered) for index in polygon):
            continue
        triangle = tuple(centered[index] for index in polygon)
        area = signed_area2(triangle)
        if area <= 1e-9:
            reverse_skipped += 1
            continue
        alphas = tuple(alpha_values[index] for index in polygon)
        if max(alphas) <= 0:
            continue
        drawable.append((polygon, alphas))
        used_indices.update(polygon)

    if not drawable:
        used_indices.update(range(len(centered)))
    used_points = [centered[index] for index in used_indices]
    min_x, max_x = min(x for x, _ in used_points), max(x for x, _ in used_points)
    min_y, max_y = min(y for _, y in used_points), max(y for _, y in used_points)
    width = max(1, int(math.ceil((max_x - min_x) * RESOURCE_RASTER_SCALE)) + RESOURCE_PADDING * 2)
    height = max(1, int(math.ceil((max_y - min_y) * RESOURCE_RASTER_SCALE)) + RESOURCE_PADDING * 2)
    origin_x = min_x - RESOURCE_PADDING / RESOURCE_RASTER_SCALE
    origin_y = min_y - RESOURCE_PADDING / RESOURCE_RASTER_SCALE
    mask = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(mask)

    if fallback:
        for polygon in polygons:
            draw.polygon(
                [
                    (
                        (centered[index][0] - origin_x) * RESOURCE_RASTER_SCALE,
                        (centered[index][1] - origin_y) * RESOURCE_RASTER_SCALE,
                    )
                    for index in polygon
                ],
                fill=255,
            )
    else:
        subdivision = gradient_subdivision(len(drawable))
        for polygon, alphas in drawable:
            triangle = tuple((centered[index], alphas[position]) for position, index in enumerate(polygon))
            if len(set(alphas)) == 1:
                draw.polygon(
                    [
                        (
                            (point[0] - origin_x) * RESOURCE_RASTER_SCALE,
                            (point[1] - origin_y) * RESOURCE_RASTER_SCALE,
                        )
                        for point, _alpha in triangle
                    ],
                    fill=alphas[0],
                )
                continue
            for piece, alpha in subdivide_gradient_triangle(triangle, subdivision):
                draw.polygon(
                    [
                        (
                            (point[0] - origin_x) * RESOURCE_RASTER_SCALE,
                            (point[1] - origin_y) * RESOURCE_RASTER_SCALE,
                        )
                        for point in piece
                    ],
                    fill=max(0, min(255, round(alpha))),
                )

    return MeshRaster(
        mask=mask,
        origin=(origin_x, origin_y),
        bounds=(min_x, min_y, max_x, max_y),
        fallback=fallback,
        reverse_triangles_skipped=reverse_skipped,
        uses_vertex_alpha=uses_vertex_alpha,
    )


def signed_area2(triangle: tuple[tuple[float, float], ...]) -> float:
    (x0, y0), (x1, y1), (x2, y2) = triangle
    return (x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0)


def shape_matrix(
    data: list[Any],
    scale: float,
    min_x: float,
    min_y: float,
    offset_x: float,
    offset_y: float,
) -> tuple[float, float, float, float, float, float]:
    x, y, sx, sy, rotation, memory_skew = (float(value) for value in data[:6])
    skew = -memory_skew
    theta = math.radians(-rotation)
    cosine, sine = math.cos(theta), math.sin(theta)
    return (
        scale * cosine * sx,
        scale * (cosine * skew - sine) * sy,
        offset_x + scale * (x - min_x),
        scale * sine * sx,
        scale * (sine * skew + cosine) * sy,
        offset_y + scale * (-y - min_y),
    )


def world_point(data: list[Any], local_x: float, local_y: float) -> tuple[float, float]:
    x, y, sx, sy, rotation, memory_skew = (float(value) for value in data[:6])
    skew = -memory_skew
    px, py = local_x * sx + skew * local_y * sy, local_y * sy
    theta = math.radians(-rotation)
    cosine, sine = math.cos(theta), math.sin(theta)
    return x + px * cosine - py * sine, -y + px * sine + py * cosine


def checkerboard(size: tuple[int, int], tile: int = 32) -> Image.Image:
    image = Image.new("RGB", size, (38, 38, 38))
    draw = ImageDraw.Draw(image)
    for y in range(0, size[1], tile):
        for x in range(0, size[0], tile):
            if ((x // tile) + (y // tile)) % 2 == 0:
                draw.rectangle((x, y, min(size[0], x + tile), min(size[1], y + tile)), fill=(58, 58, 58))
    return image


def scaled_alpha(mask: Image.Image, alpha: int) -> Image.Image:
    if alpha >= 255:
        return mask
    return mask.point(lambda value: value * alpha // 255)


def warp_shape(
    mesh: MeshRaster,
    matrix: tuple[float, float, float, float, float, float],
    render_size: tuple[int, int],
) -> tuple[tuple[int, int], Image.Image] | None:
    source = mesh.mask
    origin_x, origin_y = mesh.origin
    a, b, c, d, e, f = matrix
    c += a * origin_x + b * origin_y
    f += d * origin_x + e * origin_y
    a /= RESOURCE_RASTER_SCALE
    b /= RESOURCE_RASTER_SCALE
    d /= RESOURCE_RASTER_SCALE
    e /= RESOURCE_RASTER_SCALE
    corners = (
        (c, f),
        (a * source.width + c, d * source.width + f),
        (b * source.height + c, e * source.height + f),
        (a * source.width + b * source.height + c, d * source.width + e * source.height + f),
    )
    x0 = max(0, math.floor(min(x for x, _ in corners)))
    y0 = max(0, math.floor(min(y for _, y in corners)))
    x1 = min(render_size[0], math.ceil(max(x for x, _ in corners)))
    y1 = min(render_size[1], math.ceil(max(y for _, y in corners)))
    if x1 <= x0 or y1 <= y0:
        return None
    determinant = a * e - b * d
    if abs(determinant) < 1e-12:
        return None
    inverse_a, inverse_b = e / determinant, -b / determinant
    inverse_d, inverse_e = -d / determinant, a / determinant
    inverse_c = inverse_a * (x0 - c) + inverse_b * (y0 - f)
    inverse_f = inverse_d * (x0 - c) + inverse_e * (y0 - f)
    warped = source.transform(
        (x1 - x0, y1 - y0),
        Image.Transform.AFFINE,
        (inverse_a, inverse_b, inverse_c, inverse_d, inverse_e, inverse_f),
        resample=Image.Resampling.BILINEAR,
    )
    return (x0, y0), warped


def render_livery_surface(
    surface: dict[str, Any],
    target_size: tuple[int, int] = DEFAULT_PREVIEW_SIZE,
    resource_root: Path | None = None,
) -> tuple[Image.Image, dict[str, Any]]:
    shapes = list(surface.get("shapes") or [])
    if not shapes:
        return checkerboard(target_size), {
            "shape_count": 0,
            "fallback_shape_count": 0,
            "framing": {"excluded_shape_count": 0},
        }
    root = resource_root or default_vinyl_resource_root()
    framing_shapes, framing = remove_preview_cover_shapes(shapes)
    bounds_shapes = framing_shapes or shapes
    root_text = str(root.resolve())

    min_x = min_y = math.inf
    max_x = max_y = -math.inf
    for shape in bounds_shapes:
        data = list(shape.get("data") or [])
        if len(data) < 6:
            continue
        word = shape_word(shape)
        mesh = load_mesh(root_text, word)
        bx0, by0, bx1, by1 = mesh.bounds
        for local_x, local_y in ((bx0, by0), (bx1, by0), (bx1, by1), (bx0, by1)):
            x, y = world_point(data, local_x, local_y)
            min_x, min_y = min(min_x, x), min(min_y, y)
            max_x, max_y = max(max_x, x), max(max_y, y)
    if not math.isfinite(min_x) or max_x <= min_x or max_y <= min_y:
        return checkerboard(target_size), {
            "shape_count": len(shapes),
            "fallback_shape_count": 0,
            "framing": framing,
        }

    margin = max(8.0, max(max_x - min_x, max_y - min_y) * 0.06)
    min_x, min_y, max_x, max_y = min_x - margin, min_y - margin, max_x + margin, max_y + margin
    world_width, world_height = max_x - min_x, max_y - min_y
    render_size = (target_size[0] * SUPERSAMPLE, target_size[1] * SUPERSAMPLE)
    scale = min(render_size[0] / world_width, render_size[1] / world_height)
    offset_x = (render_size[0] - world_width * scale) / 2.0
    offset_y = (render_size[1] - world_height * scale) / 2.0
    background = checkerboard(render_size, 32 * SUPERSAMPLE)
    layer = Image.new("RGBA", render_size, (0, 0, 0, 0))
    fallback_count = 0
    reverse_skipped = 0
    vertex_alpha_shapes = 0
    for shape in shapes:
        data = list(shape.get("data") or [])
        color = shape_color(shape)
        if len(data) < 6 or color[3] <= 0:
            continue
        mesh = load_mesh(root_text, shape_word(shape))
        fallback_count += int(mesh.fallback)
        reverse_skipped += mesh.reverse_triangles_skipped
        vertex_alpha_shapes += int(mesh.uses_vertex_alpha)
        warped = warp_shape(mesh, shape_matrix(data, scale, min_x, min_y, offset_x, offset_y), render_size)
        if warped is None:
            continue
        position, alpha_mask = warped
        alpha_mask = scaled_alpha(alpha_mask, color[3])
        is_mask = bool(shape.get("mask") or (len(data) >= 7 and data[6]))
        if is_mask:
            alpha = layer.getchannel("A")
            alpha.paste(0, position, alpha_mask)
            layer.putalpha(alpha)
        else:
            colored = Image.new("RGBA", alpha_mask.size, color)
            colored.putalpha(alpha_mask)
            layer.alpha_composite(colored, position)
    output = background.convert("RGBA")
    output.alpha_composite(layer)
    preview = output.convert("RGB").resize(target_size, Image.Resampling.LANCZOS)
    return preview, {
        "shape_count": len(shapes),
        "fallback_shape_count": fallback_count,
        "reverse_triangles_skipped": reverse_skipped,
        "vertex_alpha_shape_count": vertex_alpha_shapes,
        "framing": framing,
    }


def shape_word(shape: dict[str, Any]) -> int:
    value = shape.get("type_word")
    if value is None:
        value = int(shape.get("type", 0)) - 0x100000
    return int(value) & 0xFFFF


def shape_color(shape: dict[str, Any]) -> tuple[int, int, int, int]:
    values = list(shape.get("color") or [])
    values.extend([255] * (4 - len(values)))
    return tuple(max(0, min(255, round(float(value)))) for value in values[:4])


def default_cache_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / CACHE_DIRECTORY_NAME
    return Path(__file__).resolve().parents[1] / CACHE_DIRECTORY_NAME


def source_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


class PreviewCache:
    def __init__(
        self,
        root: Path | None = None,
        *,
        max_bytes: int = DEFAULT_CACHE_MAX_BYTES,
        max_age_seconds: int = DEFAULT_CACHE_MAX_AGE_SECONDS,
    ) -> None:
        self.root = root or default_cache_root()
        self.max_bytes = max_bytes
        self.max_age_seconds = max_age_seconds
        self.available = self.ensure_root()

    def ensure_root(self) -> bool:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            return self.root.is_dir()
        except OSError:
            return False

    def path_for(self, digest: str, surface_index: int, size: tuple[int, int]) -> Path | None:
        if not self.available:
            return None
        key = f"{RENDERER_VERSION}|{digest}|{surface_index}|{size[0]}x{size[1]}"
        filename = hashlib.sha256(key.encode("ascii")).hexdigest() + ".png"
        return self.root / filename

    def load(self, path: Path | None) -> Image.Image | None:
        if path is None or not path.is_file():
            return None
        try:
            with Image.open(path) as image:
                result = image.convert("RGB")
            os.utime(path, None)
            return result
        except OSError:
            return None

    def store(self, path: Path | None, image: Image.Image) -> None:
        if path is None:
            return
        temporary = path.with_name(path.name + ".tmp")
        try:
            image.save(temporary, format="PNG", optimize=True)
            temporary.replace(path)
        except OSError:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass

    def cleanup(self) -> dict[str, int]:
        if not self.available:
            return {"removed_files": 0, "remaining_bytes": 0}
        now = time.time()
        removed = 0
        entries: list[tuple[Path, os.stat_result]] = []
        try:
            children = list(self.root.iterdir())
        except OSError:
            return {"removed_files": 0, "remaining_bytes": 0}
        for path in children:
            if not path.is_file() or (path.suffix.lower() != ".png" and not path.name.endswith(".tmp")):
                continue
            try:
                stat = path.stat()
                stale_temporary = path.name.endswith(".tmp") and now - stat.st_mtime > 60 * 60
                stale_png = path.suffix.lower() == ".png" and now - stat.st_mtime > self.max_age_seconds
                if stale_temporary or stale_png:
                    path.unlink()
                    removed += 1
                elif path.suffix.lower() == ".png":
                    entries.append((path, stat))
            except OSError:
                continue
        total = sum(stat.st_size for _path, stat in entries)
        for path, stat in sorted(entries, key=lambda item: item[1].st_mtime):
            if total <= self.max_bytes:
                break
            try:
                path.unlink()
                total -= stat.st_size
                removed += 1
            except OSError:
                continue
        return {"removed_files": removed, "remaining_bytes": total}

    def clear(self) -> int:
        if not self.available:
            return 0
        removed = 0
        try:
            children = list(self.root.iterdir())
        except OSError:
            return 0
        for path in children:
            if not path.is_file() or (path.suffix.lower() != ".png" and not path.name.endswith(".tmp")):
                continue
            try:
                path.unlink()
                removed += 1
            except OSError:
                continue
        return removed
