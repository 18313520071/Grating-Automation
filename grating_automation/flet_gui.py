# -*- coding: utf-8 -*-
from __future__ import annotations

import math
import os
import json
import re
import threading
from pathlib import Path

try:
    import flet as ft
except ModuleNotFoundError as exc:  # pragma: no cover - only hit on machines without Flet.
    ft = None
    FLET_IMPORT_ERROR = exc
else:
    FLET_IMPORT_ERROR = None

from .controller import LightToolsLCDGrating
from .defaults import (
    auto_stack_layers,
    evaluate_parameter_expression,
    grating_bottom_z,
    numeric_template_by_name,
    pickup_expression_for,
)
from .interop import DEFAULT_LT_EXE
from .models import GratingParams, LCDPixelGridSpec, LayerParams, NSRayGridParams, RectangularSourceParams
from .spatial_grid import convert_image_to_lighttools_mesh_files
from .stereo_fusion import generate_stereo_fusion_image
from .templates import DEFAULT_GRATING_MATERIAL, DEFAULT_LAYERS, DEFAULT_NUMERIC_PARAMETER_TEMPLATES, RGB_SOURCE_TEMPLATES


SURFACE_BG = "#F5F7FB"
CARD_BG = "#FFFFFF"
PRIMARY = "#2563EB"
PRIMARY_DARK = "#1E40AF"
TEXT_MUTED = "#64748B"
BORDER = "#DCE3EE"


def run_flet_gui(lt_exe: str = DEFAULT_LT_EXE) -> None:
    if ft is None:
        raise RuntimeError("Flet is not installed. Run: py -3.11 -m pip install flet") from FLET_IMPORT_ERROR
    ft.app(target=lambda page: FletGratingApp(page, lt_exe).build())


def _num_text(value: float) -> str:
    return f"{float(value):.12g}"


def _border_all(width: float = 1, color: str = BORDER) -> "ft.Border":
    side = ft.BorderSide(width, color)
    return ft.Border(side, side, side, side)


def _border_bottom(width: float = 1, color: str = BORDER) -> "ft.Border":
    empty = ft.BorderSide(0, "transparent")
    return ft.Border(empty, empty, ft.BorderSide(width, color), empty)


class FletGratingApp:
    def __init__(self, page: "ft.Page", lt_exe: str) -> None:
        self.page = page
        self.lt_exe = lt_exe
        self.controller = LightToolsLCDGrating(lt_exe)
        self.numeric_fields: dict[str, ft.TextField] = {}
        self.sim_fields: dict[str, ft.Control] = {}
        self.applied_numeric_values: dict[str, float] = {}
        self.applied_expression_values: dict[str, str] = {}
        self.log_lines: list[str] = []
        self.parameter_cache_path = Path(__file__).resolve().parent.parent / ".grating_gui_parameters.json"
        self.parameter_profiles_dir = Path(__file__).resolve().parent.parent / "saved_parameter_profiles"

        self.status_text = ft.Text("默认参数已载入", size=13, color=TEXT_MUTED)
        self.document_dropdown = ft.Dropdown(
            label="LightTools 档案",
            dense=True,
            width=260,
            border_radius=10,
            options=[],
        )
        self.log_view = ft.TextField(
            value="",
            multiline=True,
            read_only=True,
            min_lines=18,
            max_lines=24,
            text_size=12,
            border_radius=12,
            bgcolor="#0F172A",
            color="#E2E8F0",
        )
        self.summary_text = ft.Text("", size=13, selectable=True, color="#0F172A")
        self.stack_preview = ft.Column(spacing=0, expand=True)
        self.main_content = ft.Container(expand=True)
        self.navigation_rail: ft.NavigationRail | None = None
        self.section_views: list[ft.Control] = []

        self.pending_file_target: str | None = None

    def build(self) -> None:
        self.page.title = "LCD Grating Automation"
        self.page.theme_mode = ft.ThemeMode.LIGHT
        self.page.theme = ft.Theme(color_scheme_seed=PRIMARY, use_material3=True)
        self.page.padding = 0
        self.page.bgcolor = SURFACE_BG
        self.page.horizontal_alignment = ft.CrossAxisAlignment.STRETCH
        self.page.window.width = 1280
        self.page.window.height = 860
        self.page.window.min_width = 980
        self.page.window.min_height = 720
        self.page.on_close = self.on_app_close
        self.page.on_disconnect = self.on_app_close

        self.create_parameter_fields()
        self.create_simulation_fields()
        loaded_cached_parameters = self.load_saved_gui_parameters()
        self.update_derived_display()
        self.section_views = [
            self.parameter_tab(),
            self.analysis_tab(),
            self.dbset_tab(),
        ]
        self.main_content.content = self.section_views[0]

        self.page.add(
            ft.Column(
                controls=[
                    self.header_bar(),
                    ft.Row(
                        expand=True,
                        spacing=0,
                        vertical_alignment=ft.CrossAxisAlignment.START,
                        controls=[
                            self.side_navigation(),
                            ft.VerticalDivider(width=1, color=BORDER),
                            self.content_with_floating_apply_button(),
                        ],
                    ),
                ],
                expand=True,
                spacing=0,
                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            )
        )
        if loaded_cached_parameters:
            self.status_text.value = "已读取最近一次暂存的 GUI 参数"
            self.log("已读取最近一次暂存的 GUI 参数")
        self.log("Flet Material Design 界面已启动")
        self.page.update()
        self.detect_open_documents()

    def side_navigation(self) -> "ft.Control":
        self.navigation_rail = ft.NavigationRail(
            selected_index=0,
            min_width=88,
            min_extended_width=188,
            extended=True,
            bgcolor=CARD_BG,
            label_type=ft.NavigationRailLabelType.NONE,
            indicator_color="#DBEAFE",
            use_indicator=True,
            destinations=[
                ft.NavigationRailDestination(icon=ft.Icons.TUNE, selected_icon=ft.Icons.TUNE, label="参数建模"),
                ft.NavigationRailDestination(icon=ft.Icons.INSIGHTS, selected_icon=ft.Icons.INSIGHTS, label="光栅分析"),
                ft.NavigationRailDestination(icon=ft.Icons.DATA_OBJECT, selected_icon=ft.Icons.DATA_OBJECT, label="高级DbSet"),
            ],
            on_change=self.on_navigation_change,
        )
        return ft.Container(
            width=270,
            bgcolor=CARD_BG,
            padding=ft.Padding(0, 12, 0, 12),
            content=ft.Column(
                expand=True,
                spacing=10,
                controls=[
                    ft.Container(
                        height=132,
                        content=self.navigation_rail,
                    ),
                    ft.Divider(height=1, color=BORDER),
                    ft.Container(
                        padding=ft.Padding(12, 0, 12, 0),
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Text("实时日志", weight=ft.FontWeight.W_600, size=13),
                                ft.IconButton(icon=ft.Icons.DELETE_SWEEP, tooltip="清空日志", on_click=self.clear_log),
                            ],
                        ),
                    ),
                    ft.Container(
                        padding=ft.Padding(10, 0, 10, 0),
                        content=self.log_view,
                        expand=True,
                    ),
                ],
            ),
        )

    def content_with_floating_apply_button(self) -> "ft.Control":
        return ft.Stack(
            expand=True,
            fit=ft.StackFit.EXPAND,
            clip_behavior=ft.ClipBehavior.NONE,
            controls=[
                self.main_content,
                ft.Container(
                    right=24,
                    bottom=24,
                    content=ft.FloatingActionButton(
                        content="应用参数到 LightTools",
                        icon=ft.Icons.CLOUD_UPLOAD,
                        bgcolor=PRIMARY,
                        foreground_color="#FFFFFF",
                        hover_color=PRIMARY_DARK,
                        elevation=6,
                        hover_elevation=10,
                        shape=ft.RoundedRectangleBorder(radius=14),
                        tooltip="只应用 GUI 中已修改的参数到 LightTools",
                        on_click=self.apply_panel_parameters,
                    ),
                ),
            ],
        )

    def on_navigation_change(self, event) -> None:
        index = int(getattr(event.control, "selected_index", 0) or 0)
        if 0 <= index < len(self.section_views):
            self.main_content.content = self.section_views[index]
            self.safe_update()

    @staticmethod
    def toolbar_item(control: "ft.Control", width: float) -> "ft.Control":
        control.width = width
        return control

    @staticmethod
    def toolbar_text(label: str) -> "ft.Text":
        return ft.Text(label, no_wrap=True, overflow=ft.TextOverflow.CLIP)

    def header_bar(self) -> "ft.Control":
        primary_style = ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=10))
        self.document_dropdown.width = 260
        model_controls = [
            self.toolbar_item(
                ft.FilledButton(
                    content=self.toolbar_text("新建档案并创建LCD光栅模型"),
                    icon=ft.Icons.ADD_BOX,
                    style=primary_style,
                    on_click=self.rebuild_model,
                ),
                248,
            ),
            self.toolbar_item(ft.OutlinedButton(content=self.toolbar_text("保存参数"), icon=ft.Icons.SAVE, on_click=self.save_gui_parameters), 128),
            self.toolbar_item(ft.OutlinedButton(content=self.toolbar_text("恢复默认"), icon=ft.Icons.RESTART_ALT, on_click=self.reset_defaults), 128),
            self.toolbar_item(ft.Checkbox(label="实时应用", value=False, on_change=self.on_realtime_changed), 116),
        ]
        document_controls = [
            self.document_dropdown,
            self.toolbar_item(ft.OutlinedButton(content=self.toolbar_text("连接现有档案"), icon=ft.Icons.LINK, on_click=self.connect_existing_document), 152),
        ]
        return ft.Container(
            bgcolor=CARD_BG,
            border=_border_bottom(1, BORDER),
            padding=ft.Padding(16, 12, 16, 12),
            content=ft.Row(
                spacing=16,
                run_spacing=10,
                wrap=True,
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Row(
                        spacing=10,
                        run_spacing=10,
                        wrap=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=model_controls,
                    ),
                    ft.Row(
                        spacing=10,
                        run_spacing=10,
                        wrap=True,
                        alignment=ft.MainAxisAlignment.END,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=document_controls,
                    ),
                ],
            ),
        )

    def card(self, title: str, content: "ft.Control", *, expand: bool | int = False) -> "ft.Control":
        return ft.Card(
            elevation=0,
            bgcolor=CARD_BG,
            shape=ft.RoundedRectangleBorder(radius=14),
            content=ft.Container(
                padding=16,
                border=_border_all(1, BORDER),
                border_radius=14,
                content=ft.Column(
                    spacing=12,
                    controls=[
                        ft.Text(title, size=15, weight=ft.FontWeight.W_600, color="#0F172A"),
                        content,
                    ],
                ),
            ),
            expand=expand,
        )

    def parameter_tab(self) -> "ft.Control":
        left = ft.Container(
            col={"sm": 12, "md": 7, "lg": 7},
            content=ft.Column(
                spacing=12,
                controls=[
                    self.parameter_group_card("Pitch 参数", ["sc", "numberofsubpixel", "numberofpixel"], derived=True),
                    self.parameter_group_card("LCD 规格", ["LCD_X", "LCD_Y", "subpix_x", "subpix_y"], derived_resolution=True),
                    self.parameter_group_card("各层厚度", ["H_CF", "H_POL", "H_OCA", "H_basal", "H_grating"]),
                    self.parameter_group_card("R_柱镜光栅半径", ["R"]),
                    self.parameter_group_card("xtrans_x向偏移", ["xtrans"]),
                    self.parameter_group_card("旋转角度", ["THETA"]),
                ],
            ),
        )
        right = ft.Container(
            col={"sm": 12, "md": 5, "lg": 5},
            content=ft.Column(
                spacing=12,
                controls=[
                    self.card("LCD/光栅结构预览", self.preview_panel()),
                    self.card("参数摘要", ft.Container(content=self.summary_text, height=280, padding=4)),
                ],
            ),
        )
        return ft.Container(
            padding=ft.Padding(16, 16, 16, 96),
            content=ft.Column(
                expand=True,
                scroll=ft.ScrollMode.AUTO,
                controls=[
                    ft.ResponsiveRow(
                        spacing=16,
                        run_spacing=16,
                        vertical_alignment=ft.CrossAxisAlignment.START,
                        controls=[left, right],
                    )
                ],
            ),
        )

    def parameter_group_card(self, title: str, names: list[str], derived: bool = False, derived_resolution: bool = False) -> "ft.Control":
        rows = [self.parameter_row(name) for name in names if name in self.numeric_fields]
        if derived:
            rows.extend(
                [
                    self.readonly_row("lenthofpixel = numberofsubpixel*subpix_x", "lenthofpixel"),
                    self.readonly_row("pitch = lenthofpixel*sc", "pitch"),
                ]
            )
        if derived_resolution:
            rows.extend(
                [
                    self.readonly_row("resolution_x = LCD_X/subpix_x", "resolution_x"),
                    self.readonly_row("resolution_y = LCD_Y/subpix_y", "resolution_y"),
                ]
            )
        return self.card(title, ft.Column(rows, spacing=10))

    def create_parameter_fields(self) -> None:
        for template in DEFAULT_NUMERIC_PARAMETER_TEMPLATES:
            field = ft.TextField(
                value=_num_text(template.value),
                dense=True,
                width=140,
                text_align=ft.TextAlign.RIGHT,
                border_radius=10,
                keyboard_type=ft.KeyboardType.NUMBER,
                on_change=self.on_parameter_field_changed,
                on_blur=self.on_parameter_field_changed,
                on_submit=self.on_parameter_field_changed,
            )
            self.numeric_fields[template.name] = field
        self.derived_lenthofpixel = self.readonly_field()
        self.derived_pitch = self.readonly_field()
        self.derived_resolution_x = self.readonly_field()
        self.derived_resolution_y = self.readonly_field()

    def on_parameter_field_changed(self, _event=None) -> None:
        self.update_derived_display()

    @staticmethod
    def readonly_field() -> "ft.TextField":
        return ft.TextField(
            value="",
            dense=True,
            width=140,
            read_only=True,
            text_align=ft.TextAlign.RIGHT,
            border_radius=10,
            bgcolor="#F1F5F9",
            border_color="#CBD5E1",
            color="#334155",
            focused_bgcolor="#F1F5F9",
            focused_border_color="#94A3B8",
        )

    def parameter_row(self, name: str) -> "ft.Control":
        template = numeric_template_by_name(name)
        return ft.Row(
            controls=[
                ft.Column(
                    expand=True,
                    spacing=2,
                    controls=[
                        ft.Text(name, weight=ft.FontWeight.W_600, size=13),
                        ft.Text(template.description or " ", color=TEXT_MUTED, size=12),
                    ],
                ),
                self.numeric_fields[name],
            ],
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def readonly_row(self, label: str, key: str) -> "ft.Control":
        field = {
            "lenthofpixel": self.derived_lenthofpixel,
            "pitch": self.derived_pitch,
            "resolution_x": self.derived_resolution_x,
            "resolution_y": self.derived_resolution_y,
        }[key]
        return ft.Row(
            controls=[
                ft.Text(label, expand=True, color=TEXT_MUTED, size=12),
                field,
            ],
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def preview_panel(self) -> "ft.Control":
        return ft.Container(
            bgcolor="#F8FAFC",
            border_radius=12,
            border=_border_all(1, BORDER),
            padding=14,
            height=340,
            content=self.stack_preview,
        )

    def analysis_tab(self) -> "ft.Control":
        return ft.Container(
            padding=ft.Padding(16, 16, 16, 96),
            content=ft.Column(
                expand=True,
                scroll=ft.ScrollMode.AUTO,
                spacing=16,
                controls=[
                    ft.ResponsiveRow(
                        spacing=16,
                        run_spacing=16,
                        controls=[
                            ft.Container(col={"sm": 12, "md": 6}, content=self.ns_grid_card()),
                            ft.Container(col={"sm": 12, "md": 6}, content=self.receiver_card()),
                            ft.Container(col={"sm": 12, "md": 6}, content=self.source_card()),
                            ft.Container(col={"sm": 12, "md": 6}, content=self.optical_model_card()),
                        ],
                    )
                ],
            ),
        )

    def create_simulation_fields(self) -> None:
        defaults = {
            "grid_zones": "51",
            "grid_lines": "101",
            "subtended_angle": "30",
            "reserved_y": "0",
            "source_name_prefix": "",
            "receiver_width": "300",
            "receiver_height": "300",
            "receiver_z": "100",
            "receiver_thickness": "0.01",
            "receiver_coord_system": "eyebox",
            "optical_model_file": "",
            "optical_model_role": "auto",
            "source_image_file": "",
            "source_fusion_angle": "18.435",
        }
        for key, value in defaults.items():
            self.sim_fields[key] = ft.TextField(value=value, dense=True, border_radius=10)
        for channel in ("red", "green", "blue"):
            self.sim_fields[f"source_spatial_grid_file_{channel}"] = ft.TextField(value="", dense=True, border_radius=10, expand=True)
        self.sim_fields["source_rgb_mode"] = ft.Checkbox(label="生成 RGB 三通道", value=False)

    def ns_grid_card(self) -> "ft.Control":
        return self.card(
            "NS Ray Grid",
            ft.Column(
                spacing=12,
                controls=[
                    self.form_row("网格区域", self.sim_fields["grid_zones"]),
                    self.form_row("网格线", self.sim_fields["grid_lines"]),
                    self.form_row("对向角度", self.sim_fields["subtended_angle"]),
                    self.form_row("第3组Y", self.sim_fields["reserved_y"]),
                    ft.Text("Z=0; Divergent / Equiangle", size=12, color=TEXT_MUTED),
                    ft.Row(
                        spacing=10,
                        controls=[
                            ft.FilledButton("生成NS光线", icon=ft.Icons.AUTO_AWESOME, on_click=self.create_simulation_ns_grids),
                            ft.OutlinedButton("测量第1组X位置", icon=ft.Icons.STRAIGHTEN, on_click=self.measure_first_ns_grid_x),
                        ],
                    ),
                ],
            ),
            expand=True,
        )

    def source_card(self) -> "ft.Control":
        rows = []
        for channel, label in (("red", "Red grid"), ("green", "Green grid"), ("blue", "Blue grid")):
            rows.append(
                ft.Row(
                    controls=[
                        ft.Text(label, width=72),
                        self.sim_fields[f"source_spatial_grid_file_{channel}"],
                        ft.IconButton(icon=ft.Icons.FOLDER_OPEN, tooltip="选择文件", on_click=lambda _e, c=channel: self.pick_file(f"source_spatial_grid_file_{c}")),
                    ]
                )
            )
        button_style = ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=10))
        action_buttons = [
            ft.Container(col={"sm": 12, "md": 4}, content=ft.FilledButton("Create source(s)", icon=ft.Icons.LIGHT_MODE, height=40, style=button_style, on_click=self.create_rectangular_source)),
            ft.Container(col={"sm": 12, "md": 4}, content=ft.OutlinedButton("Apply grid(s)", icon=ft.Icons.GRID_ON, height=40, style=button_style, on_click=self.apply_source_spatial_grid_file)),
            ft.Container(col={"sm": 12, "md": 4}, content=ft.OutlinedButton("Image -> grid txt", icon=ft.Icons.IMAGE, height=40, style=button_style, on_click=self.generate_source_grid_files_from_image)),
        ]
        fusion_buttons = [
            ft.Container(col={"sm": 12, "md": 4}, content=ft.OutlinedButton("左黑右白 -> grid", icon=ft.Icons.CONTRAST, height=40, style=button_style, on_click=lambda _e: self.generate_fusion_grid_files("black_white"))),
            ft.Container(col={"sm": 12, "md": 4}, content=ft.OutlinedButton("左白右黑 -> grid", icon=ft.Icons.TONALITY, height=40, style=button_style, on_click=lambda _e: self.generate_fusion_grid_files("white_black"))),
            ft.Container(col={"sm": 12, "md": 4}, content=ft.OutlinedButton("左红右蓝 -> grid", icon=ft.Icons.COLOR_LENS, height=40, style=button_style, on_click=lambda _e: self.generate_fusion_grid_files("red_blue"))),
        ]
        return self.card(
            "RGB AA tile surface sources",
            ft.Column(
                spacing=12,
                controls=[
                    ft.Text("Template: Red 610nm / Green 510nm / Blue 470nm", size=12, color=TEXT_MUTED),
                    ft.ResponsiveRow(
                        spacing=12,
                        run_spacing=10,
                        controls=[
                            ft.Container(col={"sm": 12, "md": 6}, content=self.form_row("Name prefix", self.sim_fields["source_name_prefix"])),
                            ft.Container(col={"sm": 12, "md": 6}, content=self.sim_fields["source_rgb_mode"]),
                            ft.Container(col={"sm": 12, "md": 12}, content=self.form_row("融合角度", self.sim_fields["source_fusion_angle"])),
                        ],
                    ),
                    ft.Row(
                        spacing=8,
                        controls=[
                            ft.Text("Source image", width=96, size=13),
                            self.sim_fields["source_image_file"],
                            ft.IconButton(
                                icon=ft.Icons.IMAGE_SEARCH,
                                tooltip="选择用于生成空间网格的图片",
                                on_click=lambda _e: self.pick_file("source_image_file"),
                            ),
                        ]
                    ),
                    ft.Divider(height=8, color=BORDER),
                    ft.Text("光源与网格", size=12, weight=ft.FontWeight.W_600, color="#0F172A"),
                    ft.ResponsiveRow(spacing=10, run_spacing=10, controls=action_buttons),
                    ft.Text("自动生成融合图", size=12, weight=ft.FontWeight.W_600, color="#0F172A"),
                    ft.ResponsiveRow(spacing=10, run_spacing=10, controls=fusion_buttons),
                    ft.Divider(height=8, color=BORDER),
                    *rows,
                ],
            ),
            expand=True,
        )

    def receiver_card(self) -> "ft.Control":
        return self.card(
            "眼盒面接收器",
            ft.Column(
                spacing=12,
                controls=[
                    ft.Row([self.form_row("宽(mm)", self.sim_fields["receiver_width"]), self.form_row("高(mm)", self.sim_fields["receiver_height"])], spacing=16),
                    ft.Row([self.form_row("Z(mm)", self.sim_fields["receiver_z"]), self.form_row("薄片厚度", self.sim_fields["receiver_thickness"])], spacing=16),
                    self.form_row("坐标系", self.sim_fields["receiver_coord_system"]),
                    ft.Text("自动使用导入模型中包含 eyebox 的坐标系；面尺寸默认 300x300", size=12, color=TEXT_MUTED),
                    ft.FilledButton("生成面接收器", icon=ft.Icons.SENSORS, on_click=self.create_eyebox_receivers),
                ],
            ),
            expand=True,
        )

    def optical_model_card(self) -> "ft.Control":
        return self.card(
            "光路模型导入 / 角色",
            ft.Column(
                spacing=12,
                controls=[
                    ft.Row(
                        controls=[
                            self.sim_fields["optical_model_file"],
                            ft.IconButton(icon=ft.Icons.FOLDER_OPEN, tooltip="选择 CATPart/STP", on_click=lambda _e: self.pick_file("optical_model_file")),
                        ]
                    ),
                    self.form_row("角色", self.sim_fields["optical_model_role"]),
                    ft.Text("auto=name match; unmatched -> Transmitting", size=12, color=TEXT_MUTED),
                    ft.Row(
                        spacing=10,
                        controls=[
                            ft.FilledButton("导入到当前档案", icon=ft.Icons.UPLOAD_FILE, on_click=self.register_optical_path_model),
                            ft.OutlinedButton("设置现有模型属性", icon=ft.Icons.TASK_ALT, on_click=self.apply_optical_model_role),
                        ],
                    ),
                ],
            ),
            expand=True,
        )

    def dbset_tab(self) -> "ft.Control":
        self.db_key = ft.TextField(label="Key", border_radius=10)
        self.db_field = ft.TextField(label="字段", width=220, border_radius=10)
        self.db_value = ft.TextField(label="值", width=220, border_radius=10)
        return ft.Container(
            padding=ft.Padding(16, 16, 16, 96),
            content=self.card(
                "高级 DbSet",
                ft.Column(
                    spacing=14,
                    controls=[
                        ft.Text("高级控制：可对已建好的层或单个光栅物体调用 DbSet。", color=TEXT_MUTED),
                        self.db_key,
                        ft.Row([self.db_field, self.db_value], spacing=12),
                        ft.Row(
                            controls=[
                                ft.FilledButton("执行 DbSet", icon=ft.Icons.PLAY_ARROW, on_click=self.apply_db_set),
                                ft.OutlinedButton("同步参数控制", icon=ft.Icons.SYNC, on_click=self.sync_pickups_to_source),
                            ],
                            spacing=10,
                        ),
                    ],
                ),
            ),
        )

    def log_tab(self) -> "ft.Control":
        return ft.Container(
            padding=ft.Padding(16, 16, 16, 96),
            content=ft.Column(
                expand=True,
                spacing=12,
                controls=[
                    ft.Row([ft.FilledButton("清空日志", icon=ft.Icons.DELETE_SWEEP, on_click=self.clear_log)]),
                    ft.Container(content=self.log_view, expand=True),
                ],
            ),
        )

    @staticmethod
    def form_row(label: str, control: "ft.Control") -> "ft.Control":
        return ft.Row(
            controls=[ft.Text(label, width=88, size=13), control],
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            expand=True,
        )

    def set_status(self, text: str) -> None:
        self.status_text.value = text
        self.log(text)

    def notify(self, text: str) -> None:
        try:
            self.page.open(ft.SnackBar(ft.Text(text)))
        except Exception:
            self.page.snack_bar = ft.SnackBar(ft.Text(text))
            self.page.snack_bar.open = True
        self.safe_update()

    def log(self, text: str) -> None:
        from datetime import datetime

        self.log_lines.insert(0, f"[{datetime.now():%H:%M:%S}] {text}")
        self.log_lines = self.log_lines[:400]
        self.log_view.value = "\n".join(self.log_lines)
        try:
            self.log_view.update()
        except Exception:
            pass
        self.safe_update()

    def safe_update(self) -> None:
        try:
            self.page.update()
            return
        except Exception:
            pass
        try:
            if hasattr(self.page, "schedule_update"):
                self.page.schedule_update()
        except Exception:
            pass

    def run_task(self, label: str, fn) -> None:
        self.set_status(label)

        def worker() -> None:
            try:
                fn()
                if self.status_text.value == label:
                    self.set_status(f"完成: {label}")
                else:
                    self.safe_update()
            except Exception as exc:
                self.set_status(f"失败: {exc}")
                self.notify(str(exc))
        try:
            self.page.run_thread(worker)
        except Exception:
            threading.Thread(target=worker, daemon=True).start()

    def collect_gui_parameters(self) -> dict:
        return {
            "version": 1,
            "numeric": {name: str(field.value or "") for name, field in self.numeric_fields.items()},
            "simulation": {
                name: bool(control.value) if isinstance(control, ft.Checkbox) else str(getattr(control, "value", "") or "")
                for name, control in self.sim_fields.items()
            },
        }

    def load_saved_gui_parameters(self) -> bool:
        if not self.parameter_cache_path.exists():
            return False
        try:
            data = json.loads(self.parameter_cache_path.read_text(encoding="utf-8"))
        except Exception as exc:
            self.log(f"读取暂存参数失败: {exc}")
            return False

        for name, value in dict(data.get("numeric", {})).items():
            field = self.numeric_fields.get(name)
            if field is not None:
                field.value = str(value)

        for name, value in dict(data.get("simulation", {})).items():
            control = self.sim_fields.get(name)
            if control is None:
                continue
            if isinstance(control, ft.Checkbox):
                control.value = bool(value)
            elif hasattr(control, "value"):
                control.value = str(value)
        return True

    def write_gui_parameters_to_path(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.collect_gui_parameters(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def auto_save_gui_parameters(self, _event=None) -> bool:
        try:
            self.write_gui_parameters_to_path(self.parameter_cache_path)
            self.log(f"已自动保存最近一次 GUI 参数: {self.parameter_cache_path}")
            return True
        except Exception as exc:
            self.log(f"自动保存 GUI 参数失败: {exc}")
            return False

    def on_app_close(self, _event=None) -> None:
        self.auto_save_gui_parameters()

    @staticmethod
    def safe_parameter_profile_name(name: str) -> str:
        cleaned = re.sub(r"[^A-Za-z0-9_\-.\u4e00-\u9fff]+", "_", str(name or "").strip())
        return cleaned.strip("._-") or "profile"

    def save_named_gui_parameters(self, name: str) -> Path:
        safe_name = self.safe_parameter_profile_name(name)
        target = self.parameter_profiles_dir / f"{safe_name}.json"
        self.write_gui_parameters_to_path(target)
        self.write_gui_parameters_to_path(self.parameter_cache_path)
        return target

    def save_gui_parameters(self, _event=None) -> None:
        from datetime import datetime

        self.update_derived_display()
        default_name = datetime.now().strftime("params_%Y%m%d_%H%M%S")
        name_field = ft.TextField(
            label="参数方案名称",
            value=default_name,
            autofocus=True,
            border_radius=10,
        )
        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("命名保存 GUI 参数"),
            content=ft.Column(
                tight=True,
                spacing=10,
                controls=[
                    ft.Text("将当前 GUI 参数保存为一个命名方案，同时更新最近一次自动缓存。"),
                    name_field,
                ],
            ),
            actions=[],
            actions_alignment=ft.MainAxisAlignment.END,
        )

        def close_dialog(_event=None) -> None:
            dialog.open = False
            self.safe_update()

        def confirm_save(_event=None) -> None:
            try:
                target = self.save_named_gui_parameters(str(name_field.value or ""))
                dialog.open = False
                self.set_status(f"已命名保存 GUI 参数: {target}")
            except Exception as exc:
                self.set_status(f"保存参数失败: {exc}")
                self.notify(str(exc))

        dialog.actions = [
            ft.TextButton("取消", on_click=close_dialog),
            ft.FilledButton("保存", icon=ft.Icons.SAVE, on_click=confirm_save),
        ]
        self.page.open(dialog)
        self.safe_update()

    def reset_defaults(self, _event=None) -> None:
        for template in DEFAULT_NUMERIC_PARAMETER_TEMPLATES:
            if template.name in self.numeric_fields:
                self.numeric_fields[template.name].value = _num_text(template.value)
        self.applied_numeric_values = {}
        self.applied_expression_values = {}
        self.update_derived_display()
        self.set_status("默认参数已载入")

    def on_realtime_changed(self, _event=None) -> None:
        self.set_status("实时应用状态已切换；Flet 界面中仍建议使用按钮显式应用参数")

    @staticmethod
    def clean_lighttools_window_title(title: str) -> str:
        title = str(title or "").replace("\r", " ").replace("\n", " ").strip()
        title = re.sub(r"\bLightTools\s*\(\s*64\s*\)\s*9\.0\.0\b", "", title, flags=re.IGNORECASE)
        title = re.sub(r"\bLightTools\s*9\.0\.0\b", "", title, flags=re.IGNORECASE)
        title = re.sub(r"\bLightTools\s*\(\s*64\s*\)\b", "", title, flags=re.IGNORECASE)
        title = re.sub(r"\s*[-|:]+\s*$", "", title).strip()
        title = re.sub(r"^\s*[-|:]+\s*", "", title).strip()
        return re.sub(r"\s{2,}", " ", title).strip()

    @classmethod
    def document_option_text(cls, pid: int, title: str = "") -> str:
        title = cls.clean_lighttools_window_title(title)
        return f"{int(pid)} - {title}" if title else str(int(pid))

    def selected_document_id(self) -> str:
        text = str(self.document_dropdown.value or "").strip()
        match = re.match(r"^(\d+)", text)
        return match.group(1) if match else ""

    def detect_open_documents(self, _event=None) -> None:
        def work() -> None:
            sessions = LightToolsLCDGrating.open_lighttools_sessions()
            options = [ft.dropdown.Option(self.document_option_text(pid, title)) for pid, title in sessions]
            self.document_dropdown.options = options
            if options:
                self.document_dropdown.value = options[0].key
                self.set_status(f"已识别到 {len(options)} 个 LightTools 档案")
                for pid, title in sessions:
                    self.log(f"已识别档案: {self.document_option_text(pid, title)}")
            else:
                self.set_status("未识别到已打开的 LightTools 档案")
            self.safe_update()

        self.run_task("正在自动识别当前 LightTools 档案...", work)

    def connect_existing_document(self, _event=None) -> None:
        target = self.selected_document_id()
        if not target:
            self.notify("请先选择 LightTools 档案")
            return

        def work() -> None:
            self.controller.attach_to_existing_document_id(int(target))
            numeric_count, expression_count = self.sync_panel_parameters_from_lighttools()
            self.set_status(f"已连接 LightTools 档案ID: {target}；已自动读取并同步参数: 数字={numeric_count}, 表达式={expression_count}")

        self.run_task(f"正在连接 LightTools 档案ID: {target}", work)

    def ensure_connected_for_parameters(self) -> bool:
        target = self.selected_document_id()
        if self.controller.connected:
            if target and str(getattr(self.controller, "session_id", "")) != str(target):
                self.controller.attach_to_existing_document_id(int(target))
            return True
        if target:
            self.controller.attach_to_existing_document_id(int(target))
            return True
        self.notify("请先创建模型或连接现有 LightTools 档案")
        return False
    def rebuild_model(self, _event=None) -> None:
        def work() -> None:
            numeric_values = self.read_numeric_parameters_from_ui()
            expression_values = self.read_expression_parameters_from_ui()
            layers = self.read_layers_from_ui()
            grating = self.read_grating_from_ui(update=False)
            self.controller = LightToolsLCDGrating(self.lt_exe)
            self.controller.start_lighttools()
            model = self.controller.build_lcd_grating_model(
                layers,
                grating,
                numeric_parameter_values=numeric_values,
                expression_parameter_values=expression_values,
            )
            self.remember_applied_parameter_values(numeric_values, expression_values)
            self.set_status(f"已创建 LCD 光栅模型: 层数={len(model.layers)}, 光栅={model.grating}")

        self.run_task("正在新建 LightTools 档案并创建 LCD 光栅模型...", work)
    @staticmethod
    def _numeric_changed(old_value: float | None, new_value: float) -> bool:
        return old_value is None or abs(float(old_value) - float(new_value)) > 1e-12

    def changed_parameter_values(self, numeric_values: dict[str, float], expression_values: dict[str, str]) -> tuple[dict[str, float], dict[str, str]]:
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

    def remember_applied_parameter_values(self, numeric_values: dict[str, float], expression_values: dict[str, str]) -> None:
        self.applied_numeric_values = dict(numeric_values)
        self.applied_expression_values = dict(expression_values)

    def sync_panel_parameters_from_lighttools(self) -> tuple[int, int]:
        numeric_values = self.controller.read_numeric_parameter_values(tuple(self.numeric_fields))
        expression_values = self.controller.read_expression_parameter_values({"lenthofpixel", "pitch", "resolution_x", "resolution_y"})
        for name, value in numeric_values.items():
            if name in self.numeric_fields:
                self.numeric_fields[name].value = _num_text(value)
        self.update_derived_display()
        if numeric_values or expression_values:
            self.remember_applied_parameter_values(self.read_numeric_parameters_from_ui(), self.read_expression_parameters_from_ui())
        return len(numeric_values), len(expression_values)

    def read_existing_document_parameters(self, _event=None) -> None:
        def work() -> None:
            if not self.ensure_connected_for_parameters():
                return
            self.sync_panel_parameters_from_lighttools()
            self.set_status(f"已读取档案参数: 数字={numeric_count}, 表达式={expression_count}")

        self.run_task("正在读取当前 LightTools 档案参数...", work)

    def apply_panel_parameters(self, _event=None) -> None:
        def work() -> None:
            if not self.ensure_connected_for_parameters():
                return
            if not self.applied_numeric_values and not self.applied_expression_values:
                self.sync_panel_parameters_from_lighttools()
            self.update_derived_display()
            numeric_values = self.read_numeric_parameters_from_ui()
            expression_values = self.read_expression_parameters_from_ui()
            changed_numeric, changed_expressions = self.changed_parameter_values(numeric_values, expression_values)
            if not changed_numeric and not changed_expressions:
                self.set_status("没有参数变化")
                return
            self.controller.apply_parameter_control_values(changed_numeric, changed_expressions)
            self.remember_applied_parameter_values(numeric_values, expression_values)
            changed_names = list(changed_numeric) + list(changed_expressions)
            self.set_status(f"已应用 {len(changed_names)} 个参数: {', '.join(changed_names[:6])}")

        self.run_task("正在应用已修改参数...", work)

    def read_numeric_parameters_from_ui(self) -> dict[str, float]:
        return {name: float(field.value) for name, field in self.numeric_fields.items()}

    def read_expression_parameters_from_ui(self) -> dict[str, str]:
        return {
            "lenthofpixel": "numberofsubpixel*subpix_x",
            "pitch": "lenthofpixel*sc",
            "resolution_x": "LCD_X/subpix_x",
            "resolution_y": "LCD_Y/subpix_y",
        }

    def parameter_value(self, name: str, default: float = 0.0) -> float:
        try:
            if name in self.numeric_fields:
                return float(self.numeric_fields[name].value)
            if name == "lenthofpixel":
                return self.computed_lenthofpixel()
            if name == "pitch":
                return self.computed_pitch()
            if name == "resolution_x":
                return self.computed_resolution_x()
            if name == "resolution_y":
                return self.computed_resolution_y()
        except Exception:
            return default
        return default

    def computed_lenthofpixel(self) -> float:
        return self.parameter_value("numberofsubpixel", 8.0) * self.parameter_value("subpix_x", 0.0192)

    def computed_pitch(self) -> float:
        return self.computed_lenthofpixel() * self.parameter_value("sc", 1.0012)

    def computed_resolution_x(self) -> float:
        subpix_x = self.parameter_value("subpix_x", 0.0192)
        return self.parameter_value("LCD_X", 110.59) / subpix_x if abs(subpix_x) > 1e-12 else 0.0

    def computed_resolution_y(self) -> float:
        subpix_y = self.parameter_value("subpix_y", 0.0576)
        return self.parameter_value("LCD_Y", 62.208) / subpix_y if abs(subpix_y) > 1e-12 else 0.0

    def update_derived_display(self) -> None:
        self.derived_lenthofpixel.value = _num_text(self.computed_lenthofpixel())
        self.derived_pitch.value = _num_text(self.computed_pitch())
        self.derived_resolution_x.value = _num_text(self.computed_resolution_x())
        self.derived_resolution_y.value = _num_text(self.computed_resolution_y())
        self.update_preview()
        self.safe_update()

    def evaluated_parameter_expression(self, expression: str, fallback: float = 0.0) -> float:
        return evaluate_parameter_expression(expression, self.read_numeric_parameters_from_ui(), fallback)

    def layer_dimension_expression(self, prefix: str, suffix: str, fallback: str) -> str:
        return pickup_expression_for(f"{prefix}_{suffix}", fallback)

    def read_layer_from_ui(self, key: str) -> LayerParams:
        meta_by_key = {item[0]: item for item in DEFAULT_LAYERS}
        _key, label, entity_name, _width, _height, _thickness, material = meta_by_key[key]
        suffix_by_key = {"cfclass": "CF", "upper_pol": "POL", "oca": "OCA", "base": "basal"}
        thickness_by_key = {"cfclass": "H_CF", "upper_pol": "H_POL", "oca": "H_OCA", "base": "H_basal"}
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

    def read_layers_from_ui(self) -> list[LayerParams]:
        layers = [self.read_layer_from_ui(key) for key in [item[0] for item in DEFAULT_LAYERS]]
        auto_stack_layers(layers, self.current_grating_height())
        return layers

    def current_grating_height(self) -> float:
        return self.parameter_value("H_grating", 0.001)

    def read_grating_from_ui(self, update: bool = True) -> GratingParams:
        layers = self.read_layers_from_ui()
        if update:
            self.update_derived_display()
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

    def update_preview(self) -> None:
        try:
            layers = self.read_layers_from_ui()
            grating_z = grating_bottom_z(layers)
            rows = [
                ("CFClass", layers[0].thickness, "#60A5FA"),
                ("POL", layers[1].thickness, "#86EFAC"),
                ("OCA", layers[2].thickness, "#FCD34D"),
                ("Base", layers[3].thickness, "#C4B5FD"),
                ("Grating", self.parameter_value("H_grating", 0.001), "#FB7185"),
            ]
            display_rows = list(reversed(rows))
            preview_height = 240.0
            total = sum(max(0.0, item[1]) for item in rows) or 1.0
            controls = []
            for name, thickness, color in display_rows:
                ratio = max(0.0, thickness) / total
                height = preview_height * ratio
                controls.append(
                    ft.Container(
                        bgcolor=color,
                        height=height,
                        alignment=ft.Alignment(0, 0),
                        tooltip=f"{name}: H={thickness:g} mm, {ratio * 100:.3f}%",
                        content=ft.Text(f"{name}", size=11, color="#0F172A") if height >= 18 else None,
                    )
                )
            legend = [
                ft.Row(
                    spacing=8,
                    controls=[
                        ft.Container(width=12, height=12, bgcolor=color, border_radius=3),
                        ft.Text(f"{name}: H={thickness:g} mm ({max(0.0, thickness) / total * 100:.3f}%)", size=11, color="#0F172A"),
                    ],
                )
                for name, thickness, color in display_rows
            ]
            self.stack_preview.controls = [
                ft.Text(f"AA: {self.parameter_value('LCD_X', 110.59):.4g} x {self.parameter_value('LCD_Y', 62.208):.4g} mm", size=12),
                ft.Row(
                    expand=True,
                    spacing=14,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                    controls=[
                        ft.Container(
                            width=150,
                            height=preview_height,
                            border=_border_all(1, "#334155"),
                            clip_behavior=ft.ClipBehavior.HARD_EDGE,
                            content=ft.Column(controls, spacing=0),
                        ),
                        ft.Container(
                            expand=True,
                            content=ft.Column(legend, spacing=6),
                        ),
                    ],
                ),
                ft.Text(f"Pitch: {self.computed_pitch():.6g} mm    Theta/Gamma: {self.parameter_value('THETA', 0):.6g} deg", size=12),
            ]
            summary = [
                "LCD AA区",
                f"长 x 宽: {self.parameter_value('LCD_X', 110.59):.6g} x {self.parameter_value('LCD_Y', 62.208):.6g} mm",
                f"分辨率: {self.parameter_value('resolution_x', 5760) / 3.0:.0f} x {self.parameter_value('resolution_y', 1080):.0f} (大像素)",
                f"子像素数量: {self.parameter_value('resolution_x', 5760):.0f} x {self.parameter_value('resolution_y', 1080):.0f}",
                f"子像素: {self.parameter_value('subpix_x', 0.0192):.6g} x {self.parameter_value('subpix_y', 0.0576):.6g} mm",
                "",
                "周期与纹理",
                f"numberofsubpixel: {self.parameter_value('numberofsubpixel', 8):.6g}",
                f"sc: {self.parameter_value('sc', 1):.6g}",
                f"lenthofpixel: {self.computed_lenthofpixel():.9g} mm",
                f"pitch: {self.computed_pitch():.9g} mm",
                f"R: {self.parameter_value('R', 0.37):.6g} mm",
                f"xtrans: {self.parameter_value('xtrans', 0.11):.6g} mm",
                f"Theta/Gamma: {self.parameter_value('THETA', 0):.6g} deg",
                "",
                "贴合层叠结构",
            ]
            for layer in layers:
                summary.append(f"{layer.entity_name}: Z={layer.z:.9g}, H={layer.thickness:.9g}")
            summary.append(f"LCD_05_Grating: Z={grating_z:.9g}, H={self.parameter_value('H_grating', 0.001):.9g}")
            summary.append(f"总厚度: {grating_z + self.parameter_value('H_grating', 0.001):.9g} mm")
            self.summary_text.value = "\n".join(summary)
        except Exception as exc:
            self.summary_text.value = f"预览暂不可用: {exc}"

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
        return bool(self.sim_fields["source_rgb_mode"].value)

    def source_name_prefix(self) -> str:
        raw = str(self.sim_fields["source_name_prefix"].value or "").strip()
        return LightToolsLCDGrating.safe_lighttools_file_stem(raw) if raw else ""

    def source_name_for_channel(self, base_name: str) -> str:
        prefix = self.source_name_prefix()
        return f"{prefix}_{base_name}" if prefix else base_name

    def source_overwrite_mode(self) -> bool:
        return not bool(self.source_name_prefix())

    def source_grid_file_by_channel(self, channel_key: str) -> str:
        return str(self.sim_fields[f"source_spatial_grid_file_{channel_key}"].value or "").strip()

    def read_rectangular_source_params(self, entity_name: str, channel_key: str, spectrum_wavelength: float, overwrite_existing: bool) -> RectangularSourceParams:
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
        channels = tuple((name, wavelength, name.lower()) for name, wavelength in RGB_SOURCE_TEMPLATES)
        if not self.source_rgb_mode_enabled():
            channels = channels[:1]
        overwrite = self.source_overwrite_mode()
        return [
            self.read_rectangular_source_params(self.source_name_for_channel(name), channel_key, wavelength, overwrite)
            for name, wavelength, channel_key in channels
        ]

    def create_rectangular_source(self, _event=None) -> None:
        def work() -> None:
            if not self.ensure_connected_for_parameters():
                return
            params = self.read_selected_source_params()
            names = self.controller.create_rgb_template_sources(params)
            self.set_status(f"已创建 AA 图块表面光源: {', '.join(names)}{self.controller.rgb_wavelength_summary()}")

        self.run_task("正在创建 AA 图块表面光源...", work)

    def apply_source_spatial_grid_file(self, _event=None) -> None:
        def work() -> None:
            if not self.ensure_connected_for_parameters():
                return
            grid_files = {
                self.source_name_for_channel(name): self.source_grid_file_by_channel(name.lower())
                for name, _wavelength in RGB_SOURCE_TEMPLATES
                if self.source_grid_file_by_channel(name.lower())
            }
            if not grid_files:
                self.notify("请至少选择一个 Red/Green/Blue 空间网格文件")
                return
            applied = self.controller.apply_rgb_source_grid_files(grid_files)
            self.set_status(f"已应用空间网格: {', '.join(applied)}")

        self.run_task("正在应用所选 RGB 通道空间网格...", work)

    def generate_source_grid_files_from_image(self, _event=None) -> None:
        def work() -> None:
            image_file = str(self.sim_fields["source_image_file"].value or "").strip()
            if not image_file:
                self.notify("请先选择一张图片")
                return
            image_path = Path(image_file)
            output_dir = image_path.parent / "generated_lighttools_grids"
            prefix = self.source_name_prefix() or image_path.stem
            results = convert_image_to_lighttools_mesh_files(
                image_path,
                output_dir,
                lcd_width=self.parameter_value("LCD_X", 110.59),
                lcd_height=self.parameter_value("LCD_Y", 62.208),
                rgb_mode=self.source_rgb_mode_enabled(),
                prefix=prefix,
                preserve_rgb_subpixels_for_single_source=True,
                subpix_x=self.parameter_value("subpix_x", 0.0192),
                subpix_y=self.parameter_value("subpix_y", 0.0576),
            )
            channel_key_by_name = {"Red": "red", "Green": "green", "Blue": "blue"}
            for result in results:
                field = self.sim_fields.get(f"source_spatial_grid_file_{channel_key_by_name[result.channel]}")
                if hasattr(field, "value"):
                    field.value = str(result.path)
            if not self.source_rgb_mode_enabled():
                for channel in ("green", "blue"):
                    field = self.sim_fields.get(f"source_spatial_grid_file_{channel}")
                    if hasattr(field, "value"):
                        field.value = ""
            self.set_status(
                "已从图片生成 LightTools 空间网格: "
                + ", ".join(f"{item.channel}={item.columns}x{item.rows}" for item in results)
            )
            self.safe_update()

        self.run_task("正在从图片生成 LightTools 空间网格 txt...", work)

    def generate_fusion_grid_files(self, mode: str) -> None:
        def work() -> None:
            subpixel_width = max(1, int(round(self.parameter_value("resolution_x", 5760))))
            pixel_width = max(1, int(round(subpixel_width / 3.0)))
            pixel_height = max(1, int(round(self.parameter_value("resolution_y", 1080))))
            period = self.parameter_value("numberofpixel", self.parameter_value("numberofsubpixel", 8.0))
            angle = float(self.sim_fields["source_fusion_angle"].value or 0.0)
            output_dir = Path(__file__).resolve().parent.parent / "generated_stereo_fusion"
            prefix = self.source_name_prefix() or "fusion"
            fusion = generate_stereo_fusion_image(
                mode=mode,
                width=pixel_width,
                height=pixel_height,
                period=period,
                angle_deg=angle,
                output_dir=output_dir,
                prefix=prefix,
            )
            self.sim_fields["source_image_file"].value = str(fusion.image_path)
            results = convert_image_to_lighttools_mesh_files(
                fusion.image_path,
                output_dir,
                lcd_width=self.parameter_value("LCD_X", 110.59),
                lcd_height=self.parameter_value("LCD_Y", 62.208),
                rgb_mode=self.source_rgb_mode_enabled(),
                prefix=fusion.image_path.stem,
                preserve_rgb_subpixels_for_single_source=True,
                subpix_x=self.parameter_value("subpix_x", 0.0192),
                subpix_y=self.parameter_value("subpix_y", 0.0576),
            )
            channel_key_by_name = {"Red": "red", "Green": "green", "Blue": "blue"}
            for result in results:
                field = self.sim_fields.get(f"source_spatial_grid_file_{channel_key_by_name[result.channel]}")
                if hasattr(field, "value"):
                    field.value = str(result.path)
            if not self.source_rgb_mode_enabled():
                for channel in ("green", "blue"):
                    field = self.sim_fields.get(f"source_spatial_grid_file_{channel}")
                    if hasattr(field, "value"):
                        field.value = ""
            self.set_status(
                f"已生成融合图和网格: {fusion.image_path.name}; "
                + ", ".join(f"{item.channel}={item.columns}x{item.rows}" for item in results)
            )
            self.safe_update()

        self.run_task("正在生成融合图并转换 LightTools 空间网格 txt...", work)

    def create_eyebox_receivers(self, _event=None) -> None:
        def work() -> None:
            if not self.ensure_connected_for_parameters():
                return
            width = float(self.sim_fields["receiver_width"].value or 300.0)
            height = float(self.sim_fields["receiver_height"].value or 300.0)
            thickness = float(self.sim_fields["receiver_thickness"].value or 0.01)
            coord = str(self.sim_fields["receiver_coord_system"].value or "eyebox").strip()
            receiver_name, coord_name = self.controller.create_eyebox_receiver_from_coordinate(
                coord,
                width,
                height,
                thickness,
            )
            self.set_status(f"已建立眼盒DummyPlane接收器: {receiver_name}; 坐标系={coord_name}")

        self.run_task("正在建立眼盒DummyPlane接收器...", work)

    def read_simulation_params(self) -> NSRayGridParams:
        grid_spec = self.lcd_pixel_grid_spec()
        reserved_y = float(self.sim_fields["reserved_y"].value or 0.0)
        placements = grid_spec.default_ns_grid_placements(0.0, reserved_y)
        return NSRayGridParams(
            grid_zones=int(float(self.sim_fields["grid_zones"].value or 51)),
            grid_lines=int(float(self.sim_fields["grid_lines"].value or 101)),
            subtended_angle=float(self.sim_fields["subtended_angle"].value or 30.0),
            placements=placements,
        )

    def create_simulation_ns_grids(self, _event=None) -> None:
        def work() -> None:
            if not self.ensure_connected_for_parameters():
                return
            names = self.controller.create_ns_ray_grids(self.read_simulation_params())
            self.set_status(f"已建立 {len(names)} 组 NS Ray Grid: {', '.join(names[:4])}")

        self.run_task("正在建立 NS Ray Grid...", work)

    def measure_first_ns_grid_x(self, _event=None) -> None:
        def work() -> None:
            if not self.ensure_connected_for_parameters():
                return
            result = self.controller.measure_equivalent_point_source_period_x("Eyebox_DummyPlane_Receiver")
            spacing = result.get("beam_spacing")
            spacing_text = "N/A" if spacing is None else f"{float(spacing):.6g} mm"
            self.set_status(f"等效点光源测量: 相邻两束光X间距={spacing_text}")

        self.run_task("正在测量相邻两束光的X间距...", work)

    def register_optical_path_model(self, _event=None) -> None:
        def work() -> None:
            file_path = str(self.sim_fields["optical_model_file"].value or "").strip()
            role = str(self.sim_fields["optical_model_role"].value or "auto").strip().lower()
            if not file_path:
                self.notify("请先选择 CATPart/STP 光路模型文件")
                return
            if not self.ensure_connected_for_parameters():
                return
            imported, modified = self.controller.import_optical_model_file(file_path, role)
            self.set_status(f"已导入光路模型: {Path(file_path).name}; 对象数={len(imported)}; 已设置区域={modified}")

        self.run_task("正在导入光路模型...", work)

    def apply_optical_model_role(self, _event=None) -> None:
        def work() -> None:
            role = str(self.sim_fields["optical_model_role"].value or "auto").strip().lower()
            if not self.ensure_connected_for_parameters():
                return
            solids = sorted(self.controller.imported_solid_names())
            modified = self.controller.apply_named_or_role_optical_properties_to_solids(solids, role)
            double_sided = self.controller.configure_double_sided_ray_tracing(solids)
            self.set_status(f"已设置现有光路模型属性: 区域={modified}; 双面追迹={double_sided}")

        self.run_task("正在设置现有光路模型属性...", work)

    def apply_db_set(self, _event=None) -> None:
        def work() -> None:
            if not self.ensure_connected_for_parameters():
                return
            key = str(self.db_key.value or "").strip()
            field = str(self.db_field.value or "").strip()
            value = str(self.db_value.value or "").strip()
            if not key or not field:
                self.notify("Key 和字段不能为空")
                return
            from .defaults import parse_value

            self.controller.db_set(key, field, parse_value(value))
            self.controller.repaint()
            self.set_status("DbSet 已执行")

        self.run_task("正在执行 DbSet...", work)

    def sync_pickups_to_source(self, _event=None) -> None:
        def work() -> None:
            if not self.controller.connected:
                self.controller.attach_to_open_lighttools()
            numeric_count, expression_count, pickup_count = self.controller.sync_control_templates_to_source()
            self.set_status(f"已同步参数控制: 数字={numeric_count}, 表达式={expression_count}, 拾取={pickup_count}")

        self.run_task("正在同步参数控制...", work)

    def pick_file(self, target_key: str) -> None:
        self.pending_file_target = target_key
        if target_key == "optical_model_file":
            allowed = ["CATPart", "stp", "step"]
        elif target_key == "source_image_file":
            allowed = ["png", "jpg", "jpeg", "bmp", "tif", "tiff"]
        else:
            allowed = ["txt", "dat", "csv"]
        path = self.pick_file_with_tk_dialog(target_key, allowed)
        if path:
            self.set_picked_file_path(path)

    @staticmethod
    def pick_file_with_tk_dialog(target_key: str, allowed_extensions: list[str]) -> str:
        import tkinter as tk
        from tkinter import filedialog

        patterns = [f"*.{extension}" for extension in allowed_extensions]
        if target_key == "source_image_file":
            title = "选择用于生成空间网格的图片"
            filetypes = [("Image files", " ".join(patterns)), ("All files", "*.*")]
        elif target_key == "optical_model_file":
            title = "选择 CATPart/STP 模型文件"
            filetypes = [("Model files", " ".join(patterns)), ("All files", "*.*")]
        else:
            title = "选择 LightTools 空间网格文件"
            filetypes = [("Grid files", " ".join(patterns)), ("All files", "*.*")]

        root = tk.Tk()
        root.withdraw()
        root.update_idletasks()
        try:
            root.attributes("-topmost", True)
            path = filedialog.askopenfilename(parent=root, title=title, filetypes=filetypes)
        finally:
            root.destroy()
        return str(path or "")

    def on_file_picked(self, event: "ft.FilePickerResultEvent") -> None:
        if not self.pending_file_target or not event.files:
            return
        self.set_picked_file_path(event.files[0].path)

    def set_picked_file_path(self, path: str) -> None:
        if not self.pending_file_target:
            return
        field = self.sim_fields.get(self.pending_file_target)
        if hasattr(field, "value"):
            field.value = path
            self.log(f"已选择文件: {path}")
            self.safe_update()
        self.pending_file_target = None

    def clear_log(self, _event=None) -> None:
        self.log_lines.clear()
        self.log_view.value = ""
        self.log("日志已清空")
        self.safe_update()
