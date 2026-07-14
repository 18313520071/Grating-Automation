# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .agent_api import run_agent_action
from .controller import LightToolsLCDGrating
from .defaults import auto_stack_layers, default_layer_params, grating_bottom_z
from .flet_gui import run_flet_gui
from .interop import DEFAULT_LT_EXE
from .models import GratingParams
from .templates import DEFAULT_GRATING_MATERIAL

def run_gui(lt_exe: str) -> None:
    run_flet_gui(lt_exe)


def run_winforms_gui(lt_exe: str) -> None:
    from .gui import create_winforms_app

    application, form = create_winforms_app(lt_exe)
    application.EnableVisualStyles()
    application.Run(form)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build an LCD grating model in LightTools.")
    parser.add_argument("--lt-exe", default=DEFAULT_LT_EXE, help="Path to lt.exe.")
    parser.add_argument("--cli", action="store_true", help="Build once without opening the GUI.")
    parser.add_argument("--winforms", action="store_true", help="Use the legacy WinForms GUI instead of the Flet Material GUI.")
    parser.add_argument("--sync-controls-from-open-lt", action="store_true", help="Read parametric controls from an already-open LightTools session and write them into this source file.")
    parser.add_argument("--list-open-lt", action="store_true", help="List open LightTools document/session IDs.")
    parser.add_argument("--attach-lt-id", type=int, default=None, help="Attach to an open LightTools document/session ID instead of starting a new session.")
    parser.add_argument("--agent-request", help="Run one AI-Agent JSON action request from this file. Use '-' to read stdin.")
    parser.add_argument("--agent-output", help="Optional path for the AI-Agent JSON response.")
    parser.add_argument("--agent-compact", action="store_true", help="Write compact AI-Agent JSON response.")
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
    if args.agent_request:
        if args.agent_request == "-":
            request_text = sys.stdin.read()
        else:
            request_text = Path(args.agent_request).read_text(encoding="utf-8")
        response = run_agent_action(json.loads(request_text), lt_exe=args.lt_exe)
        response_text = json.dumps(response, ensure_ascii=False, indent=None if args.agent_compact else 2)
        if args.agent_output:
            Path(args.agent_output).write_text(response_text + "\n", encoding="utf-8")
        else:
            print(response_text)
        if not response.get("ok"):
            raise SystemExit(1)
        return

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
        if args.winforms:
            run_winforms_gui(args.lt_exe)
        else:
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
