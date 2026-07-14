# -*- coding: utf-8 -*-
"""OrchestratorAgent — top-level workflow coordinator.

Workflow phase: 全流程编排 (对应工作流 第1、6节)

This agent holds references to all six specialised agents and exposes
composite workflows that span multiple phases.

Phase 1 capability
------------------
- Full "build → validate → trace → evaluate" pipeline as a single action.
- Session management across agents (shared ``LightToolsLCDGrating`` controller).
- Structured report output.

Phase 3 / 4 additions (planned)
-------------------------------
- ``run_coarse_scan_workflow`` — full coarse scan orchestration.
- ``run_fine_scan_workflow`` — full fine scan orchestration.
- ``run_full_optimisation_cycle`` — coarse → fine → save → verify.

Usage
-----
>>> orchestrator = OrchestratorAgent()
>>> report = orchestrator.run_action("build_and_measure", ...)
"""

from __future__ import annotations

from typing import Any

from ..interop import DEFAULT_LT_EXE
from .base_agent import BaseAgent
from .evaluation_agent import EvaluationAgent
from .modeling_agent import ModelingAgent
from .optimization_agent import OptimizationAgent
from .simulation_agent import SimulationAgent
from .validation_agent import ValidationAgent
from .verification_agent import VerificationAgent


class OrchestratorAgent(BaseAgent):
    """Top-level workflow coordinator.

    Parameters
    ----------
    lt_exe : str
        Path to LightTools ``lt.exe``.
    """

    def __init__(self, lt_exe: str = DEFAULT_LT_EXE) -> None:
        super().__init__(lt_exe)
        # Create sub-agents sharing our ``lt_exe``
        self.modeling = ModelingAgent(lt_exe)
        self.validation = ValidationAgent(lt_exe)
        self.simulation = SimulationAgent(lt_exe)
        self.evaluation = EvaluationAgent(lt_exe)
        self.optimization = OptimizationAgent(lt_exe)
        self.verification = VerificationAgent(lt_exe)

    # ------------------------------------------------------------------
    # Action registry
    # ------------------------------------------------------------------

    def _register_actions(self) -> None:
        self._actions.update({
            "build_and_measure": self.build_and_measure,
            "full_model_report": self.full_model_report,
            "build_validate_trace_evaluate": self.build_validate_trace_evaluate,
            "list_sessions": self.list_sessions,
        })

    # ------------------------------------------------------------------
    # Composite workflows
    # ------------------------------------------------------------------

    def build_and_measure(
        self,
        *,
        layers: list[dict[str, Any]] | None = None,
        grating: dict[str, Any] | None = None,
        ns_grid_params: dict[str, Any] | None = None,
        source_params: dict[str, Any] | None = None,
        receiver_params: dict[str, Any] | None = None,
        target_period: float = 260.0,
        connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """End-to-end: build model → validate → create sources/rays →
        run trace → measure period metrics.

        This is the primary single-call entry point corresponding to one
        iteration of the workflow loop (工作流 第6节 Step 1–5).

        Parameters
        ----------
        layers : list of dict, optional
            Layer definitions (see ``ModelingAgent.build_lcd_grating``).
        grating : dict, optional
            Grating parameters.
        ns_grid_params : dict, optional
            NS Ray Grid parameters (see ``SimulationAgent.create_ns_ray_grids``).
        source_params : dict, optional
            Source parameters.
        receiver_params : dict, optional
            Receiver creation parameters.
        target_period : float
            Target split period (mm).
        connection : dict, optional
            Session connection spec.

        Returns
        -------
        report : dict
            Structured result with all phases.
        """
        conn = connection or {"attach_existing": False}
        ctrl = self.connect(conn)

        # Phase 1: Build
        build_result = self.modeling.build_lcd_grating(
            layers=layers, grating=grating,
            clear_existing=True,
            connection=conn,
        )

        # Phase 2: Validate (basic probe)
        validation_report = self.validation.full_model_report(connection=conn)

        # Phase 3: Create NS grids & receiver
        if ns_grid_params:
            self.simulation.create_ns_ray_grids(connection=conn, **ns_grid_params)
        if receiver_params:
            self.simulation.create_receiver(connection=conn, **receiver_params)

        # If sources are provided, create them
        if source_params:
            self.simulation.create_rectangular_sources(connection=conn, **source_params)

        # Phase 4: Measure period metrics
        metrics = self.evaluation.measure_period_metrics(
            target_period=target_period,
            connection=conn,
        )

        return {
            "session": self.session_info(),
            "build": {
                "model": build_result.get("model"),
                "parameters": build_result.get("parameters"),
            },
            "validation": validation_report,
            "metrics": metrics,
        }

    def build_validate_trace_evaluate(
        self,
        *,
        layers: list[dict[str, Any]] | None = None,
        grating: dict[str, Any] | None = None,
        ns_grid_params: dict[str, Any] | None = None,
        receiver_params: dict[str, Any] | None = None,
        target_period: float = 260.0,
        run_trace: bool = True,
        connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Compose build → validate → trace → evaluate in sequence.

        More granular than ``build_and_measure`` — allows pre-existing
        sources and custom trace control.
        """
        conn = connection or {"attach_existing": False}
        self.connect(conn)

        # Build
        build_result = self.modeling.build_lcd_grating(
            layers=layers, grating=grating, clear_existing=True, connection=conn,
        )

        # Validate
        validation = self.validation.full_model_report(connection=conn)

        # Simulation setup
        if ns_grid_params:
            self.simulation.create_ns_ray_grids(connection=conn, **ns_grid_params)
        if receiver_params:
            self.simulation.create_receiver(connection=conn, **receiver_params)

        # Trace & evaluate
        metrics = {}
        if run_trace:
            metrics = self.evaluation.measure_period_metrics(
                target_period=target_period, connection=conn,
            )

        return {
            "build": {"model": build_result.get("model")},
            "validation": validation,
            "metrics": metrics,
        }

    # ------------------------------------------------------------------
    # Utility
    # ------------------------------------------------------------------

    def full_model_report(
        self,
        *, connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Consolidated probe report across all model aspects."""
        self.connect(connection)
        return self.validation.full_model_report(connection=connection)

    @staticmethod
    def list_sessions() -> dict[str, Any]:
        """List all open LightTools sessions."""
        from ..controller import LightToolsLCDGrating
        sessions = LightToolsLCDGrating.open_lighttools_sessions()
        return {
            "sessions": [
                {"id": sid, "title": title} for sid, title in sessions
            ],
            "count": len(sessions),
        }
