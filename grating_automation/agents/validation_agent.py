# -*- coding: utf-8 -*-
"""ValidationAgent — probe model integrity and run sanity checks.

Workflow phase: 建模验证阶段 (对应工作流 第2节)

Responsibilities
----------------
- Enumerate solids, surfaces, zones, sources, receivers in the model.
- Verify geometry correctness (z_exit, pitch, layer thickness, refractive index).
- Confirm material and optical-property assignments.
- Execute a sanity-case trace and compare against a known baseline.

Code sources
------------
- ``optical_mixins.OpticalModelMixin`` — solid/surface/zone enumeration.
- ``geometry_mixins.GeometryMixin`` — surface name listing, zone lookup.
- ``controller.LightToolsLCDGrating`` — DB key queries, material reads.
- ``source_mixins.SourceMixin`` — source enumeration.
- ``simulation_mixins.SimulationMixin`` — receiver listing.
"""

from __future__ import annotations

from typing import Any

from ..models import GratingParams, LayerParams
from ..templates import GRATING_TEXTURE_SURFACE, GRATING_TEXTURE_ZONE
from .base_agent import BaseAgent


# A known-baseline record for sanity-case comparison.
# Fields are filled by the user when setting up a new sanity case.
SanityRecord = dict[str, Any]


class ValidationAgent(BaseAgent):
    """Probe and verify the LCD grating model in LightTools.

    Usage
    -----
    >>> agent = ValidationAgent()
    >>> agent.connect()
    >>> report = agent.run_action("probe_all_solids")
    """

    # ------------------------------------------------------------------
    # Action registry
    # ------------------------------------------------------------------

    def _register_actions(self) -> None:
        self._actions.update({
            "probe_all_solids": self.probe_all_solids,
            "probe_solid_detail": self.probe_solid_detail,
            "probe_surfaces": self.probe_surfaces,
            "probe_zones": self.probe_zones,
            "probe_sources": self.probe_sources,
            "probe_receivers": self.probe_receivers,
            "verify_material": self.verify_material,
            "verify_z_exit": self.verify_z_exit,
            "check_texture_integrity": self.check_texture_integrity,
            "run_sanity_check": self.run_sanity_check,
            "set_sanity_baseline": self.set_sanity_baseline,
            "full_model_report": self.full_model_report,
        })

    def __init__(self, lt_exe: str = "") -> None:
        super().__init__(lt_exe)
        self._sanity_baseline: SanityRecord | None = None

    # ------------------------------------------------------------------
    # Probe actions
    # ------------------------------------------------------------------

    def probe_all_solids(
        self, *, connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """List every solid in the model with its data key."""
        ctrl = self.controller if self._controller else self.connect(connection)
        from ..optical_mixins import OpticalModelMixin
        solids = OpticalModelMixin.solid_names_with_keys(ctrl)
        return {"solids": solids, "count": len(solids)}

    def probe_solid_detail(
        self, name: str, *, connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Read thickness, position, and material of a named solid."""
        ctrl = self.controller if self._controller else self.connect(connection)
        thickness = ctrl.db_get_value(name, "Thickness", None)
        material = ctrl.db_get_text(name, "Material")
        x = ctrl.db_get_value(name, "X", None)
        y = ctrl.db_get_value(name, "Y", None)
        z = ctrl.db_get_value(name, "Z", None)
        return {
            "entity": name,
            "thickness": thickness,
            "material": material,
            "x": x, "y": y, "z": z,
        }

    def probe_surfaces(
        self, solid_name: str, *, connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """List surface names for a solid."""
        ctrl = self.controller if self._controller else self.connect(connection)
        names = ctrl.list_surface_names(solid_name)
        return {"solid": solid_name, "surfaces": names, "count": len(names)}

    def probe_zones(
        self, solid_name: str, zone_name: str = "",
        *, connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Find a named zone on a solid (or list zones when *zone_name* is
        empty)."""
        ctrl = self.controller if self._controller else self.connect(connection)
        if zone_name:
            key = ctrl.find_named_zone_key(solid_name, zone_name)
            return {"solid": solid_name, "zone": zone_name, "key": key}
        # No zone_name given — list all zones
        self._warn("", "list_zones not yet implemented via API; use probe_solid_detail")
        return {"solid": solid_name, "zone": "", "key": ""}

    def probe_sources(
        self, *, connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """List all source names in the model."""
        ctrl = self.controller if self._controller else self.connect(connection)
        from ..source_mixins import SourceMixin
        names = SourceMixin.source_names(ctrl)
        return {"sources": names, "count": len(names)}

    def probe_receivers(
        self, *, connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """List all receiver keys in the model."""
        ctrl = self.controller if self._controller else self.connect(connection)
        from ..simulation_mixins import SimulationMixin
        keys = SimulationMixin.list_receiver_keys(ctrl)
        receivers = []
        for key in keys:
            name = SimulationMixin.db_name(ctrl, key)
            receivers.append({"key": key, "name": name or key})
        return {"receivers": receivers, "count": len(receivers)}

    # ------------------------------------------------------------------
    # Verification actions
    # ------------------------------------------------------------------

    def verify_material(
        self, entity_name: str, expected_material: str,
        *, connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Check that *entity_name* has the expected material."""
        ctrl = self.controller if self._controller else self.connect(connection)
        actual = ctrl.db_get_text(entity_name, "Material")
        ok = actual.strip().lower() == expected_material.strip().lower()
        return {
            "entity": entity_name,
            "expected": expected_material,
            "actual": actual,
            "ok": ok,
        }

    def verify_z_exit(
        self, z_exit: float, *,
        max_deviation: float = 0.001,
        connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Verify that the exit-plane Z position matches *z_exit*.

        The agent probes the last layer's Z + thickness and compares.
        """
        ctrl = self.controller if self._controller else self.connect(connection)
        solids = list(ctrl.current_layers.values())
        if not solids:
            return {"ok": False, "error": "No layers tracked in current model."}
        last_layer = solids[-1]
        computed_exit = last_layer.z + last_layer.thickness
        deviation = abs(computed_exit - z_exit)
        return {
            "ok": deviation <= max_deviation,
            "z_exit_expected": z_exit,
            "z_exit_computed": computed_exit,
            "deviation": deviation,
            "last_layer": last_layer.entity_name,
        }

    def check_texture_integrity(
        self, solid_name: str = "LCD_05_Grating",
        *, connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Verify that the grating texture zone exists and has proper
        configuration."""
        ctrl = self.controller if self._controller else self.connect(connection)
        zone_key = ctrl.find_named_zone_key(solid_name, GRATING_TEXTURE_ZONE)
        has_zone = bool(zone_key)
        details: dict[str, Any] = {"solid": solid_name, "zone_key": zone_key or ""}
        if has_zone:
            details["pitch"] = ctrl.db_get_value(zone_key, "X Spacing", None)
            details["radius"] = ctrl.db_get_value(zone_key, "Radius", None)
            details["height"] = ctrl.db_get_value(zone_key, "Sag Height", None)
        return {"ok": has_zone, **details}

    # ------------------------------------------------------------------
    # Sanity case management
    # ------------------------------------------------------------------

    def set_sanity_baseline(self, record: SanityRecord) -> dict[str, Any]:
        """Store a sanity-case baseline for later comparison."""
        self._sanity_baseline = dict(record)
        return {"stored": True, "baseline": self._sanity_baseline}

    def run_sanity_check(
        self, *, connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run a sanity check against the stored baseline.

        Returns a comparison dict. If no baseline is set, the check
        returns a warning but does not fail.
        """
        ctrl = self.controller if self._controller else self.connect(connection)
        if self._sanity_baseline is None:
            return {
                "ok": False,
                "warning": "No sanity baseline set. Call set_sanity_baseline() first.",
            }

        baseline = self._sanity_baseline
        failures: list[str] = []

        # 1. Check that model path / model exists
        if not ctrl.db_key_exists("LENS_MANAGER[1]"):
            failures.append("LightTools model is empty (no LENS_MANAGER[1]).")

        # 2. Check z_exit
        z_check = self.verify_z_exit(
            float(baseline.get("z_exit", 0.0)),
            connection=connection,
        )
        if not z_check["ok"]:
            failures.append(
                f"z_exit mismatch: expected {baseline['z_exit']}, "
                f"got {z_check['z_exit_computed']:.4f}"
            )

        # 3. Check centroid01 / rms_avg baseline metrics
        #    (delegated to EvaluationAgent later; here we only report readiness)
        return {
            "ok": len(failures) == 0,
            "failures": failures,
            "checked": ["z_exit"],
            "note": "Metric comparison requires EvaluationAgent.",
        }

    # ------------------------------------------------------------------
    # Consolidated report
    # ------------------------------------------------------------------

    def full_model_report(
        self, *, connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run all probes and return a consolidated model health report."""
        ctrl = self.controller if self._controller else self.connect(connection)

        solids = self.probe_all_solids(connection=connection)
        sources = self.probe_sources(connection=connection)
        receivers = self.probe_receivers(connection=connection)

        texture_ok = self.check_texture_integrity(connection=connection)

        return {
            "solids": solids,
            "sources": sources,
            "receivers": receivers,
            "texture_ok": texture_ok["ok"],
            "session": self.session_info(),
        }
