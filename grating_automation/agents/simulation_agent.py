# -*- coding: utf-8 -*-
"""SimulationAgent — configure ray sources, run traces, collect raw data.

Workflow phase: 仿真追迹 (对应工作流 第3节)

Responsibilities
----------------
- Create and configure NS Ray Grids (multiple placements, colors).
- Create and configure receivers (eyebox plane, mesh resolution).
- Execute forward ray traces.
- Read raw illuminance mesh data from receivers.
- Manage source raytraceable states and grid enable/disable.

Code sources
------------
- ``simulation_mixins.SimulationMixin`` — NS grids, receivers, trace, mesh.
- ``source_mixins.SourceMixin`` — rectangular/cube sources, RGB setup.
"""

from __future__ import annotations

from typing import Any

from ..models import (
    LCDPixelGridSpec,
    NSRayGridParams,
    RectangularSourceParams,
)
from ..templates import RGB_SOURCE_TEMPLATES
from .base_agent import BaseAgent


class SimulationAgent(BaseAgent):
    """Configure and run LightTools simulations.

    Usage
    -----
    >>> agent = SimulationAgent()
    >>> agent.connect()
    >>> agent.run_action("create_ns_ray_grids", ...)
    >>> agent.run_action("run_forward_trace", ...)
    """

    # ------------------------------------------------------------------
    # Action registry
    # ------------------------------------------------------------------

    def _register_actions(self) -> None:
        self._actions.update({
            "create_ns_ray_grids": self.create_ns_ray_grids,
            "create_receiver": self.create_receiver,
            "set_receiver_mesh": self.set_receiver_mesh,
            "run_forward_trace": self.run_forward_trace,
            "read_illuminance_mesh": self.read_illuminance_mesh,
            "create_point_source": self.create_point_source,
            "create_rectangular_sources": self.create_rectangular_sources,
            "configure_source_grid": self.configure_source_grid,
            "list_ns_grids": self.list_ns_grids,
            "clear_simulation_data": self.clear_simulation_data,
        })

    # ------------------------------------------------------------------
    # NS Ray Grids
    # ------------------------------------------------------------------

    def create_ns_ray_grids(
        self,
        *,
        lcd_x: float = 110.59,
        lcd_y: float = 62.208,
        resolution_x: int = 5760,
        resolution_y: int = 1080,
        subpix_x: float = 0.0192,
        subpix_y: float = 0.0576,
        group_count: int = 3,
        grid_zones: int = 51,
        grid_lines: int = 101,
        subtended_angle: float = 30.0,
        reserved_x: float = 0.0,
        reserved_y: float = 0.0,
        connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create NS Ray Grids for simulation.

        Parameters
        ----------
        lcd_x, lcd_y : float
            LCD active-area dimensions (mm).
        resolution_x, resolution_y : int
            Pixel counts.
        subpix_x, subpix_y : float
            Sub-pixel dimensions (mm).
        group_count : int
            Number of grid groups (default 3: center, 2/3-edge, reserved).
        grid_zones, grid_lines : int
            Grid resolution.
        subtended_angle : float
            Cone half-angle (degrees).
        reserved_x, reserved_y : float
            Reserved pixel offset for the third grid placement.

        Returns
        -------
        result : dict
            ``{"ns_ray_grids": [name, ...], "session_id": ...}``
        """
        ctrl = self.controller if self._controller else self.connect(connection)

        grid_spec = LCDPixelGridSpec(
            aa_width=lcd_x, aa_height=lcd_y,
            resolution_x=resolution_x, resolution_y=resolution_y,
            subpix_x=subpix_x, subpix_y=subpix_y,
        )

        params = NSRayGridParams(
            group_count=group_count,
            grid_zones=grid_zones,
            grid_lines=grid_lines,
            subtended_angle=subtended_angle,
            placements=grid_spec.default_ns_grid_placements(reserved_x, reserved_y),
        )

        names = ctrl.create_ns_ray_grids(params)
        return {"ns_ray_grids": names, "session_id": ctrl.session_id}

    def list_ns_grids(
        self, *, connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """List all NS Ray Grid names in the model."""
        ctrl = self.controller if self._controller else self.connect(connection)
        keys = ctrl.list_ns_grid_keys()
        grids = [{"key": k, "name": ctrl.db_name(k) or k} for k in keys]
        return {"ns_grids": grids, "count": len(grids)}

    # ------------------------------------------------------------------
    # Receivers
    # ------------------------------------------------------------------

    def create_receiver(
        self,
        *,
        coord_system: str = "eyebox",
        width: float = 300.0,
        height: float = 300.0,
        thickness: float = 0.01,
        connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create an eyebox receiver plane."""
        ctrl = self.controller if self._controller else self.connect(connection)
        receiver_name, coord_name = ctrl.create_eyebox_receiver_from_coordinate(
            coord_system, width, height, thickness,
        )
        return {
            "receiver": receiver_name,
            "coordinate": coord_name,
            "session_id": ctrl.session_id,
        }

    def set_receiver_mesh(
        self,
        receiver_name: str,
        min_x: float, max_x: float, cols: int,
        min_y: float, max_y: float, rows: int,
        *, connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Set the illuminance mesh limits for a receiver."""
        ctrl = self.controller if self._controller else self.connect(connection)
        ctrl.set_receiver_mesh_limits(
            receiver_name, min_x, max_x, cols, min_y, max_y, rows,
        )
        return {"receiver": receiver_name, "cols": cols, "rows": rows}

    # ------------------------------------------------------------------
    # Ray tracing
    # ------------------------------------------------------------------

    def run_forward_trace(
        self,
        ns_grid_name: str = "",
        receiver_name: str = "Eyebox_DummyPlane_Receiver",
        *, connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run a forward ray trace for a single NS grid."""
        ctrl = self.controller if self._controller else self.connect(connection)
        ctrl.run_forward_trace_for_ns_grid(ns_grid_name, receiver_name)
        return {"ns_grid": ns_grid_name, "receiver": receiver_name}

    def clear_simulation_data(
        self,
        receiver_name: str = "",
        *, connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Clear receiver / simulation data."""
        ctrl = self.controller if self._controller else self.connect(connection)
        ctrl.clear_receiver_simulation_data(receiver_name)
        return {"cleared": True}

    def read_illuminance_mesh(
        self,
        receiver_name: str = "Eyebox_DummyPlane_Receiver",
        *, connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Read the current illuminance mesh data and mesh info.

        Returns mesh metadata (cols, rows, bounds) and summary profile
        statistics.  The raw 2-D array is *not* returned (too large);
        use ``analyze_receiver_mesh_profile`` in EvaluationAgent instead.
        """
        ctrl = self.controller if self._controller else self.connect(connection)
        mesh_info = ctrl.receiver_mesh_info(receiver_name)
        return {
            "receiver": receiver_name,
            "mesh_info": mesh_info,
        }

    # ------------------------------------------------------------------
    # Sources
    # ------------------------------------------------------------------

    def create_rectangular_sources(
        self,
        *,
        lcd_x: float = 110.59,
        lcd_y: float = 62.208,
        rgb: bool = False,
        name_prefix: str = "",
        grid_files: dict[str, str] | None = None,
        overwrite_existing: bool | None = None,
        connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create rectangular surface sources (mono or RGB).

        Parameters
        ----------
        lcd_x, lcd_y : float
            Source emission area (mm).
        rgb : bool
            If True, create Red / Green / Blue sources with distinct
            wavelengths.
        name_prefix : str
            Optional prefix for source entity names.
        grid_files : dict
            ``{"Red": "path.sre", "Green": "...", "Blue": "..."}``
        overwrite_existing : bool or None
            Whether to overwrite existing sources.

        Returns
        -------
        result : dict
            ``{"sources": [name, ...], "session_id": ...}``
        """
        ctrl = self.controller if self._controller else self.connect(connection)
        grids = dict(grid_files or {})
        channels = RGB_SOURCE_TEMPLATES if rgb else RGB_SOURCE_TEMPLATES[:1]
        overwrite = (not bool(name_prefix)) if overwrite_existing is None else bool(overwrite_existing)

        params: list[RectangularSourceParams] = []
        for name, wavelength in channels:
            source_name = f"{name_prefix}_{name}" if name_prefix else name
            params.append(
                RectangularSourceParams(
                    width=lcd_x, height=lcd_y, thickness=0.5,
                    x=0.0, y=0.0, z=-0.5,
                    entity_name=source_name,
                    spatial_grid_file=grids.get(name, grids.get(name.lower(), "")),
                    spectrum_wavelength=float(wavelength),
                    overwrite_existing=overwrite,
                )
            )
        names = ctrl.create_rgb_template_sources(params)
        return {"sources": names, "session_id": ctrl.session_id}

    def configure_source_grid(
        self,
        grid_files: dict[str, str],
        *, connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Apply spatial grid (``.sre``) files to existing sources."""
        ctrl = self.controller if self._controller else self.connect(connection)
        applied = ctrl.apply_rgb_source_grid_files(dict(grid_files))
        return {"applied_sources": applied}

    def create_point_source(
        self,
        source_name: str,
        x: float = 0.0, y: float = 0.0, z: float = 0.0,
        alpha: float = 0.0, cone_angle: float = 30.0,
        *, connection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a temporary point source for diagnostic tracing."""
        ctrl = self.controller if self._controller else self.connect(connection)
        ctrl.force_delete_source(source_name)
        actual = ctrl.create_temporary_point_source(source_name, x, y, z)
        ctrl.configure_point_source_alpha(actual, alpha, max(1.0, cone_angle))
        return {"source": actual, "session_id": ctrl.session_id}
