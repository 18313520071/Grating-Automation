# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import math
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from .controller import LightToolsLCDGrating
from .defaults import auto_stack_layers, evaluate_parameter_expression, grating_bottom_z
from .interop import DEFAULT_LT_EXE
from .models import GratingParams, LCDPixelGridSpec, LayerParams, NSRayGridParams, RectangularSourceParams
from .spatial_grid import convert_image_to_lighttools_mesh_files
from .stereo_fusion import generate_stereo_fusion_image
from .templates import DEFAULT_GRATING_MATERIAL, DEFAULT_LAYERS, DEFAULT_NUMERIC_PARAMETER_TEMPLATES, RGB_SOURCE_TEMPLATES


DEFAULT_AGENT_EXPRESSIONS: dict[str, str] = {
    "lenthofpixel": "numberofsubpixel*subpix_x",
    "pitch": "lenthofpixel*sc",
    "resolution_x": "LCD_X/subpix_x",
    "resolution_y": "LCD_Y/subpix_y",
}


def _jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return _jsonable(asdict(value))
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    return value


def agent_numeric_defaults() -> dict[str, float]:
    return {template.name: float(template.value) for template in DEFAULT_NUMERIC_PARAMETER_TEMPLATES}


def normalize_agent_parameters(parameters: dict[str, Any] | None = None) -> dict[str, float]:
    values = agent_numeric_defaults()
    for name, value in dict(parameters or {}).items():
        if value is None or value == "":
            continue
        values[str(name)] = float(value)

    for name in ("lenthofpixel", "pitch", "resolution_x", "resolution_y"):
        values.pop(name, None)

    values["lenthofpixel"] = evaluate_parameter_expression(
        DEFAULT_AGENT_EXPRESSIONS["lenthofpixel"],
        values,
        values.get("numberofsubpixel", 8.0) * values.get("subpix_x", 0.0192),
    )
    values["pitch"] = evaluate_parameter_expression(
        DEFAULT_AGENT_EXPRESSIONS["pitch"],
        values,
        values["lenthofpixel"] * values.get("sc", 1.0),
    )
    values["resolution_x"] = evaluate_parameter_expression(
        DEFAULT_AGENT_EXPRESSIONS["resolution_x"],
        values,
        values.get("LCD_X", 110.59) / max(values.get("subpix_x", 0.0192), 1e-12),
    )
    values["resolution_y"] = evaluate_parameter_expression(
        DEFAULT_AGENT_EXPRESSIONS["resolution_y"],
        values,
        values.get("LCD_Y", 62.208) / max(values.get("subpix_y", 0.0576), 1e-12),
    )
    return values


def agent_expression_values(overrides: dict[str, Any] | None = None) -> dict[str, str]:
    expressions = dict(DEFAULT_AGENT_EXPRESSIONS)
    for name, value in dict(overrides or {}).items():
        if value is not None:
            expressions[str(name)] = str(value)
    return expressions


def make_lcd_layers_from_parameters(parameters: dict[str, Any] | None = None) -> list[LayerParams]:
    values = normalize_agent_parameters(parameters)
    thickness_by_key = {
        "cfclass": "H_CF",
        "upper_pol": "H_POL",
        "oca": "H_OCA",
        "base": "H_basal",
    }
    layers: list[LayerParams] = []
    for key, label, entity_name, _width, _height, default_thickness, material in DEFAULT_LAYERS:
        layers.append(
            LayerParams(
                key=key,
                label=label,
                entity_name=entity_name,
                width=values["LCD_X"] + 20.0,
                height=values["LCD_Y"] + 20.0,
                thickness=values.get(thickness_by_key[key], float(default_thickness)),
                x=0.0,
                y=0.0,
                z=0.0,
                material=material,
            )
        )
    auto_stack_layers(layers, values.get("H_grating", 0.001))
    return layers


def make_grating_from_parameters(parameters: dict[str, Any] | None = None) -> GratingParams:
    values = normalize_agent_parameters(parameters)
    layers = make_lcd_layers_from_parameters(values)
    width = max(layer.width for layer in layers)
    length = max(layer.height for layer in layers)
    pitch = max(values["pitch"], 1e-9)
    return GratingParams(
        pitch=pitch,
        duty=0.5,
        height=max(values.get("H_grating", 0.001), 1e-9),
        width=width,
        count=max(1, int(math.ceil(width / pitch))),
        length=length,
        gamma=values.get("THETA", 0.0),
        x=0.0,
        y=0.0,
        z=grating_bottom_z(layers),
        material=DEFAULT_GRATING_MATERIAL,
    )


class GratingAutomationAgent:
    """Stable programmatic entry point for AI agents.

    The class intentionally delegates all LightTools-native operations to
    LightToolsLCDGrating. If a future feature needs an unverified native
    LightTools command, mark it as unverified before wiring it into this API.
    """

    def __init__(self, lt_exe: str = DEFAULT_LT_EXE) -> None:
        self.lt_exe = lt_exe

    @staticmethod
    def list_open_sessions() -> list[dict[str, Any]]:
        return [
            {"id": int(session_id), "title": title}
            for session_id, title in LightToolsLCDGrating.open_lighttools_sessions()
        ]

    def controller_for(self, connection: dict[str, Any] | None = None) -> LightToolsLCDGrating:
        spec = dict(connection or {})
        controller = LightToolsLCDGrating(str(spec.get("lt_exe") or self.lt_exe))
        attach_id = spec.get("attach_lt_id", spec.get("document_id"))
        if attach_id not in (None, ""):
            controller.attach_to_existing_document_id(int(attach_id))
        elif spec.get("attach_existing"):
            controller.attach_to_existing_document_id(None)
        else:
            controller.start_lighttools()
        return controller

    def build_lcd_grating(
        self,
        *,
        parameters: dict[str, Any] | None = None,
        expressions: dict[str, Any] | None = None,
        connection: dict[str, Any] | None = None,
        clear_existing: bool = True,
    ) -> dict[str, Any]:
        values = normalize_agent_parameters(parameters)
        layers = make_lcd_layers_from_parameters(values)
        grating = make_grating_from_parameters(values)
        controller = self.controller_for(connection)
        model = controller.build_lcd_grating_model(
            layers,
            grating,
            clear_existing=clear_existing,
            numeric_parameter_values={name: values[name] for name in agent_numeric_defaults() if name in values},
            expression_parameter_values=agent_expression_values(expressions),
        )
        return {
            "session_id": controller.session_id,
            "session_title": controller.session_title,
            "parameters": values,
            "layers": layers,
            "grating": grating,
            "model": model,
        }

    def apply_parameters(
        self,
        *,
        parameters: dict[str, Any] | None = None,
        expressions: dict[str, Any] | None = None,
        connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        controller = self.controller_for(connection)
        numeric = {name: float(value) for name, value in dict(parameters or {}).items()}
        expr = {name: str(value) for name, value in dict(expressions or {}).items()}
        controller.apply_parameter_control_values(numeric, expr)
        return {"session_id": controller.session_id, "numeric": numeric, "expressions": expr}

    def create_sources(
        self,
        *,
        parameters: dict[str, Any] | None = None,
        connection: dict[str, Any] | None = None,
        rgb: bool = False,
        name_prefix: str = "",
        grid_files: dict[str, str] | None = None,
        overwrite_existing: bool | None = None,
    ) -> dict[str, Any]:
        values = normalize_agent_parameters(parameters)
        controller = self.controller_for(connection)
        grids = dict(grid_files or {})
        channels = RGB_SOURCE_TEMPLATES if rgb else RGB_SOURCE_TEMPLATES[:1]
        overwrite = (not bool(name_prefix)) if overwrite_existing is None else bool(overwrite_existing)
        params: list[RectangularSourceParams] = []
        for name, wavelength in channels:
            source_name = f"{name_prefix}_{name}" if name_prefix else name
            params.append(
                RectangularSourceParams(
                    width=values["LCD_X"],
                    height=values["LCD_Y"],
                    thickness=0.5,
                    x=0.0,
                    y=0.0,
                    z=-0.5,
                    entity_name=source_name,
                    spatial_grid_file=grids.get(name, grids.get(name.lower(), "")),
                    spectrum_wavelength=float(wavelength),
                    overwrite_existing=overwrite,
                )
            )
        names = controller.create_rgb_template_sources(params)
        return {"session_id": controller.session_id, "sources": names}

    def apply_source_grids(
        self,
        *,
        grid_files: dict[str, str],
        connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        controller = self.controller_for(connection)
        applied = controller.apply_rgb_source_grid_files(dict(grid_files))
        return {"session_id": controller.session_id, "applied_sources": applied}

    def generate_mesh_from_image(
        self,
        *,
        image_file: str,
        output_dir: str,
        parameters: dict[str, Any] | None = None,
        rgb: bool = False,
        prefix: str = "",
    ) -> dict[str, Any]:
        values = normalize_agent_parameters(parameters)
        results = convert_image_to_lighttools_mesh_files(
            image_file,
            output_dir,
            lcd_width=values["LCD_X"],
            lcd_height=values["LCD_Y"],
            rgb_mode=rgb,
            prefix=prefix,
            preserve_rgb_subpixels_for_single_source=True,
            subpix_x=values["subpix_x"],
            subpix_y=values["subpix_y"],
        )
        return {"mesh_files": results}

    def generate_fusion_mesh(
        self,
        *,
        mode: str,
        output_dir: str,
        parameters: dict[str, Any] | None = None,
        rgb: bool = False,
        angle_deg: float = 0.0,
        prefix: str = "fusion",
    ) -> dict[str, Any]:
        values = normalize_agent_parameters(parameters)
        pixel_width = max(1, int(round(values["resolution_x"] / 3.0)))
        pixel_height = max(1, int(round(values["resolution_y"])))
        fusion = generate_stereo_fusion_image(
            mode=mode,
            width=pixel_width,
            height=pixel_height,
            period=values.get("numberofpixel", values.get("numberofsubpixel", 8.0)),
            angle_deg=float(angle_deg),
            output_dir=output_dir,
            prefix=prefix,
        )
        grids = convert_image_to_lighttools_mesh_files(
            fusion.image_path,
            output_dir,
            lcd_width=values["LCD_X"],
            lcd_height=values["LCD_Y"],
            rgb_mode=rgb,
            prefix=fusion.image_path.stem,
            preserve_rgb_subpixels_for_single_source=True,
            subpix_x=values["subpix_x"],
            subpix_y=values["subpix_y"],
        )
        return {"fusion_image": fusion, "mesh_files": grids}

    def create_ns_rays(
        self,
        *,
        parameters: dict[str, Any] | None = None,
        connection: dict[str, Any] | None = None,
        reserved_y: float = 0.0,
        grid_zones: int = 51,
        grid_lines: int = 101,
        subtended_angle: float = 30.0,
    ) -> dict[str, Any]:
        values = normalize_agent_parameters(parameters)
        grid_spec = LCDPixelGridSpec(
            aa_width=values["LCD_X"],
            aa_height=values["LCD_Y"],
            resolution_x=max(1, int(round(values["resolution_x"]))),
            resolution_y=max(1, int(round(values["resolution_y"]))),
            subpix_x=values["subpix_x"],
            subpix_y=values["subpix_y"],
        )
        params = NSRayGridParams(
            grid_zones=int(grid_zones),
            grid_lines=int(grid_lines),
            subtended_angle=float(subtended_angle),
            placements=grid_spec.default_ns_grid_placements(0.0, float(reserved_y)),
        )
        controller = self.controller_for(connection)
        names = controller.create_ns_ray_grids(params)
        return {"session_id": controller.session_id, "ns_ray_grids": names}

    def create_eyebox_receiver(
        self,
        *,
        connection: dict[str, Any] | None = None,
        coord_system: str = "eyebox",
        width: float = 300.0,
        height: float = 300.0,
        thickness: float = 0.01,
    ) -> dict[str, Any]:
        controller = self.controller_for(connection)
        receiver_name, coord_name = controller.create_eyebox_receiver_from_coordinate(
            coord_system,
            float(width),
            float(height),
            float(thickness),
        )
        return {"session_id": controller.session_id, "receiver": receiver_name, "coordinate": coord_name}

    def measure_equivalent_period(
        self,
        *,
        connection: dict[str, Any] | None = None,
        receiver_name: str = "Eyebox_DummyPlane_Receiver",
    ) -> dict[str, Any]:
        controller = self.controller_for(connection)
        result = controller.measure_equivalent_point_source_period_x(receiver_name)
        return {"session_id": controller.session_id, "measurement": result}


def run_agent_action(request: dict[str, Any], *, lt_exe: str = DEFAULT_LT_EXE) -> dict[str, Any]:
    action = str(request.get("action", "")).strip()
    agent = GratingAutomationAgent(str(request.get("lt_exe") or lt_exe))
    connection = dict(request.get("connection") or {})
    try:
        if action == "list_sessions":
            result = {"sessions": agent.list_open_sessions()}
        elif action == "build_lcd_grating":
            result = agent.build_lcd_grating(
                parameters=request.get("parameters"),
                expressions=request.get("expressions"),
                connection=connection,
                clear_existing=bool(request.get("clear_existing", True)),
            )
        elif action == "apply_parameters":
            result = agent.apply_parameters(
                parameters=request.get("parameters"),
                expressions=request.get("expressions"),
                connection=connection,
            )
        elif action == "create_sources":
            result = agent.create_sources(
                parameters=request.get("parameters"),
                connection=connection,
                rgb=bool(request.get("rgb", False)),
                name_prefix=str(request.get("name_prefix", "")),
                grid_files=request.get("grid_files"),
                overwrite_existing=request.get("overwrite_existing"),
            )
        elif action == "apply_source_grids":
            result = agent.apply_source_grids(grid_files=request.get("grid_files") or {}, connection=connection)
        elif action == "generate_mesh_from_image":
            result = agent.generate_mesh_from_image(
                image_file=str(request["image_file"]),
                output_dir=str(request.get("output_dir") or Path.cwd()),
                parameters=request.get("parameters"),
                rgb=bool(request.get("rgb", False)),
                prefix=str(request.get("prefix", "")),
            )
        elif action == "generate_fusion_mesh":
            result = agent.generate_fusion_mesh(
                mode=str(request["mode"]),
                output_dir=str(request.get("output_dir") or Path.cwd()),
                parameters=request.get("parameters"),
                rgb=bool(request.get("rgb", False)),
                angle_deg=float(request.get("angle_deg", 0.0)),
                prefix=str(request.get("prefix", "fusion")),
            )
        elif action == "create_ns_rays":
            result = agent.create_ns_rays(
                parameters=request.get("parameters"),
                connection=connection,
                reserved_y=float(request.get("reserved_y", 0.0)),
                grid_zones=int(request.get("grid_zones", 51)),
                grid_lines=int(request.get("grid_lines", 101)),
                subtended_angle=float(request.get("subtended_angle", 30.0)),
            )
        elif action == "create_eyebox_receiver":
            result = agent.create_eyebox_receiver(
                connection=connection,
                coord_system=str(request.get("coord_system", "eyebox")),
                width=float(request.get("width", 300.0)),
                height=float(request.get("height", 300.0)),
                thickness=float(request.get("thickness", 0.01)),
            )
        elif action == "measure_equivalent_period":
            result = agent.measure_equivalent_period(
                connection=connection,
                receiver_name=str(request.get("receiver_name", "Eyebox_DummyPlane_Receiver")),
            )
        else:
            raise ValueError(f"Unknown agent action: {action}")
        return {"ok": True, "action": action, "result": _jsonable(result)}
    except Exception as exc:
        return {"ok": False, "action": action, "error": {"type": type(exc).__name__, "message": str(exc)}}


def run_agent_action_json(text: str, *, lt_exe: str = DEFAULT_LT_EXE) -> str:
    response = run_agent_action(json.loads(text), lt_exe=lt_exe)
    return json.dumps(response, ensure_ascii=False, indent=2)
