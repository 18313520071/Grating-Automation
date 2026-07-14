# -*- coding: utf-8 -*-
"""ModelingAgent — build, modify, and parameterise LCD grating models.

Workflow phase: 建模构建 (对应工作流第6节 Step 1, 2, 3)

Responsibilities
----------------
- Build complete LCD layer stack + grating with cylindrical bump texture.
- Manage grating geometry (pitch, radius, height, gamma rotation).
- Publish parametric controls (numeric parameters, expressions, pickups).
- Delete / rename / move entities in the LightTools model tree.

Code sources
------------
- ``geometry_mixins.GeometryMixin`` — rectangular slabs, grating textures,
  surface/zone management, rotation.
- ``parametric_mixins.ParametricControlMixin`` — numeric / expression /
  pickup parameter publishing.
- ``controller.LightToolsLCDGrating`` — entity CRUD, material assignment.
"""

from __future__ import annotations

from typing import Any

from ..defaults import (
    auto_stack_layers,
    evaluate_parameter_expression,
    expression_template_by_name,
    grating_bottom_z,
    numeric_template_by_name,
)
from ..models import (
    GratingParams,
    LCDGratingModel,
    LayerParams,
)
from ..templates import (
    DEFAULT_EXPRESSION_GROUP_TEMPLATES,
    DEFAULT_GRATING_MATERIAL,
    DEFAULT_NUMERIC_PARAMETER_TEMPLATES,
    DEFAULT_PICKUP_GROUP_TEMPLATES,
    DEFAULT_PICKUP_TEMPLATES,
)
from .base_agent import BaseAgent


class ModelingAgent(BaseAgent):
    """Build and manage LCD grating models in LightTools.

    Usage
    -----
    >>> agent = ModelingAgent()
    >>> agent.connect()  # starts LightTools
    >>> result = agent.run_action("build_lcd_grating", layers=[...], grating={...})
    """

    # ------------------------------------------------------------------
    # Action registry
    # ------------------------------------------------------------------

    def _register_actions(self) -> None:
        self._actions.update({
            "build_lcd_grating": self.build_lcd_grating,
            "build_rectangular_slab": self.build_rectangular_slab,
            "create_grating_texture": self.create_grating_texture,
            "delete_entity": self.delete_entity,
            "move_entity": self.move_entity,
            "rotate_entity": self.rotate_entity,
            "set_material": self.set_material,
            "apply_optical_contact": self.apply_optical_contact,
            "publish_parameters": self.publish_parameters,
            "list_entities": self.list_entities,
        })

    # ------------------------------------------------------------------
    # High-level build actions
    # ------------------------------------------------------------------

    def build_lcd_grating(
        self,
        layers: list[dict[str, Any]] | None = None,
        grating: dict[str, Any] | None = None,
        *,
        clear_existing: bool = True,
        numeric_parameter_values: dict[str, float] | None = None,
        expression_parameter_values: dict[str, str] | None = None,
        connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Build a complete LCD layer stack + grating model.

        Parameters
        ----------
        layers : list of dict, optional
            Each dict must contain keys corresponding to ``LayerParams``.
            If omitted, defaults from ``templates.DEFAULT_LAYERS`` are used.
        grating : dict, optional
            Keys corresponding to ``GratingParams``.
        clear_existing : bool
            Start a fresh model (default ``True``).
        numeric_parameter_values : dict, optional
            Named numeric overrides for parametric controls.
        expression_parameter_values : dict, optional
            Named expression overrides.
        connection : dict, optional
            Session connection spec (see ``BaseAgent.connect``).

        Returns
        -------
        result : dict
            ``{"model": {...}, "session_id": ..., "parameters": {...}}``
        """
        ctrl = self.controller if self._controller else self.connect(connection)

        # Convert dicts to dataclasses
        layer_objects: list[LayerParams] = [
            LayerParams(**item) for item in (layers or [])
        ]
        grating_object = GratingParams(**(grating or {})) if grating else None

        # --- delegate to LightToolsLCDGrating.build_lcd_grating_model ---
        ctrl.start_lighttools()
        if not ctrl.has_model or clear_existing:
            ctrl.new_model()
        ctrl.load_project_resource_libraries()

        if layer_objects:
            ctrl.validate_layers(layer_objects)
            built_layers = [
                ctrl.make_rectangular_slab(layer, apply_material=False)
                for layer in layer_objects
            ]
            for layer_obj, built_name in zip(layer_objects, built_layers):
                ctrl.set_entity_material(built_name, layer_obj.material)
        else:
            built_layers = []

        if grating_object:
            ctrl.validate_grating(grating_object)
            grating_name = ctrl.create_grating_with_texture(grating_object)
            ctrl.set_entity_material(grating_name, grating_object.material)
            if built_layers:
                ctrl.apply_optical_contact_between_layers(built_layers, grating_name)
        else:
            grating_name = ""

        ctrl.publish_parameter_controls(
            layer_objects,
            grating_object,
            numeric_parameter_values=numeric_parameter_values or {},
            expression_parameter_values=expression_parameter_values or {},
        )
        ctrl.repaint()

        model = LCDGratingModel(layers=built_layers, grating=grating_name)
        ctrl.current_entities = list(built_layers)
        ctrl.current_grating_entity = grating_name

        return {
            "model": model,
            "session_id": ctrl.session_id,
            "parameters": numeric_parameter_values or {},
        }

    # ------------------------------------------------------------------
    # Mid-level geometry actions
    # ------------------------------------------------------------------

    def build_rectangular_slab(
        self,
        entity_name: str,
        width: float,
        height: float,
        thickness: float,
        material: str = "",
        x: float = 0.0,
        y: float = 0.0,
        z: float = 0.0,
        *,
        connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a single rectangular slab entity."""
        ctrl = self.controller if self._controller else self.connect(connection)
        params = LayerParams(
            key="", label="", entity_name=entity_name,
            width=width, height=height, thickness=thickness,
            x=x, y=y, z=z, material=material,
        )
        name = ctrl.make_rectangular_slab(params)
        return {"entity_name": name}

    def create_grating_texture(
        self,
        pitch: float,
        height: float,
        count: int = 20,
        duty: float = 0.5,
        width: float = 20.0,
        length: float = 12.0,
        gamma: float = 0.0,
        material: str = DEFAULT_GRATING_MATERIAL,
        *,
        connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a cylindrical bump grating on a rectangular carrier."""
        ctrl = self.controller if self._controller else self.connect(connection)
        grating = GratingParams(
            pitch=pitch, duty=duty, height=height,
            width=width, count=count, length=length,
            gamma=gamma, x=0.0, y=0.0, z=0.0, material=material,
        )
        name = ctrl.create_grating_with_texture(grating)
        return {"entity_name": name, "grating": grating}

    # ------------------------------------------------------------------
    # Low-level entity actions
    # ------------------------------------------------------------------

    def delete_entity(self, name: str, *, connection=None) -> dict[str, Any]:
        """Delete a named LightTools entity."""
        ctrl = self.controller if self._controller else self.connect(connection)
        ctrl.delete_existing_named_entity(name)
        return {"deleted": name}

    def move_entity(
        self, name: str, dx: float = 0.0, dy: float = 0.0, dz: float = 0.0,
        *, connection=None,
    ) -> dict[str, Any]:
        """Translate an entity by ``(dx, dy, dz)``."""
        ctrl = self.controller if self._controller else self.connect(connection)
        ctrl.move_entity(name, dx, dy, dz)
        return {"entity": name, "dx": dx, "dy": dy, "dz": dz}

    def rotate_entity(
        self, name: str, gamma: float,
        x: float = 0.0, y: float = 0.0, z: float = 0.0,
        *, connection=None,
    ) -> dict[str, Any]:
        """Rotate an entity about the Z axis by *gamma* degrees."""
        ctrl = self.controller if self._controller else self.connect(connection)
        result_name = ctrl.rotate_entity_about_z(name, gamma, x, y, z)
        return {"entity": result_name, "gamma": gamma}

    def set_material(
        self, name: str, material: str, *, connection=None,
    ) -> dict[str, Any]:
        """Assign a material to an entity."""
        ctrl = self.controller if self._controller else self.connect(connection)
        ok = ctrl.set_entity_material(name, material)
        return {"entity": name, "material": material, "ok": ok}

    def apply_optical_contact(
        self, layer_names: list[str], *, connection=None,
    ) -> dict[str, Any]:
        """Apply optical contact between consecutive layers and grating."""
        ctrl = self.controller if self._controller else self.connect(connection)
        ctrl.apply_optical_contact_between_layers(layer_names[:-1], layer_names[-1])
        return {"layers": layer_names}

    # ------------------------------------------------------------------
    # Parametric controls
    # ------------------------------------------------------------------

    def publish_parameters(
        self,
        numeric: dict[str, float] | None = None,
        expressions: dict[str, str] | None = None,
        *,
        connection=None,
    ) -> dict[str, Any]:
        """Refresh parametric controls in LightTools."""
        ctrl = self.controller if self._controller else self.connect(connection)
        ctrl.publish_parameter_controls(
            list(ctrl.current_layers.values()),
            ctrl.current_grating,
            numeric_parameter_values=numeric or {},
            expression_parameter_values=expressions or {},
        )
        return {"status": "published"}

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    def list_entities(self, *, connection=None) -> dict[str, Any]:
        """Return all solid names currently tracked by the agent."""
        ctrl = self.controller if self._controller else self.connect(connection)
        return {
            "current_entities": list(ctrl.current_entities),
            "current_grating_entity": ctrl.current_grating_entity or "",
            "current_layers": {
                k: str(v) for k, v in (ctrl.current_layers or {}).items()
            },
        }

    # ------------------------------------------------------------------
    # Validation helpers (delegated to controller)
    # ------------------------------------------------------------------

    @staticmethod
    def validate_layer_params(layer: LayerParams) -> None:
        """Raise ``ValueError`` if a layer's dimensions are invalid."""
        LightToolsLCDGrating.validate_layers([layer])

    @staticmethod
    def validate_grating_params(grating: GratingParams) -> None:
        """Raise ``ValueError`` if grating parameters are invalid."""
        LightToolsLCDGrating.validate_grating(grating)


# Import needed for static-method type hint only
from ..controller import LightToolsLCDGrating  # noqa: E402, F811
