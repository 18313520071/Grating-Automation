# -*- coding: utf-8 -*-
from __future__ import annotations

from dataclasses import dataclass, field

@dataclass
class LayerParams:
    key: str
    label: str
    entity_name: str
    width: float
    height: float
    thickness: float
    x: float
    y: float
    z: float
    material: str


@dataclass
class GratingParams:
    pitch: float
    duty: float
    height: float
    width: float
    count: int
    length: float
    gamma: float
    x: float
    y: float
    z: float
    material: str


@dataclass
class RectangularSourceParams:
    width: float
    height: float
    thickness: float = 0.5
    x: float = 0.0
    y: float = 0.0
    z: float = -0.5
    entity_name: str = "LCD_AA_Rectangular_Source"
    power: float = 1.0
    flux_units: str = "Lumen"
    spatial_grid_file: str = ""
    emitting_surface_name: str = "RightSurface"
    spectrum_wavelength: float = 0.0
    overwrite_existing: bool = True
    aim_power_extent: str = "Aim Region"
    draw_aim_entity: str = "Yes"
    aim_alpha: float = 0.0
    aim_beta: float = 0.0
    aim_upper_angle: float = 0.0
    aim_lower_angle: float = 20.0
    ray_traceable: str = "No"



@dataclass
class NSRayGridPlacement:
    base_name: str
    x: float
    y: float
    z: float = 0.0


@dataclass
class LCDPixelGridSpec:
    aa_width: float
    aa_height: float
    resolution_x: int
    resolution_y: int
    subpix_x: float
    subpix_y: float

    @staticmethod
    def _snap_to_grid_center(target: float, count: int, pitch: float, extent: float) -> float:
        if count <= 0 or pitch <= 0 or extent <= 0:
            return target
        first_center = -extent / 2.0 + pitch / 2.0
        last_index = max(0, count - 1)
        index = round((target - first_center) / pitch)
        index = max(0, min(last_index, int(index)))
        return first_center + index * pitch

    def snap_x(self, target: float) -> float:
        return self._snap_to_grid_center(target, self.resolution_x, self.subpix_x, self.aa_width)

    def snap_y(self, target: float) -> float:
        return self._snap_to_grid_center(target, self.resolution_y, self.subpix_y, self.aa_height)

    def center_pixel(self) -> NSRayGridPlacement:
        return NSRayGridPlacement("NS_CenterPixel", 0.0, 0.0, 0.0)

    def horizontal_two_thirds_to_edge_pixel(self) -> NSRayGridPlacement:
        target_x = self.aa_width / 2.0 * (2.0 / 3.0)
        return NSRayGridPlacement("NS_Horizontal_2_3_EdgePixel", self.snap_x(target_x), 0.0, 0.0)

    def reserved_pixel(self, x: float = 0.0, y: float = 0.0) -> NSRayGridPlacement:
        snapped_x = 0.0 if abs(x) < 1e-12 else self.snap_x(x)
        snapped_y = 0.0 if abs(y) < 1e-12 else self.snap_y(y)
        return NSRayGridPlacement("NS_ReservedPixel_03", snapped_x, snapped_y, 0.0)

    def default_ns_grid_placements(self, reserved_x: float = 0.0, reserved_y: float = 0.0) -> tuple[NSRayGridPlacement, ...]:
        return (
            self.center_pixel(),
            self.horizontal_two_thirds_to_edge_pixel(),
            self.reserved_pixel(reserved_x, reserved_y),
        )


@dataclass
class NSRayGridParams:
    group_count: int = 3
    grid_zones: int = 51
    grid_lines: int = 101
    subtended_angle: float = 30.0
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    spacing: str = "Equiangle"
    vergence: str = "Divergent"
    base_name: str = "Grating_NSGrid"
    placements: tuple[NSRayGridPlacement, ...] = field(default_factory=tuple)


@dataclass
class LCDGratingModel:
    layers: list[str]
    grating: str

@dataclass
class NumericParameterTemplate:
    group_path: tuple[str, ...]
    name: str
    value: float
    description: str = ""


@dataclass
class ExpressionTemplate:
    group_path: tuple[str, ...]
    name: str
    expression: str
    description: str = ""


@dataclass
class PickupTemplate:
    group: str
    name: str
    data_access: str
    pickup_expression: str
    description: str = ""
    group_path: tuple[str, ...] = ()

    def resolved_group_path(self) -> tuple[str, ...]:
        if self.group_path:
            return self.group_path
        if self.group and self.group != "Pickups":
            return (self.group,)
        return ()
