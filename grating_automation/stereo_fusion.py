# -*- coding: utf-8 -*-
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

try:
    from PIL import Image
except ModuleNotFoundError as exc:  # pragma: no cover - only hit on machines without Pillow.
    Image = None
    PILLOW_IMPORT_ERROR = exc
else:
    PILLOW_IMPORT_ERROR = None


@dataclass(frozen=True)
class StereoFusionResult:
    mode: str
    image_path: Path
    width: int
    height: int
    period: float
    angle_deg: float



def rational_approx(value: float, max_denom: int) -> tuple[int, int]:
    raise NotImplementedError("Non-integer stereo fusion period support is reserved for a later update.")


def generate_balanced_lr_sequence(period: float, total_length: int) -> np.ndarray:
    raise NotImplementedError("Non-integer stereo fusion period support is reserved for a later update.")


def _solid_views(mode: str, width: int, height: int) -> list[np.ndarray]:
    mode = str(mode).strip().lower()
    black = np.zeros((height, width, 3), dtype=np.uint8)
    white = np.ones((height, width, 3), dtype=np.uint8) * 255
    red = np.zeros((height, width, 3), dtype=np.uint8)
    red[:, :, 0] = 255
    blue = np.zeros((height, width, 3), dtype=np.uint8)
    blue[:, :, 2] = 255
    if mode == "black_white":
        return [black, white]
    if mode == "white_black":
        return [white, black]
    if mode == "red_blue":
        return [red, blue]
    raise ValueError(f"Unknown stereo fusion mode: {mode}")


def generate_stereo_fusion_image(
    *,
    mode: str,
    width: int,
    height: int,
    period: float,
    angle_deg: float,
    output_dir: str | Path,
    prefix: str = "",
) -> StereoFusionResult:
    if Image is None:
        raise RuntimeError("Pillow is not installed. Run: py -3.11 -m pip install pillow") from PILLOW_IMPORT_ERROR
    width = int(width)
    height = int(height)
    if width <= 0 or height <= 0:
        raise ValueError("Stereo fusion image width and height must be positive.")
    if float(period) <= 0:
        raise ValueError("Stereo fusion period must be positive.")

    num_views = 2
    num_channels = 3
    original_width = width
    views = _solid_views(mode, width, height)
    if abs(float(period) - int(float(period))) > 1e-12:
        raise NotImplementedError("非整数周期融合算法暂未移植，接口已保留，后续再添加。")

    period_value = int(round(float(period)))
    if period_value <= 0 or period_value % num_views != 0:
        raise ValueError(f"Fusion period {period_value} must be divisible by {num_views}.")

    offset_per_row = float(np.tan(np.radians(float(angle_deg))) * num_channels)
    max_offset = abs(offset_per_row) * max(0, height - 1)
    original_subpixel_width = original_width * num_channels
    tile_count = max(3, int(np.ceil((original_subpixel_width + 2 * max_offset) / original_subpixel_width)))

    tiled_views = [np.tile(view, (1, tile_count, 1)) for view in views]
    width = original_width * tile_count
    subpixel_width = width * num_channels
    all_subpixels = [view.reshape(height, -1).astype(np.uint8) for view in tiled_views]

    assignment = np.zeros((height, subpixel_width), dtype=int)
    positions = np.arange(subpixel_width)
    subpixels_per_view = period_value / num_views
    base_assignment = np.zeros(int(period_value), dtype=int)
    for index in range(int(period_value)):
        base_assignment[index] = int(np.floor((index % period_value) / subpixels_per_view + 1e-10))
    full_assignment = np.tile(base_assignment, int(np.ceil(subpixel_width / period_value)))[:subpixel_width]
    for row in range(height):
        row_offset = row * offset_per_row
        if row_offset >= 0:
            integer_offset = int(np.floor(row_offset + 0.5))
        else:
            integer_offset = int(np.ceil(row_offset - 0.5))
        seq_positions = (positions - integer_offset) % subpixel_width
        assignment[row, :] = full_assignment[seq_positions]

    fusion_subpixels = np.zeros((height, subpixel_width), dtype=np.uint8)
    for row in range(height):
        for view_index in range(num_views):
            mask = assignment[row, :] == view_index
            if np.any(mask):
                fusion_subpixels[row, mask] = all_subpixels[view_index][row, mask]

    fusion_rgb = fusion_subpixels.reshape(height, width, num_channels)
    start_col = (tile_count // 2) * original_width
    end_col = start_col + original_width
    fusion_rgb = fusion_rgb[:, start_col:end_col, :]

    output_path = Path(output_dir).expanduser().resolve()
    output_path.mkdir(parents=True, exist_ok=True)
    safe_prefix = prefix.strip("_") if prefix else "fusion"
    image_path = output_path / f"{safe_prefix}_{mode}_P{period_value:g}_A{float(angle_deg):g}.bmp"
    Image.fromarray(fusion_rgb, "RGB").save(image_path, format="BMP")
    return StereoFusionResult(
        mode=mode,
        image_path=image_path,
        width=original_width,
        height=height,
        period=float(period_value),
        angle_deg=float(angle_deg),
    )
