# -*- coding: utf-8 -*-
"""
LCD grating automation for LightTools.

The model is built around the origin. From bottom to top:
    1. CFClass
    2. Upper POL
    3. OCA
    4. Base
    5. Grating ridges

Run GUI:
    python build_lighttools_model.py

Run once from command line:
    python build_lighttools_model.py --cli
"""

from __future__ import annotations

import argparse
import os
from dataclasses import dataclass, replace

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
    count: int
    length: float
    x: float
    y: float
    z: float
    material: str


@dataclass
class LCDGratingModel:
    layers: list[str]
    grating_ridges: list[str]


DEFAULT_LAYERS = [
    ("cfclass", "CFClass", "LCD_01_CFClass", 20.0, 12.0, 0.50, "PMMA"),
    ("upper_pol", "Upper POL", "LCD_02_Upper_POL", 20.0, 12.0, 0.12, "PMMA"),
    ("oca", "OCA", "LCD_03_OCA", 20.0, 12.0, 0.20, "ACRYLIC_SPECIAL"),
    ("base", "Base", "LCD_04_Base", 20.0, 12.0, 0.70, "NBK7_SCHOTT"),
]


class LightToolsLCDGrating:
    """LightTools wrapper focused on LCD grating model creation and editing."""

    def __init__(self, lt_exe: str = DEFAULT_LT_EXE) -> None:
        self.lt_exe = lt_exe
        self.js = JSNET2()
        self.lt = LTAPIx()
        self.connected = False
        self.has_model = False
        self.current_entities: list[str] = []
        self.current_ridges: list[str] = []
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

    def new_model(self) -> None:
        self.start_lighttools()
        self._check(self.js.NewV3D(), "NewV3D")
        self.has_model = True
        self.current_entities = []
        self.current_ridges = []
        self.current_layers = {}
        self.current_grating = None

    def clear_current_model_entities(self) -> None:
        for name in reversed(self.current_ridges + self.current_entities):
            try:
                self.js.DeleteEntity(name)
            except Exception:
                pass
        self.current_entities = []
        self.current_ridges = []
        self.current_layers = {}
        self.current_grating = None

    def repaint(self) -> None:
        self.js.RepaintV3DViews()

    def delete_entity(self, name: str) -> None:
        try:
            self.js.DeleteEntity(name)
        except Exception:
            pass

    def message(self, text: str) -> None:
        try:
            self.lt.Message(text)
        except Exception:
            print(text)

    def rename_entity(self, old_name: str, new_name: str) -> str:
        try:
            result = self.js.RenameLastEntity(new_name, "Solid")
            if self._status_value(result) == 0:
                renamed = str(self._out_value(result, new_name))
                self.lt.UpdateLTPointer()
                return renamed
        except Exception:
            pass
        result = self.lt.DbSet(old_name, "Name", new_name, 0, 0)
        if self._status_value(result) == 0:
            return new_name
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

    def make_grating_ridge(
        self,
        name: str,
        ridge_width: float,
        ridge_length: float,
        ridge_height: float,
        x: float,
        y: float,
        z: float,
        material: str,
    ) -> str:
        result = self.js.MakeTube(ridge_height, ridge_width, ridge_length, "Rectangular", "")
        self._check(result, f"MakeTube {name}")
        entity_name = str(self._out_value(result, ""))
        self.lt.UpdateLTPointer()
        entity_name = self.rename_entity(entity_name, name)
        if x or y or z:
            self.move_entity(entity_name, x, y, z)
        self.set_entity_material(entity_name, material)
        return entity_name

    def move_entity(self, name: str, dx: float, dy: float, dz: float) -> None:
        self._check(self.js.MoveVector(name, dx, dy, dz), f"MoveVector {name}")

    def ensure_model(self) -> None:
        self.start_lighttools()
        if not self.has_model:
            self.new_model()

    def apply_layer_params(self, params: LayerParams) -> str:
        self.ensure_model()
        self.validate_layers([params])
        old = self.current_layers.get(params.key)
        if old is None:
            name = self.make_rectangular_slab(params)
            self.current_layers[params.key] = replace(params)
            if name not in self.current_entities:
                self.current_entities.append(name)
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
        self.repaint()
        return name

    def apply_grating_params(self, grating: GratingParams) -> list[str]:
        self.ensure_model()
        self.validate_grating(grating)
        old = self.current_grating
        if old is not None:
            shape_changed = (
                abs(old.pitch - grating.pitch) > 1e-9
                or abs(old.duty - grating.duty) > 1e-9
                or abs(old.height - grating.height) > 1e-9
                or abs(old.length - grating.length) > 1e-9
                or old.count != grating.count
            )
            if not shape_changed and len(self.current_ridges) == grating.count:
                dx = grating.x - old.x
                dy = grating.y - old.y
                dz = grating.z - old.z
                for ridge_name in self.current_ridges:
                    if dx or dy or dz:
                        self.move_entity(ridge_name, dx, dy, dz)
                    self.set_entity_material(ridge_name, grating.material)
                self.current_grating = replace(grating)
                self.repaint()
                return list(self.current_ridges)

        for ridge_name in self.current_ridges:
            self.delete_entity(ridge_name)
        self.current_ridges = self.create_grating_ridges(grating)
        self.current_grating = replace(grating)
        self.repaint()
        return list(self.current_ridges)

    def create_grating_ridges(self, grating: GratingParams) -> list[str]:
        ridge_width = grating.pitch * grating.duty
        first_x = grating.x - ((grating.count - 1) * grating.pitch) / 2.0
        ridge_names: list[str] = []
        for index in range(grating.count):
            ridge_x = first_x + index * grating.pitch
            ridge_names.append(
                self.make_grating_ridge(
                    f"LCD_05_Grating_Ridge_{index + 1:03d}",
                    ridge_width,
                    grating.length,
                    grating.height,
                    ridge_x,
                    grating.y,
                    grating.z,
                    grating.material,
                )
            )
        return ridge_names

    def db_set(self, key: str, field: str, value) -> None:
        self._check(self.lt.DbSet(key, field, value, 0, 0), f"DbSet {key}.{field}")

    def db_key_exists(self, key: str) -> bool:
        result = self.lt.DbKeyStr(key, 0)
        return isinstance(result, tuple) and len(result) >= 2 and int(result[1]) == 0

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
        if not self.has_model:
            self.new_model()
        elif clear_existing:
            self.clear_current_model_entities()

        self.validate_layers(layers)
        self.validate_grating(grating)

        layer_names = [self.make_rectangular_slab(layer) for layer in layers]
        ridge_names = self.create_grating_ridges(grating)

        self.current_entities = list(layer_names)
        self.current_ridges = list(ridge_names)
        self.current_layers = {
            layer.key: replace(layer, entity_name=layer_names[index])
            for index, layer in enumerate(layers)
        }
        self.current_grating = replace(grating)
        self.repaint()
        self.message("Python created LCD grating model.")
        return LCDGratingModel(layers=layer_names, grating_ridges=ridge_names)

    @staticmethod
    def validate_layers(layers: list[LayerParams]) -> None:
        for layer in layers:
            if layer.width <= 0 or layer.height <= 0 or layer.thickness <= 0:
                raise ValueError(f"{layer.label}: width, height and thickness must be positive")

    @staticmethod
    def validate_grating(grating: GratingParams) -> None:
        if grating.pitch <= 0 or grating.height <= 0 or grating.length <= 0:
            raise ValueError("Grating pitch, height and length must be positive")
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
    grating = GratingParams(
        pitch=1.0,
        duty=0.5,
        height=0.25,
        count=20,
        length=max(layer.height for layer in layers),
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

            self.auto_stack_button = Button(Text="应用贴合堆叠", Location=Point(195, 12), Size=Size(105, 30))
            self.auto_stack_button.Click += self.auto_stack_ui
            self.Controls.Add(self.auto_stack_button)

            self.reset_button = Button(Text="恢复默认", Location=Point(315, 12), Size=Size(90, 30))
            self.reset_button.Click += self.reset_defaults
            self.Controls.Add(self.reset_button)

            self.realtime_box = CheckBox(Text="实时应用", Checked=False, Location=Point(425, 16), Size=Size(90, 24))
            self.Controls.Add(self.realtime_box)

            self.status_label = Label(Text="未连接 LightTools", Location=Point(520, 18), Size=Size(470, 22))
            self.Controls.Add(self.status_label)

            tabs = TabControl(Location=Point(12, 55), Size=Size(1000, 650))
            self.Controls.Add(tabs)
            layer_tab = TabPage(Text="LCD分层与光栅")
            db_tab = TabPage(Text="高级DbSet")
            tabs.TabPages.Add(layer_tab)
            tabs.TabPages.Add(db_tab)

            self._add_layer_controls(layer_tab)
            self._add_grating_controls(layer_tab)
            self._add_db_controls(db_tab)

        def _add_lcd_spec_controls(self, parent) -> None:
            group = GroupBox(Text="LCD规格", Location=Point(14, 12), Size=Size(950, 88))
            parent.Controls.Add(group)
            self.lcd_spec_boxes = {}
            fields = [
                ("AA长", "aa_width", 18, "20.0"),
                ("AA宽", "aa_height", 142, "12.0"),
                ("分辨率X", "resolution_x", 266, "1920"),
                ("分辨率Y", "resolution_y", 410, "1080"),
                ("subpixX", "subpix_x", 554, "0.0032"),
                ("subpixY", "subpix_y", 698, "0.0096"),
            ]
            for label_text, field, left, default in fields:
                group.Controls.Add(Label(Text=label_text, Location=Point(left, 25), Size=Size(65, 22)))
                box = TextBox(Text=default, Location=Point(left + 68, 22), Size=Size(62, 24))
                group.Controls.Add(box)
                self.lcd_spec_boxes[field] = box
            apply_button = Button(Text="应用AA到1-4层", Location=Point(805, 20), Size=Size(115, 28))
            apply_button.Click += self.apply_lcd_spec_to_layers
            group.Controls.Add(apply_button)

        def _add_layer_controls(self, parent) -> None:
            self._add_lcd_spec_controls(parent)
            top = 110
            for key, label, entity_name, _width, _height, _thickness, _material in DEFAULT_LAYERS:
                group = GroupBox(Text=f"{label}  ({entity_name})", Location=Point(14, top), Size=Size(950, 88))
                parent.Controls.Add(group)
                boxes = {}
                fields = [
                    ("宽", "width", 58),
                    ("高", "height", 180),
                    ("厚", "thickness", 302),
                    ("材料", "material", 424),
                ]
                for label_text, field, left in fields:
                    group.Controls.Add(Label(Text=label_text, Location=Point(left, 25), Size=Size(40, 22)))
                    width = 125 if field == "material" else 62
                    box = TextBox(Location=Point(left + 38, 22), Size=Size(width, 24))
                    box.TextChanged += lambda _sender, _event, layer_key=key: self.schedule_layer_apply(layer_key)
                    group.Controls.Add(box)
                    boxes[field] = box
                apply_button = Button(Text="应用层参数", Location=Point(660, 20), Size=Size(95, 28))
                apply_button.Click += self.apply_lcd_layers
                group.Controls.Add(apply_button)
                self.layer_boxes[key] = {
                    "label": label,
                    "entity_name": entity_name,
                    "boxes": boxes,
                }
                top += 98

        def _add_grating_controls(self, parent) -> None:
            group = GroupBox(Text="第五层：顶层光栅", Location=Point(14, 508), Size=Size(950, 120))
            parent.Controls.Add(group)
            self.grating_boxes = {}
            fields = [
                ("Pitch", "pitch", 18, "1.0"),
                ("Duty", "duty", 132, "0.5"),
                ("高度", "height", 246, "0.25"),
                ("数量", "count", 360, "20"),
                ("长度Y", "length", 474, "12.0"),
            ]
            for label_text, field, left, default in fields:
                group.Controls.Add(Label(Text=label_text, Location=Point(left, 27), Size=Size(50, 22)))
                box = TextBox(Text=default, Location=Point(left + 52, 24), Size=Size(58, 24))
                box.TextChanged += self.schedule_grating_apply
                group.Controls.Add(box)
                self.grating_boxes[field] = box

            group.Controls.Add(Label(Text="材料", Location=Point(18, 73), Size=Size(50, 22)))
            material_box = TextBox(Text="PMMA", Location=Point(70, 70), Size=Size(140, 24))
            material_box.TextChanged += self.schedule_grating_apply
            group.Controls.Add(material_box)
            self.grating_boxes["material"] = material_box

            rebuild_button = Button(Text="应用光栅", Location=Point(230, 68), Size=Size(90, 28))
            rebuild_button.Click += self.apply_grating
            group.Controls.Add(rebuild_button)

        def _add_db_controls(self, parent) -> None:
            parent.Controls.Add(
                Label(
                    Text="高级控制：可对已建好的层或光栅 ridge 调用 DbSet。",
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

        def reset_defaults(self, _sender, _event) -> None:
            layers = default_layer_params()
            grating = default_grating_params(layers)
            self._set_lcd_spec_boxes(
                aa_width=layers[0].width,
                aa_height=layers[0].height,
                resolution_x=1920,
                resolution_y=1080,
                subpix_x=0.0032,
                subpix_y=0.0096,
            )
            for layer in layers:
                self._set_layer_boxes(layer)
            self._set_grating_boxes(grating)
            self.status_label.Text = "默认参数已载入"

        def apply_lcd_spec_to_layers(self, _sender, _event) -> None:
            try:
                spec = self.read_lcd_spec_from_ui()
                if spec["aa_width"] <= 0 or spec["aa_height"] <= 0:
                    raise ValueError("AA区长和宽必须大于 0")
                layer_width = spec["aa_width"] + 20.0
                layer_height = spec["aa_height"] + 20.0
                for key in [item[0] for item in DEFAULT_LAYERS]:
                    boxes = self.layer_boxes[key]["boxes"]
                    boxes["width"].Text = f"{layer_width:.6g}"
                    boxes["height"].Text = f"{layer_height:.6g}"
                if "length" in self.grating_boxes:
                    self.grating_boxes["length"].Text = f"{spec['aa_height']:.6g}"
                if self.controller.has_model:
                    self.apply_lcd_layers(None, None, show_error=False)
                self.status_label.Text = "LCD 1-4层长宽已设为 AA区长宽 + 20mm"
            except Exception as exc:
                MessageBox.Show(str(exc), "LCD规格错误")

        def auto_stack_ui(self, _sender, _event) -> None:
            try:
                if self.controller.has_model:
                    self.apply_lcd_layers(None, None, show_error=False)
                else:
                    self.read_layers_from_ui()
                    self.read_grating_from_ui()
                self.status_label.Text = "已按厚度重新计算贴合堆叠"
            except Exception as exc:
                MessageBox.Show(str(exc), "自动堆叠失败")

        def schedule_layer_apply(self, key: str) -> None:
            if not self.realtime_box.Checked or not self.controller.has_model:
                return
            self.pending_apply = ("layers", None)
            self.timer.Stop()
            self.timer.Start()

        def schedule_grating_apply(self, _sender, _event) -> None:
            if not self.realtime_box.Checked or not self.controller.has_model:
                return
            self.pending_apply = ("grating", None)
            self.timer.Stop()
            self.timer.Start()

        def apply_pending(self, _sender, _event) -> None:
            self.timer.Stop()
            if self.pending_apply is None:
                return
            kind, key = self.pending_apply
            self.pending_apply = None
            if kind == "layers":
                self.apply_lcd_layers(None, None, show_error=False)
            elif kind == "grating":
                self.apply_grating(None, None, show_error=False)

        def rebuild_model(self, _sender, _event) -> None:
            try:
                self.status_label.Text = "正在创建/重建 LCD 光栅模型..."
                Application.DoEvents()
                layers = self.read_layers_from_ui()
                grating = self.read_grating_from_ui()
                model = self.controller.build_lcd_grating_model(layers, grating)
                self.status_label.Text = (
                    f"已创建: {len(model.layers)} 层, {len(model.grating_ridges)} 条光栅"
                )
            except Exception as exc:
                self.status_label.Text = "建模失败"
                MessageBox.Show(str(exc), "LightTools 错误")

        def apply_lcd_layers(self, _sender, _event, show_error: bool = True) -> None:
            if not self.controller.has_model:
                if show_error:
                    MessageBox.Show("请先点击“连接并创建LCD光栅模型”。", "未创建模型")
                return
            try:
                layers = self.read_layers_from_ui()
                for layer in layers:
                    self.controller.apply_layer_params(layer)
                grating = self.read_grating_from_ui()
                self.controller.apply_grating_params(grating)
                self.status_label.Text = "已按厚度贴合更新LCD 1-4层和光栅位置"
            except Exception as exc:
                self.status_label.Text = "层参数更新失败"
                if show_error:
                    MessageBox.Show(str(exc), "层参数更新失败")

        def apply_grating(self, _sender, _event, show_error: bool = True) -> None:
            if not self.controller.has_model:
                if show_error:
                    MessageBox.Show("请先点击“连接并创建LCD光栅模型”。", "未创建模型")
                return
            try:
                grating = self.read_grating_from_ui()
                ridges = self.controller.apply_grating_params(grating)
                self.status_label.Text = f"已单独更新光栅: {len(ridges)} 条"
            except Exception as exc:
                self.status_label.Text = "光栅更新失败"
                if show_error:
                    MessageBox.Show(str(exc), "光栅更新失败")

        def read_layers_from_ui(self) -> list[LayerParams]:
            layers = [self.read_layer_from_ui(key) for key in [item[0] for item in DEFAULT_LAYERS]]
            auto_stack_layers(layers, self.current_grating_height())
            return layers

        def read_lcd_spec_from_ui(self) -> dict[str, float | int]:
            return {
                "aa_width": float(self.lcd_spec_boxes["aa_width"].Text),
                "aa_height": float(self.lcd_spec_boxes["aa_height"].Text),
                "resolution_x": int(float(self.lcd_spec_boxes["resolution_x"].Text)),
                "resolution_y": int(float(self.lcd_spec_boxes["resolution_y"].Text)),
                "subpix_x": float(self.lcd_spec_boxes["subpix_x"].Text),
                "subpix_y": float(self.lcd_spec_boxes["subpix_y"].Text),
            }

        def read_layer_from_ui(self, key: str) -> LayerParams:
            meta = self.layer_boxes[key]
            boxes = meta["boxes"]
            return LayerParams(
                key=key,
                label=meta["label"],
                entity_name=meta["entity_name"],
                x=0.0,
                y=0.0,
                z=0.0,
                width=float(boxes["width"].Text),
                height=float(boxes["height"].Text),
                thickness=float(boxes["thickness"].Text),
                material=boxes["material"].Text.strip(),
            )

        def read_grating_from_ui(self) -> GratingParams:
            layers = self.read_layers_from_ui()
            height = float(self.grating_boxes["height"].Text)
            return GratingParams(
                pitch=float(self.grating_boxes["pitch"].Text),
                duty=float(self.grating_boxes["duty"].Text),
                height=height,
                count=int(float(self.grating_boxes["count"].Text)),
                length=float(self.grating_boxes["length"].Text),
                x=0.0,
                y=0.0,
                z=grating_bottom_z(layers),
                material=self.grating_boxes["material"].Text.strip(),
            )

        def current_grating_height(self) -> float:
            try:
                return float(self.grating_boxes["height"].Text)
            except Exception:
                return 0.25

        def _set_layer_boxes(self, layer: LayerParams) -> None:
            boxes = self.layer_boxes[layer.key]["boxes"]
            boxes["width"].Text = f"{layer.width:.6g}"
            boxes["height"].Text = f"{layer.height:.6g}"
            boxes["thickness"].Text = f"{layer.thickness:.6g}"
            boxes["material"].Text = layer.material

        def _set_lcd_spec_boxes(
            self,
            aa_width: float,
            aa_height: float,
            resolution_x: int,
            resolution_y: int,
            subpix_x: float,
            subpix_y: float,
        ) -> None:
            self.lcd_spec_boxes["aa_width"].Text = f"{aa_width:.6g}"
            self.lcd_spec_boxes["aa_height"].Text = f"{aa_height:.6g}"
            self.lcd_spec_boxes["resolution_x"].Text = str(resolution_x)
            self.lcd_spec_boxes["resolution_y"].Text = str(resolution_y)
            self.lcd_spec_boxes["subpix_x"].Text = f"{subpix_x:.6g}"
            self.lcd_spec_boxes["subpix_y"].Text = f"{subpix_y:.6g}"

        def _set_grating_boxes(self, grating: GratingParams) -> None:
            self.grating_boxes["pitch"].Text = f"{grating.pitch:.6g}"
            self.grating_boxes["duty"].Text = f"{grating.duty:.6g}"
            self.grating_boxes["height"].Text = f"{grating.height:.6g}"
            self.grating_boxes["count"].Text = str(grating.count)
            self.grating_boxes["length"].Text = f"{grating.length:.6g}"
            self.grating_boxes["material"].Text = grating.material

        def read_selected_object(self, _sender, _event) -> None:
            if not self.controller.connected:
                MessageBox.Show("请先创建 LCD 光栅模型。", "未连接")
                return
            tag = self.controller.selected_tag_name()
            if not tag:
                MessageBox.Show(
                    "没有从 LightTools 读到当前选中对象。\n"
                    "也可以手动输入对象名，例如 LCD_01_CFClass 或 LCD_05_Grating_Ridge_001。",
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

    return Application, LCDGratingForm(lt_exe)


def run_gui(lt_exe: str) -> None:
    application, form = create_winforms_app(lt_exe)
    application.EnableVisualStyles()
    application.Run(form)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build an LCD grating model in LightTools.")
    parser.add_argument("--lt-exe", default=DEFAULT_LT_EXE, help="Path to lt.exe.")
    parser.add_argument("--cli", action="store_true", help="Build once without opening the GUI.")
    parser.add_argument("--panel-width", type=float, default=20.0)
    parser.add_argument("--panel-height", type=float, default=12.0)
    parser.add_argument("--grating-pitch", type=float, default=1.0)
    parser.add_argument("--grating-duty", type=float, default=0.5)
    parser.add_argument("--grating-height", type=float, default=0.25)
    parser.add_argument("--grating-count", type=int, default=20)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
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
        count=args.grating_count,
        length=args.panel_height,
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
    print(f"  Grating ridges: {len(model.grating_ridges)}")
    if model.grating_ridges:
        print(f"    First: {model.grating_ridges[0]}")
        print(f"    Last:  {model.grating_ridges[-1]}")


if __name__ == "__main__":
    main()
