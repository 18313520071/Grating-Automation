# -*- coding: utf-8 -*-
"""
LCD grating automation for LightTools.

The model is built around the origin. From bottom to top:
    1. CFClass
    2. Upper POL
    3. OCA
    4. Base
    5. One grating substrate with cylindrical bump texture on the top surface

Run GUI:
    python build_lighttools_model.py

Run once from command line:
    python build_lighttools_model.py --cli
"""

from __future__ import annotations

import argparse
import math
import os
import re
from dataclasses import dataclass, replace
from pathlib import Path

try:
    import clr
except ModuleNotFoundError as exc:
    raise ModuleNotFoundError(
        "Missing dependency 'pythonnet', which provides the 'clr' module. "
        "Install it into the Python interpreter that runs this script: "
        "python -m pip install pythonnet"
    ) from exc


LTCOM64_DLL = (
    r"C:\Program Files\Common Files\Optical Research Associates"
    r"\LightTools\LTCOM64.dll"
)
DEFAULT_LT_EXE = r"C:\Program Files\Optical Research Associates\LightTools 9.0.0\lt.exe"


clr.AddReference(LTCOM64_DLL)
import System  # noqa: E402
from LTCOM64 import JSNET2, LTAPIx  # noqa: E402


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


DEFAULT_LAYERS = [
    ("cfclass", "CFClass", "LCD_01_CFClass", 20.0, 12.0, 0.50, "PMMA"),
    ("upper_pol", "Upper POL", "LCD_02_Upper_POL", 20.0, 12.0, 0.12, "PMMA"),
    ("oca", "OCA", "LCD_03_OCA", 20.0, 12.0, 0.20, "ACRYLIC_SPECIAL"),
    ("base", "Base", "LCD_04_Base", 20.0, 12.0, 0.70, "NBK7_SCHOTT"),
]
GRATING_TEXTURE_SURFACE = "RightSurface"
GRATING_TEXTURE_ZONE = "Texture"
GRATING_TRIM_MARGIN_PITCHES = 4.0
DEFAULT_NUMERIC_PARAMETERS = [
    ("sc", 1.0012, "pitch宽度调制系数", ""),
    ("lenthofpixel", 0.1536, "0.0192*8(pitch基本宽度 子像素宽度*数量）", ""),
    ("H_CF", 0.5, "CF_Class厚度", "各层厚度"),
    ("H_POL", 0.117, "POL厚度", "各层厚度"),
    ("H_OCA", 0.025, "OCA厚度", "各层厚度"),
    ("H_basal", 0.2, "光栅基底厚度", "各层厚度"),
    ("H_grating", 0.001, "光栅基材厚度", "各层厚度"),
    ("R", 0.37, "柱镜半径值", "R_柱镜光栅半径"),
    ("xtrans", 0.11, "柱镜横向偏移量", "xtrans_x向偏移"),
    ("THETA", 18.435, "光栅纹理Theta角度(正值-逆时针旋转)", "纹理角度Theta"),
    ("LCD_X", 110.59, "LCDAA区长度", "LCD规格"),
    ("LCD_Y", 62.208, "LCDAA区宽度", "LCD规格"),
    ("subpix_x", 0.0192, "子像素x向长度", "LCD规格"),
    ("subpix_y", 0.0576, "子像素y向长度", "LCD规格"),
    ("resolution_x", 5760, "横向像素数*3(x向子像素数量)", "LCD规格"),
    ("resolution_y", 1080, "纵向像素数(y向子像素数量)", "LCD规格"),
]

# BEGIN GENERATED PARAMETER TEMPLATES
DEFAULT_EXPRESSION_GROUP_TEMPLATES: list[tuple[str, ...]] = [
    ('各层厚度',),
    ('R_柱镜光栅半径',),
    ('xtrans_x向偏移',),
    ('纹理角度Theta',),
    ('LCD规格',),
]
DEFAULT_NUMERIC_PARAMETER_TEMPLATES: list[NumericParameterTemplate] = [
    NumericParameterTemplate(
        group_path=(),
        name='sc',
        value=1.0,
        description='pitch宽度调制系数',
    ),
    NumericParameterTemplate(
        group_path=(),
        name='numberofsubpixel',
        value=8.0,
        description='一个周期的子像素数量',
    ),
    NumericParameterTemplate(
        group_path=('各层厚度',),
        name='H_CF',
        value=0.5,
        description='CF_Class厚度',
    ),
    NumericParameterTemplate(
        group_path=('各层厚度',),
        name='H_POL',
        value=0.117,
        description='POL厚度',
    ),
    NumericParameterTemplate(
        group_path=('各层厚度',),
        name='H_OCA',
        value=0.025,
        description='OCA厚度',
    ),
    NumericParameterTemplate(
        group_path=('各层厚度',),
        name='H_grating',
        value=0.001,
        description='光栅基材厚度',
    ),
    NumericParameterTemplate(
        group_path=('R_柱镜光栅半径',),
        name='R',
        value=0.37,
        description='柱镜半径值',
    ),
    NumericParameterTemplate(
        group_path=('xtrans_x向偏移',),
        name='xtrans',
        value=0.11,
        description='柱镜横向偏移量',
    ),
    NumericParameterTemplate(
        group_path=('纹理角度Theta',),
        name='THETA',
        value=0.0,
        description='光栅纹理Theta角度(正值-逆时针旋转)',
    ),
    NumericParameterTemplate(
        group_path=('LCD规格',),
        name='LCD_X',
        value=110.59,
        description='LCDAA区长度',
    ),
    NumericParameterTemplate(
        group_path=('LCD规格',),
        name='LCD_Y',
        value=62.208,
        description='LCDAA区宽度',
    ),
    NumericParameterTemplate(
        group_path=('LCD规格',),
        name='subpix_x',
        value=0.0192,
        description='子像素x向长度',
    ),
    NumericParameterTemplate(
        group_path=('LCD规格',),
        name='subpix_y',
        value=0.0576,
        description='子像素y向长度',
    ),
    NumericParameterTemplate(
        group_path=('LCD规格',),
        name='resolution_x',
        value=5760.0,
        description='横向像素数*3(x向子像素数量)',
    ),
    NumericParameterTemplate(
        group_path=('LCD规格',),
        name='resolution_y',
        value=1080.0,
        description='纵向像素数(y向子像素数量)',
    ),
    NumericParameterTemplate(
        group_path=('各层厚度',),
        name='H_basal',
        value=0.2,
        description='光栅基底厚度',
    ),
]
DEFAULT_EXPRESSION_TEMPLATES: list[ExpressionTemplate] = [
    ExpressionTemplate(
        group_path=(),
        name='pitch',
        expression='lenthofpixel*sc',
        description='pitch宽度(沿LCD长边方向)',
    ),
    ExpressionTemplate(
        group_path=(),
        name='lenthofpixel',
        expression='numberofsubpixel*subpix_x',
        description='一个周期宽度',
    ),
]
# END GENERATED PARAMETER TEMPLATES

# BEGIN GENERATED PICKUP TEMPLATES
DEFAULT_PICKUP_GROUP_TEMPLATES: list[tuple[str, ...]] = [
    ('H_厚度',),
    ('Z_高度定位',),
    ('Width_长',),
    ('Height_宽',),
]
DEFAULT_PICKUP_TEMPLATES: list[PickupTemplate] = [
    PickupTemplate(
        group='Pickups',
        name='xtrans_1',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_05_Grating].CUBE_PRIMITIVE[CubePrimitive_5].PLANAR_SURFACE[RightSurface].ZONE[Texture].TEXTURE_ZONE_EXTENT[zone].TEXTURE_PLACEMENT[Placement].X Offset',
        pickup_expression='xtrans',
        description='柱镜横向偏移量',
        group_path=(),
    ),
    PickupTemplate(
        group='Pickups',
        name='X_Spacing',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_05_Grating].CUBE_PRIMITIVE[CubePrimitive_5].PLANAR_SURFACE[RightSurface].ZONE[Texture].TEXTURE_ZONE_EXTENT[zone].TEXTURE_PLACEMENT[Placement].X Spacing',
        pickup_expression='pitch*cos(THETA)',
        description='pitch(柱镜宽度)',
        group_path=(),
    ),
    PickupTemplate(
        group='Pickups',
        name='Radius',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_05_Grating].CUBE_PRIMITIVE[CubePrimitive_5].PLANAR_SURFACE[RightSurface].ZONE[Texture].TEXTURE_ZONE_EXTENT[zone].CYLINDER_UNIT_CELL[CylinderElement].Radius',
        pickup_expression='R',
        description='柱镜半径',
        group_path=(),
    ),
    PickupTemplate(
        group='Pickups',
        name='柱镜矢高',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_05_Grating].CUBE_PRIMITIVE[CubePrimitive_5].PLANAR_SURFACE[RightSurface].ZONE[Texture].TEXTURE_ZONE_EXTENT[zone].CYLINDER_UNIT_CELL[CylinderElement].SurfaceToVertex',
        pickup_expression='R-(R*R-0.25*pitch*pitch*cos(THETA)*cos(THETA))^0.5',
        description='柱镜矢高',
        group_path=(),
    ),
    PickupTemplate(
        group='H_厚度',
        name='Pickup_H_CF',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_01_CFClass].CUBE_PRIMITIVE[CubePrimitive_1].Length',
        pickup_expression='H_CF',
        description='LCD_01_CFClass thickness pickup controlled by H_CF',
        group_path=('H_厚度',),
    ),
    PickupTemplate(
        group='H_厚度',
        name='Pickup_H_POL',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_02_Upper_POL].CUBE_PRIMITIVE[CubePrimitive_2].Length',
        pickup_expression='H_POL',
        description='LCD_02_Upper_POL thickness pickup controlled by H_POL',
        group_path=('H_厚度',),
    ),
    PickupTemplate(
        group='H_厚度',
        name='Pickup_H_OCA',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_03_OCA].CUBE_PRIMITIVE[CubePrimitive_3].Length',
        pickup_expression='H_OCA',
        description='LCD_03_OCA thickness pickup controlled by H_OCA',
        group_path=('H_厚度',),
    ),
    PickupTemplate(
        group='H_厚度',
        name='Pickup_H_basal',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_04_Base].CUBE_PRIMITIVE[CubePrimitive_4].Length',
        pickup_expression='H_basal',
        description='LCD_04_Base thickness pickup controlled by H_basal',
        group_path=('H_厚度',),
    ),
    PickupTemplate(
        group='H_厚度',
        name='Pickup_H_grating',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_05_Grating].CUBE_PRIMITIVE[CubePrimitive_5].Length',
        pickup_expression='H_grating',
        description='LCD_05_Grating thickness pickup controlled by H_grating',
        group_path=('H_厚度',),
    ),
    PickupTemplate(
        group='Z_高度定位',
        name='Pickup_Z_CF',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_01_CFClass].Z',
        pickup_expression='0.001',
        description='CF高度定位',
        group_path=('Z_高度定位',),
    ),
    PickupTemplate(
        group='Z_高度定位',
        name='Pickup_Z_POL',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_02_Upper_POL].Z',
        pickup_expression='0.001+H_CF',
        description='',
        group_path=('Z_高度定位',),
    ),
    PickupTemplate(
        group='Z_高度定位',
        name='Pickup_Z_OCA',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_03_OCA].Z',
        pickup_expression='0.001+H_CF+H_POL',
        description='',
        group_path=('Z_高度定位',),
    ),
    PickupTemplate(
        group='Z_高度定位',
        name='Pickup_Z_basal',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_04_Base].Z',
        pickup_expression='0.001+H_CF+H_POL+H_OCA',
        description='',
        group_path=('Z_高度定位',),
    ),
    PickupTemplate(
        group='Z_高度定位',
        name='Pickup_Z_grating',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_05_Grating].Z',
        pickup_expression='0.001+H_CF+H_POL+H_OCA+H_basal',
        description='',
        group_path=('Z_高度定位',),
    ),
    PickupTemplate(
        group='Width_长',
        name='Width_CF',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_01_CFClass].CUBE_PRIMITIVE[CubePrimitive_1].Width',
        pickup_expression='LCD_X+20',
        description='',
        group_path=('Width_长',),
    ),
    PickupTemplate(
        group='Width_长',
        name='Width_POL',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_02_Upper_POL].CUBE_PRIMITIVE[CubePrimitive_2].Width',
        pickup_expression='LCD_X+20',
        description='',
        group_path=('Width_长',),
    ),
    PickupTemplate(
        group='Width_长',
        name='Width_OCA',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_03_OCA].CUBE_PRIMITIVE[CubePrimitive_3].Width',
        pickup_expression='LCD_X+20',
        description='',
        group_path=('Width_长',),
    ),
    PickupTemplate(
        group='Width_长',
        name='Width_basal',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_04_Base].CUBE_PRIMITIVE[CubePrimitive_4].Width',
        pickup_expression='LCD_X+20',
        description='',
        group_path=('Width_长',),
    ),
    PickupTemplate(
        group='Height_宽',
        name='Height_CF',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_01_CFClass].CUBE_PRIMITIVE[CubePrimitive_1].Height',
        pickup_expression='LCD_Y+12',
        description='',
        group_path=('Height_宽',),
    ),
    PickupTemplate(
        group='Height_宽',
        name='Height_POL',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_02_Upper_POL].CUBE_PRIMITIVE[CubePrimitive_2].Height',
        pickup_expression='LCD_Y+12',
        description='',
        group_path=('Height_宽',),
    ),
    PickupTemplate(
        group='Height_宽',
        name='Height_OCA',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_03_OCA].CUBE_PRIMITIVE[CubePrimitive_3].Height',
        pickup_expression='LCD_Y+12',
        description='',
        group_path=('Height_宽',),
    ),
    PickupTemplate(
        group='Height_宽',
        name='Height_basal',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_04_Base].CUBE_PRIMITIVE[CubePrimitive_4].Height',
        pickup_expression='LCD_Y+12',
        description='',
        group_path=('Height_宽',),
    ),
    PickupTemplate(
        group='Pickups',
        name='Gamma',
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_05_Grating].CUBE_PRIMITIVE[CubePrimitive_5].PLANAR_SURFACE[RightSurface].ZONE[Texture].TEXTURE_ZONE_EXTENT[zone].CYLINDER_UNIT_CELL[CylinderElement].Theta',
        pickup_expression='THETA',
        description='',
        group_path=(),
    ),
]
# END GENERATED PICKUP TEMPLATES


class LightToolsLCDGrating:
    """LightTools wrapper focused on LCD grating model creation and editing."""

    def __init__(self, lt_exe: str = DEFAULT_LT_EXE) -> None:
        self.lt_exe = lt_exe
        self.js = JSNET2()
        self.lt = LTAPIx()
        self.connected = False
        self.has_model = False
        self.current_entities: list[str] = []
        self.current_grating_entity: str = ""
        self.current_layers: dict[str, LayerParams] = {}
        self.current_grating: GratingParams | None = None

    @staticmethod
    def _status_value(result) -> int:
        if isinstance(result, tuple):
            return int(result[0])
        return int(result)

    @staticmethod
    def _out_value(result, fallback):
        if isinstance(result, tuple) and len(result) >= 2:
            return result[1]
        return fallback

    def _check(self, result, action: str) -> None:
        rc = self._status_value(result)
        if rc != 0:
            raise RuntimeError(f"{action} failed, return code = {rc}")

    def _warn_if_failed(self, result, action: str) -> bool:
        rc = self._status_value(result)
        if rc == 0:
            return True
        print(f"Warning: {action} failed, return code = {rc}")
        return False

    def start_lighttools(self) -> None:
        if self.connected:
            return
        if not os.path.exists(self.lt_exe):
            raise FileNotFoundError(f"LightTools executable was not found: {self.lt_exe}")

        result = self.js.StartLightTools(self.lt_exe, 0)
        if isinstance(result, tuple):
            pid, status = result[0], int(result[1])
        else:
            pid, status = result, 0
        if status != 0:
            raise RuntimeError(f"StartLightTools failed, status = {status}")

        self.js.UpdateLTPointer()
        self.lt.UpdateLTPointer()
        self.connected = True
        print(f"Connected to LightTools, PID = {pid}")

    @staticmethod
    def lighttools_process_ids() -> list[int]:
        processes = []
        for process in System.Diagnostics.Process.GetProcesses():
            try:
                name = str(process.ProcessName).lower()
            except Exception:
                continue
            if name == "lt" or name == "lighttools" or name.startswith("lt"):
                processes.append(process)
        try:
            processes.sort(key=lambda item: item.StartTime, reverse=True)
        except Exception:
            pass
        return [int(process.Id) for process in processes]

    def attach_to_open_lighttools(self, pid: int | None = None) -> None:
        if self.connected:
            return
        candidate_pids = [pid] if pid is not None else self.lighttools_process_ids()
        errors: list[str] = []
        for candidate_pid in candidate_pids:
            try:
                self.js.LTPID = int(candidate_pid)
                self.lt = LTAPIx()
                self.update_lt_pointer()
                server_id = int(self.lt.GetServerID())
                if server_id != int(candidate_pid):
                    errors.append(f"PID {candidate_pid}: attached server id {server_id}")
                    continue
                self.connected = True
                self.has_model = True
                print(f"Attached to open LightTools, PID = {candidate_pid}")
                return
            except Exception as exc:
                errors.append(f"PID {candidate_pid}: {exc}")
        detail = "; ".join(errors) if errors else "no LightTools process was found"
        raise RuntimeError(f"Could not attach to an open LightTools session: {detail}")

    def new_model(self) -> None:
        self.start_lighttools()
        self._check(self.js.NewV3D(), "NewV3D")
        self.has_model = True
        self.current_entities = []
        self.current_grating_entity = ""
        self.current_layers = {}
        self.current_grating = None

    def clear_current_model_entities(self) -> None:
        names = list(self.current_entities)
        if self.current_grating_entity:
            names.append(self.current_grating_entity)
        for name in reversed(names):
            try:
                self.js.DeleteEntity(name)
            except Exception:
                pass
        self.current_entities = []
        self.current_grating_entity = ""
        self.current_layers = {}
        self.current_grating = None

    def repaint(self) -> None:
        self.js.RepaintV3DViews()

    def delete_entity(self, name: str) -> None:
        try:
            self.js.DeleteEntity(name)
        except Exception:
            pass

    def delete_existing_named_entity(self, name: str) -> None:
        self.lt.UpdateLTPointer()
        for _ in range(20):
            if not self.db_key_exists(name):
                return
            self.delete_entity(name)
            self.lt.UpdateLTPointer()
        raise RuntimeError(f"Could not remove existing LightTools entity: {name}")

    def message(self, text: str) -> None:
        try:
            self.lt.Message(text)
        except Exception:
            print(text)

    def update_lt_pointer(self) -> None:
        try:
            self.js.UpdateLTPointer()
        except Exception:
            pass
        updater = getattr(self.lt, "UpdateLTPointer", None)
        if updater is not None:
            updater()

    def refresh_pointer(self) -> None:
        self.update_lt_pointer()

    def rename_entity(self, old_name: str, new_name: str) -> str:
        self.refresh_pointer()
        if old_name == new_name and self.db_key_exists(new_name):
            return new_name
        try:
            result = self.js.RenameLastEntity(new_name, "Solid")
            if self._status_value(result) == 0:
                self.refresh_pointer()
                return str(self._out_value(result, new_name)) or new_name
        except Exception:
            pass
        try:
            result = self.lt.DbSet(old_name, "Name", new_name, 0, 0)
            if self._status_value(result) == 0:
                self.refresh_pointer()
                return new_name
        except Exception:
            pass
        print(f"Warning: could not rename {old_name} to {new_name}")
        return old_name

    def set_entity_material(self, name: str, material: str) -> bool:
        if not material:
            return True
        self.lt.UpdateLTPointer()
        try:
            return self._warn_if_failed(
                self.lt.DbSet(name, "Material", material, 0, 0),
                f"Set Material {name}",
            )
        except Exception as exc:
            print(f"Warning: Set Material {name} failed: {exc}")
            return False

    def make_rectangular_slab(self, params: LayerParams) -> str:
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
        self.lt.UpdateLTPointer()
        entity_name = self.rename_entity(entity_name, params.entity_name)
        if params.x or params.y or params.z:
            self.move_entity(entity_name, params.x, params.y, params.z)
        self.set_entity_material(entity_name, params.material)
        return entity_name

    def move_entity(self, name: str, dx: float, dy: float, dz: float) -> None:
        self._check(self.js.MoveVector(name, dx, dy, dz), f"MoveVector {name}")

    def ensure_model(self) -> None:
        self.start_lighttools()
        if not self.has_model:
            self.new_model()

    def apply_layer_params(self, params: LayerParams, publish: bool = True) -> str:
        self.ensure_model()
        self.validate_layers([params])
        old = self.current_layers.get(params.key)
        if old is None:
            name = self.make_rectangular_slab(params)
            self.current_layers[params.key] = replace(params)
            if name not in self.current_entities:
                self.current_entities.append(name)
            if publish:
                self.publish_current_parameter_controls()
                self.repaint()
            return name

        dimensions_changed = any(
            abs(a - b) > 1e-9
            for a, b in (
                (old.width, params.width),
                (old.height, params.height),
                (old.thickness, params.thickness),
            )
        )
        if dimensions_changed:
            self.delete_entity(old.entity_name)
            name = self.make_rectangular_slab(params)
            self.current_entities = [
                name if item == old.entity_name else item for item in self.current_entities
            ]
        else:
            dx = params.x - old.x
            dy = params.y - old.y
            dz = params.z - old.z
            if dx or dy or dz:
                self.move_entity(old.entity_name, dx, dy, dz)
            self.set_entity_material(old.entity_name, params.material)
            name = old.entity_name

        self.current_layers[params.key] = replace(params, entity_name=name)
        if publish:
            self.publish_current_parameter_controls()
            self.repaint()
        return name

    def apply_grating_params(self, grating: GratingParams, publish: bool = True) -> str:
        self.ensure_model()
        self.validate_grating(grating)
        old = self.current_grating
        if old is None or not self.current_grating_entity:
            self.current_grating_entity = self.create_grating_with_texture(grating)
        elif self.grating_geometry_changed(old, grating):
            self.delete_entity(self.current_grating_entity)
            self.current_grating_entity = self.create_grating_with_texture(grating)
        else:
            dx = grating.x - old.x
            dy = grating.y - old.y
            dz = grating.z - old.z
            if dx or dy or dz:
                self.move_entity(self.current_grating_entity, dx, dy, dz)
            self.set_entity_material(self.current_grating_entity, grating.material)
        self.current_grating = replace(grating)
        if publish:
            self.publish_current_parameter_controls()
            self.repaint()
        return self.current_grating_entity

    def apply_lcd_grating_params(self, layers: list[LayerParams], grating: GratingParams) -> str:
        self.ensure_model()
        self.validate_layers(layers)
        self.validate_grating(grating)
        for layer in layers:
            self.apply_layer_params(layer, publish=False)
        grating_name = self.apply_grating_params(grating, publish=False)
        self.publish_current_parameter_controls()
        self.repaint()
        return grating_name

    def apply_grating_texture_params(self, grating: GratingParams) -> None:
        self.ensure_model()
        self.validate_grating(grating)
        if not self.current_grating_entity:
            self.current_grating_entity = self.create_grating_with_texture(grating)
        else:
            self.apply_cylindrical_bump_texture(
                self.current_grating_entity,
                grating,
                grating.width,
                grating.length,
            )
        self.current_grating = replace(grating)
        self.repaint()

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
        self.set_entity_material(name, grating.material)
        self.apply_cylindrical_bump_texture(name, grating, blank_width, blank_length)
        return name

    @staticmethod
    def grating_geometry_changed(old: GratingParams, new: GratingParams) -> bool:
        return (
            abs(old.pitch - new.pitch) > 1e-9
            or abs(old.duty - new.duty) > 1e-9
            or abs(old.height - new.height) > 1e-9
            or abs(old.width - new.width) > 1e-9
            or abs(old.length - new.length) > 1e-9
            or old.count != new.count
        )

    def expanded_grating_size(self, grating: GratingParams) -> tuple[float, float]:
        return grating.width, grating.length

    @staticmethod
    def rotated_texture_element_length(width: float, height: float, pitch: float) -> float:
        margin = max(abs(pitch) * 8.0, 1e-3)
        return math.hypot(width, height) + 2.0 * margin

    @classmethod
    def texture_zone_size(cls, width: float, height: float, theta_degrees: float, pitch: float) -> tuple[float, float]:
        theta = math.radians(theta_degrees)
        margin = max(abs(pitch) * 2.0, 1e-3)
        element_length = cls.rotated_texture_element_length(width, height, pitch)
        zone_width = width + element_length * abs(math.sin(theta)) + 2.0 * margin
        zone_height = element_length
        return zone_width, zone_height

    @staticmethod
    def projected_texture_pitch(pitch: float, theta_degrees: float) -> float:
        projected = abs(pitch * math.cos(math.radians(theta_degrees)))
        return max(projected, abs(pitch) * 1e-6, 1e-9)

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
        for attempt in range(8):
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
        texture_width, texture_height = self.texture_zone_size(
            surface_width,
            surface_height,
            grating.gamma,
            grating.pitch,
        )
        texture_x_spacing = self.projected_texture_pitch(grating.pitch, grating.gamma)
        element_width = texture_x_spacing * grating.duty
        element_height = self.rotated_texture_element_length(surface_width, surface_height, grating.pitch)
        element_x_offset = 0.0
        element_y_offset = texture_height / 2.0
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
                texture_x_spacing,
                element_height,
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
                grating.gamma,
            ),
            f"ModifyTextureKey {zone_key}",
        ) and ok
        return ok

    @staticmethod
    def _cmd_quote(text: object) -> str:
        return f'"{str(text).replace(chr(34), chr(39))}"'

    @staticmethod
    def _is_number(value) -> bool:
        return isinstance(value, (int, float)) and not isinstance(value, bool)

    def lt_command(self, command: str, action: str, warn: bool = True) -> bool:
        try:
            result = self.lt.Cmd(command)
        except Exception as exc:
            if warn:
                print(f"Warning: {action} failed: {exc}")
            return False
        if str(result) == "ltStatusSuccess":
            return True
        if warn:
            print(f"Warning: {action} failed, return code = {result}")
        return False

    def list_parametric_items(self, filter_name: str) -> list[str]:
        self.refresh_pointer()
        try:
            item_list, status = self.lt.DbList("PARAMETRIC_CONTROLS[1]", filter_name, 0)
        except Exception:
            return []
        if int(status) != 0:
            return []
        try:
            count_result = self.lt.ListSize(item_list, 0)
            count = int(count_result[0] if isinstance(count_result, tuple) else count_result)
        except Exception:
            return []
        keys: list[str] = []
        for index in range(1, count + 1):
            try:
                item_result = self.lt.ListAtPos(item_list, index, 0)
                key = str(item_result[0] if isinstance(item_result, tuple) else item_result)
            except Exception:
                continue
            if key:
                keys.append(key)
        return keys

    def parametric_item_name(self, key: str) -> str:
        try:
            result = self.lt.DbGet(key, "Name", 0, 0, 0)
        except Exception:
            return ""
        if isinstance(result, tuple) and len(result) >= 2 and int(result[1]) == 0:
            return str(result[0])
        return ""

    def find_parametric_item(self, filter_name: str, name: str) -> str:
        for key in self.list_parametric_items(filter_name):
            if self.parametric_item_name(key) == name:
                return key
        return ""

    def ensure_numeric_parameter(self, name: str, value: float | int, description: str) -> bool:
        key = self.find_parametric_item("NUMERIC_PARAMETER", name)
        if key:
            ok = self._warn_if_failed(self.lt.DbSet(key, "Value", float(value), 0, 0), f"Update numeric parameter {name}")
            self._warn_if_failed(self.lt.DbSet(key, "Description", description, 0, 0), f"Update numeric parameter description {name}")
            return ok
        command = f"AddParameter {self._cmd_quote(name)} {float(value):.12g} {self._cmd_quote(description)}"
        return self.lt_command(command, f"Add numeric parameter {name}")

    def ensure_string_parameter(self, name: str, value: str, description: str) -> bool:
        key = self.find_parametric_item("STRING_PARAMETER", name)
        if key:
            ok = self._warn_if_failed(self.lt.DbSet(key, "Value", value, 0, 0), f"Update string parameter {name}")
            self._warn_if_failed(self.lt.DbSet(key, "Description", description, 0, 0), f"Update string parameter description {name}")
            return ok
        command = f"AddStringParameter {self._cmd_quote(name)} {self._cmd_quote(value)} {self._cmd_quote(description)}"
        return self.lt_command(command, f"Add string parameter {name}")

    def remove_numeric_parameter(self, name: str) -> bool:
        ok = False
        for _ in range(20):
            key = self.find_parametric_item("NUMERIC_PARAMETER", name)
            if not key:
                return ok
            command = f"RemoveParameter {self._cmd_quote(name)}"
            self.lt_command(command, f"Remove numeric parameter {name}", warn=False)
            ok = True
            self.refresh_pointer()
            System.Threading.Thread.Sleep(50)
        print(f"Warning: could not remove all existing numeric parameters named {name}")
        return ok

    def clear_numeric_parameters_except(self, keep_names: set[str]) -> None:
        for _ in range(20):
            names = []
            for key in self.list_parametric_items("NUMERIC_PARAMETER"):
                name = self.parametric_item_name(key)
                if name and name not in keep_names and name not in names:
                    names.append(name)
            if not names:
                return
            for name in names:
                self.remove_numeric_parameter(name)
        print("Warning: could not clear all numeric parameters")

    def ensure_expression_group(self, group_name: str, parent_group: str = "Parametric Expressions") -> None:
        if not group_name or self.find_parametric_item("PARAMETRIC_EXPRESSION_GROUP", group_name):
            return
        command = f"AddExpressionGroup {self._cmd_quote(group_name)} {self._cmd_quote(parent_group)}"
        self.lt_command(command, f"Add expression group {group_name}", warn=False)

    def ensure_numeric_parameter_group(self, name: str, group_name: str) -> None:
        if not group_name:
            return
        self.ensure_expression_group(group_name)
        command = f"MoveNumericParameter {self._cmd_quote(name)} {self._cmd_quote(group_name)}"
        self.lt_command(command, f"Move numeric parameter {name}", warn=False)

    def publish_numeric_parameters(self) -> None:
        self.clear_numeric_parameters_except({"sc"})
        for name, value, description, group_name in DEFAULT_NUMERIC_PARAMETERS:
            self.ensure_numeric_parameter(name, value, description)
            self.ensure_numeric_parameter_group(name, group_name)
            self.set_control_variable(name, value)

    def list_real_expression_items(self) -> list[str]:
        keys: list[str] = []
        for key in self.list_parametric_items("EXPRESSION"):
            try:
                keystr_result = self.lt.DbKeyStr(key, 0)
                keystr = str(keystr_result[0] if isinstance(keystr_result, tuple) else keystr_result)
            except Exception:
                continue
            if ".PARAMETRIC_EXPRESSION_GROUP[" in keystr and ".EXPRESSION[" in keystr:
                keys.append(key)
        return keys

    def find_real_expression_item(self, name: str) -> str:
        for key in self.list_real_expression_items():
            if self.parametric_item_name(key) == name:
                return key
        return ""

    def remove_parametric_expression(self, name: str) -> bool:
        ok = False
        for _ in range(20):
            key = self.find_real_expression_item(name)
            if not key:
                return ok
            command = f"RemoveParameter {self._cmd_quote(name)}"
            self.lt_command(command, f"Remove expression {name}", warn=False)
            ok = True
            self.refresh_pointer()
            System.Threading.Thread.Sleep(50)
        print(f"Warning: could not remove all existing expressions named {name}")
        return ok

    def clear_parametric_expressions(self) -> None:
        for _ in range(20):
            names = []
            for key in self.list_real_expression_items():
                name = self.parametric_item_name(key)
                if name and name not in names:
                    names.append(name)
            if not names:
                return
            for name in names:
                self.remove_parametric_expression(name)
        print("Warning: could not clear all parametric expressions")

    def publish_parametric_expressions(self) -> None:
        self.clear_parametric_expressions()

    def set_control_variable(self, name: str, value) -> bool:
        try:
            result = self.lt.SetVar(name, value)
        except Exception:
            return False
        return str(result) == "ltStatusSuccess"

    def pickup_connection(self, key: str) -> str:
        try:
            result = self.lt.DbGet(key, "ConnectionString", 0, 0, 0)
        except Exception:
            return ""
        if isinstance(result, tuple) and len(result) >= 2 and int(result[1]) == 0:
            return str(result[0])
        return ""

    @staticmethod
    def _normalized_connection(text: str) -> str:
        value = text.strip().strip("{}").lower()
        for prefix in ("lens_manager[1].components[components].", "components[1]."):
            if value.startswith(prefix):
                value = value[len(prefix):]
        return value

    @classmethod
    def _connection_matches(cls, connection: str, data_access: str) -> bool:
        target = cls._normalized_connection(data_access)
        current = cls._normalized_connection(connection)
        if not target or not current:
            return False
        return current == target or current.endswith(target) or target.endswith(current)

    def find_pickup_by_connection(self, data_access: str) -> str:
        for key in self.list_parametric_items("PICKUP"):
            if self._connection_matches(self.pickup_connection(key), data_access):
                return key
        return ""

    def ensure_pickup_group(self, group_name: str) -> None:
        if self.find_parametric_item("PICKUP_GROUP", group_name):
            return
        command = f"AddPickupGroup {self._cmd_quote(group_name)} {self._cmd_quote('Pickups')}"
        self.lt_command(command, f"Add pickup group {group_name}", warn=False)

    def ensure_pickup(
        self,
        name: str,
        data_access: str,
        description: str,
        group_name: str,
        pickup_expression: str | None = None,
    ) -> bool:
        key = self.find_pickup_by_connection(data_access)
        if not key:
            command = f"AddPickup {self._cmd_quote(data_access)}"
            for attempt in range(8):
                if self.lt_command(command, f"Add pickup {name}", warn=attempt == 7):
                    for _ in range(15):
                        key = self.find_pickup_by_connection(data_access)
                        if key:
                            break
                        System.Threading.Thread.Sleep(100)
                    if key:
                        break
                System.Threading.Thread.Sleep(250)
        if not key:
            print(f"Warning: could not locate pickup after creation: {name}")
            return False
        self._warn_if_failed(self.lt.DbSet(key, "Name", name, 0, 0), f"Rename pickup {name}")
        self._warn_if_failed(self.lt.DbSet(key, "Description", description, 0, 0), f"Describe pickup {name}")
        if pickup_expression is not None:
            self._warn_if_failed(
                self.lt.DbSet(key, "Pickup Expression", pickup_expression, 0, 0),
                f"Set pickup expression {name}",
            )
        if group_name:
            actual_name = self.parametric_item_name(key) or name
            command = f"MovePickup {self._cmd_quote(actual_name)} {self._cmd_quote(group_name)}"
            self.lt_command(command, f"Move pickup {actual_name}", warn=False)
        return True

    def db_get_text(self, key: str, field: str) -> str:
        try:
            result = self.lt.DbGet(key, field, 0, 0, 0)
        except Exception:
            return ""
        if isinstance(result, tuple) and len(result) >= 2 and int(result[1]) == 0:
            return str(result[0])
        return ""

    def db_get_value(self, key: str, field: str, default=None):
        try:
            result = self.lt.DbGet(key, field, 0, 0, 0)
        except Exception:
            return default
        if isinstance(result, tuple) and len(result) >= 2 and int(result[1]) == 0:
            return result[0]
        return default

    def parametric_item_key_string(self, key: str) -> str:
        try:
            result = self.lt.DbKeyStr(key, 0)
        except Exception:
            return ""
        if isinstance(result, tuple) and len(result) >= 2 and int(result[1]) == 0:
            return str(result[0])
        return ""

    @staticmethod
    def _group_path_from_key_string(
        key_string: str,
        group_type: str,
        root_names: str | tuple[str, ...],
    ) -> tuple[str, ...]:
        names = re.findall(rf"\.{group_type}\[([^\]]+)\]", key_string, flags=re.IGNORECASE)
        roots = {root_names} if isinstance(root_names, str) else set(root_names)
        return tuple(name for name in names if name and name not in roots)

    def expression_group_path(self, key: str) -> tuple[str, ...]:
        return self._group_path_from_key_string(
            self.parametric_item_key_string(key),
            "PARAMETRIC_EXPRESSION_GROUP",
            ("Parametric Expressions", "Parametric_Expressions"),
        )

    def pickup_group_path(self, key: str) -> tuple[str, ...]:
        return self._group_path_from_key_string(self.parametric_item_key_string(key), "PICKUP_GROUP", "Pickups")

    def pickup_group_name(self, key: str) -> str:
        group_path = self.pickup_group_path(key)
        return group_path[-1] if group_path else "Pickups"

    def ensure_expression_group_path(self, group_path: tuple[str, ...]) -> None:
        parent = "Parametric Expressions"
        for group_name in group_path:
            self.ensure_expression_group(group_name, parent)
            parent = group_name

    def ensure_pickup_group_path(self, group_path: tuple[str, ...]) -> None:
        parent = "Pickups"
        for group_name in group_path:
            if not self.find_parametric_item("PICKUP_GROUP", group_name):
                command = f"AddPickupGroup {self._cmd_quote(group_name)} {self._cmd_quote(parent)}"
                self.lt_command(command, f"Add pickup group {group_name}", warn=False)
            parent = group_name

    def ensure_numeric_parameter_template(self, template: NumericParameterTemplate) -> None:
        self.ensure_expression_group_path(template.group_path)
        self.ensure_numeric_parameter(template.name, template.value, template.description)
        if template.group_path:
            command = f"MoveNumericParameter {self._cmd_quote(template.name)} {self._cmd_quote(template.group_path[-1])}"
            self.lt_command(command, f"Move numeric parameter {template.name}", warn=False)
        self.set_control_variable(template.name, template.value)

    def ensure_expression_template(self, template: ExpressionTemplate) -> None:
        self.ensure_expression_group_path(template.group_path)
        key = self.find_real_expression_item(template.name)
        if not key:
            commands = [
                f"AddExpression {self._cmd_quote(template.name)} {self._cmd_quote(template.expression)}",
                f"AddParameter {self._cmd_quote(template.name)} {self._cmd_quote(template.expression)}",
            ]
            for index, command in enumerate(commands):
                if self.lt_command(command, f"Add expression {template.name}", warn=index == len(commands) - 1):
                    break
            key = self.find_real_expression_item(template.name)
        if key:
            for field in ("Pickup Expression", "Expression"):
                self.lt.DbSet(key, field, template.expression, 0, 0)
            self.lt.DbSet(key, "Description", template.description, 0, 0)
        if template.group_path:
            command = f"MoveParameter {self._cmd_quote(template.name)} {self._cmd_quote(template.group_path[-1])}"
            self.lt_command(command, f"Move expression {template.name}", warn=False)

    def update_numeric_parameter_value(self, name: str, value: float) -> None:
        key = self.find_parametric_item("NUMERIC_PARAMETER", name)
        if key:
            self._check(self.lt.DbSet(key, "Value", float(value), 0, 0), f"Update numeric parameter {name}")
        else:
            template = numeric_template_by_name(name)
            self.ensure_numeric_parameter_template(replace(template, value=float(value)))
        self.set_control_variable(name, value)

    def update_expression_value(self, name: str, expression: str) -> None:
        key = self.find_real_expression_item(name)
        if key:
            updated = False
            for field in ("Pickup Expression", "Expression"):
                try:
                    if self._status_value(self.lt.DbSet(key, field, str(expression), 0, 0)) == 0:
                        updated = True
                except Exception:
                    pass
            if not updated:
                raise RuntimeError(f"Update expression {name} failed")
        else:
            template = expression_template_by_name(name)
            self.ensure_expression_template(replace(template, expression=str(expression)))

    def export_expression_group_templates(self) -> list[tuple[str, ...]]:
        groups: list[tuple[str, ...]] = []
        for key in self.list_parametric_items("PARAMETRIC_EXPRESSION_GROUP"):
            group_path = self.expression_group_path(key)
            if group_path and group_path not in groups:
                groups.append(group_path)
        return groups

    def export_pickup_group_templates(self) -> list[tuple[str, ...]]:
        groups: list[tuple[str, ...]] = []
        for key in self.list_parametric_items("PICKUP_GROUP"):
            group_path = self.pickup_group_path(key)
            if group_path and group_path not in groups:
                groups.append(group_path)
        return groups

    def publish_expression_group_templates(self, group_templates: list[tuple[str, ...]]) -> None:
        for group_path in group_templates:
            self.ensure_expression_group_path(group_path)

    def publish_pickup_group_templates(self, group_templates: list[tuple[str, ...]]) -> None:
        for group_path in group_templates:
            self.ensure_pickup_group_path(group_path)

    @staticmethod
    def inferred_expression_group_path(name: str) -> tuple[str, ...]:
        if name in {"H_CF", "H_POL", "H_OCA", "H_basal", "H_grating"}:
            return ("各层厚度",)
        if name == "R":
            return ("R_柱镜光栅半径",)
        if name == "xtrans":
            return ("xtrans_x向偏移",)
        if name == "THETA":
            return ("纹理角度Theta",)
        if name in {"LCD_X", "LCD_Y", "subpix_x", "subpix_y", "resolution_x", "resolution_y"}:
            return ("LCD规格",)
        return ()

    def export_numeric_parameter_templates(self) -> list[NumericParameterTemplate]:
        templates: list[NumericParameterTemplate] = []
        for key in self.list_parametric_items("NUMERIC_PARAMETER"):
            name = self.parametric_item_name(key)
            if not name:
                continue
            value = self.db_get_value(key, "Value", 0.0)
            try:
                value = float(value)
            except Exception:
                value = 0.0
            group_path = self.expression_group_path(key)
            if not group_path:
                group_path = self.inferred_expression_group_path(name)
            templates.append(
                NumericParameterTemplate(
                    group_path=group_path,
                    name=name,
                    value=value,
                    description=self.db_get_text(key, "Description"),
                )
            )
        return templates

    def export_expression_templates(self) -> list[ExpressionTemplate]:
        templates: list[ExpressionTemplate] = []
        for key in self.list_real_expression_items():
            name = self.parametric_item_name(key)
            if not name:
                continue
            expression = ""
            for field in ("Expression", "Pickup Expression", "Value"):
                expression = self.db_get_text(key, field)
                if expression:
                    break
            group_path = self.expression_group_path(key)
            if not group_path:
                group_path = self.inferred_expression_group_path(name)
            templates.append(
                ExpressionTemplate(
                    group_path=group_path,
                    name=name,
                    expression=expression,
                    description=self.db_get_text(key, "Description"),
                )
            )
        return templates

    @staticmethod
    def inferred_pickup_group_path(name: str, data_access: str = "") -> tuple[str, ...]:
        lower_name = name.lower()
        lower_access = data_access.lower()
        if lower_name.startswith("pickup_h_") or lower_access.endswith(".length"):
            return ("H_厚度",)
        if lower_name.startswith("pickup_z_") or lower_access.endswith(".z"):
            return ("Z_高度定位",)
        if lower_name.startswith("width_") or lower_access.endswith(".width"):
            return ("Width_长",)
        if lower_name.startswith("height_") or lower_access.endswith(".height"):
            return ("Height_宽",)
        return ()

    def export_pickup_templates(self) -> list[PickupTemplate]:
        templates: list[PickupTemplate] = []
        for key in self.list_parametric_items("PICKUP"):
            name = self.parametric_item_name(key)
            data_access = self.pickup_connection(key)
            if not name or not data_access:
                continue
            group_path = self.pickup_group_path(key)
            if not group_path:
                group_path = self.inferred_pickup_group_path(name, data_access)
            templates.append(
                PickupTemplate(
                    group=group_path[-1] if group_path else "Pickups",
                    name=name,
                    data_access=data_access,
                    pickup_expression=self.db_get_text(key, "Pickup Expression"),
                    description=self.db_get_text(key, "Description"),
                    group_path=group_path,
                )
            )
        return templates

    def publish_parameter_templates(
        self,
        numeric_templates: list[NumericParameterTemplate],
        expression_templates: list[ExpressionTemplate],
    ) -> None:
        self.clear_parametric_expressions()
        self.clear_numeric_parameters_except(set())
        for template in numeric_templates:
            self.ensure_numeric_parameter_template(template)
        for template in expression_templates:
            self.ensure_expression_template(template)

    def publish_pickup_templates(self, templates: list[PickupTemplate]) -> None:
        for template in templates:
            self.ensure_pickup_group_path(template.resolved_group_path())
        for template in templates:
            group_path = template.resolved_group_path()
            self.ensure_pickup(
                template.name,
                template.data_access,
                template.description,
                group_path[-1] if group_path else template.group,
                pickup_expression=template.pickup_expression,
            )

    @staticmethod
    def group_templates_source(name: str, templates: list[tuple[str, ...]]) -> str:
        if not templates:
            return f"{name}: list[tuple[str, ...]] = []"
        lines = [f"{name}: list[tuple[str, ...]] = ["]
        for group_path in templates:
            lines.append(f"    {group_path!r},")
        lines.append("]")
        return "\n".join(lines)

    @staticmethod
    def numeric_parameter_templates_source(templates: list[NumericParameterTemplate]) -> str:
        if not templates:
            return "DEFAULT_NUMERIC_PARAMETER_TEMPLATES: list[NumericParameterTemplate] = []"
        lines = ["DEFAULT_NUMERIC_PARAMETER_TEMPLATES: list[NumericParameterTemplate] = ["]
        for template in templates:
            lines.extend(
                [
                    "    NumericParameterTemplate(",
                    f"        group_path={template.group_path!r},",
                    f"        name={template.name!r},",
                    f"        value={template.value!r},",
                    f"        description={template.description!r},",
                    "    ),",
                ]
            )
        lines.append("]")
        return "\n".join(lines)

    @staticmethod
    def expression_templates_source(templates: list[ExpressionTemplate]) -> str:
        if not templates:
            return "DEFAULT_EXPRESSION_TEMPLATES: list[ExpressionTemplate] = []"
        lines = ["DEFAULT_EXPRESSION_TEMPLATES: list[ExpressionTemplate] = ["]
        for template in templates:
            lines.extend(
                [
                    "    ExpressionTemplate(",
                    f"        group_path={template.group_path!r},",
                    f"        name={template.name!r},",
                    f"        expression={template.expression!r},",
                    f"        description={template.description!r},",
                    "    ),",
                ]
            )
        lines.append("]")
        return "\n".join(lines)

    @staticmethod
    def pickup_templates_source(templates: list[PickupTemplate]) -> str:
        if not templates:
            return "DEFAULT_PICKUP_TEMPLATES: list[PickupTemplate] = []"
        lines = ["DEFAULT_PICKUP_TEMPLATES: list[PickupTemplate] = ["]
        for template in templates:
            lines.extend(
                [
                    "    PickupTemplate(",
                    f"        group={template.group!r},",
                    f"        name={template.name!r},",
                    f"        data_access={template.data_access!r},",
                    f"        pickup_expression={template.pickup_expression!r},",
                    f"        description={template.description!r},",
                    f"        group_path={template.resolved_group_path()!r},",
                    "    ),",
                ]
            )
        lines.append("]")
        return "\n".join(lines)

    @classmethod
    def write_control_templates_to_source(
        cls,
        expression_group_templates: list[tuple[str, ...]],
        numeric_templates: list[NumericParameterTemplate],
        expression_templates: list[ExpressionTemplate],
        pickup_group_templates: list[tuple[str, ...]],
        pickup_templates: list[PickupTemplate],
        source_path: str | None = None,
    ) -> None:
        path = Path(source_path or __file__).resolve()
        source = path.read_text(encoding="utf-8")
        parameter_block = (
            "# BEGIN GENERATED PARAMETER TEMPLATES\n"
            f"{cls.group_templates_source('DEFAULT_EXPRESSION_GROUP_TEMPLATES', expression_group_templates)}\n"
            f"{cls.numeric_parameter_templates_source(numeric_templates)}\n"
            f"{cls.expression_templates_source(expression_templates)}\n"
            "# END GENERATED PARAMETER TEMPLATES"
        )
        pickup_block = (
            "# BEGIN GENERATED PICKUP TEMPLATES\n"
            f"{cls.group_templates_source('DEFAULT_PICKUP_GROUP_TEMPLATES', pickup_group_templates)}\n"
            f"{cls.pickup_templates_source(pickup_templates)}\n"
            "# END GENERATED PICKUP TEMPLATES"
        )

        def replace_marked_block(text: str, begin: str, end: str, replacement: str) -> str:
            begin_index = text.find(begin)
            end_index = text.find(end, begin_index + len(begin))
            if begin_index < 0 or end_index < 0:
                raise RuntimeError(f"Could not find generated template block: {begin}")
            return text[:begin_index] + replacement + text[end_index + len(end):]

        source = replace_marked_block(
            source,
            "# BEGIN GENERATED PARAMETER TEMPLATES",
            "# END GENERATED PARAMETER TEMPLATES",
            parameter_block,
        )
        source = replace_marked_block(
            source,
            "# BEGIN GENERATED PICKUP TEMPLATES",
            "# END GENERATED PICKUP TEMPLATES",
            pickup_block,
        )
        path.write_text(source, encoding="utf-8")

    def sync_control_templates_to_source(self, source_path: str | None = None) -> tuple[int, int, int]:
        expression_group_templates = self.export_expression_group_templates()
        numeric_templates = self.export_numeric_parameter_templates()
        expression_templates = self.export_expression_templates()
        pickup_group_templates = self.export_pickup_group_templates()
        pickup_templates = self.export_pickup_templates()
        self.write_control_templates_to_source(
            expression_group_templates,
            numeric_templates,
            expression_templates,
            pickup_group_templates,
            pickup_templates,
            source_path,
        )
        return len(numeric_templates), len(expression_templates), len(pickup_templates)

    def sync_pickup_templates_to_source(self, source_path: str | None = None) -> int:
        _numeric_count, _expression_count, pickup_count = self.sync_control_templates_to_source(source_path)
        return pickup_count

    def cube_primitive_key(self, solid_name: str) -> str:
        self.refresh_pointer()
        try:
            primitive_list, status = self.lt.DbList("COMPONENTS[1]", "CUBE_PRIMITIVE", 0)
        except Exception:
            return ""
        if int(status) != 0:
            return ""
        try:
            count_result = self.lt.ListSize(primitive_list, 0)
            count = int(count_result[0] if isinstance(count_result, tuple) else count_result)
        except Exception:
            return ""
        marker = f"SOLID[{solid_name}]."
        for index in range(1, count + 1):
            try:
                item_result = self.lt.ListAtPos(primitive_list, index, 0)
                key = str(item_result[0] if isinstance(item_result, tuple) else item_result)
                keystr_result = self.lt.DbKeyStr(key, 0)
                keystr = str(keystr_result[0] if isinstance(keystr_result, tuple) else keystr_result)
            except Exception:
                continue
            if marker in keystr:
                return keystr
        return ""

    def publish_parameter_controls(self, layers: list[LayerParams], grating: GratingParams) -> None:
        if DEFAULT_EXPRESSION_GROUP_TEMPLATES:
            self.publish_expression_group_templates(DEFAULT_EXPRESSION_GROUP_TEMPLATES)
        if DEFAULT_NUMERIC_PARAMETER_TEMPLATES or DEFAULT_EXPRESSION_TEMPLATES:
            self.publish_parameter_templates(DEFAULT_NUMERIC_PARAMETER_TEMPLATES, DEFAULT_EXPRESSION_TEMPLATES)
        else:
            self.publish_parametric_expressions()
            self.publish_numeric_parameters()
        string_values: dict[str, str] = {
            "LCD_GRATING_MATERIAL": grating.material,
        }
        texture_key = self.find_named_zone_key(self.current_grating_entity or "LCD_05_Grating", GRATING_TEXTURE_ZONE)
        if texture_key:
            string_values["LCD_GRATING_TEXTURE_ZONE_KEY"] = texture_key

        for index, layer in enumerate(layers, start=1):
            prefix = f"LCD_LAYER_{index:02d}_{layer.key.upper()}"
            string_values[f"{prefix}_MATERIAL"] = layer.material

        for name, value in string_values.items():
            self.ensure_string_parameter(name, str(value), f"Python LCD grating parameter: {name}")
            self.set_control_variable(name, value)

        if DEFAULT_PICKUP_GROUP_TEMPLATES:
            self.publish_pickup_group_templates(DEFAULT_PICKUP_GROUP_TEMPLATES)
        if DEFAULT_PICKUP_TEMPLATES:
            self.publish_pickup_templates(DEFAULT_PICKUP_TEMPLATES)
        else:
            self.publish_thickness_pickups(layers)

    def publish_thickness_pickups(self, layers: list[LayerParams]) -> None:
        group_name = "H_厚度"
        self.ensure_pickup_group(group_name)
        layer_expression_map = {
            "cfclass": "H_CF",
            "upper_pol": "H_POL",
            "oca": "H_OCA",
            "base": "H_basal",
        }
        for layer in layers:
            expression_name = layer_expression_map.get(layer.key)
            if not expression_name:
                continue
            primitive_key = self.cube_primitive_key(layer.entity_name)
            if not primitive_key:
                print(f"Warning: could not find cube primitive for pickup: {layer.entity_name}")
                continue
            self.ensure_pickup(
                f"Pickup_{expression_name}",
                f"{primitive_key}.Length",
                f"{layer.entity_name} thickness pickup controlled by {expression_name}",
                group_name,
                pickup_expression=expression_name,
            )

        grating_primitive = self.cube_primitive_key(self.current_grating_entity or "LCD_05_Grating")
        if not grating_primitive:
            print("Warning: could not find grating cube primitive for thickness pickup")
            return
        self.ensure_pickup(
            "Pickup_H_grating",
            f"{grating_primitive}.Length",
            "LCD_05_Grating thickness pickup controlled by H_grating",
            group_name,
            pickup_expression="H_grating",
        )

    def publish_current_parameter_controls(self) -> None:
        if self.current_grating is None or not self.current_layers:
            return
        layers = [self.current_layers[key] for key, *_rest in DEFAULT_LAYERS if key in self.current_layers]
        if layers:
            self.publish_parameter_controls(layers, self.current_grating)

    def apply_parameter_control_values(
        self,
        numeric_values: dict[str, float],
        expression_values: dict[str, str],
    ) -> None:
        self.start_lighttools()
        for name, value in numeric_values.items():
            self.update_numeric_parameter_value(name, float(value))
        for name, expression in expression_values.items():
            self.update_expression_value(name, str(expression))
        if numeric_values or expression_values:
            self.repaint()

    def db_set(self, key: str, field: str, value) -> None:
        self._check(self.lt.DbSet(key, field, value, 0, 0), f"DbSet {key}.{field}")

    def db_key_exists(self, key: str) -> bool:
        for attempt in range(2):
            try:
                result = self.lt.DbKeyStr(key, 0)
                return isinstance(result, tuple) and len(result) >= 2 and int(result[1]) == 0
            except Exception:
                if attempt == 0:
                    self.refresh_pointer()
        return False

    def selected_tag_name(self) -> str:
        contexts = [""]
        try:
            active_view = self.lt.GetActiveView()
            if isinstance(active_view, tuple) and len(active_view) >= 2 and int(active_view[1]) == 0:
                contexts.append(str(active_view[0]))
        except Exception:
            pass

        for context in contexts:
            try:
                result = self.lt.SelectedTagName(context, 0)
            except Exception:
                continue
            if isinstance(result, tuple) and len(result) >= 2 and int(result[1]) == 0:
                tag = str(result[0]).strip()
                if tag:
                    return tag
        return ""

    def resolve_data_key(self, tag_or_key: str) -> str:
        text = tag_or_key.strip()
        if not text:
            raise ValueError("对象名或 Key 不能为空")
        if self.db_key_exists(text):
            return text
        candidates = [
            f"LENS_MANAGER[1].NS_RAYS[Rays].NS_FAN[{text}]",
            f"LENS_MANAGER[1].NS_RAYS[{text}]",
        ]
        for candidate in candidates:
            if self.db_key_exists(candidate):
                return candidate
        raise ValueError(f"没有找到可用的 LightTools Key: {text}")

    def build_lcd_grating_model(
        self,
        layers: list[LayerParams],
        grating: GratingParams,
        clear_existing: bool = True,
    ) -> LCDGratingModel:
        self.start_lighttools()
        if not self.has_model or clear_existing:
            self.new_model()

        self.validate_layers(layers)
        self.validate_grating(grating)

        layer_names = [self.make_rectangular_slab(layer) for layer in layers]
        grating_name = self.create_grating_with_texture(grating)

        self.current_entities = list(layer_names)
        self.current_grating_entity = grating_name
        self.current_layers = {
            layer.key: replace(layer, entity_name=layer_names[index])
            for index, layer in enumerate(layers)
        }
        self.current_grating = replace(grating)
        self.publish_parameter_controls(layers, grating)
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


def default_layer_params(grating_height: float = 0.25) -> list[LayerParams]:
    layers = [
        LayerParams(
            key=key,
            label=label,
            entity_name=name,
            width=width,
            height=height,
            thickness=thickness,
            x=0.0,
            y=0.0,
            z=0.0,
            material=material,
        )
        for key, label, name, width, height, thickness, material in DEFAULT_LAYERS
    ]
    auto_stack_layers(layers, grating_height)
    return layers


def default_grating_params(layers: list[LayerParams] | None = None) -> GratingParams:
    if layers is None:
        layers = default_layer_params()
    pitch = 1.0
    width = max(layer.width for layer in layers)
    grating = GratingParams(
        pitch=pitch,
        duty=0.5,
        height=0.25,
        width=width,
        count=max(1, math.ceil(width / pitch)),
        length=max(layer.height for layer in layers),
        gamma=0.0,
        x=0.0,
        y=0.0,
        z=0.0,
        material="PMMA",
    )
    auto_stack_layers(layers, grating.height)
    grating.z = grating_bottom_z(layers)
    return grating


def auto_stack_layers(layers: list[LayerParams], grating_height: float) -> None:
    current_z = 0.0
    for layer in layers:
        layer.z = current_z
        current_z += layer.thickness


def grating_bottom_z(layers: list[LayerParams]) -> float:
    return max(layer.z + layer.thickness for layer in layers)


def parse_value(text: str):
    for parser in (int, float):
        try:
            return parser(text)
        except ValueError:
            pass
    return text


def ordered_numeric_template_names() -> list[str]:
    return [template.name for template in DEFAULT_NUMERIC_PARAMETER_TEMPLATES]


def numeric_template_by_name(name: str) -> NumericParameterTemplate:
    for template in DEFAULT_NUMERIC_PARAMETER_TEMPLATES:
        if template.name == name:
            return template
    raise KeyError(name)


def expression_template_by_name(name: str) -> ExpressionTemplate:
    for template in DEFAULT_EXPRESSION_TEMPLATES:
        if template.name == name:
            return template
    raise KeyError(name)


def evaluate_parameter_expression(expression: str, values: dict[str, float], fallback: float = 0.0) -> float:
    allowed = {name: getattr(math, name) for name in ("sin", "cos", "tan", "sqrt", "radians", "degrees")}
    allowed.update(values)
    try:
        return float(eval(expression.replace("^", "**"), {"__builtins__": {}}, allowed))
    except Exception:
        return fallback


def pickup_expression_for(name: str, fallback: str) -> str:
    for template in DEFAULT_PICKUP_TEMPLATES:
        if template.name == name and template.pickup_expression:
            return template.pickup_expression
    return fallback


def create_winforms_app(lt_exe: str):
    clr.AddReference("System.Drawing")
    clr.AddReference("System.Windows.Forms")
    from System.Drawing import Point, Size
    from System.Windows.Forms import (
        Application,
        Button,
        CheckBox,
        Form,
        GroupBox,
        Label,
        MessageBox,
        TabControl,
        TabPage,
        TextBox,
        Timer,
    )

    def make_control(control_class, **properties):
        control = control_class()
        for name, value in properties.items():
            setattr(control, name, value)
        return control

    ButtonClass = Button
    CheckBoxClass = CheckBox
    GroupBoxClass = GroupBox
    LabelClass = Label
    TabControlClass = TabControl
    TabPageClass = TabPage
    TextBoxClass = TextBox

    Button = lambda **properties: make_control(ButtonClass, **properties)
    CheckBox = lambda **properties: make_control(CheckBoxClass, **properties)
    GroupBox = lambda **properties: make_control(GroupBoxClass, **properties)
    Label = lambda **properties: make_control(LabelClass, **properties)
    TabControl = lambda **properties: make_control(TabControlClass, **properties)
    TabPage = lambda **properties: make_control(TabPageClass, **properties)
    TextBox = lambda **properties: make_control(TextBoxClass, **properties)

    class LCDGratingForm(Form):
        def __init__(self, exe_path: str) -> None:
            Form.__init__(self)
            self.Text = "LCD Grating Automation"
            self.Size = Size(1040, 760)
            self.MinimumSize = Size(960, 680)
            self.controller = LightToolsLCDGrating(exe_path)
            self.layer_boxes: dict[str, dict[str, object]] = {}
            self.applied_numeric_values: dict[str, float] = {}
            self.applied_expression_values: dict[str, str] = {}
            self.pending_apply: tuple[str, str | None] | None = None
            self.timer = Timer()
            self.timer.Interval = 1200
            self.timer.Tick += self.apply_pending
            self._build_ui()
            self.reset_defaults(None, None)

        def _build_ui(self) -> None:
            self.build_button = Button(Text="连接并创建LCD光栅模型", Location=Point(12, 12), Size=Size(170, 30))
            self.build_button.Click += self.rebuild_model
            self.Controls.Add(self.build_button)

            self.apply_button = Button(Text="应用参数", Location=Point(195, 12), Size=Size(105, 30))
            self.apply_button.Click += self.apply_panel_parameters
            self.Controls.Add(self.apply_button)

            self.reset_button = Button(Text="恢复默认", Location=Point(315, 12), Size=Size(90, 30))
            self.reset_button.Click += self.reset_defaults
            self.Controls.Add(self.reset_button)

            self.realtime_box = CheckBox(Text="实时应用", Checked=False, Location=Point(425, 16), Size=Size(90, 24))
            self.Controls.Add(self.realtime_box)

            self.status_label = Label(Text="未连接 LightTools", Location=Point(520, 18), Size=Size(470, 22))
            self.Controls.Add(self.status_label)

            tabs = TabControl(Location=Point(12, 55), Size=Size(1000, 650))
            self.Controls.Add(tabs)
            parameter_tab = TabPage(Text="参数控制建模")
            db_tab = TabPage(Text="高级DbSet")
            tabs.TabPages.Add(parameter_tab)
            tabs.TabPages.Add(db_tab)

            self._add_parameter_controls(parameter_tab)
            self._add_db_controls(db_tab)

        def _parameter_group_definitions(self) -> list[tuple[str, list[str], list[str]]]:
            return [
                ("Pitch\u53c2\u6570", ["sc", "numberofsubpixel"], []),
                ("LCD\u89c4\u683c", ["LCD_X", "LCD_Y", "subpix_x", "subpix_y", "resolution_x", "resolution_y"], []),
                ("\u5404\u5c42\u539a\u5ea6", ["H_CF", "H_POL", "H_OCA", "H_basal", "H_grating"], []),
                ("R_\u67f1\u955c\u5149\u6805\u534a\u5f84", ["R"], []),
                ("xtrans_x\u5411\u504f\u79fb", ["xtrans"], []),
                ("\u7eb9\u7406\u89d2\u5ea6Theta", ["THETA"], []),
            ]

        def _add_parameter_controls(self, parent) -> None:
            self.parameter_boxes = {}
            self.expression_boxes = {}
            self.display_boxes = {}
            layout = [
                (14, 12, 470, 165),
                (494, 12, 470, 150),
                (14, 190, 470, 150),
                (494, 174, 470, 85),
                (494, 270, 470, 85),
                (494, 366, 470, 85),
            ]
            for index, (title, numeric_names, expression_names) in enumerate(self._parameter_group_definitions()):
                left, top, width, height = layout[index]
                group = GroupBox(Text=title, Location=Point(left, top), Size=Size(width, height))
                parent.Controls.Add(group)
                row = 24
                available_numeric = {template.name for template in DEFAULT_NUMERIC_PARAMETER_TEMPLATES}
                available_expressions = {template.name for template in DEFAULT_EXPRESSION_TEMPLATES}
                for name in numeric_names:
                    if name not in available_numeric:
                        continue
                    template = numeric_template_by_name(name)
                    label_text = name if not template.description else f"{name}  {template.description}"
                    group.Controls.Add(Label(Text=label_text, Location=Point(16, row + 3), Size=Size(300, 22)))
                    box = TextBox(Text=f"{template.value:.12g}", Location=Point(width - 130, row), Size=Size(90, 24))
                    box.TextChanged += self.schedule_parameter_apply
                    group.Controls.Add(box)
                    self.parameter_boxes[name] = box
                    row += 32
                if title.startswith("Pitch"):
                    display_formulas = {
                        "lenthofpixel": "lenthofpixel = numberofsubpixel*subpix_x",
                        "pitch": "pitch = lenthofpixel*sc",
                    }
                    for display_name, formula_text in display_formulas.items():
                        group.Controls.Add(Label(Text=formula_text, Location=Point(16, row + 3), Size=Size(300, 22)))
                        display_box = TextBox(Text="", Location=Point(width - 130, row), Size=Size(90, 24))
                        display_box.ReadOnly = True
                        group.Controls.Add(display_box)
                        self.display_boxes[display_name] = display_box
                        row += 32
                for name in expression_names:
                    if name not in available_expressions:
                        continue
                    template = expression_template_by_name(name)
                    label_text = name if not template.description else f"{name}  {template.description}"
                    group.Controls.Add(Label(Text=label_text, Location=Point(16, row + 3), Size=Size(205, 22)))
                    box = TextBox(Text=template.expression, Location=Point(225, row), Size=Size(width - 265, 24))
                    box.TextChanged += self.schedule_parameter_apply
                    group.Controls.Add(box)
                    self.expression_boxes[name] = box
                    row += 32

            apply_button = Button(Text="应用参数到LightTools", Location=Point(14, 560), Size=Size(150, 30))
            apply_button.Click += self.apply_panel_parameters
            parent.Controls.Add(apply_button)

        def _add_db_controls(self, parent) -> None:
            parent.Controls.Add(
                Label(
                    Text="高级控制：可对已建好的层或单个光栅物体调用 DbSet。",
                    Location=Point(16, 18),
                    Size=Size(780, 24),
                )
            )
            parent.Controls.Add(Label(Text="当前选择/对象名", Location=Point(16, 62), Size=Size(105, 22)))
            self.selected_tag_box = TextBox(Location=Point(125, 59), Size=Size(230, 24))
            parent.Controls.Add(self.selected_tag_box)

            read_button = Button(Text="读取当前选中对象", Location=Point(370, 57), Size=Size(135, 28))
            read_button.Click += self.read_selected_object
            parent.Controls.Add(read_button)
            resolve_button = Button(Text="自动匹配 Key", Location=Point(515, 57), Size=Size(105, 28))
            resolve_button.Click += self.resolve_selected_key
            parent.Controls.Add(resolve_button)

            parent.Controls.Add(Label(Text="Key", Location=Point(16, 110), Size=Size(60, 22)))
            self.db_key_box = TextBox(Location=Point(90, 107), Size=Size(690, 24))
            parent.Controls.Add(self.db_key_box)
            parent.Controls.Add(Label(Text="字段", Location=Point(16, 150), Size=Size(60, 22)))
            self.db_field_box = TextBox(Location=Point(90, 147), Size=Size(220, 24))
            parent.Controls.Add(self.db_field_box)
            parent.Controls.Add(Label(Text="值", Location=Point(16, 190), Size=Size(60, 22)))
            self.db_value_box = TextBox(Location=Point(90, 187), Size=Size(220, 24))
            parent.Controls.Add(self.db_value_box)
            db_button = Button(Text="执行 DbSet", Location=Point(90, 230), Size=Size(100, 30))
            db_button.Click += self.apply_db_set
            parent.Controls.Add(db_button)

            sync_pickups_button = Button(Text="\u540c\u6b65\u53c2\u6570\u63a7\u5236", Location=Point(210, 230), Size=Size(130, 30))
            sync_pickups_button.Click += self.sync_pickups_to_source
            parent.Controls.Add(sync_pickups_button)

        @staticmethod
        def _numeric_changed(old_value: float | None, new_value: float) -> bool:
            if old_value is None:
                return True
            return abs(float(old_value) - float(new_value)) > 1e-12

        def changed_parameter_values(
            self,
            numeric_values: dict[str, float],
            expression_values: dict[str, str],
        ) -> tuple[dict[str, float], dict[str, str]]:
            changed_numeric = {
                name: value
                for name, value in numeric_values.items()
                if self._numeric_changed(self.applied_numeric_values.get(name), value)
            }
            changed_expressions = {
                name: expression
                for name, expression in expression_values.items()
                if self.applied_expression_values.get(name) != expression
            }
            return changed_numeric, changed_expressions

        def remember_applied_parameter_values(
            self,
            numeric_values: dict[str, float],
            expression_values: dict[str, str],
        ) -> None:
            self.applied_numeric_values = dict(numeric_values)
            self.applied_expression_values = dict(expression_values)

        @staticmethod
        def changed_names_require_texture_update(changed_names: set[str]) -> bool:
            texture_parameter_names = {
                "THETA",
                "sc",
                "numberofsubpixel",
                "subpix_x",
                "lenthofpixel",
                "pitch",
            }
            return bool(changed_names & texture_parameter_names)

        def reset_defaults(self, _sender, _event) -> None:
            for template in DEFAULT_NUMERIC_PARAMETER_TEMPLATES:
                if template.name in self.parameter_boxes:
                    self.parameter_boxes[template.name].Text = f"{template.value:.12g}"
            for template in DEFAULT_EXPRESSION_TEMPLATES:
                if template.name in self.expression_boxes:
                    self.expression_boxes[template.name].Text = template.expression
            self.update_display_values()
            self.status_label.Text = "默认参数已载入"

        def schedule_parameter_apply(self, _sender, _event) -> None:
            self.update_display_values()
            if not self.realtime_box.Checked or not self.controller.has_model:
                return
            self.pending_apply = ("parameters", None)
            self.timer.Stop()
            self.timer.Start()

        def schedule_layer_apply(self, key: str) -> None:
            self.schedule_parameter_apply(None, None)

        def schedule_grating_apply(self, _sender, _event) -> None:
            self.schedule_parameter_apply(None, None)

        def apply_pending(self, _sender, _event) -> None:
            self.timer.Stop()
            if self.pending_apply is None:
                return
            self.pending_apply = None
            self.apply_panel_parameters(None, None, show_error=False)

        def rebuild_model(self, _sender, _event) -> None:
            try:
                self.status_label.Text = "\u6b63\u5728\u521b\u5efa/\u91cd\u5efa LCD \u5149\u6805\u6a21\u578b..."
                Application.DoEvents()
                layers = self.read_layers_from_ui()
                grating = self.read_grating_from_ui()
                model = self.controller.build_lcd_grating_model(layers, grating)
                numeric_values = self.read_numeric_parameters_from_ui()
                expression_values = self.read_expression_parameters_from_ui()
                self.controller.apply_parameter_control_values(numeric_values, expression_values)
                self.remember_applied_parameter_values(numeric_values, expression_values)
                self.status_label.Text = f"\u5df2\u521b\u5efa: {len(model.layers)} \u5c42, \u5149\u6805\u7269\u4f53 {model.grating}"
            except Exception as exc:
                self.status_label.Text = "\u5efa\u6a21\u5931\u8d25"
                MessageBox.Show(str(exc), "LightTools \u9519\u8bef")

        def apply_panel_parameters(self, _sender, _event, show_error: bool = True) -> None:
            if not self.controller.connected:
                if show_error:
                    MessageBox.Show("\u8bf7\u5148\u521b\u5efa LCD \u5149\u6805\u6a21\u578b\u3002", "\u672a\u8fde\u63a5")
                return
            try:
                self.update_display_values()
                numeric_values = self.read_numeric_parameters_from_ui()
                expression_values = self.read_expression_parameters_from_ui()
                changed_numeric, changed_expressions = self.changed_parameter_values(numeric_values, expression_values)
                if not changed_numeric and not changed_expressions:
                    self.status_label.Text = "\u6ca1\u6709\u53c2\u6570\u53d8\u5316"
                    return
                changed_names = set(changed_numeric) | set(changed_expressions)
                self.controller.apply_parameter_control_values(changed_numeric, changed_expressions)
                if self.controller.has_model and self.changed_names_require_texture_update(changed_names):
                    grating = self.read_grating_from_ui()
                    self.status_label.Text = "\u6b63\u5728\u66f4\u65b0\u5149\u6805\u7eb9\u7406Theta\u89d2\u5ea6..."
                    Application.DoEvents()
                    self.controller.apply_grating_texture_params(grating)
                self.remember_applied_parameter_values(numeric_values, expression_values)
                changed_name_list = list(changed_numeric) + list(changed_expressions)
                self.status_label.Text = f"\u5df2\u5e94\u7528 {len(changed_name_list)} \u4e2a\u53c2\u6570: {', '.join(changed_name_list[:6])}"
            except Exception as exc:
                self.status_label.Text = "\u53c2\u6570\u5e94\u7528\u5931\u8d25"
                if show_error:
                    MessageBox.Show(str(exc), "\u53c2\u6570\u5e94\u7528\u5931\u8d25")

        def apply_lcd_layers(self, _sender, _event, show_error: bool = True) -> None:
            self.apply_panel_parameters(_sender, _event, show_error)

        def apply_grating(self, _sender, _event, show_error: bool = True) -> None:
            self.apply_panel_parameters(_sender, _event, show_error)

        def auto_stack_ui(self, _sender, _event) -> None:
            self.apply_panel_parameters(_sender, _event)

        def read_numeric_parameters_from_ui(self) -> dict[str, float]:
            values = {}
            for name, box in self.parameter_boxes.items():
                values[name] = float(box.Text)
            return values

        def read_expression_parameters_from_ui(self) -> dict[str, str]:
            values = {name: box.Text.strip() for name, box in self.expression_boxes.items()}
            values["lenthofpixel"] = "numberofsubpixel*subpix_x"
            values["pitch"] = "lenthofpixel*sc"
            return values

        def computed_lenthofpixel(self) -> float:
            return self.parameter_value("numberofsubpixel", 8.0) * self.parameter_value("subpix_x", 0.0192)

        def computed_pitch(self) -> float:
            return self.computed_lenthofpixel() * self.parameter_value("sc", 1.0012)

        def update_display_values(self) -> None:
            if "lenthofpixel" in self.display_boxes:
                self.display_boxes["lenthofpixel"].Text = f"{self.computed_lenthofpixel():.12g}"
            if "pitch" in self.display_boxes:
                self.display_boxes["pitch"].Text = f"{self.computed_pitch():.12g}"

        def parameter_value(self, name: str, default: float = 0.0) -> float:
            try:
                return float(self.parameter_boxes[name].Text)
            except Exception:
                return default

        def evaluated_parameter_expression(self, expression: str, fallback: float = 0.0) -> float:
            return evaluate_parameter_expression(expression, self.read_numeric_parameters_from_ui(), fallback)

        def read_layers_from_ui(self) -> list[LayerParams]:
            layers = [self.read_layer_from_ui(key) for key in [item[0] for item in DEFAULT_LAYERS]]
            auto_stack_layers(layers, self.current_grating_height())
            return layers

        def read_lcd_spec_from_ui(self) -> dict[str, float | int]:
            return {
                "aa_width": self.parameter_value("LCD_X", 110.59),
                "aa_height": self.parameter_value("LCD_Y", 62.208),
                "resolution_x": int(self.parameter_value("resolution_x", 5760)),
                "resolution_y": int(self.parameter_value("resolution_y", 1080)),
                "subpix_x": self.parameter_value("subpix_x", 0.0192),
                "subpix_y": self.parameter_value("subpix_y", 0.0576),
            }

        def layer_dimension_expression(self, prefix: str, suffix: str, fallback: str) -> str:
            return pickup_expression_for(f"{prefix}_{suffix}", fallback)

        def read_layer_from_ui(self, key: str) -> LayerParams:
            meta_by_key = {item[0]: item for item in DEFAULT_LAYERS}
            _key, label, entity_name, _width, _height, _thickness, material = meta_by_key[key]
            suffix_by_key = {
                "cfclass": "CF",
                "upper_pol": "POL",
                "oca": "OCA",
                "base": "basal",
            }
            thickness_by_key = {
                "cfclass": "H_CF",
                "upper_pol": "H_POL",
                "oca": "H_OCA",
                "base": "H_basal",
            }
            suffix = suffix_by_key[key]
            width_expr = self.layer_dimension_expression("Width", suffix, "LCD_X+20")
            height_expr = self.layer_dimension_expression("Height", suffix, "LCD_Y+20")
            return LayerParams(
                key=key,
                label=label,
                entity_name=entity_name,
                x=0.0,
                y=0.0,
                z=0.0,
                width=self.evaluated_parameter_expression(width_expr, self.parameter_value("LCD_X", 110.59) + 20.0),
                height=self.evaluated_parameter_expression(height_expr, self.parameter_value("LCD_Y", 62.208) + 20.0),
                thickness=self.parameter_value(thickness_by_key[key], _thickness),
                material=material,
            )

        def read_grating_from_ui(self) -> GratingParams:
            layers = self.read_layers_from_ui()
            numeric_values = self.read_numeric_parameters_from_ui()
            self.update_display_values()
            pitch = self.computed_pitch()
            grating_width = self.parameter_value("LCD_X", 110.59)
            grating_length = self.parameter_value("LCD_Y", 62.208)
            return GratingParams(
                pitch=max(pitch, 1e-9),
                duty=0.5,
                height=self.parameter_value("H_grating", 0.001),
                width=grating_width,
                count=max(1, math.ceil(grating_width / max(pitch, 1e-9))),
                length=grating_length,
                gamma=self.parameter_value("THETA", 0.0),
                x=0.0,
                y=0.0,
                z=grating_bottom_z(layers),
                material="PMMA",
            )

        def current_grating_height(self) -> float:
            return self.parameter_value("H_grating", 0.001)

        def _set_layer_boxes(self, layer: LayerParams) -> None:
            return

        def _set_lcd_spec_boxes(
            self,
            aa_width: float,
            aa_height: float,
            resolution_x: int,
            resolution_y: int,
            subpix_x: float,
            subpix_y: float,
        ) -> None:
            values = {
                "LCD_X": aa_width,
                "LCD_Y": aa_height,
                "resolution_x": resolution_x,
                "resolution_y": resolution_y,
                "subpix_x": subpix_x,
                "subpix_y": subpix_y,
            }
            for name, value in values.items():
                if name in self.parameter_boxes:
                    self.parameter_boxes[name].Text = f"{float(value):.12g}"

        def _set_grating_boxes(self, grating: GratingParams) -> None:
            if "THETA" in self.parameter_boxes:
                self.parameter_boxes["THETA"].Text = f"{grating.gamma:.12g}"
            if "H_grating" in self.parameter_boxes:
                self.parameter_boxes["H_grating"].Text = f"{grating.height:.12g}"

        def read_selected_object(self, _sender, _event) -> None:
            if not self.controller.connected:
                MessageBox.Show("请先创建 LCD 光栅模型。", "未连接")
                return
            tag = self.controller.selected_tag_name()
            if not tag:
                MessageBox.Show(
                    "没有从 LightTools 读到当前选中对象。\n"
                    "也可以手动输入对象名，例如 LCD_01_CFClass 或 LCD_05_Grating。",
                    "未读取到对象",
                )
                return
            self.selected_tag_box.Text = tag
            self.db_key_box.Text = tag
            self.status_label.Text = f"已读取选中对象: {tag}"

        def resolve_selected_key(self, _sender, _event) -> None:
            if not self.controller.connected:
                MessageBox.Show("请先创建 LCD 光栅模型。", "未连接")
                return
            text = self.selected_tag_box.Text.strip() or self.db_key_box.Text.strip()
            if not text:
                MessageBox.Show("请先读取当前选中对象，或手动输入对象名/Key。", "对象为空")
                return
            try:
                key = self.controller.resolve_data_key(text)
                self.db_key_box.Text = key
                self.status_label.Text = f"已匹配 Key: {key}"
            except Exception as exc:
                MessageBox.Show(str(exc), "匹配 Key 失败")

        def apply_db_set(self, _sender, _event) -> None:
            if not self.controller.connected:
                MessageBox.Show("请先创建 LCD 光栅模型。", "未连接")
                return
            key = self.db_key_box.Text.strip()
            field = self.db_field_box.Text.strip()
            value_text = self.db_value_box.Text.strip()
            if not key or not field:
                MessageBox.Show("Key 和字段不能为空。", "DbSet 参数不足")
                return
            try:
                self.controller.db_set(key, field, parse_value(value_text))
                self.controller.repaint()
                self.status_label.Text = "DbSet 已执行"
            except Exception as exc:
                MessageBox.Show(str(exc), "DbSet 失败")

        def sync_pickups_to_source(self, _sender, _event) -> None:
            try:
                if not self.controller.connected:
                    self.controller.attach_to_open_lighttools()
                numeric_count, expression_count, pickup_count = self.controller.sync_control_templates_to_source()
                self.status_label.Text = (
                    f"已同步 {numeric_count} 个数字参数, "
                    f"{expression_count} 个参数表达式, {pickup_count} 个拾取"
                )
                MessageBox.Show(
                    f"已从当前打开的 LightTools 设计档读取参数控制并写入源码。\n"
                    f"数字参数: {numeric_count}\n"
                    f"参数表达式: {expression_count}\n"
                    f"拾取: {pickup_count}",
                    "同步完成",
                )
            except Exception as exc:
                MessageBox.Show(str(exc), "同步参数控制失败")

    return Application, LCDGratingForm(lt_exe)


def run_gui(lt_exe: str) -> None:
    application, form = create_winforms_app(lt_exe)
    application.EnableVisualStyles()
    application.Run(form)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build an LCD grating model in LightTools.")
    parser.add_argument("--lt-exe", default=DEFAULT_LT_EXE, help="Path to lt.exe.")
    parser.add_argument("--cli", action="store_true", help="Build once without opening the GUI.")
    parser.add_argument("--sync-controls-from-open-lt", action="store_true", help="Read parametric controls from an already-open LightTools session and write them into this source file.")
    parser.add_argument("--panel-width", type=float, default=20.0)
    parser.add_argument("--panel-height", type=float, default=12.0)
    parser.add_argument("--grating-pitch", type=float, default=1.0)
    parser.add_argument("--grating-duty", type=float, default=0.5)
    parser.add_argument("--grating-height", type=float, default=0.25)
    parser.add_argument("--grating-count", type=int, default=20)
    parser.add_argument("--grating-gamma", type=float, default=0.0)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.sync_controls_from_open_lt:
        controller = LightToolsLCDGrating(args.lt_exe)
        controller.attach_to_open_lighttools()
        numeric_count, expression_count, pickup_count = controller.sync_control_templates_to_source()
        print(f"Synced controls from open LightTools: numeric={numeric_count}, expressions={expression_count}, pickups={pickup_count}")
        return

    if not args.cli:
        run_gui(args.lt_exe)
        return

    layers = default_layer_params(args.grating_height)
    for layer in layers:
        layer.width = args.panel_width
        layer.height = args.panel_height
    auto_stack_layers(layers, args.grating_height)
    grating = GratingParams(
        pitch=args.grating_pitch,
        duty=args.grating_duty,
        height=args.grating_height,
        width=args.panel_width,
        count=args.grating_count,
        length=args.panel_height,
        gamma=args.grating_gamma,
        x=0.0,
        y=0.0,
        z=grating_bottom_z(layers),
        material="PMMA",
    )

    controller = LightToolsLCDGrating(args.lt_exe)
    controller.start_lighttools()
    model = controller.build_lcd_grating_model(layers, grating)
    print("LCD grating model created.")
    print("  Layers:")
    for layer_name in model.layers:
        print(f"    {layer_name}")
    print(f"  Grating: {model.grating}")


if __name__ == "__main__":
    main()
