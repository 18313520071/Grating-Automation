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
import sys
from dataclasses import dataclass, field, replace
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
LTJUMPSTARTNET_DLL = r"C:\Program Files\Optical Research Associates\LightTools 9.0.0\Utilities.NET\LTJumpStartNET.dll"
RGB_SOURCE_TEMPLATES = (
    ("Red", 610.0),
    ("Green", 510.0),
    ("Blue", 470.0),
)


clr.AddReference(LTCOM64_DLL)
clr.AddReference(LTJUMPSTARTNET_DLL)
import System  # noqa: E402
from LTCOM64 import JSNET2, LTAPIx  # noqa: E402
from LTJumpStartNET import OPUtilities, SmoothOptical as LTJS_SmoothOptical  # noqa: E402
import LightTools  # noqa: E402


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
class FaceReceiverParams:
    width: float
    height: float
    thickness: float = 0.01
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    solid_name: str = "Eyebox_Receiver_Surface"
    receiver_name: str = "Eyebox_Receiver"
    surface_name: str = "RightSurface"
    material: str = "Air"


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


class TargetLTAPI:
    def __init__(self, api) -> None:
        self.api = api

    @staticmethod
    def _success_status():
        return LightTools.LTReturnCodeEnum.ltStatusSuccess

    @staticmethod
    def _status_value(status) -> int:
        return int(status)

    def __getattr__(self, name: str):
        return getattr(self.api, name)

    def GetServerID(self):
        return self.api.GetServerID()

    def DbList(self, data_key: str, filter_name: str, _status=0):
        result = self.api.DbList(data_key, filter_name, self._success_status())
        return result[0], self._status_value(result[-1])

    def ListSize(self, list_key: str, _status=0):
        result = self.api.ListSize(list_key, self._success_status())
        return result[0], self._status_value(result[-1])

    def ListAtPos(self, list_key: str, index: int, _status=0):
        result = self.api.ListAtPos(list_key, int(index), self._success_status())
        return result[0], self._status_value(result[-1])

    def DbKeyStr(self, data_key: str, _status=0):
        result = self.api.DbKeyStr(data_key, self._success_status())
        return result[0], self._status_value(result[-1])

    def DbGet(self, data_key: str, field: str, *_unused):
        result = self.api.DbGet(data_key, field, self._success_status())
        return result[0], self._status_value(result[-1])

    def DbSet(self, data_key: str, field: str, value, *_unused):
        result = self.api.DbSet(data_key, field, value)
        return self._status_value(result[0] if isinstance(result, tuple) else result)

    def Cmd(self, command: str):
        result = self.api.Cmd(command)
        return result[0] if isinstance(result, tuple) else result

    def SetVar(self, name: str, value):
        result = self.api.SetVar(name, value)
        return result[0] if isinstance(result, tuple) else result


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
    ("cfclass", "CFClass", "LCD_01_CFClass", 20.0, 12.0, 0.50, "CF"),
    ("upper_pol", "Upper POL", "LCD_02_Upper_POL", 20.0, 12.0, 0.12, "POL_1"),
    ("oca", "OCA", "LCD_03_OCA", 20.0, 12.0, 0.20, "OCA_1"),
    ("base", "Base", "LCD_04_Base", 20.0, 12.0, 0.70, "basal_1"),
]
DEFAULT_GRATING_MATERIAL = "grating"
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
    ("THETA", 18.435, "光栅贴合的倾斜角度(正值-逆时针旋转)", "旋转角度"),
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
    ('旋转角度',),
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
        group_path=('旋转角度',),
        name='THETA',
        value=0.0,
        description='光栅贴合的倾斜角度(正值-逆时针旋转)',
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
        data_access='LENS_MANAGER[1].COMPONENTS[Components].SOLID[LCD_05_Grating].Gamma',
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
        self.session_id: int | None = None
        self.session_title: str = ""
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

    def _check_modified_count(self, result, action: str) -> None:
        count = self._status_value(result)
        if count <= 0:
            raise RuntimeError(f"{action} did not modify any LightTools object, return value = {count}")

    def _warn_if_failed(self, result, action: str) -> bool:
        rc = self._status_value(result)
        if rc == 0:
            return True
        print(f"Warning: {action} failed, return code = {rc}")
        return False

    def extended_ltapi(self) -> LTAPIx:
        api = LTAPIx()
        if self.session_id is not None:
            api.LTPID = int(self.session_id)
        try:
            api.UpdateLTPointer()
        except Exception:
            pass
        if self.session_id is not None:
            server_id = int(api.GetServerID())
            if server_id != int(self.session_id):
                raise RuntimeError(f"Extended LTAPI pointer mismatch: target PID {self.session_id}, attached PID {server_id}")
        return api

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

        self.session_id = int(pid)
        self.session_title = self.process_title(int(pid))
        self.lt = self.ltapi_from_pid(int(pid))
        self.update_lt_pointer()
        self.connected = True
        server_id = int(self.lt.GetServerID())
        if server_id != self.session_id:
            raise RuntimeError(f"Started LightTools PID {self.session_id}, but API attached to PID {server_id}")
        print(f"Connected to LightTools, PID = {pid}")

    @staticmethod
    def lighttools_processes() -> list:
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
        return processes

    @classmethod
    def lighttools_process_ids(cls) -> list[int]:
        return [int(process.Id) for process in cls.lighttools_processes()]

    @classmethod
    def open_lighttools_sessions(cls) -> list[tuple[int, str]]:
        sessions: list[tuple[int, str]] = []
        for process in cls.lighttools_processes():
            try:
                title = str(process.MainWindowTitle or "")
            except Exception:
                title = ""
            sessions.append((int(process.Id), title))
        return sessions

    @classmethod
    def open_lighttools_sessions_text(cls) -> str:
        sessions = cls.open_lighttools_sessions()
        if not sessions:
            return "No open LightTools sessions were found."
        return "\n".join(f"{pid}: {title or '(no title)'}" for pid, title in sessions)

    @classmethod
    def single_open_lighttools_id(cls) -> int | None:
        sessions = cls.open_lighttools_sessions()
        return sessions[0][0] if len(sessions) == 1 else None

    @staticmethod
    def process_title(pid: int) -> str:
        try:
            process = System.Diagnostics.Process.GetProcessById(int(pid))
            return str(process.MainWindowTitle or "")
        except Exception:
            return ""

    def ltapi_from_pid(self, pid: int):
        result = self.js.GetLTAPIFromPID(int(pid), 0)
        if isinstance(result, tuple):
            api = result[0]
            status = int(result[1]) if len(result) > 1 else 0
        else:
            api = result
            status = 0
        if status != 0:
            raise RuntimeError(f"GetLTAPIFromPID {pid} failed, status = {status}")
        return TargetLTAPI(api)

    def attach_to_open_lighttools(self, pid: int | None = None) -> None:
        candidate_pids = [pid] if pid is not None else self.lighttools_process_ids()
        errors: list[str] = []
        for candidate_pid in candidate_pids:
            try:
                candidate_pid = int(candidate_pid)
                if self.connected and self.session_id == candidate_pid:
                    self.update_lt_pointer()
                    print(f"Already attached to LightTools, PID = {candidate_pid}")
                    return
                self.session_id = candidate_pid
                self.js.LTPID = candidate_pid
                self.lt = self.ltapi_from_pid(candidate_pid)
                self.update_lt_pointer()
                server_id = int(self.lt.GetServerID())
                if server_id != candidate_pid:
                    errors.append(f"PID {candidate_pid}: attached server id {server_id}")
                    continue
                self.connected = True
                self.has_model = True
                self.session_title = self.process_title(candidate_pid)
                print(f"Attached to open LightTools, PID = {candidate_pid}")
                return
            except Exception as exc:
                errors.append(f"PID {candidate_pid}: {exc}")
        detail = "; ".join(errors) if errors else "no LightTools process was found"
        raise RuntimeError(f"Could not attach to an open LightTools session: {detail}")

    def attach_to_existing_document_id(self, document_id: int | str | None = None) -> None:
        if document_id is None or str(document_id).strip() == "":
            single_id = self.single_open_lighttools_id()
            if single_id is None:
                raise RuntimeError("\u8bf7\u8f93\u5165 LightTools \u6863\u6848ID\uff1b\u5f53\u524d\u6ca1\u6709\u552f\u4e00\u53ef\u81ea\u52a8\u8bc6\u522b\u7684\u6253\u5f00\u6863\u6848\u3002")
            document_id = single_id
        self.attach_to_open_lighttools(int(str(document_id).strip()))

    def connected_session_label(self) -> str:
        if self.session_id is None:
            return "\u672a\u8fde\u63a5 LightTools"
        title = f" {self.session_title}" if self.session_title else ""
        return f"\u5df2\u8fde\u63a5 LightTools \u6863\u6848ID {self.session_id}{title}"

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
        self.refresh_pointer()
        for _ in range(20):
            if not self.db_key_exists(name):
                return
            self.delete_entity(name)
            self.refresh_pointer()
        raise RuntimeError(f"Could not remove existing LightTools entity: {name}")

    def message(self, text: str) -> None:
        try:
            self.lt.Message(text)
        except Exception:
            print(text)

    def update_lt_pointer(self) -> None:
        target_pid = self.session_id
        if target_pid is not None:
            try:
                self.js.LTPID = int(target_pid)
            except Exception:
                pass
        try:
            self.js.UpdateLTPointer()
        except Exception:
            pass
        updater = getattr(self.lt, "UpdateLTPointer", None)
        if updater is not None:
            updater()
        if target_pid is not None:
            try:
                server_id = int(self.lt.GetServerID())
            except Exception:
                return
            if server_id != int(target_pid):
                self.js.LTPID = int(target_pid)
                self.lt = self.ltapi_from_pid(int(target_pid))
                try:
                    self.js.UpdateLTPointer()
                except Exception:
                    pass
                server_id = int(self.lt.GetServerID())
                if server_id != int(target_pid):
                    raise RuntimeError(f"LightTools API pointer mismatch: target PID {target_pid}, attached PID {server_id}")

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
        self.refresh_pointer()
        try:
            ok = self._warn_if_failed(
                self.lt.DbSet(name, "Material", material, 0, 0),
                f"Set Material {name}",
            )
            return ok
        except Exception as exc:
            print(f"Warning: Set Material {name} failed: {exc}")
            return False
        finally:
            self.refresh_pointer()

    @staticmethod
    def source_full_key(source_name: str) -> str:
        return f"LENS_MANAGER[1].ILLUM_MANAGER[Illumination Manager].SOURCES[Source List].CUBE_SURFACE_SOURCE[{source_name}]"

    def source_names(self) -> list[str]:
        self.refresh_pointer()
        names: list[str] = []
        try:
            source_list, status = self.lt.DbList("LENS_MANAGER[1]", "SOURCE", 0)
            if int(status) != 0:
                return names
            count = int(self.lt.ListSize(source_list, 0)[0])
            for index in range(1, count + 1):
                key = self.lt.ListAtPos(source_list, index, 0)[0]
                name, name_status = self.lt.DbGet(key, "Name", 0)
                if int(name_status) == 0 and str(name):
                    names.append(str(name))
        except Exception:
            pass
        return names

    def source_named_key(self, source_name: str) -> str:
        self.refresh_pointer()
        full_key = self.source_full_key(source_name)
        if self.db_key_exists(full_key):
            return full_key
        try:
            source_list, status = self.lt.DbList("LENS_MANAGER[1]", "SOURCE", 0)
            if int(status) != 0:
                return ""
            count = int(self.lt.ListSize(source_list, 0)[0])
            for index in range(1, count + 1):
                key = str(self.lt.ListAtPos(source_list, index, 0)[0])
                name, name_status = self.lt.DbGet(key, "Name", 0)
                if int(name_status) == 0 and str(name) == source_name:
                    return key
        except Exception:
            pass
        return ""

    def source_exists(self, source_name: str) -> bool:
        return bool(self.source_named_key(source_name))

    def delete_existing_source(self, source_name: str) -> None:
        self.refresh_pointer()
        for _ in range(20):
            source_key = self.source_named_key(source_name)
            if not source_key:
                return
            try:
                self.js.DeleteEntity(source_key)
            except Exception:
                try:
                    self.js.DeleteEntity(source_name)
                except Exception:
                    pass
            self.refresh_pointer()
        raise RuntimeError(f"Could not remove existing LightTools source: {source_name}")

    def rename_source(self, old_name: str, new_name: str) -> str:
        self.refresh_pointer()
        if old_name == new_name and self.source_exists(new_name):
            return new_name
        old_key = self.source_named_key(old_name)
        if not old_key:
            raise RuntimeError(f"Cannot rename source {old_name}: source key was not found")
        result = self.lt.DbSet(old_key, "Name", new_name, 0, 0)
        self._check(result, f"Rename source {old_name} to {new_name}")
        self.refresh_pointer()
        return new_name

    def source_key(self, source_name: str) -> str:
        source_key = self.source_named_key(source_name)
        if source_key:
            return source_key
        return source_name

    def source_surface_emitters(self, source_name: str) -> list[tuple[str, str]]:
        self.refresh_pointer()
        source_key = self.source_key(source_name)
        emitters: list[tuple[str, str]] = []
        seen: set[str] = set()
        for filter_name in ("SURFACE_EMITTER", "NATIVE_EMITTER"):
            try:
                emitter_list, status = self.lt.DbList(source_key, filter_name, 0)
            except Exception:
                continue
            if int(status) != 0:
                continue
            try:
                count = int(self.lt.ListSize(emitter_list, 0)[0])
            except Exception:
                continue
            for index in range(1, count + 1):
                try:
                    emitter_key = str(self.lt.ListAtPos(emitter_list, index, 0)[0])
                except Exception:
                    continue
                if not emitter_key or emitter_key in seen:
                    continue
                seen.add(emitter_key)
                name = ""
                try:
                    name_result = self.lt.DbGet(emitter_key, "Name", 0, 0, 0)
                    if isinstance(name_result, tuple) and int(name_result[1]) == 0:
                        name = str(name_result[0])
                except Exception:
                    pass
                emitters.append((emitter_key, name))

        for candidate in ("LeftSurface", "BackSurface", "TopSurface", "FrontSurface", "BottomSurface", "RightSurface"):
            for child_type in ("NATIVE_EMITTER", "SURFACE_EMITTER"):
                direct_key = f"{source_key}.{child_type}[{candidate}]"
                if direct_key not in seen and self.db_key_exists(direct_key):
                    seen.add(direct_key)
                    emitters.append((direct_key, candidate))
        return emitters

    @staticmethod
    def _surface_name_variants(surface_name: str) -> set[str]:
        variants = {surface_name, surface_name.replace("Surface", " Surface"), surface_name.replace("Surface", "")}
        return {item.strip().lower() for item in variants if item.strip()}

    def source_surface_emitter_key(self, source_name: str, surface_name: str = "RightSurface") -> str:
        variants = self._surface_name_variants(surface_name)
        available: list[tuple[str, str]] = []
        for attempt in range(8):
            available = self.source_surface_emitters(source_name)
            for emitter_key, name in available:
                normalized_name = name.strip().lower()
                if normalized_name in variants or f"[{surface_name}]" in emitter_key:
                    return emitter_key
            if attempt < 7:
                self.repaint()
                System.Threading.Thread.Sleep(150)

        if len(available) == 1:
            key, name = available[0]
            print(
                f"Warning: Source {source_name} did not expose {surface_name}; "
                f"using the only available emitter {name or key}."
            )
            return key

        available_names = ", ".join(name or key for key, name in available) or "none"
        raise RuntimeError(
            f"Source {source_name} does not contain surface emitter {surface_name}. "
            f"Available emitters: {available_names}"
        )

    def set_emitter_surface_grid(self, emitter_key: str, label: str) -> bool:
        fields = ["Surface Apodizer Type", "SurfaceApodizerType"]
        for field in fields:
            try:
                result = self.lt.DbSet(emitter_key, field, "Grid", 0, 0)
            except Exception as exc:
                print(f"Warning: Set {label}.{field}=Grid raised {exc}")
                continue
            if self._status_value(result) != 0:
                print(f"Warning: Set {label}.{field}=Grid failed, return code = {self._status_value(result)}")
                continue
            self.refresh_pointer()
            try:
                readback = self.lt.DbGet(emitter_key, field, 0, 0, 0)
            except Exception:
                readback = None
            if isinstance(readback, tuple) and len(readback) >= 2 and int(readback[1]) == 0:
                value = str(readback[0])
                if value.strip().lower() == "grid":
                    print(f"Set {label} spatial distribution to Grid via {field}.")
                    return True
                print(f"Warning: {label}.{field} readback is {value}, expected Grid.")
            else:
                print(f"Set {label} spatial distribution to Grid via {field}; readback was unavailable.")
                return True
        return False

    def lt_command_string(self, value: str) -> str:
        try:
            result = self.lt.api.Str(str(value))
            if isinstance(result, tuple):
                return str(result[0])
            return str(result)
        except Exception:
            return '"' + str(value).replace('\\', '\\\\').replace('\"', '\\"') + '"'

    def list_object_names_by_filters(self, root_key: str, filters: tuple[str, ...]) -> set[str]:
        self.refresh_pointer()
        names: set[str] = set()
        for filter_name in filters:
            try:
                item_list, status = self.lt.DbList(root_key, filter_name, 0)
            except Exception:
                continue
            if int(status) != 0:
                continue
            try:
                count_result = self.lt.ListSize(item_list, 0)
                count = int(count_result[0] if isinstance(count_result, tuple) else count_result)
            except Exception:
                continue
            for index in range(1, count + 1):
                try:
                    item_result = self.lt.ListAtPos(item_list, index, 0)
                    key = str(item_result[0] if isinstance(item_result, tuple) else item_result)
                except Exception:
                    continue
                name = ""
                try:
                    name_result = self.lt.DbGet(key, "Name", 0, 0, 0)
                    if isinstance(name_result, tuple) and int(name_result[1]) == 0:
                        name = str(name_result[0])
                except Exception:
                    pass
                names.add(name or key)
        return names

    def solid_names_with_keys(self) -> dict[str, str]:
        self.refresh_pointer()
        solids: dict[str, str] = {}
        try:
            solid_list, status = self.lt.DbList("LENS_MANAGER[1]", "SOLID", 0)
            if int(status) != 0:
                return solids
            count = int(self.lt.ListSize(solid_list, 0)[0])
            for index in range(1, count + 1):
                key = str(self.lt.ListAtPos(solid_list, index, 0)[0])
                name = ""
                try:
                    name_result = self.lt.DbGet(key, "Name", 0, 0, 0)
                    if isinstance(name_result, tuple) and int(name_result[1]) == 0:
                        name = str(name_result[0])
                except Exception:
                    pass
                if name:
                    solids[name] = key
        except Exception:
            pass
        return solids

    def list_cad_model_object_names(self) -> set[str]:
        names = self.list_object_names_by_filters(
            "LENS_MANAGER[1]",
            (
                "SOLID",
                "Solid",
                "ENTITY",
                "Entity",
                "CAD_FILE",
                "CAD File",
                "CAD_PART",
                "CAD Part",
                "SURFACE",
                "Surface",
            ),
        )
        names.update(self.list_object_names_by_filters("COMPONENTS[1]", ("SOLID", "Solid", "CUBE_PRIMITIVE")))
        return names

    def imported_solid_names(self) -> set[str]:
        generated_names = {item[2] for item in DEFAULT_LAYERS} | {
            "LCD_05_Grating",
            "Eyebox_Forward_Receiver_Surface",
            "Eyebox_Reverse_Receiver_Surface",
            "Red",
            "Green",
            "Blue",
        }
        return {name for name in self.solid_names_with_keys() if name not in generated_names}

    def surface_zone_names_for_solid(self, solid_key: str) -> list[tuple[str, str]]:
        pairs: list[tuple[str, str]] = []
        for surface_filter in ("Surface", "SURFACE"):
            try:
                surface_list, status = self.lt.DbList(solid_key, surface_filter, 0)
            except Exception:
                continue
            if int(status) != 0:
                continue
            count = int(self.lt.ListSize(surface_list, 0)[0])
            for index in range(1, count + 1):
                surface_key = str(self.lt.ListAtPos(surface_list, index, 0)[0])
                try:
                    surface_name = str(self.lt.DbGet(surface_key, "Name", 0, 0, 0)[0])
                except Exception:
                    continue
                try:
                    zone_list, zone_status = self.lt.DbList(surface_key, "ZONE", 0)
                except Exception:
                    continue
                if int(zone_status) != 0:
                    continue
                zone_count = int(self.lt.ListSize(zone_list, 0)[0])
                for zone_index in range(1, zone_count + 1):
                    zone_key = str(self.lt.ListAtPos(zone_list, zone_index, 0)[0])
                    try:
                        zone_name = str(self.lt.DbGet(zone_key, "Name", 0, 0, 0)[0])
                    except Exception:
                        zone_name = "BareSurface"
                    pairs.append((surface_name, zone_name or "BareSurface"))
            if pairs:
                break
        return pairs

    def set_surface_zone_optical_role(self, solid_name: str, surface_name: str, zone_name: str, role: str) -> bool:
        role = (role or "reflect").strip().lower()
        if role == "reflect":
            result = self.js.SetSurfaceProperties(
                solid_name,
                surface_name,
                zone_name,
                "Reflectance",
                "Reflective",
                100.0,
                0.0,
            )
        elif role == "absorb":
            result = self.js.SetSurfaceProperties(
                solid_name,
                surface_name,
                zone_name,
                "Reflectance",
                "Optical Absorber",
                0.0,
                0.0,
            )
        else:
            raise ValueError("角色只能填 reflect 或 absorb")
        ok = self._status_value(result) == 0
        if not ok:
            print(
                f"Warning: Set optical role {role} failed for "
                f"{solid_name}.{surface_name}.{zone_name}, return code = {self._status_value(result)}"
            )
        return ok

    def apply_optical_role_to_solids(self, solid_names: list[str] | set[str], role: str) -> int:
        self.refresh_pointer()
        solid_map = self.solid_names_with_keys()
        modified = 0
        for solid_name in solid_names:
            solid_key = solid_map.get(solid_name)
            if not solid_key:
                continue
            for surface_name, zone_name in self.surface_zone_names_for_solid(solid_key):
                if self.set_surface_zone_optical_role(solid_name, surface_name, zone_name, role):
                    modified += 1
        if modified:
            self.repaint()
        return modified

    def import_optical_model_file(self, file_path: str, role: str = "reflect") -> tuple[list[str], int]:
        self.ensure_model()
        path = Path(file_path).expanduser().resolve()
        if not path.exists():
            raise FileNotFoundError(f"光路模型文件不存在: {path}")
        suffix = path.suffix.lower()
        quoted_path = self.lt_command_string(str(path))
        if suffix == ".catpart":
            command = f"ImportCATIAv5File {quoted_path} 1 1 1"
        elif suffix in {".stp", ".step"}:
            command = f"ImportSTEPFile {quoted_path} 1 1 0 1 0"
        else:
            raise ValueError("当前只支持导入 .CATPart、.stp、.step 光路模型文件")

        before_solids = set(self.solid_names_with_keys())
        if not self.lt_command(command, f"Import optical model {path.name}", warn=True):
            raise RuntimeError(f"LightTools 导入失败: {path.name}")
        System.Threading.Thread.Sleep(300)
        self.refresh_pointer()
        after_solids = set(self.solid_names_with_keys())
        imported = sorted(after_solids - before_solids)
        modified = self.apply_optical_role_to_solids(imported, role) if imported else 0
        self.repaint()
        print(
            f"Imported optical model {path.name}; role={role}; "
            f"new solids={len(imported)}; optical zones modified={modified}"
        )
        return imported, modified

    def read_surface_mesh_file(self, grid_file: str):
        file_path = Path(grid_file)
        if not file_path.exists():
            raise FileNotFoundError(f"Spatial grid file was not found: {grid_file}")

        header_pattern = re.compile(
            r"^MESH:\s+(\d+)\s+(\d+)\s+"
            r"([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s*$"
        )
        with file_path.open("r", encoding="utf-8", errors="replace") as fh:
            header = fh.readline().strip()
            match = header_pattern.match(header)
            if not match:
                raise ValueError(
                    "Spatial grid file must start with: "
                    "MESH: <columns> <rows> <xmin> <ymin> <xmax> <ymax>"
                )

            num_cols = int(match.group(1))
            num_rows = int(match.group(2))
            x_min = float(match.group(3))
            y_min = float(match.group(4))
            x_max = float(match.group(5))
            y_max = float(match.group(6))
            if num_cols <= 0 or num_rows <= 0:
                raise ValueError(f"Invalid mesh dimensions: {num_cols} x {num_rows}")

            mesh = System.Array.CreateInstance(System.Double, num_cols, num_rows)
            col = 0
            row = 0
            value_min = math.inf
            value_max = -math.inf
            total_values = num_cols * num_rows
            print(
                f"Reading spatial MESH file {file_path}: "
                f"{num_cols} x {num_rows}, bounds=({x_min}, {y_min}) - ({x_max}, {y_max})"
            )
            for line in fh:
                if row >= num_rows:
                    break
                for token in line.split():
                    value = float(token)
                    mesh[col, row] = value
                    if value < value_min:
                        value_min = value
                    if value > value_max:
                        value_max = value
                    col += 1
                    if col == num_cols:
                        col = 0
                        row += 1
                        if row and row % 100 == 0:
                            print(f"Read spatial grid rows: {row}/{num_rows}")
                        if row >= num_rows:
                            break

            read_values = row * num_cols + col
            if read_values != total_values:
                raise ValueError(
                    f"Spatial grid file ended early: read {read_values} values, expected {total_values}"
                )

            # The MESH header bounds are recorded for diagnostics. LightTools exposes the apodizer
            # dimensions and values through the API; its file-import bounds are not writable by DbSet.
            return {
                "file": str(file_path),
                "cols": num_cols,
                "rows": num_rows,
                "x_min": x_min,
                "y_min": y_min,
                "x_max": x_max,
                "y_max": y_max,
                "value_min": value_min,
                "value_max": value_max,
                "mesh": mesh,
            }

    def surface_grid_apodizer_key(self, emitter_key: str, source_name: str, surface_name: str) -> str:
        grid_list, status = self.lt.DbList(emitter_key, "SURFACE_GRID_APODIZER", 0)
        if int(status) != 0:
            raise RuntimeError(f"Could not list SurfaceGridApodizer for {source_name}.{surface_name}, status={status}")
        count = int(self.lt.ListSize(grid_list, 0)[0])
        if count < 1:
            raise RuntimeError(f"LightTools did not create a SurfaceGridApodizer for {source_name}.{surface_name}")
        return str(self.lt.ListAtPos(grid_list, 1, 0)[0])

    def import_surface_grid_file_to_mesh(
        self,
        source_name: str,
        surface_name: str,
        emitter_key: str,
        grid_file: str,
    ) -> bool:
        mesh_info = self.read_surface_mesh_file(grid_file)
        grid_key = self.surface_grid_apodizer_key(emitter_key, source_name, surface_name)
        cols = int(mesh_info["cols"])
        rows = int(mesh_info["rows"])

        self._check(self.lt.DbSet(grid_key, "X_Dimension", cols, 0), f"Set {grid_key}.X_Dimension")
        self._check(self.lt.DbSet(grid_key, "Y_Dimension", rows, 0), f"Set {grid_key}.Y_Dimension")

        result = self.extended_ltapi().SetMeshData(grid_key, mesh_info["mesh"], cols, rows, "ValueAtUI")
        self._check(result, f"SetMeshData {grid_key} ValueAtUI")
        print(
            f"Imported spatial grid into {source_name}.{surface_name}: "
            f"{cols} x {rows}, value range {mesh_info['value_min']:g}..{mesh_info['value_max']:g}, "
            f"file bounds ({mesh_info['x_min']:g}, {mesh_info['y_min']:g}) - "
            f"({mesh_info['x_max']:g}, {mesh_info['y_max']:g})"
        )
        return True

    def configure_source_spatial_grid(self, source_name: str, grid_file: str = "", surface_name: str = "RightSurface") -> bool:
        preferred_key = self.source_surface_emitter_key(source_name, surface_name)
        attempts = [(preferred_key, surface_name)]
        for key, name in self.source_surface_emitters(source_name):
            if key != preferred_key:
                attempts.append((key, name or key))

        emitter_key = ""
        for candidate_key, label in attempts:
            if self.set_emitter_surface_grid(candidate_key, f"{source_name}.{label}"):
                emitter_key = candidate_key
                break
        if not emitter_key:
            available_names = ", ".join(name or key for key, name in self.source_surface_emitters(source_name)) or "none"
            raise RuntimeError(
                f"Could not set {source_name}.{surface_name} spatial distribution to Grid. "
                f"Available emitters: {available_names}"
            )

        if not grid_file:
            print(f"Set {source_name}.{surface_name} spatial distribution to Grid; no spatial grid file selected.")
            return True

        grid_file = str(Path(grid_file))
        if not Path(grid_file).exists():
            raise FileNotFoundError(f"Spatial grid file was not found: {grid_file}")

        return self.import_surface_grid_file_to_mesh(source_name, surface_name, emitter_key, grid_file)

    @staticmethod
    def safe_lighttools_file_stem(value: str) -> str:
        stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value).strip())
        return stem.strip("._") or "source"

    def source_spectrum_directory(self) -> Path:
        directory = Path(__file__).resolve().parent / "generated_lighttools_spectra"
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    @staticmethod
    def project_directory() -> Path:
        return Path(__file__).resolve().parent

    @classmethod
    def first_existing_resource_directory(cls, *names: str) -> Path | None:
        base = cls.project_directory()
        for name in names:
            path = base / name
            if path.exists() and path.is_dir():
                return path
        return None

    @staticmethod
    def _nonempty_resource_files(directory: Path | None, suffixes: tuple[str, ...] = ()) -> list[Path]:
        if directory is None:
            return []
        files: list[Path] = []
        normalized_suffixes = tuple(item.lower() for item in suffixes)
        for path in sorted(directory.rglob("*")):
            if not path.is_file():
                continue
            if normalized_suffixes and path.suffix.lower() not in normalized_suffixes:
                continue
            if path.name.startswith("~") or path.name.startswith("."):
                continue
            files.append(path)
        return files

    @staticmethod
    def optical_property_name_from_opr(path: Path) -> str:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
            match = re.search(r'setName:\s*"([^"]+)"', text)
            if match and match.group(1).strip():
                return match.group(1).strip()
        except Exception:
            pass
        stem = path.stem
        if "." in stem:
            stem = stem.split(".", 1)[0]
        return stem or path.stem

    @staticmethod
    def material_name_from_mat(path: Path) -> str:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
            match = re.search(r'setName:\s*"([^"]+)"', text)
            if match and match.group(1).strip():
                return match.group(1).strip()
        except Exception:
            pass
        stem = path.stem
        if "." in stem:
            stem = stem.split(".", 1)[0]
        return stem or path.stem

    def material_names(self) -> set[str]:
        self.refresh_pointer()
        names: set[str] = set()
        try:
            material_list, status = self.lt.DbList("LENS_MANAGER[1]", "MATERIAL", 0)
            if int(status) != 0:
                return names
            count = int(self.lt.ListSize(material_list, 0)[0])
            for index in range(1, count + 1):
                key = str(self.lt.ListAtPos(material_list, index, 0)[0])
                result = self.lt.DbGet(key, "Name", 0, 0, 0)
                if isinstance(result, tuple) and int(result[1]) == 0 and str(result[0]):
                    names.add(str(result[0]))
        except Exception:
            pass
        return names

    def load_material_library_files(self) -> list[str]:
        directory = self.first_existing_resource_directory("\u6750\u6599", "grating_materials")
        loaded: list[str] = []
        for path in self._nonempty_resource_files(directory, (".mat",)):
            material_name = self.material_name_from_mat(path)
            try:
                result = self.js.LoadMaterial(str(path))
            except Exception as exc:
                print(f"Warning: LoadMaterial {path.name} failed: {exc}")
                continue
            rc = self._status_value(result)
            if rc == 0 or material_name in self.material_names():
                loaded.append(material_name)
            else:
                print(f"Warning: LoadMaterial {path.name} failed, return code = {rc}")
        return loaded

    def model_property_names(self) -> set[str]:
        self.refresh_pointer()
        names: set[str] = set()
        try:
            property_list, status = self.lt.DbList("LENS_MANAGER[1]", "PROPERTY", 0)
            if int(status) != 0:
                return names
            count = int(self.lt.ListSize(property_list, 0)[0])
            for index in range(1, count + 1):
                key = str(self.lt.ListAtPos(property_list, index, 0)[0])
                result = self.lt.DbGet(key, "Name", 0, 0, 0)
                if isinstance(result, tuple) and int(result[1]) == 0 and str(result[0]):
                    names.add(str(result[0]))
        except Exception:
            pass
        return names

    def ensure_model_property_exists(self, property_name: str) -> None:
        property_name = str(property_name).strip()
        if not property_name:
            raise ValueError("模型属性名称不能为空")
        if property_name in self.model_property_names():
            return
        try:
            OPUtilities.AddNewOpticalProperty(self.lt.api, property_name)
        except Exception as exc:
            raise RuntimeError(f"创建模型属性 {property_name} 失败: {exc}") from exc
        self.refresh_pointer()
        if property_name not in self.model_property_names():
            raise RuntimeError(f"创建模型属性 {property_name} 后未能在模型属性列表中读回")

    def load_optical_property_files(self) -> list[str]:
        directory = self.first_existing_resource_directory("\u5149\u5b66\u5c5e\u6027", "grating_optical properties")
        loaded: list[str] = []
        loader = LTJS_SmoothOptical()
        for path in self._nonempty_resource_files(directory, (".opr",)):
            property_name = self.optical_property_name_from_opr(path)
            try:
                self.ensure_model_property_exists(property_name)
                result = loader.LoadOPRToProperty(self.lt.api, property_name, str(path))
            except Exception as exc:
                print(f"Warning: LoadOPRToProperty {path.name} failed: {exc}")
                continue
            rc = self._status_value(result)
            if rc == 0 and property_name in self.model_property_names():
                loaded.append(property_name)
            else:
                print(f"Warning: LoadOPRToProperty {property_name} failed, return code = {rc}")
        return loaded

    def load_project_resource_libraries(self) -> tuple[list[str], list[str]]:
        materials = self.load_material_library_files()
        optical_properties = self.load_optical_property_files()
        if materials or optical_properties:
            print(
                "Loaded project resource libraries: "
                f"materials={materials or 'none'}, optical_properties={optical_properties or 'none'}"
            )
        else:
            print("No project material or optical-property resource files were found to load.")
        self.refresh_pointer()
        return materials, optical_properties

    def write_monochromatic_sre_file(self, source_name: str, wavelength: float) -> Path:
        wavelength = float(wavelength)
        stem = self.safe_lighttools_file_stem(source_name)
        file_path = self.source_spectrum_directory() / f"{stem}_{wavelength:g}nm.sre"
        file_path.write_text(
            "\n".join(
                (
                    "dfat 1.0",
                    f"dataname: {stem}_{wavelength:g}nm",
                    "discrete",
                    "radiometric",
                    f"{wavelength:.12g} 1.0",
                    "",
                )
            ),
            encoding="ascii",
        )
        return file_path

    def set_source_monochromatic_wavelength(self, source_name: str, wavelength: float) -> Path:
        self.ensure_model()
        if not self.source_exists(source_name):
            raise RuntimeError(f"Cannot set spectrum: source {source_name} was not found")
        spectrum_file = self.write_monochromatic_sre_file(source_name, wavelength)
        result = self.js.SetSourceSpectralRegion(source_name, str(spectrum_file))
        self._check(result, f"Set {source_name} spectrum to {float(wavelength):g} nm")
        self.refresh_pointer()
        print(f"Set source {source_name} monochromatic spectrum to {float(wavelength):g} nm using {spectrum_file}.")
        return spectrum_file

    def apply_source_default_settings(self, source_name: str, params: RectangularSourceParams) -> None:
        aim_result = self.js.SetSourceAimSphere(
            source_name,
            params.aim_power_extent,
            params.draw_aim_entity,
            float(params.aim_alpha),
            float(params.aim_beta),
            float(params.aim_upper_angle),
            float(params.aim_lower_angle),
        )
        self._check_modified_count(
            aim_result,
            f"Set {source_name} aim sphere {params.aim_power_extent}, upper={params.aim_upper_angle:g}, lower={params.aim_lower_angle:g}",
        )
        raytrace_result = self.js.SetRayTraceable(source_name, params.ray_traceable)
        self._check_modified_count(raytrace_result, f"Set {source_name} ray traceable = {params.ray_traceable}")
        self.refresh_pointer()
        print(
            f"Set source {source_name} defaults: measured at/extent={params.aim_power_extent}, "
            f"aim upper={params.aim_upper_angle:g} deg, lower={params.aim_lower_angle:g} deg, "
            f"ray traceable={params.ray_traceable}."
        )

    def create_rectangular_aa_source(self, params: RectangularSourceParams) -> str:
        self.ensure_model()
        if params.width <= 0 or params.height <= 0 or params.thickness <= 0:
            raise ValueError("Block surface source width, height and thickness must be positive")
        if params.overwrite_existing:
            self.delete_existing_source(params.entity_name)
        elif self.source_exists(params.entity_name):
            raise RuntimeError(f"Source {params.entity_name} already exists; use another prefix or clear the prefix to overwrite")
        before_sources = set(self.source_names())
        result = self.js.MakeSourceSurfaceCube(
            params.thickness,
            params.width,
            params.height,
            "",
            0,
            0,
            0,
            0,
            0,
            1,
        )
        self._check(result, f"MakeSourceSurfaceCube {params.entity_name}")
        self.refresh_pointer()
        after_sources = self.source_names()
        created_candidates = [name for name in after_sources if name not in before_sources]
        source_name = created_candidates[-1] if created_candidates else str(self._out_value(result, ""))
        if not source_name or not self.source_exists(source_name):
            raise RuntimeError(f"MakeSourceSurfaceCube did not create a detectable source for {params.entity_name}")
        source_name = self.rename_source(source_name, params.entity_name)
        if params.x or params.y or params.z:
            self.move_entity(source_name, params.x, params.y, params.z)
        try:
            self.js.SetSourcePower(source_name, float(params.power), params.flux_units, "Automatic")
        except Exception as exc:
            print(f"Warning: SetSourcePower {source_name} failed: {exc}")
        self.refresh_pointer()
        self.apply_source_default_settings(source_name, params)
        self.configure_source_spatial_grid(source_name, params.spatial_grid_file, params.emitting_surface_name)
        print(
            f"Created AA block surface source {source_name}: "
            f"RightSurface face={params.width:g} x {params.height:g} mm, "
            f"source length={params.thickness:g} mm, position=({params.x:g}, {params.y:g}, {params.z:g})."
        )
        return source_name

    def create_rgb_template_sources(self, source_params: list[RectangularSourceParams]) -> list[str]:
        self.ensure_model()
        selected_names = {params.entity_name for params in source_params}
        wavelength_by_name = {name: wavelength for name, wavelength in RGB_SOURCE_TEMPLATES}
        overwrite_mode = all(params.overwrite_existing for params in source_params)
        if overwrite_mode:
            for template_name, _wavelength in RGB_SOURCE_TEMPLATES:
                if template_name not in selected_names:
                    self.delete_existing_source(template_name)
        created = []
        for params in source_params:
            source_name = self.create_rectangular_aa_source(params)
            wavelength = params.spectrum_wavelength or wavelength_by_name.get(source_name, 0.0)
            if wavelength:
                self.set_source_monochromatic_wavelength(source_name, wavelength)
            created.append(source_name)
        return created

    def apply_rgb_source_grid_files(self, grid_files: dict[str, str]) -> list[str]:
        applied = []
        for source_name, grid_file in grid_files.items():
            grid_file = (grid_file or "").strip()
            if not grid_file:
                continue
            self.configure_source_spatial_grid(source_name, grid_file, "RightSurface")
            applied.append(source_name)
        return applied

    def rgb_wavelength_summary(self) -> str:
        try:
            wavelength_list, status = self.lt.DbList("LENS_MANAGER[1]", "WAVELENGTH", 0)
            if int(status) != 0:
                return ""
            count = int(self.lt.ListSize(wavelength_list, 0)[0])
            values = []
            for index in range(1, count + 1):
                key = self.lt.ListAtPos(wavelength_list, index, 0)[0]
                value, value_status = self.lt.DbGet(key, "Wavelength", 0)
                if int(value_status) == 0:
                    values.append(float(value))
            required = [wavelength for _name, wavelength in RGB_SOURCE_TEMPLATES]
            missing = [value for value in required if not any(abs(value - item) < 1e-6 for item in values)]
            if missing:
                return f"; source spectra set, spectral table missing: {', '.join(f'{item:g}nm' for item in missing)}"
            return "; source spectra set: Red 610nm, Green 510nm, Blue 470nm"
        except Exception as exc:
            return f"; wavelength check skipped: {exc}"

    def coordinate_system_names_with_keys(self) -> dict[str, str]:
        self.refresh_pointer()
        systems: dict[str, str] = {}
        for root_key in ("LENS_MANAGER[1]", "COMPONENTS[1]"):
            try:
                cs_list, status = self.lt.DbList(root_key, "COORDINATE_SYSTEM", 0)
            except Exception:
                continue
            if int(status) != 0:
                continue
            try:
                count = int(self.lt.ListSize(cs_list, 0)[0])
            except Exception:
                continue
            for index in range(1, count + 1):
                try:
                    key = str(self.lt.ListAtPos(cs_list, index, 0)[0])
                    name = str(self.lt.DbGet(key, "Name", 0, 0, 0)[0])
                except Exception:
                    continue
                if name and name not in systems:
                    systems[name] = key
        return systems

    def find_coordinate_system_key(self, name_hint: str = "eyebox") -> tuple[str, str]:
        systems = self.coordinate_system_names_with_keys()
        if not systems:
            raise RuntimeError("当前档案没有识别到导入坐标系")
        hint = (name_hint or "eyebox").strip().lower()
        for name, key in systems.items():
            if name.lower() == hint:
                return name, key
        for name, key in systems.items():
            if hint in name.lower():
                return name, key
        available = ", ".join(systems) or "none"
        raise RuntimeError(f"没有找到包含 {name_hint!r} 的坐标系；当前坐标系: {available}")

    def coordinate_system_pose(self, coord_key: str) -> tuple[float, float, float, float, float, float]:
        values: list[float] = []
        for field in ("X", "Y", "Z", "Alpha", "Beta", "Gamma"):
            result = self.lt.DbGet(coord_key, field, 0, 0, 0)
            if not isinstance(result, tuple) or int(result[1]) != 0:
                raise RuntimeError(f"无法读取坐标系字段 {field}")
            values.append(float(result[0]))
        return values[0], values[1], values[2], values[3], values[4], values[5]

    def set_entity_pose(
        self,
        entity_name: str,
        x: float,
        y: float,
        z: float,
        alpha: float = 0.0,
        beta: float = 0.0,
        gamma: float = 0.0,
    ) -> None:
        for field, value in (
            ("X", x),
            ("Y", y),
            ("Z", z),
            ("Alpha", alpha),
            ("Beta", beta),
            ("Gamma", gamma),
        ):
            self._check(self.lt.DbSet(entity_name, field, float(value), 0, 0), f"Set {entity_name}.{field}")
        self.refresh_pointer()

    def create_dummy_plane_receiver(
        self,
        plane_name: str,
        receiver_name: str,
        x: float,
        y: float,
        z: float,
        alpha: float,
        beta: float,
        gamma: float,
        width: float,
        height: float,
    ) -> str:
        self.delete_existing_named_entity(receiver_name)
        self.delete_existing_named_entity(plane_name)
        result = self.js.MakeDummyPlane(
            float(x),
            float(y),
            float(z),
            0.0,
            0.0,
            1.0,
            "No",
            "Rectangle",
            float(width),
            float(height),
            plane_name,
            0.0,
            0.0,
            0.0,
        )
        self._check(result, f"MakeDummyPlane {plane_name}")
        actual_plane_name = str(self._out_value(result, plane_name)) or plane_name
        self.refresh_pointer()
        self.set_entity_pose(actual_plane_name, x, y, z, alpha, beta, gamma)
        receiver_result = self.js.MakeReceiver(actual_plane_name, "", receiver_name)
        self._check(receiver_result, f"MakeReceiver {receiver_name}")
        actual_receiver_name = str(self._out_value(receiver_result, receiver_name)) or receiver_name
        self.refresh_pointer()
        print(
            f"Created dummy-plane receiver {actual_receiver_name}: plane={actual_plane_name}, "
            f"size={width:g} x {height:g} mm, center=({x:g}, {y:g}, {z:g}), "
            f"angles=({alpha:g}, {beta:g}, {gamma:g})."
        )
        return actual_receiver_name

    def create_eyebox_receiver_from_coordinate(
        self,
        coord_hint: str = "eyebox",
        width: float = 300.0,
        height: float = 300.0,
        thickness: float = 0.01,
    ) -> tuple[str, str]:
        self.ensure_model()
        coord_name, coord_key = self.find_coordinate_system_key(coord_hint or "eyebox")
        x, y, z, alpha, beta, gamma = self.coordinate_system_pose(coord_key)
        receiver_name = self.create_dummy_plane_receiver(
            "DummyPlane",
            "Eyebox_DummyPlane_Receiver",
            x,
            y,
            z,
            alpha,
            beta,
            gamma,
            width,
            height,
        )
        self.repaint()
        print(
            f"Created eyebox receiver on DummyPlane from coordinate system {coord_name}: "
            f"origin=({x:g}, {y:g}, {z:g}), angles=({alpha:g}, {beta:g}, {gamma:g}), "
            f"size={width:g} x {height:g} mm."
        )
        return receiver_name, coord_name

    def create_face_receiver(self, params: FaceReceiverParams) -> str:
        self.ensure_model()
        if params.width <= 0 or params.height <= 0 or params.thickness <= 0:
            raise ValueError("Receiver width, height and thickness must be positive")
        self.delete_existing_named_entity(params.receiver_name)
        slab = LayerParams(
            key=params.solid_name,
            label=params.solid_name,
            entity_name=params.solid_name,
            width=params.width,
            height=params.height,
            thickness=params.thickness,
            x=params.x,
            y=params.y,
            z=params.z,
            material=params.material,
        )
        solid_name = self.make_rectangular_slab(slab, apply_material=bool(params.material))
        result = self.js.MakeReceiver(solid_name, params.surface_name, params.receiver_name)
        self._check(result, f"MakeReceiver {params.receiver_name}")
        receiver_name = str(self._out_value(result, params.receiver_name)) or params.receiver_name
        self.refresh_pointer()
        print(
            f"Created face receiver {receiver_name}: solid={solid_name}, surface={params.surface_name}, "
            f"size={params.width:g} x {params.height:g} mm, center=({params.x:g}, {params.y:g}, {params.z:g})."
        )
        return receiver_name

    def create_eyebox_receiver_pair(
        self,
        width: float,
        height: float,
        z: float,
        thickness: float = 0.01,
        coord_system: str = "",
    ) -> list[str]:
        names = []
        for solid_suffix, receiver_suffix, surface_name in (
            ("Forward", "Forward", "RightSurface"),
            ("Reverse", "Reverse", "LeftSurface"),
        ):
            names.append(
                self.create_face_receiver(
                    FaceReceiverParams(
                        width=width,
                        height=height,
                        thickness=thickness,
                        z=z,
                        solid_name=f"Eyebox_{solid_suffix}_Receiver_Surface",
                        receiver_name=f"Eyebox_{receiver_suffix}_Receiver",
                        surface_name=surface_name,
                    )
                )
            )
        if coord_system.strip():
            print(
                f"Receiver coordinate system requested: {coord_system.strip()}. "
                "The current API path creates receivers at the numeric position; "
                "coordinate-system binding will be applied after the CATPart import API is confirmed."
            )
        self.repaint()
        return names

    def report_optical_contacts(self) -> None:
        self.lt_command("ReportOpticalContacts", "Report optical contacts", warn=False)
        self.refresh_pointer()

    def current_optical_contact_count(self) -> float | None:
        try:
            manager_list, status = self.lt.DbList("LENS_MANAGER[1]", "CONTACT_MANAGER", 0)
            if int(status) != 0:
                return None
            size_result = self.lt.ListSize(manager_list, 0)
            size = int(size_result[0] if isinstance(size_result, tuple) else size_result)
            if size < 1:
                return None
            manager_key = self.lt.ListAtPos(manager_list, 1, 0)[0]
            count_result = self.lt.DbGet(manager_key, "NumberOfContacts", 0, 0, 0)
            count = count_result[0] if isinstance(count_result, tuple) else count_result
            return float(count)
        except Exception:
            return None

    def declare_optical_contact_pair(self, lower_solid: str, upper_solid: str) -> bool:
        self.refresh_pointer()
        try:
            self.js.SelectEntity2(lower_solid, "Solid")
            self.js.SelectMore2(upper_solid, "Solid")
        except Exception as exc:
            print(f"Warning: could not select optical contact pair {lower_solid} / {upper_solid}: {exc}")
            return False

        ok = self.lt_command(
            "AutoDeclareContacts",
            f"Auto declare optical contact {lower_solid} to {upper_solid}",
            warn=False,
        )
        if not ok:
            ok = self.lt_command(
                "DeclareContact",
                f"Declare optical contact {lower_solid} to {upper_solid}",
                warn=True,
            )
        self.report_optical_contacts()
        return ok

    def apply_optical_contact_between_layers(self, layer_names: list[str], grating_name: str) -> None:
        stack = [name for name in layer_names if name]
        if grating_name:
            stack.append(grating_name)
        if len(stack) < 2:
            return

        declared_count = 0
        for lower_solid, upper_solid in zip(stack, stack[1:]):
            if self.declare_optical_contact_pair(lower_solid, upper_solid):
                declared_count += 1
        total_count = self.current_optical_contact_count()
        if total_count is None:
            print(f"Declared optical contact on {declared_count} layer interfaces.")
        else:
            print(
                f"Declared optical contact on {declared_count} layer interfaces; "
                f"LightTools reports {total_count:g} optical contacts."
            )

    def ns_ray_manager_key(self) -> str:
        return "LENS_MANAGER[1].NS_RAYS[Rays]"

    def list_ns_grid_keys(self) -> list[str]:
        self.refresh_pointer()
        try:
            grid_list, status = self.lt.DbList(self.ns_ray_manager_key(), "NS_GRID", 0)
        except Exception:
            return []
        if int(status) != 0:
            return []
        try:
            count_result = self.lt.ListSize(grid_list, 0)
            count = int(count_result[0] if isinstance(count_result, tuple) else count_result)
        except Exception:
            return []
        keys: list[str] = []
        for index in range(1, count + 1):
            try:
                item_result = self.lt.ListAtPos(grid_list, index, 0)
                key = str(item_result[0] if isinstance(item_result, tuple) else item_result)
            except Exception:
                continue
            if key:
                keys.append(key)
        return keys

    def db_name(self, key: str) -> str:
        try:
            result = self.lt.DbGet(key, "Name", 0, 0, 0)
        except Exception:
            return ""
        if isinstance(result, tuple) and len(result) >= 2 and int(result[1]) == 0:
            return str(result[0])
        return ""

    def unique_ns_grid_name(self, base_name: str, index: int) -> str:
        existing = {self.db_name(key) for key in self.list_ns_grid_keys()}
        start = max(1, int(index))
        for suffix in range(start, start + 10000):
            name = f"{base_name}_{suffix:02d}"
            if name not in existing:
                return name
        return f"{base_name}_{start:02d}"

    def configure_ns_grid(self, grid_key: str, params: NSRayGridParams, name: str) -> None:
        updates = [
            ("Name", name),
            ("X", float(params.x)),
            ("Y", float(params.y)),
            ("Z", float(params.z)),
            ("Grid Spacing", params.spacing),
            ("Vergence", params.vergence),
            ("Subtended Angle", float(params.subtended_angle)),
            ("Grid Rows", int(params.grid_zones)),
            ("Grid Columns", int(params.grid_lines)),
        ]
        for field, value in updates:
            self._warn_if_failed(self.lt.DbSet(grid_key, field, value, 0, 0), f"Set NS grid {name}.{field}")
        self.refresh_pointer()

    def create_ns_ray_grid(
        self,
        params: NSRayGridParams,
        index: int = 1,
        placement: NSRayGridPlacement | None = None,
    ) -> str:
        self.ensure_model()
        if params.grid_zones <= 0 or params.grid_lines <= 0 or params.group_count <= 0:
            raise ValueError("NS Ray Grid group count, grid zones and grid lines must be positive")
        if placement is not None:
            params = replace(
                params,
                x=placement.x,
                y=placement.y,
                z=placement.z,
                base_name=placement.base_name,
            )
        before = set(self.list_ns_grid_keys())
        p0 = f"{params.x:.12g},{params.y:.12g},{params.z:.12g}"
        p1 = f"{params.x:.12g},{params.y - 1.0:.12g},{params.z + 10.0:.12g}"
        p2 = f"{params.x:.12g},{params.y + 1.0:.12g},{params.z + 10.0:.12g}"
        command = f"\\V3D NSGrid xyz {p0} xyz {p1} xyz {p2}"
        self._check(self.lt.Cmd(command), "Create NS Ray Grid")
        self.refresh_pointer()
        after = self.list_ns_grid_keys()
        new_keys = [key for key in after if key not in before]
        if not new_keys:
            raise RuntimeError("LightTools did not return a new NS Ray Grid key")
        grid_key = new_keys[-1]
        name = self.unique_ns_grid_name(params.base_name, index)
        self.configure_ns_grid(grid_key, params, name)
        print(
            f"Created NS Ray Grid {name}: origin=({params.x:.6g}, {params.y:.6g}, {params.z:.6g}), "
            f"{params.grid_zones} zones, {params.grid_lines} lines, "
            f"{params.vergence}, {params.spacing}, subtended angle {params.subtended_angle:g} deg."
        )
        return name

    def create_ns_ray_grids(self, params: NSRayGridParams) -> list[str]:
        names = []
        placements = params.placements or tuple(
            NSRayGridPlacement(params.base_name, params.x, params.y, params.z)
            for _index in range(int(params.group_count))
        )
        for index, placement in enumerate(placements, start=1):
            names.append(self.create_ns_ray_grid(params, index, placement))
        self.repaint()
        return names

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
        layer_names = [self.current_layers[layer.key].entity_name for layer in layers if layer.key in self.current_layers]
        self.apply_optical_contact_between_layers(layer_names, grating_name)
        self.publish_current_parameter_controls()
        self.repaint()
        return grating_name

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
    def grating_geometry_changed(old: GratingParams, new: GratingParams) -> bool:
        return (
            abs(old.pitch - new.pitch) > 1e-9
            or abs(old.duty - new.duty) > 1e-9
            or abs(old.height - new.height) > 1e-9
            or abs(old.width - new.width) > 1e-9
            or abs(old.length - new.length) > 1e-9
            or abs(old.gamma - new.gamma) > 1e-9
            or old.count != new.count
        )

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

    @staticmethod
    def _lt_point(x: float, y: float, z: float):
        return System.Array[System.Double]([0.0, float(x), float(y), float(z)])

    @staticmethod
    def inverse_rotate_point_about_z(x: float, y: float, cx: float, cy: float, angle_degrees: float) -> tuple[float, float]:
        theta = math.radians(-angle_degrees)
        dx = x - cx
        dy = y - cy
        return (
            cx + dx * math.cos(theta) - dy * math.sin(theta),
            cy + dx * math.sin(theta) + dy * math.cos(theta),
        )

    def trim_grating_to_lcd_bounds(self, name: str, grating: GratingParams) -> None:
        half_width = grating.width / 2.0
        half_length = grating.length / 2.0
        x0 = grating.x
        y0 = grating.y
        z_mid = grating.z + grating.height / 2.0
        span_margin = max(grating.width, grating.length, math.hypot(grating.width, grating.length), 1.0) * 2.0
        z_low = grating.z - span_margin
        z_high = grating.z + grating.height + span_margin
        x_left = x0 - half_width
        x_right = x0 + half_width
        y_back = y0 - half_length
        y_front = y0 + half_length
        inside = self._lt_point(x0, y0, z_mid)

        def boundary_point(x: float, y: float, z: float):
            return self._lt_point(x, y, z)

        planes = [
            (
                boundary_point(x_right, y_back - span_margin, z_low),
                boundary_point(x_right, y_front + span_margin, z_low),
                boundary_point(x_right, y_front + span_margin, z_high),
                "right",
            ),
            (
                boundary_point(x_left, y_front + span_margin, z_low),
                boundary_point(x_left, y_back - span_margin, z_low),
                boundary_point(x_left, y_back - span_margin, z_high),
                "left",
            ),
            (
                boundary_point(x_left - span_margin, y_front, z_low),
                boundary_point(x_right + span_margin, y_front, z_low),
                boundary_point(x_right + span_margin, y_front, z_high),
                "front",
            ),
            (
                boundary_point(x_right + span_margin, y_back, z_low),
                boundary_point(x_left - span_margin, y_back, z_low),
                boundary_point(x_left - span_margin, y_back, z_high),
                "back",
            ),
        ]
        self.refresh_pointer()
        for p1, p2, p3, label in planes:
            self._check(
                self.js.TrimPlane3pts(name, p1, p2, p3, inside),
                f"TrimPlane3pts {name} {label}",
            )
            self.refresh_pointer()
            System.Threading.Thread.Sleep(50)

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
        try:
            if int(result) == 0:
                return True
        except Exception:
            pass
        if str(result) == "ltStatusSuccess":
            return True
        if warn:
            print(f"Warning: {action} failed, return code = {result}; command = {command}")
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
            return ("旋转角度",)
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
                self.resolve_pickup_data_access(template.data_access),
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

    @staticmethod
    def _to_lens_manager_data_access(component_key: str) -> str:
        prefix = "COMPONENTS[1]."
        if component_key.startswith(prefix):
            return "LENS_MANAGER[1].COMPONENTS[Components]." + component_key[len(prefix):]
        return component_key

    def resolve_pickup_data_access(self, data_access: str) -> str:
        def replace_primitive(match: re.Match[str]) -> str:
            solid_name = match.group(1)
            primitive_key = self.cube_primitive_key(solid_name)
            if not primitive_key:
                return match.group(0)
            return self._to_lens_manager_data_access(primitive_key)

        return re.sub(
            r"LENS_MANAGER\[1\]\.COMPONENTS\[Components\]\.SOLID\[([^\]]+)\]\.CUBE_PRIMITIVE\[[^\]]+\]",
            replace_primitive,
            data_access,
        )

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
        material=DEFAULT_GRATING_MATERIAL,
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
        OpenFileDialog,
        ScrollBars,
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

    class UILogWriter:
        def __init__(self, form, original) -> None:
            self.form = form
            self.original = original

        def write(self, text: str) -> None:
            if self.original is not None:
                self.original.write(text)
            if text:
                self.form.append_log(text)

        def flush(self) -> None:
            if self.original is not None:
                self.original.flush()

    class LCDGratingForm(Form):
        def __init__(self, exe_path: str) -> None:
            Form.__init__(self)
            self.Text = "LCD Grating Automation"
            self.Size = Size(1040, 760)
            self.MinimumSize = Size(960, 680)
            self.exe_path = exe_path
            self.controller = LightToolsLCDGrating(exe_path)
            self.layer_boxes: dict[str, dict[str, object]] = {}
            self.applied_numeric_values: dict[str, float] = {}
            self.applied_expression_values: dict[str, str] = {}
            self.pending_apply: tuple[str, str | None] | None = None
            self.original_stdout = sys.stdout
            self.original_stderr = sys.stderr
            self.timer = Timer()
            self.timer.Interval = 1200
            self.timer.Tick += self.apply_pending
            self._build_ui()
            self.install_log_redirect()
            self.FormClosed += self.restore_logging
            self.reset_defaults(None, None)
            self.log("实时日志窗口已启动")

        def _build_ui(self) -> None:
            self.build_button = Button(Text="新建档案并创建LCD光栅模型", Location=Point(12, 12), Size=Size(190, 30))
            self.build_button.Click += self.rebuild_model
            self.Controls.Add(self.build_button)

            self.apply_button = Button(Text="应用参数", Location=Point(214, 12), Size=Size(90, 30))
            self.apply_button.Click += self.apply_panel_parameters
            self.Controls.Add(self.apply_button)

            self.reset_button = Button(Text="恢复默认", Location=Point(316, 12), Size=Size(80, 30))
            self.reset_button.Click += self.reset_defaults
            self.Controls.Add(self.reset_button)

            self.realtime_box = CheckBox(Text="实时应用", Checked=False, Location=Point(408, 16), Size=Size(86, 24))
            self.Controls.Add(self.realtime_box)

            self.Controls.Add(Label(Text="档案ID", Location=Point(510, 17), Size=Size(52, 22)))
            self.document_id_box = TextBox(Text="", Location=Point(566, 14), Size=Size(72, 24))
            self.Controls.Add(self.document_id_box)

            self.connect_existing_button = Button(Text="连接现有档案", Location=Point(648, 12), Size=Size(112, 30))
            self.connect_existing_button.Click += self.connect_existing_document
            self.Controls.Add(self.connect_existing_button)

            self.detect_sessions_button = Button(Text="识别档案ID", Location=Point(770, 12), Size=Size(100, 30))
            self.detect_sessions_button.Click += self.detect_open_documents
            self.Controls.Add(self.detect_sessions_button)
 

            self.status_label = Label(Text="未连接 LightTools", Location=Point(12, 50), Size=Size(980, 22))
            self.Controls.Add(self.status_label)

            tabs = TabControl(Location=Point(12, 80), Size=Size(1000, 620))
            self.Controls.Add(tabs)
            parameter_tab = TabPage(Text="\u53c2\u6570\u63a7\u5236\u5efa\u6a21")
            simulation_tab = TabPage(Text="\u5149\u6805\u4eff\u771f")
            db_tab = TabPage(Text="\u9ad8\u7ea7DbSet")
            log_tab = TabPage(Text="\u5b9e\u65f6\u65e5\u5fd7")
            tabs.TabPages.Add(parameter_tab)
            tabs.TabPages.Add(simulation_tab)
            tabs.TabPages.Add(db_tab)
            tabs.TabPages.Add(log_tab)

            self._add_parameter_controls(parameter_tab)
            self._add_simulation_controls(simulation_tab)
            self._add_db_controls(db_tab)
            self._add_log_window(log_tab)


        def _add_log_window(self, parent) -> None:
            self.log_box = TextBox(
                Location=Point(14, 14),
                Size=Size(952, 530),
                Multiline=True,
                ReadOnly=True,
                ScrollBars=ScrollBars.Vertical,
                WordWrap=False,
            )
            parent.Controls.Add(self.log_box)
            clear_button = Button(Text="\u6e05\u7a7a\u65e5\u5fd7", Location=Point(14, 558), Size=Size(90, 30))
            clear_button.Click += self.clear_log
            parent.Controls.Add(clear_button)

        def install_log_redirect(self) -> None:
            sys.stdout = UILogWriter(self, self.original_stdout)
            sys.stderr = UILogWriter(self, self.original_stderr)

        def restore_logging(self, _sender=None, _event=None) -> None:
            sys.stdout = self.original_stdout
            sys.stderr = self.original_stderr

        def append_log(self, text: str) -> None:
            if not hasattr(self, "log_box") or self.log_box is None:
                return
            self.log_box.AppendText(str(text).replace("\n", "\r\n"))
            self.log_box.SelectionStart = len(self.log_box.Text)
            self.log_box.ScrollToCaret()

        def log(self, text: str) -> None:
            timestamp = System.DateTime.Now.ToString("HH:mm:ss")
            self.append_log(f"[{timestamp}] {text}\r\n")

        def clear_log(self, _sender, _event) -> None:
            self.log_box.Clear()
            self.log("\u65e5\u5fd7\u5df2\u6e05\u7a7a")

        def _parameter_group_definitions(self) -> list[tuple[str, list[str], list[str]]]:
            return [
                ("Pitch\u53c2\u6570", ["sc", "numberofsubpixel"], []),
                ("LCD\u89c4\u683c", ["LCD_X", "LCD_Y", "subpix_x", "subpix_y", "resolution_x", "resolution_y"], []),
                ("\u5404\u5c42\u539a\u5ea6", ["H_CF", "H_POL", "H_OCA", "H_basal", "H_grating"], []),
                ("R_\u67f1\u955c\u5149\u6805\u534a\u5f84", ["R"], []),
                ("xtrans_x\u5411\u504f\u79fb", ["xtrans"], []),
                ("\u65cb\u8f6c\u89d2\u5ea6", ["THETA"], []),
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

        def _add_simulation_controls(self, parent) -> None:
            self.simulation_boxes = {}

            param_group = GroupBox(
                Text="\u4eff\u771f\u53c2\u6570",
                Location=Point(14, 14),
                Size=Size(430, 230),
            )
            parent.Controls.Add(param_group)
            rows = [
                ("grid_zones", "\u7f51\u683c\u533a\u57df", "51"),
                ("grid_lines", "\u7f51\u683c\u7ebf", "101"),
                ("subtended_angle", "\u5bf9\u5411\u89d2\u5ea6", "30"),
                ("reserved_y", "\u7b2c3\u7ec4Y(\u9884\u7559)", "0"),
            ]
            top = 30
            for key, label_text, default_text in rows:
                param_group.Controls.Add(Label(Text=label_text, Location=Point(18, top + 3), Size=Size(170, 22)))
                box = TextBox(Text=default_text, Location=Point(205, top), Size=Size(90, 24))
                param_group.Controls.Add(box)
                self.simulation_boxes[key] = box
                top += 38

            param_group.Controls.Add(Label(Text="Z=0", Location=Point(18, top + 4), Size=Size(80, 22)))
            param_group.Controls.Add(Label(Text="Divergent / Equiangle", Location=Point(205, top + 4), Size=Size(190, 22)))

            action_group = GroupBox(
                Text="NS Ray Grid",
                Location=Point(464, 14),
                Size=Size(500, 230),
            )
            parent.Controls.Add(action_group)
            action_group.Controls.Add(Label(Text="1. \u5c4f\u5e55\u4e2d\u5fc3\u50cf\u7d20: (0, 0, 0)", Location=Point(18, 30), Size=Size(440, 24)))
            action_group.Controls.Add(Label(Text="2. \u6c34\u5e73\u9760\u8fb92/3\u5904\u50cf\u7d20: \u7531LCD\u89c4\u683c\u81ea\u52a8\u8ba1\u7b97", Location=Point(18, 62), Size=Size(460, 24)))
            action_group.Controls.Add(Label(Text="3. \u9884\u7559\u50cf\u7d20: X=0, Z=0, \u53ea\u4fee\u6539Y\u5750\u6807", Location=Point(18, 94), Size=Size(440, 24)))
            action_group.Controls.Add(Label(Text="\u751f\u6210\u540e\u51713\u7ec4NS\u5149\u7ebf", Location=Point(18, 126), Size=Size(260, 24)))

            create_button = Button(
                Text="\u751f\u6210NS\u5149\u7ebf",
                Location=Point(18, 168),
                Size=Size(150, 32),
            )
            create_button.Click += self.create_simulation_ns_grids
            action_group.Controls.Add(create_button)

            source_group = GroupBox(
                Text="RGB AA tile surface sources",
                Location=Point(14, 260),
                Size=Size(430, 260),
            )
            parent.Controls.Add(source_group)
            source_group.Controls.Add(Label(Text="Template: Red 610nm / Green 510nm / Blue 470nm", Location=Point(18, 24), Size=Size(380, 22)))
            source_group.Controls.Add(Label(Text="LCD_X/LCD_Y; aim 0-20deg; ray trace off; RightSurface emits", Location=Point(18, 50), Size=Size(390, 22)))
            source_group.Controls.Add(Label(Text="Name prefix", Location=Point(18, 80), Size=Size(78, 22)))
            prefix_box = TextBox(Text="", Location=Point(98, 76), Size=Size(118, 24))
            source_group.Controls.Add(prefix_box)
            self.simulation_boxes["source_name_prefix"] = prefix_box
            source_group.Controls.Add(Label(Text="blank=overwrite", Location=Point(224, 80), Size=Size(110, 22)))
            rgb_mode_box = CheckBox(Text="Generate RGB three channels", Location=Point(18, 108), Size=Size(210, 24))
            source_group.Controls.Add(rgb_mode_box)
            self.simulation_boxes["source_rgb_mode"] = rgb_mode_box
            source_button = Button(
                Text="Create source(s)",
                Location=Point(260, 104),
                Size=Size(140, 30),
            )
            source_button.Click += self.create_rectangular_source
            source_group.Controls.Add(source_button)

            channel_rows = [("red", "Red grid", 140), ("green", "Green grid", 172), ("blue", "Blue grid", 204)]
            for channel_key, label_text, row in channel_rows:
                source_group.Controls.Add(Label(Text=label_text, Location=Point(18, row + 4), Size=Size(78, 22)))
                grid_file_box = TextBox(Text="", Location=Point(98, row), Size=Size(210, 24))
                source_group.Controls.Add(grid_file_box)
                self.simulation_boxes[f"source_spatial_grid_file_{channel_key}"] = grid_file_box
                if channel_key == "red":
                    self.simulation_boxes["source_spatial_grid_file"] = grid_file_box
                grid_browse_button = Button(Text="Browse", Location=Point(316, row - 1), Size=Size(82, 27))
                grid_browse_button.Click += getattr(self, f"browse_source_spatial_grid_file_{channel_key}")
                source_group.Controls.Add(grid_browse_button)

            apply_grid_button = Button(Text="Apply grid(s)", Location=Point(260, 232), Size=Size(140, 24))
            apply_grid_button.Click += self.apply_source_spatial_grid_file
            source_group.Controls.Add(apply_grid_button)

            receiver_group = GroupBox(
                Text="\u773c\u76d2\u9762\u63a5\u6536\u5668",
                Location=Point(464, 260),
                Size=Size(500, 225),
            )
            parent.Controls.Add(receiver_group)
            receiver_rows = [
                ("receiver_width", "\u5bbd(mm)", "300"),
                ("receiver_height", "\u9ad8(mm)", "300"),
                ("receiver_z", "Z(mm)", "100"),
                ("receiver_thickness", "\u8584\u7247\u539a\u5ea6", "0.01"),
            ]
            for idx, (key, label_text, default_text) in enumerate(receiver_rows):
                col = 18 if idx < 2 else 250
                row = 30 if idx % 2 == 0 else 64
                receiver_group.Controls.Add(Label(Text=label_text, Location=Point(col, row + 3), Size=Size(92, 22)))
                box = TextBox(Text=default_text, Location=Point(col + 100, row), Size=Size(80, 24))
                receiver_group.Controls.Add(box)
                self.simulation_boxes[key] = box
            receiver_group.Controls.Add(Label(Text="\u5750\u6807\u7cfb", Location=Point(18, 102), Size=Size(92, 22)))
            coord_box = TextBox(Text="eyebox", Location=Point(118, 99), Size=Size(180, 24))
            receiver_group.Controls.Add(coord_box)
            self.simulation_boxes["receiver_coord_system"] = coord_box
            receiver_group.Controls.Add(Label(Text="自动使用导入模型中包含eyebox的坐标系; 面尺寸默认300x300", Location=Point(18, 135), Size=Size(430, 22)))
            receiver_button = Button(
                Text="\u751f\u6210\u9762\u63a5\u6536\u5668",
                Location=Point(330, 98),
                Size=Size(140, 30),
            )
            receiver_button.Click += self.create_eyebox_receivers
            receiver_group.Controls.Add(receiver_button)

            model_group = GroupBox(
                Text="\u5149\u8def\u6a21\u578b\u5bfc\u5165/\u89d2\u8272",
                Location=Point(14, 500),
                Size=Size(950, 95),
            )
            parent.Controls.Add(model_group)
            model_group.Controls.Add(Label(Text="CATPart/STP", Location=Point(18, 30), Size=Size(85, 22)))
            file_box = TextBox(Text="", Location=Point(105, 27), Size=Size(520, 24))
            model_group.Controls.Add(file_box)
            self.simulation_boxes["optical_model_file"] = file_box
            browse_button = Button(Text="\u9009\u62e9\u6587\u4ef6", Location=Point(638, 25), Size=Size(90, 28))
            browse_button.Click += self.browse_optical_model_file
            model_group.Controls.Add(browse_button)
            model_group.Controls.Add(Label(Text="\u89d2\u8272", Location=Point(18, 70), Size=Size(85, 22)))
            role_box = TextBox(Text="reflect", Location=Point(105, 67), Size=Size(110, 24))
            model_group.Controls.Add(role_box)
            self.simulation_boxes["optical_model_role"] = role_box
            model_group.Controls.Add(Label(Text="reflect=\u53cd\u5c04100%, absorb=\u5149\u5b66\u5438\u6536", Location=Point(230, 70), Size=Size(300, 22)))
            register_button = Button(Text="导入到当前档案", Location=Point(638, 65), Size=Size(130, 28))
            register_button.Click += self.register_optical_path_model
            model_group.Controls.Add(register_button)
            apply_role_button = Button(Text="设置现有模型属性", Location=Point(780, 65), Size=Size(135, 28))
            apply_role_button.Click += self.apply_optical_model_role
            model_group.Controls.Add(apply_role_button)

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

        def detect_open_documents(self, _sender, _event) -> None:
            self.log("\u6b63\u5728\u8bc6\u522b\u6253\u5f00\u7684 LightTools \u6863\u6848ID...")
            sessions = LightToolsLCDGrating.open_lighttools_sessions()
            if len(sessions) == 1:
                pid, title = sessions[0]
                self.document_id_box.Text = str(pid)
                self.status_label.Text = f"已识别唯一打开档案ID: {pid} {title}"
                self.log(f"\u5df2\u8bc6\u522b\u552f\u4e00\u6253\u5f00\u6863\u6848ID: {pid} {title}")
                return
            MessageBox.Show(
                LightToolsLCDGrating.open_lighttools_sessions_text(),
                "LightTools 档案ID",
            )

        def connect_existing_document(self, _sender, _event) -> bool:
            try:
                document_id = self.document_id_box.Text.strip()
                target_id = document_id or "\u81ea\u52a8\u8bc6\u522b"
                self.log(f"\u6b63\u5728\u8fde\u63a5\u73b0\u6709 LightTools \u6863\u6848ID: {target_id}")
                self.controller.attach_to_existing_document_id(document_id)
                self.document_id_box.Text = str(self.controller.session_id or document_id)
                self.status_label.Text = self.controller.connected_session_label()
                self.log(self.controller.connected_session_label())
                return True
            except Exception as exc:
                self.status_label.Text = "连接现有档案失败"
                MessageBox.Show(str(exc), "连接现有档案失败")
                return False

        def ensure_connected_for_parameters(self, show_error: bool = True) -> bool:
            document_id = self.document_id_box.Text.strip()
            if self.controller.connected:
                if document_id and str(self.controller.session_id) != document_id:
                    self.log(f"\u6863\u6848ID\u5df2\u66f4\u6539\uff0c\u6b63\u5728\u5207\u6362\u5230 {document_id}...")
                    self.controller.attach_to_existing_document_id(document_id)
                    self.document_id_box.Text = str(self.controller.session_id or document_id)
                    self.status_label.Text = self.controller.connected_session_label()
                    self.log(self.controller.connected_session_label())
                return True
            try:
                self.controller.attach_to_existing_document_id(document_id)
                self.document_id_box.Text = str(self.controller.session_id or document_id)
                self.status_label.Text = self.controller.connected_session_label()
                self.log(self.controller.connected_session_label())
                return True
            except Exception as exc:
                if show_error:
                    MessageBox.Show(
                        f"\u8bf7\u5148\u8f93\u5165\u6216\u8bc6\u522b LightTools \u6863\u6848ID\u5e76\u8fde\u63a5\u3002\n{exc}",
                        "未连接",
                    )
                return False

        def rebuild_model(self, _sender, _event) -> None:
            try:
                self.status_label.Text = "\u6b63\u5728\u65b0\u5efa LightTools \u6863\u6848\u5e76\u521b\u5efa LCD \u5149\u6805\u6a21\u578b..."
                self.log("\u6b63\u5728\u542f\u52a8\u65b0 LightTools \u4f1a\u8bdd\u3001\u65b0\u5efa\u6863\u6848\u5e76\u521b\u5efa LCD \u5149\u6805\u6a21\u578b...")
                Application.DoEvents()
                layers = self.read_layers_from_ui()
                grating = self.read_grating_from_ui()
                self.controller = LightToolsLCDGrating(self.exe_path)
                self.controller.start_lighttools()
                model = self.controller.build_lcd_grating_model(layers, grating)
                numeric_values = self.read_numeric_parameters_from_ui()
                expression_values = self.read_expression_parameters_from_ui()
                self.controller.apply_parameter_control_values(numeric_values, expression_values)
                self.remember_applied_parameter_values(numeric_values, expression_values)
                if self.controller.session_id is not None:
                    self.document_id_box.Text = str(self.controller.session_id)
                self.status_label.Text = (
                    f"Created new document: {len(model.layers)} layers, "
                    f"grating {model.grating}; source creation is handled in the simulation tab; "
                    f"{self.controller.connected_session_label()}"
                )
                self.log(self.status_label.Text)
            except Exception as exc:
                self.status_label.Text = "\u5efa\u6a21\u5931\u8d25"
                self.log(f"\u5efa\u6a21\u5931\u8d25: {exc}")
                MessageBox.Show(str(exc), "LightTools \u9519\u8bef")

        def apply_panel_parameters(self, _sender, _event, show_error: bool = True) -> None:
            if not self.ensure_connected_for_parameters(show_error):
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
                self.log(f"\u6b63\u5728\u5e94\u7528\u53c2\u6570: {', '.join((list(changed_numeric) + list(changed_expressions))[:8])}")
                self.controller.apply_parameter_control_values(changed_numeric, changed_expressions)
                self.remember_applied_parameter_values(numeric_values, expression_values)
                changed_name_list = list(changed_numeric) + list(changed_expressions)
                self.status_label.Text = f"\u5df2\u5e94\u7528 {len(changed_name_list)} \u4e2a\u53c2\u6570: {', '.join(changed_name_list[:6])}"
                self.log(self.status_label.Text)
            except Exception as exc:
                self.status_label.Text = "\u53c2\u6570\u5e94\u7528\u5931\u8d25"
                self.log(f"\u53c2\u6570\u5e94\u7528\u5931\u8d25: {exc}")
                if show_error:
                    MessageBox.Show(str(exc), "\u53c2\u6570\u5e94\u7528\u5931\u8d25")

        def lcd_pixel_grid_spec(self) -> LCDPixelGridSpec:
            return LCDPixelGridSpec(
                aa_width=self.parameter_value("LCD_X", 110.59),
                aa_height=self.parameter_value("LCD_Y", 62.208),
                resolution_x=int(self.parameter_value("resolution_x", 5760)),
                resolution_y=int(self.parameter_value("resolution_y", 1080)),
                subpix_x=self.parameter_value("subpix_x", 0.0192),
                subpix_y=self.parameter_value("subpix_y", 0.0576),
            )

        def source_rgb_mode_enabled(self) -> bool:
            mode_control = self.simulation_boxes.get("source_rgb_mode")
            return bool(getattr(mode_control, "Checked", False))

        def selected_source_channels(self) -> tuple[tuple[str, float, str], ...]:
            channels = tuple((name, wavelength, name.lower()) for name, wavelength in RGB_SOURCE_TEMPLATES)
            if self.source_rgb_mode_enabled():
                return channels
            return channels[:1]

        def source_name_prefix(self) -> str:
            box = self.simulation_boxes.get("source_name_prefix")
            raw_prefix = box.Text.strip() if box is not None else ""
            return LightToolsLCDGrating.safe_lighttools_file_stem(raw_prefix) if raw_prefix else ""

        def source_name_for_channel(self, base_name: str) -> str:
            prefix = self.source_name_prefix()
            return f"{prefix}_{base_name}" if prefix else base_name

        def source_overwrite_mode(self) -> bool:
            return not bool(self.source_name_prefix())

        def source_grid_file_by_channel(self, channel_key: str) -> str:
            box = self.simulation_boxes.get(f"source_spatial_grid_file_{channel_key}")
            if box is None and channel_key == "red":
                box = self.simulation_boxes.get("source_spatial_grid_file")
            return box.Text.strip() if box is not None else ""

        def read_rectangular_source_params(
            self,
            entity_name: str = "Red",
            channel_key: str = "red",
            spectrum_wavelength: float = 0.0,
            overwrite_existing: bool = True,
        ) -> RectangularSourceParams:
            thickness = 0.5
            return RectangularSourceParams(
                width=self.parameter_value("LCD_X", 110.59),
                height=self.parameter_value("LCD_Y", 62.208),
                thickness=thickness,
                x=0.0,
                y=0.0,
                z=-thickness,
                entity_name=entity_name,
                flux_units="Lumen",
                spatial_grid_file=self.source_grid_file_by_channel(channel_key),
                spectrum_wavelength=spectrum_wavelength,
                overwrite_existing=overwrite_existing,
            )

        def read_selected_source_params(self) -> list[RectangularSourceParams]:
            overwrite_existing = self.source_overwrite_mode()
            return [
                self.read_rectangular_source_params(
                    entity_name=self.source_name_for_channel(name),
                    channel_key=channel_key,
                    spectrum_wavelength=wavelength,
                    overwrite_existing=overwrite_existing,
                )
                for name, wavelength, channel_key in self.selected_source_channels()
            ]

        def create_rectangular_source(self, _sender, _event) -> None:
            if not self.ensure_connected_for_parameters(True):
                return
            try:
                source_params = self.read_selected_source_params()
                source_names = [params.entity_name for params in source_params]
                action_text = "Overwriting" if self.source_overwrite_mode() else "Creating prefixed"
                self.status_label.Text = f"{action_text} RGB template AA tile source(s)..."
                self.log(
                    f"{action_text} AA tile source(s): {', '.join(source_names)}; "
                    f"emitting face {source_params[0].width:g} x {source_params[0].height:g} mm, "
                    f"length {source_params[0].thickness:g} mm, RightSurface emits"
                )
                Application.DoEvents()
                names = self.controller.create_rgb_template_sources(source_params)
                wavelength_note = self.controller.rgb_wavelength_summary()
                done_text = "Overwritten" if self.source_overwrite_mode() else "Created"
                self.status_label.Text = f"{done_text} AA tile source(s): {', '.join(names)}{wavelength_note}"
                self.log(self.status_label.Text)
            except Exception as exc:
                self.status_label.Text = "AA tile source creation failed"
                self.log(f"AA tile source creation failed: {exc}")
                MessageBox.Show(str(exc), "AA tile source error")

        def show_open_file_dialog(self, title: str, filter_text: str, target_box_key: str) -> None:
            dialog = OpenFileDialog()
            try:
                dialog.Title = title
                dialog.Filter = filter_text
                dialog.Multiselect = False
                dialog.CheckFileExists = True
                dialog.CheckPathExists = True
                dialog.RestoreDirectory = True
                try:
                    dialog.AutoUpgradeEnabled = False
                except Exception:
                    pass
                current_text = self.simulation_boxes.get(target_box_key).Text.strip() if target_box_key in self.simulation_boxes else ""
                current_dir = str(Path(current_text).parent) if current_text and Path(current_text).parent.exists() else os.getcwd()
                dialog.InitialDirectory = current_dir
                self.log(f"Opening file dialog: {title}")
                Application.DoEvents()
                result = dialog.ShowDialog(self)
                if result == System.Windows.Forms.DialogResult.OK:
                    self.simulation_boxes[target_box_key].Text = dialog.FileName
                    self.log(f"Selected file: {dialog.FileName}")
            finally:
                dialog.Dispose()

        def browse_source_spatial_grid_file_red(self, _sender, _event) -> None:
            self.show_open_file_dialog(
                "Select Red spatial grid file",
                "Grid files (*.txt;*.dat;*.csv)|*.txt;*.dat;*.csv|All files (*.*)|*.*",
                "source_spatial_grid_file_red",
            )

        def browse_source_spatial_grid_file_green(self, _sender, _event) -> None:
            self.show_open_file_dialog(
                "Select Green spatial grid file",
                "Grid files (*.txt;*.dat;*.csv)|*.txt;*.dat;*.csv|All files (*.*)|*.*",
                "source_spatial_grid_file_green",
            )

        def browse_source_spatial_grid_file_blue(self, _sender, _event) -> None:
            self.show_open_file_dialog(
                "Select Blue spatial grid file",
                "Grid files (*.txt;*.dat;*.csv)|*.txt;*.dat;*.csv|All files (*.*)|*.*",
                "source_spatial_grid_file_blue",
            )

        def browse_source_spatial_grid_file(self, _sender, _event) -> None:
            self.browse_source_spatial_grid_file_red(_sender, _event)

        def apply_source_spatial_grid_file(self, _sender, _event) -> None:
            if not self.ensure_connected_for_parameters(True):
                return
            try:
                grid_files = {
                    self.source_name_for_channel(name): self.source_grid_file_by_channel(channel_key)
                    for name, _wavelength, channel_key in self.selected_source_channels()
                }
                selected = {name: file_path for name, file_path in grid_files.items() if file_path}
                if not selected:
                    MessageBox.Show("Select at least one spatial grid file for the current channel mode", "Spatial grid file")
                    return
                self.status_label.Text = "Applying RGB channel spatial grid(s)..."
                self.log(
                    "Setting RightSurface spatial distribution = User Defined/Grid; "
                    + "; ".join(f"{name}={Path(path).name}" for name, path in selected.items())
                )
                Application.DoEvents()
                applied_names = self.controller.apply_rgb_source_grid_files(selected)
                self.status_label.Text = f"Applied spatial grid(s): {', '.join(applied_names)}"
                self.log(self.status_label.Text)
            except Exception as exc:
                self.status_label.Text = "Spatial grid application failed"
                self.log(f"Spatial grid application failed: {exc}")
                MessageBox.Show(str(exc), "Spatial grid error")

        def browse_optical_model_file(self, _sender, _event) -> None:
            self.show_open_file_dialog(
                "\u9009\u62e9\u5149\u8def\u6a21\u578b\u6587\u4ef6",
                "CAD files (*.CATPart;*.stp;*.step)|*.CATPart;*.stp;*.step|All files (*.*)|*.*",
                "optical_model_file",
            )

        def register_optical_path_model(self, _sender, _event) -> None:
            file_path = self.simulation_boxes["optical_model_file"].Text.strip()
            role = self.simulation_boxes["optical_model_role"].Text.strip().lower() or "reflect"
            if not file_path:
                MessageBox.Show("请先选择 CATPart/STP 光路模型文件", "光路模型")
                return
            if role not in {"reflect", "absorb"}:
                MessageBox.Show("角色只能填 reflect 或 absorb", "光路模型")
                return
            if not self.ensure_connected_for_parameters(True):
                return
            try:
                self.status_label.Text = f"正在导入光路模型: {Path(file_path).name}..."
                self.log(f"正在导入光路模型到当前档案ID {self.controller.session_id}: {file_path}; role={role}")
                Application.DoEvents()
                imported, modified = self.controller.import_optical_model_file(file_path, role)
                object_text = ", ".join(imported[:6]) if imported else "LightTools未返回新增对象名称"
                more_text = f" 等{len(imported)}个对象" if len(imported) > 6 else ""
                prop_text = f"; 已设置{modified}个表面zone为{role}" if modified else "; 未找到可设置的表面zone"
                self.status_label.Text = f"已导入光路模型: {Path(file_path).name}; {object_text}{more_text}{prop_text}"
                self.log(f"已导入光路模型: {file_path}; role={role}; 新增对象: {object_text}{more_text}{prop_text}")
            except Exception as exc:
                self.status_label.Text = "光路模型导入失败"
                self.log(f"光路模型导入失败: {exc}")
                MessageBox.Show(str(exc), "光路模型导入错误")

        def apply_optical_model_role(self, _sender, _event) -> None:
            role = self.simulation_boxes["optical_model_role"].Text.strip().lower() or "reflect"
            if role not in {"reflect", "absorb"}:
                MessageBox.Show("角色只能填 reflect 或 absorb", "光路模型")
                return
            if not self.ensure_connected_for_parameters(True):
                return
            try:
                solids = sorted(self.controller.imported_solid_names())
                if not solids:
                    MessageBox.Show("当前档案没有识别到导入的光路模型 solid", "光路模型")
                    return
                self.status_label.Text = f"正在设置现有光路模型属性: {role}..."
                self.log(f"正在设置{len(solids)}个现有导入solid的光学属性为{role}")
                Application.DoEvents()
                modified = self.controller.apply_optical_role_to_solids(solids, role)
                self.status_label.Text = f"已设置现有光路模型属性: {modified}个表面zone为{role}"
                self.log(self.status_label.Text)
            except Exception as exc:
                self.status_label.Text = "现有光路模型属性设置失败"
                self.log(f"现有光路模型属性设置失败: {exc}")
                MessageBox.Show(str(exc), "光路模型属性错误")

        def create_eyebox_receivers(self, _sender, _event) -> None:
            if not self.ensure_connected_for_parameters(True):
                return
            try:
                width = float(self.simulation_boxes["receiver_width"].Text or 300.0)
                height = float(self.simulation_boxes["receiver_height"].Text or 300.0)
                thickness = float(self.simulation_boxes["receiver_thickness"].Text or 0.01)
                coord_system = self.simulation_boxes["receiver_coord_system"].Text.strip() or "eyebox"
                self.status_label.Text = "正在根据eyebox坐标系生成眼盒接收器..."
                self.log(
                    f"正在查找导入模型坐标系: {coord_system}; "
                    f"创建虚拟表面 {width:g} x {height:g} mm 并添加接收器"
                )
                Application.DoEvents()
                receiver_name, coord_name = self.controller.create_eyebox_receiver_from_coordinate(
                    coord_system,
                    width,
                    height,
                    thickness,
                )
                self.status_label.Text = f"已生成眼盒接收器: {receiver_name}; 坐标系={coord_name}"
                self.log(self.status_label.Text)
            except Exception as exc:
                self.status_label.Text = "眼盒面接收器生成失败"
                self.log(f"眼盒面接收器生成失败: {exc}")
                MessageBox.Show(str(exc), "眼盒面接收器错误")

        def read_simulation_params(self) -> NSRayGridParams:
            lcd_grid = self.lcd_pixel_grid_spec()
            reserved_y = float(self.simulation_boxes["reserved_y"].Text)
            placements = lcd_grid.default_ns_grid_placements(0.0, reserved_y)
            return NSRayGridParams(
                group_count=3,
                grid_zones=int(float(self.simulation_boxes["grid_zones"].Text)),
                grid_lines=int(float(self.simulation_boxes["grid_lines"].Text)),
                subtended_angle=float(self.simulation_boxes["subtended_angle"].Text),
                placements=placements,
            )

        def create_simulation_ns_grids(self, _sender, _event) -> None:
            if not self.ensure_connected_for_parameters(True):
                return
            try:
                params = self.read_simulation_params()
                self.status_label.Text = "\u6b63\u5728\u5efa\u7acb NS Ray Grid..."
                placement_text = "; ".join(
                    f"{item.base_name}=({item.x:.6g},{item.y:.6g},{item.z:.6g})"
                    for item in params.placements
                )
                self.log(
                    f"\u6b63\u5728\u5efa\u7acb NS Ray Grid: {len(params.placements)} \u7ec4, "
                    f"{params.grid_zones} \u7f51\u683c\u533a\u57df, {params.grid_lines} \u7f51\u683c\u7ebf, "
                    f"\u5bf9\u5411\u89d2\u5ea6 {params.subtended_angle:g}\u00b0; {placement_text}"
                )
                Application.DoEvents()
                names = self.controller.create_ns_ray_grids(params)
                self.status_label.Text = f"\u5df2\u5efa\u7acb {len(names)} \u7ec4 NS Ray Grid: {', '.join(names[:4])}"
                self.log(self.status_label.Text)
            except Exception as exc:
                self.status_label.Text = "NS Ray Grid \u5efa\u7acb\u5931\u8d25"
                self.log(f"NS Ray Grid \u5efa\u7acb\u5931\u8d25: {exc}")
                MessageBox.Show(str(exc), "NS Ray Grid \u9519\u8bef")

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
            grating_width = max(layer.width for layer in layers)
            grating_length = max(layer.height for layer in layers)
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
                material=DEFAULT_GRATING_MATERIAL,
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
    parser.add_argument("--list-open-lt", action="store_true", help="List open LightTools document/session IDs.")
    parser.add_argument("--attach-lt-id", type=int, default=None, help="Attach to an open LightTools document/session ID instead of starting a new session.")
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
    if args.list_open_lt:
        print(LightToolsLCDGrating.open_lighttools_sessions_text())
        return

    if args.sync_controls_from_open_lt:
        controller = LightToolsLCDGrating(args.lt_exe)
        controller.attach_to_open_lighttools(args.attach_lt_id)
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
        material=DEFAULT_GRATING_MATERIAL,
    )

    controller = LightToolsLCDGrating(args.lt_exe)
    if args.attach_lt_id is None:
        controller.start_lighttools()
    else:
        controller.attach_to_open_lighttools(args.attach_lt_id)
    model = controller.build_lcd_grating_model(layers, grating)
    print("LCD grating model created.")
    print("  Layers:")
    for layer_name in model.layers:
        print(f"    {layer_name}")
    print(f"  Grating: {model.grating}")


if __name__ == "__main__":
    main()
