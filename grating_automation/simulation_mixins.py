# -*- coding: utf-8 -*-
from __future__ import annotations

import math
from .controller_support import *


class SimulationMixin:
    def ns_ray_manager_key(self) -> str:
        return "LENS_MANAGER[1].NS_RAYS[Rays]"

    def list_ns_grid_keys(self) -> list[str]:
        self.refresh_pointer()
        try:
            grid_list, status = self.lt.DbList(self.ns_ray_manager_key(), "NS_GRID", 0)
        except Exception:
            return []
        if int(status) != 0:
            return []
        try:
            count_result = self.lt.ListSize(grid_list, 0)
            count = int(count_result[0] if isinstance(count_result, tuple) else count_result)
        except Exception:
            return []
        keys: list[str] = []
        for index in range(1, count + 1):
            try:
                item_result = self.lt.ListAtPos(grid_list, index, 0)
                key = str(item_result[0] if isinstance(item_result, tuple) else item_result)
            except Exception:
                continue
            if key:
                keys.append(key)
        return keys

    def db_name(self, key: str) -> str:
        try:
            result = self.lt.DbGet(key, "Name", 0, 0, 0)
        except Exception:
            return ""
        if isinstance(result, tuple) and len(result) >= 2 and int(result[1]) == 0:
            return str(result[0])
        return ""

    def list_receiver_keys(self) -> list[str]:
        self.refresh_pointer()
        for filter_name in ("RECEIVER", "Receiver", "SURFACE_RECEIVER"):
            try:
                receiver_list, status = self.lt.DbList("LENS_MANAGER[1]", filter_name, 0)
            except Exception:
                continue
            if int(status) != 0:
                continue
            try:
                count = int(self.lt.ListSize(receiver_list, 0)[0])
            except Exception:
                continue
            keys: list[str] = []
            for index in range(1, count + 1):
                try:
                    key = str(self.lt.ListAtPos(receiver_list, index, 0)[0])
                except Exception:
                    continue
                if key:
                    keys.append(key)
            if keys:
                return keys
        return []

    def db_get_float(self, key: str, field: str, default: float | None = None) -> float | None:
        try:
            value, status = self.lt.DbGet(key, field, 0, 0, 0)
        except Exception:
            return default
        if int(status) != 0:
            return default
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    def receiver_key_by_name(self, receiver_name: str = "Eyebox_DummyPlane_Receiver") -> str:
        receiver_name = str(receiver_name or "").strip()
        receiver_keys = self.list_receiver_keys()
        if receiver_name:
            for key in receiver_keys:
                if self.db_name(key) == receiver_name:
                    return key
            lowered = receiver_name.lower()
            for key in receiver_keys:
                if lowered in self.db_name(key).lower():
                    return key
        if receiver_keys:
            return receiver_keys[0]
        raise RuntimeError("No LightTools receiver was found. Create the eyebox receiver first.")

    def illuminance_mesh_key_for_receiver(self, receiver_key: str) -> str:
        receiver_name = self.db_name(receiver_key)
        try:
            mesh_list, status = self.lt.DbList(receiver_key, "ILLUMINANCE_MESH", 0)
            if int(status) == 0:
                count = int(self.lt.ListSize(mesh_list, 0)[0])
                if count > 0:
                    return str(self.lt.ListAtPos(mesh_list, 1, 0)[0])
        except Exception:
            pass

        mesh_keys: list[str] = []
        for filter_name in ("ILLUMINANCE_MESH", "Illuminance Mesh"):
            try:
                mesh_list, status = self.lt.DbList("LENS_MANAGER[1]", filter_name, 0)
            except Exception:
                continue
            if int(status) != 0:
                continue
            try:
                count = int(self.lt.ListSize(mesh_list, 0)[0])
            except Exception:
                continue
            for index in range(1, count + 1):
                try:
                    mesh_keys.append(str(self.lt.ListAtPos(mesh_list, index, 0)[0]))
                except Exception:
                    continue
        if not mesh_keys:
            raise RuntimeError("No illuminance mesh was found for the receiver.")
        if receiver_name:
            for key in mesh_keys:
                try:
                    parent_name = str(self.lt.DbGet(key, "PARENT ACCESS NAME", 0, 0, 0)[0])
                except Exception:
                    parent_name = ""
                if receiver_name in parent_name:
                    return key
        return mesh_keys[0]

    def unique_ns_grid_name(self, base_name: str, index: int) -> str:
        existing = {self.db_name(key) for key in self.list_ns_grid_keys()}
        start = max(1, int(index))
        for suffix in range(start, start + 10000):
            name = f"{base_name}_{suffix:02d}"
            if name not in existing:
                return name
        return f"{base_name}_{start:02d}"

    @staticmethod
    def ns_grid_display_color(index: int) -> str:
        colors = ("RED", "GREEN", "BLUE", "CYAN", "MAGENTA", "YELLOW", "WHITE")
        return colors[(max(1, int(index)) - 1) % len(colors)]

    def set_ns_grid_display_color(self, grid_key: str, name: str, color: str) -> bool:
        color = str(color or "").strip().upper()
        if not color:
            return False
        return self.db_set_first_success(
            grid_key,
            ("COLOR", "Color", "DISPLAY COLOR", "Display Color", "Line Color", "LINE COLOR"),
            (color,),
            f"Set NS grid {name} display color to {color}",
            warn=False,
        )

    def configure_ns_grid(self, grid_key: str, params: NSRayGridParams, name: str, color: str = "") -> None:
        updates = [
            ("Name", name),
            ("X", float(params.x)),
            ("Y", float(params.y)),
            ("Z", float(params.z)),
            ("Grid Spacing", params.spacing),
            ("Vergence", params.vergence),
            ("Subtended Angle", float(params.subtended_angle)),
            ("Grid Rows", int(params.grid_zones)),
            ("Grid Columns", int(params.grid_lines)),
        ]
        for field, value in updates:
            self._warn_if_failed(self.lt.DbSet(grid_key, field, value, 0, 0), f"Set NS grid {name}.{field}")
        if color and not self.set_ns_grid_display_color(grid_key, name, color):
            print(f"Warning: could not set NS grid {name} display color to {color}")
        self.refresh_pointer()

    def create_ns_ray_grid(
        self,
        params: NSRayGridParams,
        index: int = 1,
        placement: NSRayGridPlacement | None = None,
    ) -> str:
        self.ensure_model()
        if params.grid_zones <= 0 or params.grid_lines <= 0 or params.group_count <= 0:
            raise ValueError("NS Ray Grid group count, grid zones and grid lines must be positive")
        if placement is not None:
            params = replace(
                params,
                x=placement.x,
                y=placement.y,
                z=placement.z,
                base_name=placement.base_name,
            )
        before = set(self.list_ns_grid_keys())
        p0 = f"{params.x:.12g},{params.y:.12g},{params.z:.12g}"
        p1 = f"{params.x:.12g},{params.y - 1.0:.12g},{params.z + 10.0:.12g}"
        p2 = f"{params.x:.12g},{params.y + 1.0:.12g},{params.z + 10.0:.12g}"
        command = f"\\V3D NSGrid xyz {p0} xyz {p1} xyz {p2}"
        self._check(self.lt.Cmd(command), "Create NS Ray Grid")
        self.refresh_pointer()
        after = self.list_ns_grid_keys()
        new_keys = [key for key in after if key not in before]
        if not new_keys:
            raise RuntimeError("LightTools did not return a new NS Ray Grid key")
        grid_key = new_keys[-1]
        name = self.unique_ns_grid_name(params.base_name, index)
        color = self.ns_grid_display_color(index)
        self.configure_ns_grid(grid_key, params, name, color)
        print(
            f"Created NS Ray Grid {name}: origin=({params.x:.6g}, {params.y:.6g}, {params.z:.6g}), "
            f"{params.grid_zones} zones, {params.grid_lines} lines, "
            f"{params.vergence}, {params.spacing}, subtended angle {params.subtended_angle:g} deg, color={color}."
        )
        return name

    def create_ns_ray_grids(self, params: NSRayGridParams) -> list[str]:
        names = []
        placements = params.placements or tuple(
            NSRayGridPlacement(params.base_name, params.x, params.y, params.z)
            for _index in range(int(params.group_count))
        )
        for index, placement in enumerate(placements, start=1):
            names.append(self.create_ns_ray_grid(params, index, placement))
        self.repaint()
        return names

    def ns_grid_enabled_state(self, grid_key: str) -> str:
        try:
            value, status = self.lt.DbGet(grid_key, "ENABLED", 0, 0, 0)
        except Exception:
            return "Yes"
        if int(status) == 0 and str(value):
            return str(value)
        return "Yes"

    def set_ns_grid_enabled(self, grid_key: str, enabled: bool) -> None:
        value = "Yes" if enabled else "No"
        name = self.db_name(grid_key) or grid_key
        self._warn_if_failed(self.lt.DbSet(grid_key, "ENABLED", value, 0, 0), f"Set NS grid {name}.ENABLED={value}")

    def select_ns_grid(self, grid_name: str) -> None:
        for entity_type in ("NS_GRID", "NSGrid", "NS Ray Grid", ""):
            try:
                if entity_type:
                    result = self.js.SelectEntity2(grid_name, entity_type)
                else:
                    result = self.js.SelectEntity(grid_name)
            except Exception:
                continue
            if self._status_value(result) > 0 or self._status_value(result) == 0:
                return

    def clear_receiver_simulation_data(self, receiver_name: str) -> None:
        commands = (
            f"ClearReceiverData {receiver_name}",
            f"ClearReceiver {receiver_name}",
            "ClearAllReceiverData",
            "ClearAllReceivers",
            "ClearSimulationData",
        )
        for command in commands:
            try:
                self.lt.Cmd(command)
            except Exception:
                pass

    def run_forward_trace_for_ns_grid(self, ns_grid_name: str, receiver_name: str) -> None:
        self.clear_receiver_simulation_data(receiver_name)
        self.select_ns_grid(ns_grid_name)
        try:
            result = self.lt.api.Begin() if hasattr(self.lt, "api") else self.lt.Begin()
            status = self._status_value(result)
            if status == 0:
                System.Threading.Thread.Sleep(2500)
                self.refresh_pointer()
                return
            begin_failure = f"LTAPI.Begin: status {status}"
        except Exception as exc:
            begin_failure = f"LTAPI.Begin: {exc}"

        commands = (
            "BeginAllSimulation",
            "BeginAllSimulations",
            "StartAllSimulations",
            "BeginForwardSimulation",
            "StartForwardSimulation",
            "ForwardSimulation",
            "TraceAllRays",
            "TraceRays",
            "Simulate",
            "StartSimulation",
            "\\V3D BeginAllSimulation",
            "\\V3D TraceRays",
            "\\Illum BeginAllSimulation",
            "\\Illumination BeginAllSimulation",
            "IlluminationBeginAllSimulation",
            "BeginSimulation Forward_Simulation",
            "StartSimulation Forward_Simulation",
            "Simulate Forward_Simulation",
            "UpdateAllSimulations",
            "UpdateSimulation",
            "ComputeAllSimulations",
            "ComputeSimulation",
        )
        failures: list[str] = [begin_failure]
        for command in commands:
            try:
                result = self.lt.Cmd(command)
                status = self._status_value(result)
            except Exception as exc:
                failures.append(f"{command}: {exc}")
                continue
            if status == 0:
                System.Threading.Thread.Sleep(2500)
                self.refresh_pointer()
                return
            failures.append(f"{command}: status {status}")
        raise RuntimeError("Could not start LightTools ray trace. Tried " + "; ".join(failures))

    def measure_first_ns_grid_eyebox_x(self, receiver_name: str = "Eyebox_DummyPlane_Receiver") -> dict[str, object]:
        self.ensure_model()
        self.refresh_pointer()
        grid_keys = self.list_ns_grid_keys()
        if not grid_keys:
            raise RuntimeError("No NS Ray Grid was found. Create NS rays first.")
        first_key = grid_keys[0]
        first_name = self.db_name(first_key) or first_key
        previous_states = {key: self.ns_grid_enabled_state(key) for key in grid_keys}
        try:
            for index, key in enumerate(grid_keys):
                self.set_ns_grid_enabled(key, index == 0)
            receiver_key = self.receiver_key_by_name(receiver_name)
            actual_receiver_name = self.db_name(receiver_key) or receiver_name
            mesh_key = self.illuminance_mesh_key_for_receiver(receiver_key)
            self.run_forward_trace_for_ns_grid(first_name, actual_receiver_name)
            centroid_x = self.db_get_float(mesh_key, "CENTROIDX")
            peak_x = self.db_get_float(mesh_key, "BEAM PEAK X")
            max_value = self.db_get_float(mesh_key, "MAX VALUE")
            total_flux = self.db_get_float(mesh_key, "TOTAL FLUX")
            if centroid_x is None and peak_x is None:
                raise RuntimeError("The receiver illuminance mesh did not return CENTROIDX or BEAM PEAK X.")
            return {
                "ns_grid": first_name,
                "receiver": actual_receiver_name,
                "mesh_key": mesh_key,
                "centroid_x": centroid_x,
                "peak_x": peak_x,
                "max_value": max_value,
                "total_flux": total_flux,
            }
        finally:
            for key, state in previous_states.items():
                try:
                    self.lt.DbSet(key, "ENABLED", state, 0, 0)
                except Exception:
                    pass
            self.refresh_pointer()

    def receiver_mesh_info(self, receiver_name: str) -> dict[str, object]:
        receiver_key = self.receiver_key_by_name(receiver_name)
        mesh_key = self.illuminance_mesh_key_for_receiver(receiver_key)
        cols = int(self.db_get_float(mesh_key, "X DIMENSION", 0) or 0)
        rows = int(self.db_get_float(mesh_key, "Y DIMENSION", 0) or 0)
        if cols <= 0 or rows <= 0:
            raise RuntimeError("Receiver illuminance mesh dimensions are invalid.")
        min_x = float(self.db_get_float(mesh_key, "MIN X BOUND", -150.0))
        max_x = float(self.db_get_float(mesh_key, "MAX X BOUND", 150.0))
        min_y = float(self.db_get_float(mesh_key, "MIN Y BOUND", -150.0))
        max_y = float(self.db_get_float(mesh_key, "MAX Y BOUND", 150.0))
        return {
            "receiver_key": receiver_key,
            "receiver_name": self.db_name(receiver_key) or receiver_name,
            "mesh_key": mesh_key,
            "cols": cols,
            "rows": rows,
            "min_x": min_x,
            "max_x": max_x,
            "min_y": min_y,
            "max_y": max_y,
        }

    def set_receiver_mesh_limits(
        self,
        receiver_name: str,
        min_x: float,
        max_x: float,
        cols: int,
        min_y: float,
        max_y: float,
        rows: int,
    ) -> None:
        last_error = None
        for mesh_type in ("ILLUMINANCE_MESH", "Illuminance Mesh"):
            try:
                result = self.js.SetReceiverMeshLimits(
                    receiver_name,
                    mesh_type,
                    float(min_x),
                    float(max_x),
                    int(cols),
                    float(min_y),
                    float(max_y),
                    int(rows),
                    "None",
                    "FORWARD",
                )
                status = self._status_value(result)
                if status >= 0:
                    self.refresh_pointer()
                    return
                last_error = f"status {status}"
            except Exception as exc:
                last_error = str(exc)
        raise RuntimeError(f"SetReceiverMeshLimits failed for {receiver_name}: {last_error}")

    def set_receiver_mesh_x_scale(self, receiver_name: str, base_mesh_info: dict[str, object], scale: float) -> dict[str, object]:
        min_x = float(base_mesh_info["min_x"])
        max_x = float(base_mesh_info["max_x"])
        center_x = 0.5 * (min_x + max_x)
        half_width = 0.5 * (max_x - min_x) * max(1.0, float(scale))
        self.set_receiver_mesh_limits(
            receiver_name,
            center_x - half_width,
            center_x + half_width,
            int(base_mesh_info["cols"]),
            float(base_mesh_info["min_y"]),
            float(base_mesh_info["max_y"]),
            int(base_mesh_info["rows"]),
        )
        return self.receiver_mesh_info(receiver_name)

    def restore_receiver_mesh_limits(self, receiver_name: str, mesh_info: dict[str, object]) -> None:
        self.set_receiver_mesh_limits(
            receiver_name,
            float(mesh_info["min_x"]),
            float(mesh_info["max_x"]),
            int(mesh_info["cols"]),
            float(mesh_info["min_y"]),
            float(mesh_info["max_y"]),
            int(mesh_info["rows"]),
        )

    def read_receiver_illuminance_mesh(self, receiver_name: str, mesh_info: dict[str, object] | None = None):
        if mesh_info is None:
            mesh_info = self.receiver_mesh_info(receiver_name)
        cols = int(mesh_info["cols"])
        rows = int(mesh_info["rows"])
        data = System.Array.CreateInstance(System.Double, cols, rows)
        result = self.js.GetMeshData(data, str(mesh_info["receiver_name"]), "FORWARD", "ILLUMINANCE_MESH", "CELLVALUE_UI")
        self._check(result, f"Get receiver mesh data {mesh_info['receiver_name']}")
        if isinstance(result, tuple) and len(result) >= 2:
            data = result[1]
        return data

    @staticmethod
    def _mesh_axis_value(min_value: float, max_value: float, count: int, index: int) -> float:
        return min_value + (index + 0.5) * (max_value - min_value) / max(1, count)

    def analyze_receiver_mesh_profile(self, mesh_data, mesh_info: dict[str, object], sample_step: int = 1) -> dict[str, object]:
        cols = int(mesh_info["cols"])
        rows = int(mesh_info["rows"])
        min_x = float(mesh_info["min_x"])
        max_x = float(mesh_info["max_x"])
        min_y = float(mesh_info["min_y"])
        max_y = float(mesh_info["max_y"])
        step = max(1, int(sample_step))
        profile = [0.0 for _ in range(cols)]
        row_profile = [0.0 for _ in range(rows)]
        total = 0.0
        max_value = 0.0
        for ix in range(0, cols, step):
            col_sum = 0.0
            for iy in range(0, rows, step):
                value = float(mesh_data[ix, iy])
                if value <= 0.0 or math.isnan(value):
                    continue
                col_sum += value
                row_profile[iy] += value
                total += value
                if value > max_value:
                    max_value = value
            profile[ix] = col_sum
        active_rows = []
        if row_profile:
            row_max = max(row_profile)
            row_threshold = row_max * 0.05
            active_rows = [idx for idx, value in enumerate(row_profile) if value > row_threshold]
        if active_rows:
            y_min = self._mesh_axis_value(min_y, max_y, rows, min(active_rows))
            y_max = self._mesh_axis_value(min_y, max_y, rows, max(active_rows))
            y_span = abs(y_max - y_min)
        else:
            y_min = y_max = y_span = 0.0
        return {
            "profile": profile,
            "total": total,
            "max_value": max_value,
            "y_min": y_min,
            "y_max": y_max,
            "y_span": y_span,
        }

    @staticmethod
    def smooth_profile(profile: list[float], half_window: int) -> list[float]:
        window = max(1, int(half_window))
        smoothed: list[float] = []
        count = len(profile)
        for index in range(count):
            start = max(0, index - window)
            end = min(count, index + window + 1)
            smoothed.append(sum(profile[start:end]) / max(1, end - start))
        return smoothed

    def centroid_regions_from_mesh_profile(self, mesh_data, mesh_info: dict[str, object]) -> tuple[list[dict[str, float]], list[float]]:
        analysis = self.analyze_receiver_mesh_profile(mesh_data, mesh_info, sample_step=1)
        profile = list(analysis["profile"])
        cols = int(mesh_info["cols"])
        rows = int(mesh_info["rows"])
        min_x = float(mesh_info["min_x"])
        max_x = float(mesh_info["max_x"])
        if not profile or max(profile) <= 0.0:
            return [], []

        smoothed = self.smooth_profile(profile, max(1, cols // 600))
        peak_threshold = max(smoothed) * 0.10
        min_separation = max(3, cols // 250)
        raw_peaks: list[tuple[float, int]] = []
        for index in range(1, cols - 1):
            value = smoothed[index]
            if value < peak_threshold:
                continue
            if value >= smoothed[index - 1] and value > smoothed[index + 1]:
                raw_peaks.append((value, index))

        selected: list[tuple[float, int]] = []
        for value, index in sorted(raw_peaks, reverse=True):
            if all(abs(index - existing_index) >= min_separation for _existing_value, existing_index in selected):
                selected.append((value, index))
        selected.sort(key=lambda item: item[1])

        if len(selected) < 2:
            return [], []

        boundaries: list[tuple[int, int, int]] = []
        for peak_idx, (_value, peak_index) in enumerate(selected):
            if peak_idx == 0:
                start = max(0, peak_index - min_separation)
            else:
                start = (selected[peak_idx - 1][1] + peak_index) // 2
            if peak_idx == len(selected) - 1:
                end = min(cols - 1, peak_index + min_separation)
            else:
                end = (peak_index + selected[peak_idx + 1][1]) // 2
            if end > start:
                boundaries.append((start, peak_index, end))

        centroids: list[dict[str, float]] = []
        max_flux = 0.0
        temp: list[dict[str, float]] = []
        for start, peak_index, end in boundaries:
            weighted_x = 0.0
            flux = 0.0
            peak = 0.0
            for ix in range(start, end + 1):
                x = self._mesh_axis_value(min_x, max_x, cols, ix)
                for iy in range(rows):
                    value = float(mesh_data[ix, iy])
                    if value <= 0.0 or math.isnan(value):
                        continue
                    weighted_x += x * value
                    flux += value
                    if value > peak:
                        peak = value
            if flux > 0.0:
                max_flux = max(max_flux, flux)
                temp.append({
                    "x": weighted_x / flux,
                    "flux": flux,
                    "peak": peak,
                    "peak_x": self._mesh_axis_value(min_x, max_x, cols, peak_index),
                    "start_x": self._mesh_axis_value(min_x, max_x, cols, start),
                    "end_x": self._mesh_axis_value(min_x, max_x, cols, end),
                })

        flux_threshold = max_flux * 0.08
        centroids = [item for item in temp if item["flux"] >= flux_threshold]
        centroids.sort(key=lambda item: item["x"])
        periods = [centroids[index + 1]["x"] - centroids[index]["x"] for index in range(len(centroids) - 1)]
        return centroids, periods

    @staticmethod
    def median_value(values: list[float]) -> float | None:
        if not values:
            return None
        ordered = sorted(values)
        mid = len(ordered) // 2
        if len(ordered) % 2:
            return ordered[mid]
        return 0.5 * (ordered[mid - 1] + ordered[mid])

    def parametric_numeric_value(self, name: str, default: float | None = None) -> float | None:
        key = self.find_parametric_item("NUMERIC_PARAMETER", name)
        if key:
            value = self.db_get_float(key, "Value", default)
            if value is not None:
                return value
        return default

    def measurement_source_pitch(self) -> float:
        pitch = self.parametric_numeric_value("pitch")
        if pitch and pitch > 0:
            return float(pitch)
        lenth = self.parametric_numeric_value("lenthofpixel")
        sc = self.parametric_numeric_value("sc", 1.0012)
        if lenth and lenth > 0:
            return float(lenth) * float(sc or 1.0)
        number = self.parametric_numeric_value("numberofsubpixel", 8.0) or 8.0
        subpix = self.parametric_numeric_value("subpix_x", 0.0192) or 0.0192
        return float(number) * float(subpix) * float(sc or 1.0)

    @staticmethod
    def adjacent_beam_pair_from_centroids(centroids: list[dict[str, float]]) -> tuple[list[dict[str, float]], float | None]:
        if len(centroids) < 2:
            return [], None
        ordered = sorted(centroids, key=lambda item: float(item["x"]))
        strongest_index = max(range(len(ordered)), key=lambda idx: float(ordered[idx].get("flux", 0.0)))
        candidates: list[tuple[float, int, int]] = []
        if strongest_index > 0:
            left_flux = float(ordered[strongest_index - 1].get("flux", 0.0))
            candidates.append((left_flux, strongest_index - 1, strongest_index))
        if strongest_index < len(ordered) - 1:
            right_flux = float(ordered[strongest_index + 1].get("flux", 0.0))
            candidates.append((right_flux, strongest_index, strongest_index + 1))
        if not candidates:
            return [], None
        _flux, first_index, second_index = max(candidates, key=lambda item: item[0])
        pair = [ordered[first_index], ordered[second_index]]
        spacing = abs(float(pair[1]["x"]) - float(pair[0]["x"]))
        return pair, spacing

    def receiver_mesh_centroid_x(self, mesh_data, mesh_info: dict[str, object], sample_step: int = 1) -> tuple[float | None, float]:
        cols = int(mesh_info["cols"])
        rows = int(mesh_info["rows"])
        min_x = float(mesh_info["min_x"])
        max_x = float(mesh_info["max_x"])
        step = max(1, int(sample_step))
        weighted_x = 0.0
        flux = 0.0
        for ix in range(0, cols, step):
            x = self._mesh_axis_value(min_x, max_x, cols, ix)
            for iy in range(0, rows, step):
                value = float(mesh_data[ix, iy])
                if value <= 0.0 or math.isnan(value):
                    continue
                weighted_x += x * value
                flux += value
        if flux <= 0.0:
            return None, 0.0
        return weighted_x / flux, flux

    def trace_equivalent_point_source_centroid(
        self,
        source_name: str,
        x: float,
        y: float,
        z: float,
        alpha: float,
        cone_angle: float,
        receiver_name: str,
        mesh_info: dict[str, object],
    ) -> dict[str, float | None]:
        self.force_delete_source(source_name)
        actual_source = self.create_temporary_point_source(source_name, x, y, z)
        self.configure_point_source_alpha(actual_source, alpha, max(1.0, cone_angle))
        self.run_forward_trace_for_ns_grid(actual_source, str(mesh_info["receiver_name"]))
        mesh_data = self.read_receiver_illuminance_mesh(receiver_name, mesh_info)
        scan = self.analyze_receiver_mesh_profile(mesh_data, mesh_info, sample_step=max(1, int(mesh_info["rows"]) // 300))
        centroid_x, flux = self.receiver_mesh_centroid_x(mesh_data, mesh_info, sample_step=max(1, int(mesh_info["rows"]) // 500))
        return {
            "centroid_x": centroid_x,
            "flux": flux,
            "y_span": float(scan["y_span"]),
            "y_min": float(scan["y_min"]),
            "y_max": float(scan["y_max"]),
        }

    def measure_equivalent_point_source_period_x(
        self,
        receiver_name: str = "Eyebox_DummyPlane_Receiver",
        temp_source_name: str = "TMP_NS_EQUIV_POINT",
    ) -> dict[str, object]:
        self.ensure_model()
        self.refresh_pointer()
        grid_keys = self.list_ns_grid_keys()
        if not grid_keys:
            raise RuntimeError("No NS Ray Grid was found. Create NS rays first.")
        first_key = grid_keys[0]
        ns_name = self.db_name(first_key) or first_key
        x0 = float(self.db_get_float(first_key, "X", 0.0) or 0.0)
        y0 = float(self.db_get_float(first_key, "Y", 0.0) or 0.0)
        z0 = float(self.db_get_float(first_key, "Z", 0.0) or 0.0)
        cone_angle = float(self.db_get_float(first_key, "Subtended Angle", 30.0) or 30.0)
        original_mesh_info = self.receiver_mesh_info(receiver_name)
        actual_receiver_name = str(original_mesh_info["receiver_name"])
        source_states = {name: self.source_raytraceable_state(name) for name in self.source_names()}
        try:
            for source_name in source_states:
                self.set_source_raytraceable(source_name, False)
            self.force_delete_source(temp_source_name)

            source_name = self.create_temporary_point_source(temp_source_name, x0, y0, z0)
            fixed_alpha = 0.0
            best_result: dict[str, object] | None = None
            for x_scale in (1.0, 2.0, 4.0, 8.0):
                mesh_info = self.set_receiver_mesh_x_scale(actual_receiver_name, original_mesh_info, x_scale)
                self.configure_point_source_alpha(source_name, fixed_alpha, max(1.0, cone_angle))
                self.run_forward_trace_for_ns_grid(source_name, actual_receiver_name)
                mesh_data = self.read_receiver_illuminance_mesh(actual_receiver_name, mesh_info)
                final_scan = self.analyze_receiver_mesh_profile(mesh_data, mesh_info, sample_step=max(1, int(mesh_info["rows"]) // 300))
                centroids, periods = self.centroid_regions_from_mesh_profile(mesh_data, mesh_info)
                beam_pair, beam_spacing = self.adjacent_beam_pair_from_centroids(centroids)
                best_result = {
                    "ns_grid": ns_name,
                    "source": source_name,
                    "receiver": actual_receiver_name,
                    "alpha": fixed_alpha,
                    "cone_angle": cone_angle,
                    "receiver_x_scale": x_scale,
                    "receiver_min_x": mesh_info["min_x"],
                    "receiver_max_x": mesh_info["max_x"],
                    "receiver_min_y": mesh_info["min_y"],
                    "receiver_max_y": mesh_info["max_y"],
                    "y_span": final_scan["y_span"],
                    "y_min": final_scan["y_min"],
                    "y_max": final_scan["y_max"],
                    "centroids": centroids,
                    "periods": periods,
                    "period_median": self.median_value(periods),
                    "beam_pair": beam_pair,
                    "beam_spacing": beam_spacing,
                }
                if beam_spacing is not None and len(beam_pair) == 2:
                    return best_result
            if best_result is None:
                raise RuntimeError("Equivalent point source measurement produced no receiver data.")
            return best_result
        finally:
            for source_name, state in source_states.items():
                try:
                    self.set_source_raytraceable(source_name, str(state).strip().lower() == "yes")
                except Exception:
                    pass
            try:
                self.set_source_raytraceable(temp_source_name, True)
            except Exception:
                pass
            self.refresh_pointer()
