# -*- coding: utf-8 -*-
from __future__ import annotations

import math
import os
import re
import sys
from pathlib import Path

from .controller import LightToolsLCDGrating
from .defaults import auto_stack_layers, evaluate_parameter_expression, expression_template_by_name, grating_bottom_z, numeric_template_by_name, parse_value, pickup_expression_for
from .interop import System, clr
from .models import GratingParams, LCDPixelGridSpec, LayerParams, NSRayGridParams, RectangularSourceParams
from .templates import DEFAULT_EXPRESSION_TEMPLATES, DEFAULT_GRATING_MATERIAL, DEFAULT_LAYERS, DEFAULT_NUMERIC_PARAMETER_TEMPLATES, RGB_SOURCE_TEMPLATES

def create_winforms_app(lt_exe: str):
    clr.AddReference("System.Drawing")
    clr.AddReference("System.Windows.Forms")
    from System.Drawing import Color, Font, FontStyle, Pens, Point, Size, SolidBrush
    from System.Windows.Forms import (
        Application,
        Button,
        CheckBox,
        ComboBox,
        AnchorStyles,
        BorderStyle,
        ComboBoxStyle,
        DockStyle,
        FixedPanel,
        Form,
        FormStartPosition,
        GroupBox,
        Label,
        MessageBox,
        OpenFileDialog,
        Panel,
        ScrollBars,
        SplitContainer,
        TabControl,
        TabPage,
        TextBox,
        Timer,
        ToolTip,
    )

    def make_control(control_class, **properties):
        control = control_class()
        for name, value in properties.items():
            setattr(control, name, value)
        return control

    ButtonClass = Button
    CheckBoxClass = CheckBox
    ComboBoxClass = ComboBox
    GroupBoxClass = GroupBox
    LabelClass = Label
    PanelClass = Panel
    SplitContainerClass = SplitContainer
    TabControlClass = TabControl
    TabPageClass = TabPage
    TextBoxClass = TextBox

    Button = lambda **properties: make_control(ButtonClass, **properties)
    CheckBox = lambda **properties: make_control(CheckBoxClass, **properties)
    ComboBox = lambda **properties: make_control(ComboBoxClass, **properties)
    GroupBox = lambda **properties: make_control(GroupBoxClass, **properties)
    Label = lambda **properties: make_control(LabelClass, **properties)
    Panel = lambda **properties: make_control(PanelClass, **properties)
    SplitContainer = lambda **properties: make_control(SplitContainerClass, **properties)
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
            self.syncing_panel_from_lighttools = False
            self.original_stdout = sys.stdout
            self.original_stderr = sys.stderr
            self.timer = Timer()
            self.tooltip = ToolTip()
            self.timer.Interval = 1200
            self.timer.Tick += self.apply_pending
            self._build_ui()
            self.install_log_redirect()
            self.FormClosed += self.restore_logging
            self.reset_defaults(None, None)
            self.log("实时日志窗口已启动")

        def _build_ui(self) -> None:
            self.StartPosition = FormStartPosition.CenterScreen
            self.Font = Font("Microsoft YaHei UI", 9.0)

            toolbar = Panel(Location=Point(0, 0), Size=Size(self.ClientSize.Width, 78))
            toolbar.Anchor = AnchorStyles.Left | AnchorStyles.Top | AnchorStyles.Right
            self.toolbar = toolbar
            self.Controls.Add(toolbar)

            self.build_button = Button(Text="新建档案并创建LCD光栅模型", Location=Point(12, 10), Size=Size(190, 30))
            self.build_button.Click += self.rebuild_model
            toolbar.Controls.Add(self.build_button)

            self.apply_button = Button(Text="应用参数", Location=Point(210, 10), Size=Size(78, 30))
            self.apply_button.Click += self.apply_panel_parameters
            toolbar.Controls.Add(self.apply_button)

            self.reset_button = Button(Text="恢复默认", Location=Point(296, 10), Size=Size(76, 30))
            self.reset_button.Click += self.reset_defaults
            toolbar.Controls.Add(self.reset_button)

            self.realtime_box = CheckBox(Text="实时应用", Checked=False, Location=Point(380, 14), Size=Size(78, 24))
            toolbar.Controls.Add(self.realtime_box)

            toolbar.Controls.Add(Label(Text="档案", Location=Point(466, 15), Size=Size(38, 22)))
            self.document_id_box = ComboBox(Location=Point(508, 12), Size=Size(170, 24))
            self.document_id_box.DropDownStyle = ComboBoxStyle.DropDownList
            self.document_id_box.DropDownWidth = 420
            toolbar.Controls.Add(self.document_id_box)

            self.connect_existing_button = Button(Text="连接现有档案", Location=Point(686, 10), Size=Size(108, 30))
            self.connect_existing_button.Click += self.connect_existing_document
            toolbar.Controls.Add(self.connect_existing_button)

            self.detect_sessions_button = Button(Text="识别档案", Location=Point(802, 10), Size=Size(90, 30))
            self.detect_sessions_button.Click += self.detect_open_documents
            toolbar.Controls.Add(self.detect_sessions_button)

            self.status_label = Label(Text="Not connected to LightTools", Location=Point(14, 48), Size=Size(990, 22))
            self.status_label.Anchor = AnchorStyles.Left | AnchorStyles.Top
            toolbar.Controls.Add(self.status_label)

            self.tabs = TabControl(Location=Point(0, 78), Size=Size(self.ClientSize.Width, max(1, self.ClientSize.Height - 78)))
            self.tabs.Anchor = AnchorStyles.Left | AnchorStyles.Top | AnchorStyles.Right | AnchorStyles.Bottom
            self.Controls.Add(self.tabs)
            parameter_tab = TabPage(Text="参数控制建模")
            simulation_tab = TabPage(Text="光栅分析模块")
            db_tab = TabPage(Text="高级DbSet")
            log_tab = TabPage(Text="实时日志")
            self.tabs.TabPages.Add(parameter_tab)
            self.tabs.TabPages.Add(simulation_tab)
            self.tabs.TabPages.Add(db_tab)
            self.tabs.TabPages.Add(log_tab)
            self.Resize += self.resize_main_layout

            parameter_tab.AutoScroll = False
            simulation_tab.AutoScroll = True
            db_tab.AutoScroll = True

            self._add_parameter_controls(parameter_tab)
            self._add_simulation_controls(simulation_tab)
            self._add_db_controls(db_tab)
            self._add_log_window(log_tab)

        def resize_main_layout(self, _sender=None, _event=None) -> None:
            if hasattr(self, "toolbar"):
                self.toolbar.Size = Size(max(1, self.ClientSize.Width), 78)
            if hasattr(self, "tabs"):
                self.tabs.Location = Point(0, 78)
                self.tabs.Size = Size(max(1, self.ClientSize.Width), max(1, self.ClientSize.Height - 78))
            if hasattr(self, "parameter_action_panel") and hasattr(self, "tabs"):
                selected_tab = self.tabs.TabPages[0]
                action_height = 52
                self.parameter_action_panel.Location = Point(0, 0)
                self.parameter_action_panel.Size = Size(max(1, selected_tab.ClientSize.Width), action_height)
                if hasattr(self, "parameter_split"):
                    self.parameter_split.Location = Point(0, action_height)
                    self.parameter_split.Size = Size(max(1, selected_tab.ClientSize.Width), max(1, selected_tab.ClientSize.Height - action_height))
            if hasattr(self, "parameter_split"):
                width = self.parameter_split.Width
                if width > 760:
                    right_width = min(460, max(360, width // 3))
                    splitter = max(560, width - right_width)
                    splitter = min(splitter, width - 330)
                    if splitter > 0:
                        self.parameter_split.SplitterDistance = splitter
            if hasattr(self, "grating_visual_parent"):
                self.resize_grating_visualization(self.grating_visual_parent, None)

        def _add_log_window(self, parent) -> None:
            clear_panel = Panel(Dock=DockStyle.Bottom, Height=42)
            parent.Controls.Add(clear_panel)
            clear_button = Button(Text="清空日志", Location=Point(12, 7), Size=Size(90, 28))
            clear_button.Click += self.clear_log
            clear_panel.Controls.Add(clear_button)

            self.log_box = TextBox(
                Dock=DockStyle.Fill,
                Multiline=True,
                ReadOnly=True,
                ScrollBars=ScrollBars.Vertical,
                WordWrap=False,
            )
            parent.Controls.Add(self.log_box)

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
                ("LCD\u89c4\u683c", ["LCD_X", "LCD_Y", "subpix_x", "subpix_y"], []),
                ("\u5404\u5c42\u539a\u5ea6", ["H_CF", "H_POL", "H_OCA", "H_basal", "H_grating"], []),
                ("R_\u67f1\u955c\u5149\u6805\u534a\u5f84", ["R"], []),
                ("xtrans_x\u5411\u504f\u79fb", ["xtrans"], []),
                ("\u65cb\u8f6c\u89d2\u5ea6", ["THETA"], []),
            ]

        def _add_parameter_controls(self, parent) -> None:
            self.parameter_boxes = {}
            self.expression_boxes = {}
            self.display_boxes = {}

            action_panel = Panel(Location=Point(0, 0), Size=Size(parent.ClientSize.Width, 52))
            action_panel.Anchor = AnchorStyles.Left | AnchorStyles.Top | AnchorStyles.Right
            parent.Controls.Add(action_panel)
            self.parameter_action_panel = action_panel

            self.parameter_apply_button = Button(Text="应用参数到LightTools", Location=Point(14, 10), Size=Size(150, 30))
            self.parameter_apply_button.Click += self.apply_panel_parameters
            action_panel.Controls.Add(self.parameter_apply_button)

            split = SplitContainer(Location=Point(0, 52), Size=Size(parent.ClientSize.Width, max(1, parent.ClientSize.Height - 52)))
            split.Anchor = AnchorStyles.Left | AnchorStyles.Top | AnchorStyles.Right | AnchorStyles.Bottom
            split.SplitterDistance = 610
            split.FixedPanel = FixedPanel.Panel2
            parent.Controls.Add(split)
            self.parameter_split = split
            split.SizeChanged += self.resize_main_layout
            action_panel.BringToFront()

            input_panel = Panel(Dock=DockStyle.Fill, AutoScroll=True)
            input_panel.AutoScrollMinSize = Size(0, 980)
            split.Panel1.Controls.Add(input_panel)
            self.parameter_input_panel = input_panel

            visual_panel = Panel(Dock=DockStyle.Fill, AutoScroll=True)
            split.Panel2.Controls.Add(visual_panel)

            layout = [
                (14, 12, 550, 176),
                (14, 200, 550, 236),
                (14, 448, 550, 204),
                (14, 664, 550, 92),
                (14, 768, 550, 92),
                (14, 872, 550, 92),
            ]
            for index, (title, numeric_names, expression_names) in enumerate(self._parameter_group_definitions()):
                left, top, width, height = layout[index]
                group = GroupBox(Text=title, Location=Point(left, top), Size=Size(width, height))
                group.Anchor = AnchorStyles.Left | AnchorStyles.Top
                input_panel.Controls.Add(group)
                row = 24
                available_numeric = {template.name for template in DEFAULT_NUMERIC_PARAMETER_TEMPLATES}
                available_expressions = {template.name for template in DEFAULT_EXPRESSION_TEMPLATES}
                for name in numeric_names:
                    if name not in available_numeric:
                        continue
                    template = numeric_template_by_name(name)
                    label_text = name if not template.description else f"{name}  {template.description}"
                    label = Label(Text=label_text, Location=Point(16, row + 3), Size=Size(width - 155, 22))
                    label.Anchor = AnchorStyles.Left | AnchorStyles.Top
                    group.Controls.Add(label)
                    box = TextBox(Text=f"{template.value:.12g}", Location=Point(width - 122, row), Size=Size(92, 24))
                    box.Anchor = AnchorStyles.Top | AnchorStyles.Left
                    box.TextChanged += self.schedule_parameter_apply
                    group.Controls.Add(box)
                    self.parameter_boxes[name] = box
                    row += 32
                if title.startswith("Pitch") or title.startswith("LCD"):
                    display_formulas = {}
                    if title.startswith("Pitch"):
                        display_formulas.update({
                            "lenthofpixel": "lenthofpixel = numberofsubpixel*subpix_x",
                            "pitch": "pitch = lenthofpixel*sc",
                        })
                    if title.startswith("LCD"):
                        display_formulas.update({
                            "resolution_x": "resolution_x = LCD_X/subpix_x",
                            "resolution_y": "resolution_y = LCD_Y/subpix_y",
                        })
                    for display_name, formula_text in display_formulas.items():
                        label = Label(Text=formula_text, Location=Point(16, row + 3), Size=Size(width - 155, 22))
                        label.Anchor = AnchorStyles.Left | AnchorStyles.Top
                        group.Controls.Add(label)
                        display_box = TextBox(Text="", Location=Point(width - 122, row), Size=Size(92, 24))
                        display_box.Anchor = AnchorStyles.Top | AnchorStyles.Left
                        display_box.ReadOnly = True
                        group.Controls.Add(display_box)
                        self.display_boxes[display_name] = display_box
                        row += 32
                for name in expression_names:
                    if name not in available_expressions:
                        continue
                    template = expression_template_by_name(name)
                    label_text = name if not template.description else f"{name}  {template.description}"
                    group.Controls.Add(Label(Text=label_text, Location=Point(16, row + 3), Size=Size(180, 22)))
                    box = TextBox(Text=template.expression, Location=Point(205, row), Size=Size(width - 235, 24))
                    box.Anchor = AnchorStyles.Left | AnchorStyles.Top
                    box.TextChanged += self.schedule_parameter_apply
                    group.Controls.Add(box)
                    self.expression_boxes[name] = box
                    row += 32


            self._add_grating_visualization(visual_panel)

        def _add_grating_visualization(self, parent) -> None:
            self.grating_visual_parent = parent
            title = Label(Text="LCD/光栅结构预览", Location=Point(14, 14), Size=Size(360, 26))
            title.Font = Font(self.Font, FontStyle.Bold)
            title.Anchor = AnchorStyles.Left | AnchorStyles.Top | AnchorStyles.Right
            parent.Controls.Add(title)
            self.grating_visual_title = title

            self.grating_preview_panel = Panel(Location=Point(14, 46), Size=Size(370, 260))
            self.grating_preview_panel.Anchor = AnchorStyles.Left | AnchorStyles.Top | AnchorStyles.Right
            self.grating_preview_panel.BorderStyle = BorderStyle.FixedSingle
            self.grating_preview_panel.BackColor = Color.White
            self.grating_preview_panel.Paint += self.paint_grating_preview
            self.grating_preview_panel.Resize += self.invalidate_grating_preview
            parent.Controls.Add(self.grating_preview_panel)

            self.grating_summary_box = TextBox(
                Location=Point(14, 320),
                Size=Size(370, 250),
                Multiline=True,
                ReadOnly=True,
                ScrollBars=ScrollBars.Vertical,
                WordWrap=False,
            )
            self.grating_summary_box.Anchor = AnchorStyles.Left | AnchorStyles.Top | AnchorStyles.Bottom
            parent.Controls.Add(self.grating_summary_box)
            parent.Resize += self.resize_grating_visualization
            self.resize_grating_visualization(parent, None)

        def resize_grating_visualization(self, sender, _event) -> None:
            width = max(300, sender.ClientSize.Width - 28)
            height = max(560, sender.ClientSize.Height - 20)
            if hasattr(self, "grating_visual_title"):
                self.grating_visual_title.Size = Size(width, 26)
            if hasattr(self, "grating_preview_panel"):
                preview_height = max(220, min(330, height // 2))
                self.grating_preview_panel.Size = Size(width, preview_height)
            if hasattr(self, "grating_summary_box"):
                summary_top = self.grating_preview_panel.Bottom + 14
                self.grating_summary_box.Location = Point(14, summary_top)
                self.grating_summary_box.Size = Size(width, max(180, height - summary_top - 6))
            self.invalidate_grating_preview()

        def invalidate_grating_preview(self, _sender=None, _event=None) -> None:
            if hasattr(self, "grating_preview_panel"):
                self.grating_preview_panel.Invalidate()

        def grating_visual_rows(self) -> list[tuple[str, float, float, Color]]:
            try:
                layers = self.read_layers_from_ui()
                colors = [
                    Color.FromArgb(108, 166, 255),
                    Color.FromArgb(118, 210, 150),
                    Color.FromArgb(255, 205, 102),
                    Color.FromArgb(190, 160, 230),
                ]
                rows = [(layer.label, layer.z, layer.thickness, colors[index]) for index, layer in enumerate(layers)]
                rows.append(("Grating texture", grating_bottom_z(layers), self.parameter_value("H_grating", 0.001), Color.FromArgb(255, 135, 110)))
                return rows
            except Exception:
                return []

        def paint_grating_preview(self, sender, event) -> None:
            rows = self.grating_visual_rows()
            g = event.Graphics
            g.Clear(Color.White)
            width = max(1, sender.ClientSize.Width)
            height = max(1, sender.ClientSize.Height)
            if not rows:
                g.DrawString("参数未完整，无法生成预览", self.Font, SolidBrush(Color.DimGray), 14, 14)
                return

            margin_left = 18
            margin_top = 18
            stack_width = max(80, width - 190)
            stack_height = max(100, height - 44)
            total = sum(max(0.0005, item[2]) for item in rows)
            y_bottom = margin_top + stack_height
            min_px = 12
            used = 0
            rects = []
            for name, z, thickness, color in rows:
                h = max(min_px, int(stack_height * max(0.0005, thickness) / total))
                used += h
                rects.append([name, z, thickness, color, h])
            if used > stack_height:
                scale = stack_height / float(used)
                for item in rects:
                    item[4] = max(6, int(item[4] * scale))

            y = y_bottom
            for name, z, thickness, color, h in rects:
                y -= h
                brush = SolidBrush(color)
                g.FillRectangle(brush, margin_left, y, stack_width, h)
                g.DrawRectangle(Pens.DimGray, margin_left, y, stack_width, h)
                g.DrawString(f"{name}  H={thickness:.6g}", self.Font, SolidBrush(Color.Black), margin_left + 8, y + max(1, h // 2 - 8))
                g.DrawString(f"Z={z:.6g}", self.Font, SolidBrush(Color.DimGray), margin_left + stack_width + 10, y + max(1, h // 2 - 8))

            lcd_x = self.parameter_value("LCD_X", 110.59)
            lcd_y = self.parameter_value("LCD_Y", 62.208)
            theta = self.parameter_value("THETA", 0.0)
            pitch = self.computed_pitch()
            g.DrawString(f"AA: {lcd_x:.4g} x {lcd_y:.4g} mm", self.Font, SolidBrush(Color.Black), margin_left, 2)
            g.DrawString(f"Pitch: {pitch:.6g} mm   Theta/Gamma: {theta:.6g} deg", self.Font, SolidBrush(Color.Black), margin_left, height - 20)

        def grating_visual_summary(self) -> str:
            lines = []
            try:
                layers = self.read_layers_from_ui()
                lcd_x = self.parameter_value("LCD_X", 110.59)
                lcd_y = self.parameter_value("LCD_Y", 62.208)
                lines.append("LCD AA\u533a")
                lines.append(f"  \u957f x \u5bbd: {lcd_x:.6g} x {lcd_y:.6g} mm")
                lines.append(f"  分辨率: {self.parameter_value('resolution_x', 5760) / 3.0:.0f} x {self.parameter_value('resolution_y', 1080):.0f} (大像素)")
                lines.append(f"  子像素数量: {self.parameter_value('resolution_x', 5760):.0f} x {self.parameter_value('resolution_y', 1080):.0f}")
                lines.append(f"  子像素: {self.parameter_value('subpix_x', 0.0192):.6g} x {self.parameter_value('subpix_y', 0.0576):.6g} mm")
                lines.append("")
                lines.append("周期与纹理")
                lines.append(f"  numberofsubpixel: {self.parameter_value('numberofsubpixel', 8):.6g}")
                lines.append(f"  sc: {self.parameter_value('sc', 1.0):.6g}")
                lines.append(f"  lenthofpixel: {self.computed_lenthofpixel():.9g} mm")
                lines.append(f"  pitch: {self.computed_pitch():.9g} mm")
                lines.append(f"  R: {self.parameter_value('R', 0.37):.6g} mm")
                lines.append(f"  xtrans: {self.parameter_value('xtrans', 0.11):.6g} mm")
                lines.append(f"  Theta/Gamma: {self.parameter_value('THETA', 0):.6g} deg")
                lines.append("")
                lines.append("贴合层叠结构")
                for layer in layers:
                    lines.append(f"  {layer.entity_name}: Z={layer.z:.9g}, H={layer.thickness:.9g}, W={layer.width:.6g}, Ht={layer.height:.6g}")
                pitch = max(self.computed_pitch(), 1e-9)
                grating_z = grating_bottom_z(layers)
                grating_height = self.parameter_value("H_grating", 0.001)
                grating_width = max(layer.width for layer in layers)
                grating_count = max(1, math.ceil(grating_width / pitch))
                lines.append(f"  LCD_05_Grating: Z={grating_z:.9g}, H={grating_height:.9g}, count\u2248{grating_count}")
                lines.append("")
                lines.append(f"总厚度: {grating_z + grating_height:.9g} mm")
            except Exception as exc:
                lines.append(f"预览暂不可用: {exc}")
            return "\r\n".join(lines)

        def update_grating_visualization(self) -> None:
            if hasattr(self, "grating_summary_box"):
                self.grating_summary_box.Text = self.grating_visual_summary()
            self.invalidate_grating_preview()

        def _add_simulation_controls(self, parent) -> None:
            self.simulation_boxes = {}
            parent.AutoScrollMinSize = Size(0, 720)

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

            measure_button = Button(
                Text="\u6d4b\u91cf\u7b2c1\u7ec4X\u4f4d\u7f6e",
                Location=Point(185, 168),
                Size=Size(170, 32),
            )
            measure_button.Click += self.measure_first_ns_grid_x
            action_group.Controls.Add(measure_button)

            source_group = GroupBox(
                Text="RGB AA tile surface sources",
                Location=Point(14, 260),
                Size=Size(430, 292),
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

            apply_grid_button = Button(Text="Apply grid(s)", Location=Point(260, 244), Size=Size(140, 26))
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
                Location=Point(14, 562),
                Size=Size(950, 118),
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
            role_box = TextBox(Text="auto", Location=Point(105, 67), Size=Size(110, 24))
            model_group.Controls.Add(role_box)
            self.simulation_boxes["optical_model_role"] = role_box
            model_group.Controls.Add(Label(Text="auto=name match; unmatched -> Transmitting", Location=Point(230, 70), Size=Size(300, 22)))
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

        def sync_panel_parameters_from_lighttools(self) -> None:
            self.syncing_panel_from_lighttools = True
            self.timer.Stop()
            self.pending_apply = None
            try:
                numeric_values = self.controller.read_numeric_parameter_values(tuple(self.parameter_boxes))
                expression_names = set(self.expression_boxes) | {"lenthofpixel", "pitch"}
                expression_values = self.controller.read_expression_parameter_values(expression_names)

                for name, value in numeric_values.items():
                    box = self.parameter_boxes.get(name)
                    if box is not None:
                        box.Text = f"{value:.12g}"
                for name, expression in expression_values.items():
                    box = self.expression_boxes.get(name)
                    if box is not None:
                        box.Text = expression

                self.update_display_values()
                if numeric_values or expression_values:
                    self.remember_applied_parameter_values(
                        self.read_numeric_parameters_from_ui(),
                        self.read_expression_parameters_from_ui(),
                    )
                message = (
                    f"\u5df2\u4ece\u5f53\u524d LightTools \u6863\u6848\u540c\u6b65 GUI \u53c2\u6570: "
                    f"\u6570\u5b57\u53c2\u6570 {len(numeric_values)}, "
                    f"\u8868\u8fbe\u5f0f {len(expression_values)}"
                )
                if not numeric_values and not expression_values:
                    message += "; \u672a\u8bfb\u5230\u53c2\u6570\u63a7\u5236\u9879, \u672a\u6539\u5199 GUI \u5e94\u7528\u57fa\u51c6"
                self.status_label.Text = message
                self.log(message)
            finally:
                self.pending_apply = None
                self.timer.Stop()
                self.syncing_panel_from_lighttools = False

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
            if self.syncing_panel_from_lighttools:
                return
            self.update_display_values()
            if not self.realtime_box.Checked or not self.controller.has_model:
                return
            self.pending_apply = ("parameters", None)
            self.timer.Stop()
            self.timer.Start()

        def apply_pending(self, _sender, _event) -> None:
            self.timer.Stop()
            if self.pending_apply is None:
                return
            self.pending_apply = None
            self.apply_panel_parameters(None, None, show_error=False)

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
            text = str(self.document_id_box.Text or "").strip()
            match = re.match(r"^(\d+)", text)
            return match.group(1) if match else ""

        def set_document_id_selection(self, pid: int | str, title: str = "") -> None:
            option = self.document_option_text(int(str(pid).strip()), title)
            for index in range(self.document_id_box.Items.Count):
                item = str(self.document_id_box.Items[index])
                if item == option or item.startswith(f"{int(str(pid).strip())} ") or item == str(pid).strip():
                    self.document_id_box.SelectedIndex = index
                    self.tooltip.SetToolTip(self.document_id_box, item)
                    return
            self.document_id_box.Items.Add(option)
            self.document_id_box.SelectedIndex = self.document_id_box.Items.Count - 1
            self.tooltip.SetToolTip(self.document_id_box, option)

        def populate_document_id_options(self, sessions: list[tuple[int, str]], preferred_pid: int | None = None) -> None:
            self.document_id_box.Items.Clear()
            options = [self.document_option_text(pid, title) for pid, title in sessions]
            for option in options:
                self.document_id_box.Items.Add(option)
            if not sessions:
                self.tooltip.SetToolTip(self.document_id_box, "No open LightTools sessions")
                return
            selected_index = 0
            if preferred_pid is not None:
                for index, (pid, _title) in enumerate(sessions):
                    if int(pid) == int(preferred_pid):
                        selected_index = index
                        break
            self.document_id_box.SelectedIndex = selected_index
            tooltip_text = "\n".join(options)
            self.tooltip.SetToolTip(self.document_id_box, tooltip_text)

        def detect_open_documents(self, _sender, _event) -> None:
            self.log("Detecting open LightTools document IDs...")
            sessions = LightToolsLCDGrating.open_lighttools_sessions()
            self.populate_document_id_options(sessions, self.controller.session_id)
            if not sessions:
                self.status_label.Text = "No open LightTools document was detected"
                MessageBox.Show("No open LightTools sessions were found.", "LightTools document ID")
                return
            if len(sessions) == 1:
                pid, title = sessions[0]
                self.status_label.Text = f"Detected one LightTools document: {pid} {title}"
                self.log(f"Detected one LightTools document: {pid} {title}")
                return
            self.status_label.Text = f"Detected {len(sessions)} LightTools documents; choose one from the list"
            self.log(self.status_label.Text)
            try:
                self.document_id_box.DroppedDown = True
            except Exception:
                pass

        def connect_existing_document(self, _sender, _event) -> bool:
            try:
                document_id = self.selected_document_id()
                target_id = document_id or "auto"
                self.log(f"Connecting to LightTools document ID: {target_id}")
                self.controller.attach_to_existing_document_id(document_id)
                if self.controller.session_id is not None:
                    self.set_document_id_selection(self.controller.session_id, self.controller.session_title)
                self.status_label.Text = self.controller.connected_session_label()
                self.log(self.controller.connected_session_label())
                self.sync_panel_parameters_from_lighttools()
                return True
            except Exception as exc:
                self.status_label.Text = "Failed to connect existing document"
                MessageBox.Show(str(exc), "Failed to connect existing document")
                return False

        def ensure_connected_for_parameters(self, show_error: bool = True) -> bool:
            document_id = self.selected_document_id()
            if self.controller.connected:
                if document_id and str(self.controller.session_id) != document_id:
                    self.log(f"Document ID changed; switching to {document_id}...")
                    self.controller.attach_to_existing_document_id(document_id)
                    if self.controller.session_id is not None:
                        self.set_document_id_selection(self.controller.session_id, self.controller.session_title)
                    self.status_label.Text = self.controller.connected_session_label()
                    self.log(self.controller.connected_session_label())
                    self.sync_panel_parameters_from_lighttools()
                return True
            try:
                self.controller.attach_to_existing_document_id(document_id)
                if self.controller.session_id is not None:
                    self.set_document_id_selection(self.controller.session_id, self.controller.session_title)
                self.status_label.Text = self.controller.connected_session_label()
                self.log(self.controller.connected_session_label())
                self.sync_panel_parameters_from_lighttools()
                return True
            except Exception as exc:
                if show_error:
                    MessageBox.Show(
                        f"Detect and choose a LightTools document ID first.\n{exc}",
                        "Not connected",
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
                    self.set_document_id_selection(self.controller.session_id, self.controller.session_title)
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
                if not self.applied_numeric_values and not self.applied_expression_values:
                    self.sync_panel_parameters_from_lighttools()
                self.update_display_values()
                numeric_values = self.read_numeric_parameters_from_ui()
                expression_values = self.read_expression_parameters_from_ui()
                changed_numeric, changed_expressions = self.changed_parameter_values(numeric_values, expression_values)
                if not changed_numeric and not changed_expressions:
                    self.status_label.Text = "\u6ca1\u6709\u53c2\u6570\u53d8\u5316"
                    self.log(self.status_label.Text)
                    return
                self.log(f"\u6b63\u5728\u5e94\u7528\u5df2\u4fee\u6539\u53c2\u6570: {', '.join((list(changed_numeric) + list(changed_expressions))[:8])}")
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
                    self.source_name_for_channel(name): self.source_grid_file_by_channel(name.lower())
                    for name, _wavelength in RGB_SOURCE_TEMPLATES
                    if self.source_grid_file_by_channel(name.lower())
                }
                if not grid_files:
                    MessageBox.Show("Select at least one Red/Green/Blue spatial grid file", "Spatial grid file")
                    return
                self.status_label.Text = "Applying selected RGB channel spatial grid(s)..."
                self.log(
                    "Setting RightSurface spatial distribution = User Defined/Grid; "
                    + "; ".join(f"{name}={Path(path).name}" for name, path in grid_files.items())
                )
                Application.DoEvents()
                applied_names = self.controller.apply_rgb_source_grid_files(grid_files)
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
            role = self.simulation_boxes["optical_model_role"].Text.strip().lower() or "auto"
            if not file_path:
                MessageBox.Show("请先选择 CATPart/STP 光路模型文件", "光路模型")
                return
            if role not in {"auto", "name", "named", "match", "reflect", "absorb", "absorbtion", "absorption"}:
                MessageBox.Show("role must be auto, reflect or absorb", "Optical model")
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
                prop_text = f"; 已设置{modified}个表面zone；未匹配部件默认Transmitting" if modified else "; 未找到可设置的表面zone"
                self.status_label.Text = f"已导入光路模型: {Path(file_path).name}; {object_text}{more_text}{prop_text}"
                self.log(f"已导入光路模型: {file_path}; role={role}; 新增对象: {object_text}{more_text}{prop_text}")
            except Exception as exc:
                self.status_label.Text = "光路模型导入失败"
                self.log(f"光路模型导入失败: {exc}")
                MessageBox.Show(str(exc), "光路模型导入错误")

        def apply_optical_model_role(self, _sender, _event) -> None:
            role = self.simulation_boxes["optical_model_role"].Text.strip().lower() or "auto"
            if role not in {"auto", "name", "named", "match", "reflect", "absorb", "absorbtion", "absorption"}:
                MessageBox.Show("role must be auto, reflect or absorb", "Optical model")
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
                modified = self.controller.apply_named_or_role_optical_properties_to_solids(solids, role)
                double_sided_count = self.controller.configure_double_sided_ray_tracing(solids)
                self.status_label.Text = f"Set existing optical model properties: zones={modified}; unmatched -> Transmitting; double-sided imported objects={double_sided_count}"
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

        def measure_first_ns_grid_x(self, _sender, _event) -> None:
            if not self.ensure_connected_for_parameters(True):
                return
            try:
                self.status_label.Text = "\u6b63\u5728\u7528\u7b49\u6548\u70b9\u5149\u6e90\u6d4b\u91cf\u76f8\u90bb\u4e24\u675f\u5149\u7684X\u95f4\u8ddd..."
                self.log("\u6b63\u5728\u521b\u5efa\u5e76\u4fdd\u7559\u7b49\u6548\u70b9\u5149\u6e90 TMP_NS_EQUIV_POINT\uff0c\u56fa\u5b9aAlpha=0\u00b0\u8ffd\u8ff9\uff0c\u518d\u7528\u76f8\u90bb\u4e24\u675f\u5149\u7684\u4e8c\u7ef4\u8d28\u5fc3X\u8ba1\u7b97\u95f4\u8ddd")
                Application.DoEvents()
                result = self.controller.measure_equivalent_point_source_period_x("Eyebox_DummyPlane_Receiver")
                spacing = result.get("beam_spacing")
                spacing_text = "N/A" if spacing is None else f"{float(spacing):.6g} mm"
                pair = result.get("beam_pair", [])
                pair_text = "N/A"
                if len(pair) == 2:
                    pair_text = f"{float(pair[0]['x']):.6g} mm, {float(pair[1]['x']):.6g} mm"
                x_scale = float(result.get("receiver_x_scale", 1.0))
                x_min = float(result.get("receiver_min_x", 0.0))
                x_max = float(result.get("receiver_max_x", 0.0))
                message = (
                    f"\u7b49\u6548\u70b9\u5149\u6e90\u6d4b\u91cf: NS={result['ns_grid']}, Alpha={float(result['alpha']):.6g} deg, "
                    f"Y\u8986\u76d6={float(result['y_span']):.6g} mm, X\u6269\u5c55={x_scale:g}x({x_min:.6g}..{x_max:.6g} mm), "
                    f"\u76f8\u90bb\u4e24\u675f\u5149X\u95f4\u8ddd={spacing_text}"
                )
                self.status_label.Text = message
                self.log(message)
                self.log(f"\u76f8\u90bb\u4e24\u675f\u5149\u8d28\u5fc3X: {pair_text}")
                self.log("\u5df2\u4fdd\u7559\u7b49\u6548\u70b9\u5149\u6e90 TMP_NS_EQUIV_POINT \u548c\u5f53\u524d\u63a5\u6536\u5668\u7f51\u683c/\u8ffd\u8ff9\u7ed3\u679c\uff0c\u53ef\u5728 LightTools \u4e2d\u68c0\u67e5")
            except Exception as exc:
                self.status_label.Text = "\u7b49\u6548\u70b9\u5149\u6e90\u76f8\u90bb\u5149\u675fX\u95f4\u8ddd\u6d4b\u91cf\u5931\u8d25"
                self.log(f"\u7b49\u6548\u70b9\u5149\u6e90\u76f8\u90bb\u5149\u675fX\u95f4\u8ddd\u6d4b\u91cf\u5931\u8d25: {exc}")
                MessageBox.Show(str(exc), "Equivalent point source measurement error")

        def read_numeric_parameters_from_ui(self) -> dict[str, float]:
            values = {}
            for name, box in self.parameter_boxes.items():
                values[name] = float(box.Text)
            return values

        def read_expression_parameters_from_ui(self) -> dict[str, str]:
            values = {name: box.Text.strip() for name, box in self.expression_boxes.items()}
            values["lenthofpixel"] = "numberofsubpixel*subpix_x"
            values["pitch"] = "lenthofpixel*sc"
            values["resolution_x"] = "LCD_X/subpix_x"
            values["resolution_y"] = "LCD_Y/subpix_y"
            return values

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

        def update_display_values(self) -> None:
            if "lenthofpixel" in self.display_boxes:
                self.display_boxes["lenthofpixel"].Text = f"{self.computed_lenthofpixel():.12g}"
            if "pitch" in self.display_boxes:
                self.display_boxes["pitch"].Text = f"{self.computed_pitch():.12g}"
            if "resolution_x" in self.display_boxes:
                self.display_boxes["resolution_x"].Text = f"{self.computed_resolution_x():.12g}"
            if "resolution_y" in self.display_boxes:
                self.display_boxes["resolution_y"].Text = f"{self.computed_resolution_y():.12g}"
            self.update_grating_visualization()

        def parameter_value(self, name: str, default: float = 0.0) -> float:
            try:
                if name in self.parameter_boxes:
                    return float(self.parameter_boxes[name].Text)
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

        def evaluated_parameter_expression(self, expression: str, fallback: float = 0.0) -> float:
            return evaluate_parameter_expression(expression, self.read_numeric_parameters_from_ui(), fallback)

        def read_layers_from_ui(self) -> list[LayerParams]:
            layers = [self.read_layer_from_ui(key) for key in [item[0] for item in DEFAULT_LAYERS]]
            auto_stack_layers(layers, self.current_grating_height())
            return layers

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
