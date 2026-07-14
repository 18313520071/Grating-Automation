# -*- coding: utf-8 -*-
"""Agent subpackage — workflow-aligned AI agents for grating automation.

Each agent maps to one phase of the AI 自动光栅设计优化工作流:

    ModelingAgent     → build / modify LCD grating models
    ValidationAgent   → probe & sanity-check model correctness
    SimulationAgent   → configure sources, NS rays, receivers, run traces
    EvaluationAgent   → compute split-period metrics & merit score
    OptimizationAgent → orchestrate coarse/fine parameter scans
    VerificationAgent → independently re-verify saved models
    OrchestratorAgent → top-level workflow coordinator
"""

from .base_agent import BaseAgent
from .modeling_agent import ModelingAgent
from .validation_agent import ValidationAgent
from .simulation_agent import SimulationAgent
from .evaluation_agent import EvaluationAgent
from .optimization_agent import OptimizationAgent
from .verification_agent import VerificationAgent
from .orchestrator_agent import OrchestratorAgent

__all__ = [
    "BaseAgent",
    "ModelingAgent",
    "ValidationAgent",
    "SimulationAgent",
    "EvaluationAgent",
    "OptimizationAgent",
    "VerificationAgent",
    "OrchestratorAgent",
]
