# -*- coding: utf-8 -*-
from __future__ import annotations

from .models import ExpressionTemplate, NumericParameterTemplate, PickupTemplate

RGB_SOURCE_TEMPLATES = (
    ("Red", 610.0),
    ("Green", 510.0),
    ("Blue", 470.0),
)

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
    ("numberofpixel", 8, "融合图周期像素数", ""),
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
        group_path=(),
        name='numberofpixel',
        value=8.0,
        description='融合图周期像素数',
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
    ExpressionTemplate(
        group_path=('LCD规格',),
        name='resolution_x',
        expression='LCD_X/subpix_x',
        description='横向像素数*3(x向子像素数量)',
    ),
    ExpressionTemplate(
        group_path=('LCD规格',),
        name='resolution_y',
        expression='LCD_Y/subpix_y',
        description='纵向像素数(y向子像素数量)',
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
