# -*- coding: utf-8 -*-
"""Modular LCD grating automation package."""

from .agent_api import GratingAutomationAgent, run_agent_action, run_agent_action_json
from .agents import (
    EvaluationAgent,
    ModelingAgent,
    OrchestratorAgent,
    OptimizationAgent,
    SimulationAgent,
    ValidationAgent,
    VerificationAgent,
)
from .controller import LightToolsLCDGrating
from .flet_gui import run_flet_gui
from .interop import DEFAULT_LT_EXE
from .models import (
    GratingParams,
    LCDGratingModel,
    LCDPixelGridSpec,
    LayerParams,
    NSRayGridParams,
    NSRayGridPlacement,
    RectangularSourceParams,
)


def create_winforms_app(*args, **kwargs):
    from .gui import create_winforms_app as _create_winforms_app

    return _create_winforms_app(*args, **kwargs)

__all__ = [
    "DEFAULT_LT_EXE",
    "EvaluationAgent",
    "GratingAutomationAgent",
    "GratingParams",
    "LCDGratingModel",
    "LCDPixelGridSpec",
    "LayerParams",
    "LightToolsLCDGrating",
    "ModelingAgent",
    "NSRayGridParams",
    "NSRayGridPlacement",
    "OptimizationAgent",
    "OrchestratorAgent",
    "RectangularSourceParams",
    "SimulationAgent",
    "ValidationAgent",
    "VerificationAgent",
    "create_winforms_app",
    "run_flet_gui",
    "run_agent_action",
    "run_agent_action_json",
]
