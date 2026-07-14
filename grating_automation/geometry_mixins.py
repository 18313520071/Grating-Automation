# -*- coding: utf-8 -*-
from __future__ import annotations

import math
from .controller_support import *


class GeometryMixin:
    def make_rectangular_slab(self, params: LayerParams, apply_material: bool = True) -> str:
        self.delete_existing_named_entity(params.entity_name)
        result = self.js.MakeTube(
            params.thickness,
            params.width,
            params.height,
            "Rectangular",
            "",
        )
        self._check(result, f"MakeTube {params.entity_name}")
        entity_name = str(self._out_value(result, ""))
        self.refresh_pointer()
        entity_name = self.rename_entity(entity_name, params.entity_name)
        if params.x or params.y or params.z:
            self.move_entity(entity_name, params.x, params.y, params.z)
        if apply_material:
            self.set_entity_material(entity_name, params.material)
        return entity_name

    def move_entity(self, name: str, dx: float, dy: float, dz: float) -> None:
        self._check(self.js.MoveVector(name, dx, dy, dz), f"MoveVector {name}")

    def ensure_model(self) -> None:
        self.start_lighttools()
        if not self.has_model:
            self.new_model()

    def create_grating_with_texture(self, grating: GratingParams) -> str:
        self.delete_existing_named_entity("LCD_05_Grating")
        blank_width, blank_length = self.expanded_grating_size(grating)
        result = self.js.MakeTube(
            grating.height,
            blank_width,
            blank_length,
            "Rectangular",
            "",
        )
        self._check(result, "MakeTube LCD_05_Grating")
        raw_name = str(self._out_value(result, ""))
        name = self.rename_entity(raw_name, "LCD_05_Grating")
        if grating.x or grating.y or grating.z:
            self.move_entity(name, grating.x, grating.y, grating.z)
        self.refresh_pointer()
        self.repaint()
        System.Threading.Thread.Sleep(250)
        self.wait_for_surface_names(name, attempts=30)
        self.apply_cylindrical_bump_texture(name, grating, blank_width, blank_length)
        self.set_entity_material(name, grating.material)
        name = self.rotate_entity_about_z(name, grating.gamma, grating.x, grating.y, grating.z)
        name = self.rename_entity(name, "LCD_05_Grating")
        self.refresh_pointer()
        return name

    @staticmethod
    def rotated_cover_size(width: float, height: float, gamma_degrees: float) -> tuple[float, float]:
        theta = math.radians(gamma_degrees)
        cos_theta = abs(math.cos(theta))
        sin_theta = abs(math.sin(theta))
        return (
            width * cos_theta + height * sin_theta,
            width * sin_theta + height * cos_theta,
        )

    def expanded_grating_size(self, grating: GratingParams) -> tuple[float, float]:
        cover_width, cover_height = self.rotated_cover_size(grating.width, grating.length, grating.gamma)
        margin = self.grating_trim_margin(grating)
        raw_width = max(cover_width, grating.pitch * grating.count) + 2.0 * margin
        raw_length = cover_height + 2.0 * margin
        return self.snap_grating_width_to_pitch(raw_width, grating.pitch), raw_length

    @staticmethod
    def snap_grating_width_to_pitch(width: float, pitch: float) -> float:
        if pitch <= 0:
            return width
        return max(pitch, math.ceil(width / pitch) * pitch)

    @staticmethod
    def grating_trim_margin(grating: GratingParams) -> float:
        diagonal_margin = math.hypot(grating.width, grating.length) * 0.02
        pitch_margin = grating.pitch * GRATING_TRIM_MARGIN_PITCHES
        return max(diagonal_margin, pitch_margin, grating.pitch, grating.height * 4.0, 1e-3)

    def rotate_entity_about_z(self, name: str, gamma: float, x: float, y: float, z: float) -> str:
        if abs(gamma) <= 1e-9:
            return name
        self._check(
            self.js.RotateAboutAnyAxis(name, gamma, 0.0, 0.0, 1.0, x, y, z),
            f"RotateAboutAnyAxis {name}",
        )
        self.refresh_pointer()
        if not self.db_key_exists(name):
            name = self.rename_entity(name, name)
        return name

    def list_surface_names(self, solid_name: str) -> list[str]:
        self.refresh_pointer()
        try:
            surface_list, status = self.lt.DbList(solid_name, "Surface", 0)
        except Exception:
            return []
        if int(status) != 0:
            return []
        try:
            size_result = self.lt.ListSize(surface_list, 0)
            count = int(size_result[0] if isinstance(size_result, tuple) else size_result)
        except Exception:
            return []
        names: list[str] = []
        for index in range(1, count + 1):
            try:
                item_result = self.lt.ListAtPos(surface_list, index, 0)
                surface_key = str(item_result[0] if isinstance(item_result, tuple) else item_result)
                name_result = self.lt.DbGet(surface_key, "Name", 0, 0, 0)
                name = str(name_result[0] if isinstance(name_result, tuple) else name_result)
            except Exception:
                continue
            if name and name not in names:
                names.append(name)
        return names

    def wait_for_surface_names(self, solid_name: str, attempts: int = 20) -> list[str]:
        names: list[str] = []
        for attempt in range(attempts):
            names = self.list_surface_names(solid_name)
            if names:
                return names
            self.repaint()
            self.refresh_pointer()
            System.Threading.Thread.Sleep(100 + attempt * 50)
        return names

    def texture_surface_candidates(self, solid_name: str, preferred_surface: str) -> list[str]:
        names = self.list_surface_names(solid_name)
        ordered = [preferred_surface, "RightSurface", "Right Surface", "Right", "TopSurface", "Top Surface", "Top"]
        ordered.extend([name for name in names if "Right" in name])
        ordered.extend([name for name in names if "Top" in name])
        ordered.extend(names)
        result: list[str] = []
        for name in ordered:
            if name and name not in result:
                result.append(name)
        return result

    def find_named_zone_key(self, solid_name: str, zone_name: str) -> str:
        self.refresh_pointer()
        try:
            zone_list, status = self.lt.DbList(solid_name, "Zone", 0)
        except Exception:
            return ""
        if int(status) != 0:
            return ""
        try:
            size_result = self.lt.ListSize(zone_list, 0)
            count = int(size_result[0] if isinstance(size_result, tuple) else size_result)
        except Exception:
            return ""
        for index in range(1, count + 1):
            try:
                item_result = self.lt.ListAtPos(zone_list, index, 0)
                zone_key = str(item_result[0] if isinstance(item_result, tuple) else item_result)
                name_result = self.lt.DbGet(zone_key, "Name", 0, 0, 0)
                name = str(name_result[0] if isinstance(name_result, tuple) else name_result)
            except Exception:
                continue
            if name == zone_name:
                return zone_key
        return ""

    def ensure_texture_zone(self, solid_name: str, surface_name: str, zone_name: str) -> str:
        last_rc = None
        last_candidates: list[str] = []
        self.wait_for_surface_names(solid_name)
        for attempt in range(12):
            listed_key = self.find_named_zone_key(solid_name, zone_name)
            if listed_key:
                return listed_key

            last_candidates = self.texture_surface_candidates(solid_name, surface_name)
            for candidate_surface in last_candidates:
                canonical_key = f"SOLID[{solid_name}].SURFACE[{candidate_surface}].ZONE[{zone_name}]"
                if self.db_key_exists(canonical_key):
                    return canonical_key
                result = self.js.MakeTexture2(solid_name, candidate_surface, JSNET2.TexTypes.Cylinder)
                last_rc = self._status_value(result)
                self.refresh_pointer()
                System.Threading.Thread.Sleep(100)
                if self.db_key_exists(canonical_key):
                    return canonical_key
                listed_key = self.find_named_zone_key(solid_name, zone_name)
                if listed_key:
                    return listed_key
            self.repaint()
            self.refresh_pointer()
            System.Threading.Thread.Sleep(250 + attempt * 100)
        raise RuntimeError(
            f"Texture zone was not created on {solid_name}; tried surfaces = "
            f"{last_candidates}; last return code = {last_rc}"
        )

    def apply_cylindrical_bump_texture(
        self,
        solid_name: str,
        grating: GratingParams,
        surface_width: float | None = None,
        surface_height: float | None = None,
    ) -> bool:
        if surface_width is None or surface_height is None:
            surface_width, surface_height = self.expanded_grating_size(grating)
        texture_width = surface_width
        texture_height = surface_height
        element_width = grating.pitch * grating.duty
        element_height = texture_height
        element_x_offset = 0.0
        element_y_offset = 0.0
        cylinder_radius = (element_width * element_width) / (8.0 * grating.height) + grating.height / 2.0
        surface_name = GRATING_TEXTURE_SURFACE
        zone_name = GRATING_TEXTURE_ZONE
        zone_key = self.ensure_texture_zone(solid_name, surface_name, zone_name)
        ok = True

        ok = self._warn_if_failed(
            self.js.ModifyTextureKey(
                zone_key,
                "Rectangular",
                "Cylinder",
                0.0,
                0.0,
                texture_width,
                texture_height,
                grating.pitch,
                texture_height,
                grating.height,
                cylinder_radius,
                "Bump",
                0.0,
                "X",
                0.0,
                element_x_offset,
                element_y_offset,
                0.0,
                0.0,
                element_width,
                element_height,
                0.0,
                0.0,
                0.0,
                0.0,
                0.0,
                0.0,
                0.0,
            ),
            f"ModifyTextureKey {zone_key}",
        ) and ok
        return ok

    def build_lcd_grating_model(
        self,
        layers: list[LayerParams],
        grating: GratingParams,
        clear_existing: bool = True,
        numeric_parameter_values: dict[str, float] | None = None,
        expression_parameter_values: dict[str, str] | None = None,
    ) -> LCDGratingModel:
        self.start_lighttools()
        if not self.has_model or clear_existing:
            self.new_model()
        self.load_project_resource_libraries()

        self.validate_layers(layers)
        self.validate_grating(grating)

        layer_names = [self.make_rectangular_slab(layer, apply_material=False) for layer in layers]
        grating_name = self.create_grating_with_texture(grating)
        for layer_name, layer in zip(layer_names, layers):
            self.set_entity_material(layer_name, layer.material)
        self.apply_optical_contact_between_layers(layer_names, grating_name)

        self.current_entities = list(layer_names)
        self.current_grating_entity = grating_name
        self.current_layers = {
            layer.key: replace(layer, entity_name=layer_names[index])
            for index, layer in enumerate(layers)
        }
        self.current_grating = replace(grating)
        self.publish_parameter_controls(
            layers,
            grating,
            numeric_parameter_values=numeric_parameter_values,
            expression_parameter_values=expression_parameter_values,
        )
        self.repaint()
        self.message("Python created LCD grating model and parameter controls.")
        return LCDGratingModel(layers=layer_names, grating=grating_name)

    @staticmethod
    def validate_layers(layers: list[LayerParams]) -> None:
        for layer in layers:
            if layer.width <= 0 or layer.height <= 0 or layer.thickness <= 0:
                raise ValueError(f"{layer.label}: width, height and thickness must be positive")

    @staticmethod
    def validate_grating(grating: GratingParams) -> None:
        if grating.pitch <= 0 or grating.height <= 0 or grating.width <= 0 or grating.length <= 0:
            raise ValueError("Grating pitch, height, width and length must be positive")
        if not 0 < grating.duty <= 1:
            raise ValueError("Grating duty cycle must be in (0, 1]")
        if grating.count <= 0:
            raise ValueError("Grating count must be positive")
