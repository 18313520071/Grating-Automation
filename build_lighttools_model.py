# -*- coding: utf-8 -*-
"""
Compatibility entry point for the modular LCD grating automation package.

Run GUI:
    python build_lighttools_model.py

Run once from command line:
    python build_lighttools_model.py --cli
"""

from grating_automation import *  # noqa: F401,F403
from grating_automation.cli import main, parse_args, run_gui  # noqa: F401
from grating_automation.controller import LightToolsLCDGrating  # noqa: F401
from grating_automation.defaults import (  # noqa: F401
    auto_stack_layers,
    default_layer_params,
    evaluate_parameter_expression,
    grating_bottom_z,
    parse_value,
    pickup_expression_for,
)
from grating_automation.flet_gui import run_flet_gui  # noqa: F401
from grating_automation.interop import DEFAULT_LT_EXE  # noqa: F401
from grating_automation.models import (  # noqa: F401
    ExpressionTemplate,
    GratingParams,
    LCDGratingModel,
    LCDPixelGridSpec,
    LayerParams,
    NSRayGridParams,
    NSRayGridPlacement,
    NumericParameterTemplate,
    PickupTemplate,
    RectangularSourceParams,
)
from grating_automation.templates import *  # noqa: F401,F403


def create_winforms_app(*args, **kwargs):  # noqa: F401
    from grating_automation.gui import create_winforms_app as _create_winforms_app

    return _create_winforms_app(*args, **kwargs)


if __name__ == "__main__":
    main()
