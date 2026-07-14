# -*- coding: utf-8 -*-
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

try:
    from PIL import Image
except ModuleNotFoundError as exc:  # pragma: no cover - only hit on machines without Pillow.
    Image = None
    PILLOW_IMPORT_ERROR = exc
else:
    PILLOW_IMPORT_ERROR = None


@dataclass(frozen=True)
class SpatialGridImageResult:
    channel: str
    path: Path
    columns: int
    rows: int
    xmin: float
    ymin: float
    xmax: float
    ymax: float


def _safe_stem(text: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in str(text).strip())
    return cleaned.strip("_") or "source_grid"


def _write_mesh_file(path: Path, values: list[list[float]], xmin: float, ymin: float, xmax: float, ymax: float) -> None:
    rows = len(values)
    cols = len(values[0]) if rows else 0
    if rows <= 0 or cols <= 0:
        raise ValueError("Image grid is empty.")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(f"MESH: {cols} {rows}  {xmin:.4f} {ymin:.4f} {xmax:.4f} {ymax:.4f}\r\n")
        for row in values:
            handle.write("\t".join(f"{max(0.0, min(255.0, float(value))):.4f}" for value in row))
            handle.write("\t\r\n")


def convert_image_to_lighttools_mesh_files(
    image_path: str | Path,
    output_dir: str | Path,
    *,
    lcd_width: float,
    lcd_height: float,
    rgb_mode: bool,
    prefix: str = "",
    preserve_rgb_subpixels_for_single_source: bool = False,
    subpix_x: float | None = None,
    subpix_y: float | None = None,
) -> list[SpatialGridImageResult]:
    if Image is None:
        raise RuntimeError("Pillow is not installed. Run: py -3.11 -m pip install pillow") from PILLOW_IMPORT_ERROR

    image_file = Path(image_path).expanduser().resolve()
    if not image_file.exists():
        raise FileNotFoundError(f"Image file was not found: {image_file}")

    output_path = Path(output_dir).expanduser().resolve()
    safe_prefix = _safe_stem(prefix) if prefix else _safe_stem(image_file.stem)

    with Image.open(image_file) as image:
        rgb_image = image.convert("RGB")
        pixel_columns, rows = rgb_image.size
        pixels = list(rgb_image.getdata())

    columns = pixel_columns * 3
    mesh_width = columns * float(subpix_x) if subpix_x is not None and float(subpix_x) > 0 else float(lcd_width)
    mesh_height = rows * float(subpix_y) if subpix_y is not None and float(subpix_y) > 0 else float(lcd_height)
    xmin = -mesh_width / 2.0
    xmax = mesh_width / 2.0
    ymin = -mesh_height / 2.0
    ymax = mesh_height / 2.0
    channels = [("Red", 0), ("Green", 1), ("Blue", 2)] if rgb_mode else [("Red", 0)]
    results: list[SpatialGridImageResult] = []
    for channel_name, channel_index in channels:
        channel_values = []
        for row_index in range(rows):
            row_values = []
            start = row_index * pixel_columns
            end = start + pixel_columns
            for red, green, blue in pixels[start:end]:
                if rgb_mode:
                    subpixels = [0.0, 0.0, 0.0]
                    subpixels[channel_index] = (red, green, blue)[channel_index]
                    row_values.extend(subpixels)
                elif preserve_rgb_subpixels_for_single_source:
                    row_values.extend([red, green, blue])
                else:
                    white_value = max(red, green, blue)
                    row_values.extend([white_value, white_value, white_value])
            channel_values.append(row_values)
        target = output_path / f"{safe_prefix}_{channel_name}_MESH.txt"
        _write_mesh_file(target, channel_values, xmin, ymin, xmax, ymax)
        results.append(
            SpatialGridImageResult(
                channel=channel_name,
                path=target,
                columns=columns,
                rows=rows,
                xmin=xmin,
                ymin=ymin,
                xmax=xmax,
                ymax=ymax,
            )
        )
    return results
