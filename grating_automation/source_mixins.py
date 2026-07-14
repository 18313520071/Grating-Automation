# -*- coding: utf-8 -*-
from __future__ import annotations

import math
import re
from .controller_support import *


class SourceMixin:
    @staticmethod
    def source_full_key(source_name: str) -> str:
        return f"LENS_MANAGER[1].ILLUM_MANAGER[Illumination Manager].SOURCES[Source List].CUBE_SURFACE_SOURCE[{source_name}]"

    def source_names(self) -> list[str]:
        self.refresh_pointer()
        names: list[str] = []
        try:
            source_list, status = self.lt.DbList("LENS_MANAGER[1]", "SOURCE", 0)
            if int(status) != 0:
                return names
            count = int(self.lt.ListSize(source_list, 0)[0])
            for index in range(1, count + 1):
                key = self.lt.ListAtPos(source_list, index, 0)[0]
                name, name_status = self.lt.DbGet(key, "Name", 0)
                if int(name_status) == 0 and str(name):
                    names.append(str(name))
        except Exception:
            pass
        return names

    def source_named_key(self, source_name: str) -> str:
        self.refresh_pointer()
        full_key = self.source_full_key(source_name)
        if self.db_key_exists(full_key):
            return full_key
        try:
            source_list, status = self.lt.DbList("LENS_MANAGER[1]", "SOURCE", 0)
            if int(status) != 0:
                return ""
            count = int(self.lt.ListSize(source_list, 0)[0])
            for index in range(1, count + 1):
                key = str(self.lt.ListAtPos(source_list, index, 0)[0])
                name, name_status = self.lt.DbGet(key, "Name", 0)
                if int(name_status) == 0 and str(name) == source_name:
                    return key
        except Exception:
            pass
        return ""

    def source_exists(self, source_name: str) -> bool:
        return bool(self.source_named_key(source_name))

    def delete_existing_source(self, source_name: str) -> None:
        self.refresh_pointer()
        for _ in range(20):
            source_key = self.source_named_key(source_name)
            if not source_key:
                return
            try:
                self.js.DeleteEntity(source_key)
            except Exception:
                try:
                    self.js.DeleteEntity(source_name)
                except Exception:
                    pass
            self.refresh_pointer()
        raise RuntimeError(f"Could not remove existing LightTools source: {source_name}")

    def rename_source(self, old_name: str, new_name: str) -> str:
        self.refresh_pointer()
        if old_name == new_name and self.source_exists(new_name):
            return new_name
        old_key = self.source_named_key(old_name)
        if not old_key:
            raise RuntimeError(f"Cannot rename source {old_name}: source key was not found")
        result = self.lt.DbSet(old_key, "Name", new_name, 0, 0)
        self._check(result, f"Rename source {old_name} to {new_name}")
        self.refresh_pointer()
        return new_name

    def source_key(self, source_name: str) -> str:
        source_key = self.source_named_key(source_name)
        if source_key:
            return source_key
        return source_name

    def source_surface_emitters(self, source_name: str) -> list[tuple[str, str]]:
        self.refresh_pointer()
        source_key = self.source_key(source_name)
        emitters: list[tuple[str, str]] = []
        seen: set[str] = set()
        for filter_name in ("SURFACE_EMITTER", "NATIVE_EMITTER"):
            try:
                emitter_list, status = self.lt.DbList(source_key, filter_name, 0)
            except Exception:
                continue
            if int(status) != 0:
                continue
            try:
                count = int(self.lt.ListSize(emitter_list, 0)[0])
            except Exception:
                continue
            for index in range(1, count + 1):
                try:
                    emitter_key = str(self.lt.ListAtPos(emitter_list, index, 0)[0])
                except Exception:
                    continue
                if not emitter_key or emitter_key in seen:
                    continue
                seen.add(emitter_key)
                name = ""
                try:
                    name_result = self.lt.DbGet(emitter_key, "Name", 0, 0, 0)
                    if isinstance(name_result, tuple) and int(name_result[1]) == 0:
                        name = str(name_result[0])
                except Exception:
                    pass
                emitters.append((emitter_key, name))

        for candidate in ("LeftSurface", "BackSurface", "TopSurface", "FrontSurface", "BottomSurface", "RightSurface"):
            for child_type in ("NATIVE_EMITTER", "SURFACE_EMITTER"):
                direct_key = f"{source_key}.{child_type}[{candidate}]"
                if direct_key not in seen and self.db_key_exists(direct_key):
                    seen.add(direct_key)
                    emitters.append((direct_key, candidate))
        return emitters

    @staticmethod
    def _surface_name_variants(surface_name: str) -> set[str]:
        variants = {surface_name, surface_name.replace("Surface", " Surface"), surface_name.replace("Surface", "")}
        return {item.strip().lower() for item in variants if item.strip()}

    def source_surface_emitter_key(self, source_name: str, surface_name: str = "RightSurface") -> str:
        variants = self._surface_name_variants(surface_name)
        available: list[tuple[str, str]] = []
        for attempt in range(8):
            available = self.source_surface_emitters(source_name)
            for emitter_key, name in available:
                normalized_name = name.strip().lower()
                if normalized_name in variants or f"[{surface_name}]" in emitter_key:
                    return emitter_key
            if attempt < 7:
                self.repaint()
                System.Threading.Thread.Sleep(150)

        if len(available) == 1:
            key, name = available[0]
            print(
                f"Warning: Source {source_name} did not expose {surface_name}; "
                f"using the only available emitter {name or key}."
            )
            return key

        available_names = ", ".join(name or key for key, name in available) or "none"
        raise RuntimeError(
            f"Source {source_name} does not contain surface emitter {surface_name}. "
            f"Available emitters: {available_names}"
        )

    def set_emitter_surface_grid(self, emitter_key: str, label: str) -> bool:
        fields = ["Surface Apodizer Type", "SurfaceApodizerType"]
        for field in fields:
            try:
                result = self.lt.DbSet(emitter_key, field, "Grid", 0, 0)
            except Exception as exc:
                print(f"Warning: Set {label}.{field}=Grid raised {exc}")
                continue
            if self._status_value(result) != 0:
                print(f"Warning: Set {label}.{field}=Grid failed, return code = {self._status_value(result)}")
                continue
            self.refresh_pointer()
            try:
                readback = self.lt.DbGet(emitter_key, field, 0, 0, 0)
            except Exception:
                readback = None
            if isinstance(readback, tuple) and len(readback) >= 2 and int(readback[1]) == 0:
                value = str(readback[0])
                if value.strip().lower() == "grid":
                    print(f"Set {label} spatial distribution to Grid via {field}.")
                    return True
                print(f"Warning: {label}.{field} readback is {value}, expected Grid.")
            else:
                print(f"Set {label} spatial distribution to Grid via {field}; readback was unavailable.")
                return True
        return False

    def lt_command_string(self, value: str) -> str:
        try:
            result = self.lt.api.Str(str(value))
            if isinstance(result, tuple):
                return str(result[0])
            return str(result)
        except Exception:
            return '"' + str(value).replace('\\', '\\\\').replace('\"', '\\"') + '"'

    @staticmethod
    def lt_command_literal(value: str) -> str:
        return '"' + str(value).replace('"', "'") + '"'

    def surface_grid_apodizer_key(self, emitter_key: str, source_name: str, surface_name: str) -> str:
        grid_list, status = self.lt.DbList(emitter_key, "SURFACE_GRID_APODIZER", 0)
        if int(status) != 0:
            raise RuntimeError(f"Could not list SurfaceGridApodizer for {source_name}.{surface_name}, status={status}")
        count = int(self.lt.ListSize(grid_list, 0)[0])
        if count < 1:
            raise RuntimeError(f"LightTools did not create a SurfaceGridApodizer for {source_name}.{surface_name}")
        return str(self.lt.ListAtPos(grid_list, 1, 0)[0])

    @staticmethod
    def spatial_grid_text_encoding(file_path: Path) -> str:
        sample = file_path.read_bytes()[:4096]
        if sample.startswith((b"\xff\xfe", b"\xfe\xff")):
            return "utf-16"
        if b"\x00" in sample[:128]:
            return "utf-16"
        try:
            sample.decode("utf-8-sig")
            return "utf-8-sig"
        except UnicodeDecodeError:
            return "mbcs"

    @staticmethod
    def numeric_tokens_from_line(line: str) -> list[float] | None:
        stripped = line.replace("\x00", "").strip()
        if not stripped or stripped.startswith(("#", "//", ";")):
            return []
        try:
            return [float(token) for token in stripped.split()]
        except ValueError:
            return None

    def read_plain_numeric_grid_file(self, file_path: Path, encoding: str):
        num_cols = None
        num_rows = 0
        value_min = math.inf
        value_max = -math.inf

        with file_path.open("r", encoding=encoding, errors="replace") as fh:
            for line in fh:
                values = self.numeric_tokens_from_line(line)
                if values is None:
                    raise ValueError(f"Spatial grid file contains a non-numeric data line: {line.strip()[:160]!r}")
                if not values:
                    continue
                if num_cols is None:
                    num_cols = len(values)
                elif len(values) != num_cols:
                    raise ValueError(
                        f"Spatial grid plain numeric rows are not rectangular: "
                        f"expected {num_cols} columns, got {len(values)}"
                    )
                num_rows += 1
                value_min = min(value_min, min(values))
                value_max = max(value_max, max(values))

        if not num_cols or num_rows <= 0:
            raise ValueError(f"Spatial grid file does not contain numeric grid data: {file_path}")

        mesh = System.Array.CreateInstance(System.Double, int(num_cols), int(num_rows))
        row = 0
        with file_path.open("r", encoding=encoding, errors="replace") as fh:
            for line in fh:
                values = self.numeric_tokens_from_line(line)
                if not values:
                    continue
                for col, value in enumerate(values):
                    mesh[col, row] = value
                row += 1

        return {
            "file": str(file_path),
            "cols": int(num_cols),
            "rows": int(num_rows),
            "x_min": 0.0,
            "y_min": 0.0,
            "x_max": float(num_cols - 1),
            "y_max": float(num_rows - 1),
            "value_min": value_min,
            "value_max": value_max,
            "mesh": mesh,
        }

    def read_surface_mesh_file(self, grid_file: str):
        file_path = Path(grid_file).expanduser().resolve()
        if not file_path.exists():
            raise FileNotFoundError(f"Spatial grid file was not found: {grid_file}")

        header_pattern = re.compile(
            r"^\ufeff?MESH\s*:\s+(\d+)\s+(\d+)\s+"
            r"([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s*$",
            re.IGNORECASE,
        )
        encoding = self.spatial_grid_text_encoding(file_path)
        with file_path.open("r", encoding=encoding, errors="replace") as fh:
            header = ""
            match = None
            for line in fh:
                candidate = line.replace("\x00", "").strip()
                if not candidate or candidate.startswith(("#", "//", ";")):
                    continue
                header = candidate
                match = header_pattern.match(header)
                break
            if not match:
                if self.numeric_tokens_from_line(header) is not None:
                    mesh_info = self.read_plain_numeric_grid_file(file_path, encoding)
                    print(
                        f"Read plain numeric spatial grid file without MESH header: "
                        f"{mesh_info['cols']} x {mesh_info['rows']}"
                    )
                    return mesh_info
                shown_header = header[:160] if header else "<empty file or only blank/comment lines>"
                raise ValueError(
                    "Spatial grid file could not be loaded through LightTools native file fields, "
                    "and fallback SetMeshData requires either a MESH header or a rectangular numeric matrix. "
                    "MESH header format: MESH: <columns> <rows> <xmin> <ymin> <xmax> <ymax>. "
                    f"File: {file_path}. First data line: {shown_header!r}"
                )

            num_cols = int(match.group(1))
            num_rows = int(match.group(2))
            x_min = float(match.group(3))
            y_min = float(match.group(4))
            x_max = float(match.group(5))
            y_max = float(match.group(6))
            if num_cols <= 0 or num_rows <= 0:
                raise ValueError(f"Invalid mesh dimensions: {num_cols} x {num_rows}")

            mesh = System.Array.CreateInstance(System.Double, num_cols, num_rows)
            col = 0
            row = 0
            value_min = math.inf
            value_max = -math.inf
            total_values = num_cols * num_rows
            for line in fh:
                if row >= num_rows:
                    break
                for token in line.replace("\x00", "").split():
                    value = float(token)
                    mesh[col, row] = value
                    value_min = min(value_min, value)
                    value_max = max(value_max, value)
                    col += 1
                    if col == num_cols:
                        col = 0
                        row += 1
                        if row >= num_rows:
                            break

            read_values = row * num_cols + col
            if read_values != total_values:
                raise ValueError(f"Spatial grid file ended early: read {read_values} values, expected {total_values}")

            return {
                "file": str(file_path),
                "cols": num_cols,
                "rows": num_rows,
                "x_min": x_min,
                "y_min": y_min,
                "x_max": x_max,
                "y_max": y_max,
                "value_min": value_min,
                "value_max": value_max,
                "mesh": mesh,
            }

    def import_surface_grid_mesh_data(self, grid_key: str, grid_file: str, label: str) -> bool:
        mesh_info = self.read_surface_mesh_file(grid_file)
        cols = int(mesh_info["cols"])
        rows = int(mesh_info["rows"])
        self._check(self.lt.DbSet(grid_key, "X_Dimension", cols, 0), f"Set {grid_key}.X_Dimension")
        self._check(self.lt.DbSet(grid_key, "Y_Dimension", rows, 0), f"Set {grid_key}.Y_Dimension")
        bounds = (
            ("MIN_X_BOUND", mesh_info["x_min"]),
            ("MIN_Y_BOUND", mesh_info["y_min"]),
            ("MAX_X_BOUND", mesh_info["x_max"]),
            ("MAX_Y_BOUND", mesh_info["y_max"]),
        )
        for field, value in bounds:
            self._warn_if_failed(self.lt.DbSet(grid_key, field, float(value), 0, 0), f"Set {grid_key}.{field}")
        result = self.extended_ltapi().SetMeshData(grid_key, mesh_info["mesh"], cols, rows, "ValueAtUI")
        self._check(result, f"SetMeshData {grid_key} ValueAtUI")
        print(
            f"Imported spatial grid into {label} via SetMeshData fallback: "
            f"{cols} x {rows}, value range {mesh_info['value_min']:g}..{mesh_info['value_max']:g}, "
            f"file bounds ({mesh_info['x_min']:g}, {mesh_info['y_min']:g}) - "
            f"({mesh_info['x_max']:g}, {mesh_info['y_max']:g})"
        )
        return True

    def set_grid_apodizer_file_path(self, grid_key: str, grid_file: str, label: str) -> bool:
        file_path = str(Path(grid_file).expanduser().resolve())
        object_command = r"\O" + self.lt_command_literal(grid_key)
        load_command = "LoadFileName=" + self.lt_command_literal(file_path)
        try:
            self.lt.Cmd(object_command)
            result = self.lt.Cmd(load_command)
            self.lt.Cmd(r"\Q")
        except Exception as exc:
            print(f"Warning: Native LightTools grid-file import for {label} raised {exc}")
        else:
            try:
                status = self._status_value(result)
            except Exception:
                status = 0 if str(result) == "ltStatusSuccess" else -1
            if status == 0:
                self.refresh_pointer()
                print(f"Imported spatial grid file for {label} via native LoadFileName: {file_path}")
                return True
            print(f"Warning: Native LoadFileName for {label} failed, return code = {status}")

        mode_fields = (
            "Data Source",
            "DataSource",
            "Input Method",
            "InputMethod",
            "Grid Source",
            "GridSource",
            "Source",
        )
        for field in mode_fields:
            for value in ("File", "External File", "User File", "Text File"):
                try:
                    self.lt.DbSet(grid_key, field, value, 0, 0)
                except Exception:
                    pass

        file_fields = (
            "File",
            "File Name",
            "Filename",
            "FileName",
            "Input File",
            "InputFile",
            "Grid File",
            "GridFile",
            "Grid Filename",
            "GridFilename",
            "Mesh File",
            "MeshFile",
            "Data File",
            "DataFile",
            "Source File",
            "SourceFile",
            "User File",
            "UserFile",
            "Spatial Grid File",
            "SpatialGridFile",
        )
        failures: list[str] = []
        for field in file_fields:
            try:
                result = self.lt.DbSet(grid_key, field, file_path, 0, 0)
                status = self._status_value(result)
            except Exception as exc:
                failures.append(f"{field}: {exc}")
                continue
            if status == 0:
                self.refresh_pointer()
                print(f"Imported spatial grid file for {label} via {field}: {file_path}")
                return True
            failures.append(f"{field}: status {status}")

        quoted_key = self.lt_command_string(grid_key)
        quoted_file = self.lt_command_string(file_path)
        commands = (
            f"ImportSurfaceGridApodizer {quoted_key} {quoted_file}",
            f"ImportSurfaceGrid {quoted_key} {quoted_file}",
            f"LoadSurfaceGrid {quoted_key} {quoted_file}",
            f"LoadSurfaceGridFile {quoted_key} {quoted_file}",
            f"LoadGridFile {quoted_key} {quoted_file}",
        )
        for command in commands:
            if self.lt_command(command, f"Load spatial grid file for {label}", warn=False):
                self.refresh_pointer()
                print(f"Imported spatial grid file for {label} via command: {command}")
                return True
            failures.append(f"{command}: failed")

        print("警告: LightTools 原生空间网格文件路径写入失败: " + "; ".join(failures[:8]))
        return False

    def import_surface_grid_file_to_mesh(
        self,
        source_name: str,
        surface_name: str,
        emitter_key: str,
        grid_file: str,
    ) -> bool:
        file_path = Path(grid_file).expanduser().resolve()
        if not file_path.exists():
            raise FileNotFoundError(f"Spatial grid file was not found: {grid_file}")
        grid_key = self.surface_grid_apodizer_key(emitter_key, source_name, surface_name)
        label = f"{source_name}.{surface_name}"
        if self.set_grid_apodizer_file_path(grid_key, str(file_path), label):
            return True
        raise RuntimeError(
            f"无法通过 LightTools 原生文件路径接口导入空间网格文件: {file_path}. "
            "已确认 LTAPI.SetMeshData 不适用于发光面的 SurfaceGridApodizer："
            "虽然接口返回成功，但 LightTools 内部网格数据仍为 0，效果与手动导入文件不同。"
            "请先在 LightTools 中手动导入该 txt，或提供一次 LightTools 脚本录制结果以便接入真正的原生导入命令。"
        )

    def configure_source_spatial_grid(self, source_name: str, grid_file: str = "", surface_name: str = "RightSurface") -> bool:
        preferred_key = self.source_surface_emitter_key(source_name, surface_name)
        attempts = [(preferred_key, surface_name)]
        for key, name in self.source_surface_emitters(source_name):
            if key != preferred_key:
                attempts.append((key, name or key))

        emitter_key = ""
        for candidate_key, label in attempts:
            if self.set_emitter_surface_grid(candidate_key, f"{source_name}.{label}"):
                emitter_key = candidate_key
                break
        if not emitter_key:
            available_names = ", ".join(name or key for key, name in self.source_surface_emitters(source_name)) or "none"
            raise RuntimeError(
                f"Could not set {source_name}.{surface_name} spatial distribution to Grid. "
                f"Available emitters: {available_names}"
            )

        if not grid_file:
            print(f"Set {source_name}.{surface_name} spatial distribution to Grid; no spatial grid file selected.")
            return True

        grid_file = str(Path(grid_file))
        if not Path(grid_file).exists():
            raise FileNotFoundError(f"Spatial grid file was not found: {grid_file}")

        return self.import_surface_grid_file_to_mesh(source_name, surface_name, emitter_key, grid_file)

    @staticmethod
    def safe_lighttools_file_stem(value: str) -> str:
        stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value).strip())
        return stem.strip("._") or "source"

    def source_spectrum_directory(self) -> Path:
        directory = Path(__file__).resolve().parent / "generated_lighttools_spectra"
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def write_monochromatic_sre_file(self, source_name: str, wavelength: float) -> Path:
        wavelength = float(wavelength)
        stem = self.safe_lighttools_file_stem(source_name)
        file_path = self.source_spectrum_directory() / f"{stem}_{wavelength:g}nm.sre"
        file_path.write_text(
            "\n".join(
                (
                    "dfat 1.0",
                    f"dataname: {stem}_{wavelength:g}nm",
                    "discrete",
                    "radiometric",
                    f"{wavelength:.12g} 1.0",
                    "",
                )
            ),
            encoding="ascii",
        )
        return file_path

    def set_source_monochromatic_wavelength(self, source_name: str, wavelength: float) -> Path:
        self.ensure_model()
        if not self.source_exists(source_name):
            raise RuntimeError(f"Cannot set spectrum: source {source_name} was not found")
        spectrum_file = self.write_monochromatic_sre_file(source_name, wavelength)
        result = self.js.SetSourceSpectralRegion(source_name, str(spectrum_file))
        self._check(result, f"Set {source_name} spectrum to {float(wavelength):g} nm")
        self.refresh_pointer()
        print(f"Set source {source_name} monochromatic spectrum to {float(wavelength):g} nm using {spectrum_file}.")
        return spectrum_file

    def apply_source_default_settings(self, source_name: str, params: RectangularSourceParams) -> None:
        aim_result = self.js.SetSourceAimSphere(
            source_name,
            params.aim_power_extent,
            params.draw_aim_entity,
            float(params.aim_alpha),
            float(params.aim_beta),
            float(params.aim_upper_angle),
            float(params.aim_lower_angle),
        )
        self._check_modified_count(
            aim_result,
            f"Set {source_name} aim sphere {params.aim_power_extent}, upper={params.aim_upper_angle:g}, lower={params.aim_lower_angle:g}",
        )
        raytrace_result = self.js.SetRayTraceable(source_name, params.ray_traceable)
        self._check_modified_count(raytrace_result, f"Set {source_name} ray traceable = {params.ray_traceable}")
        self.refresh_pointer()
        print(
            f"Set source {source_name} defaults: measured at/extent={params.aim_power_extent}, "
            f"aim upper={params.aim_upper_angle:g} deg, lower={params.aim_lower_angle:g} deg, "
            f"ray traceable={params.ray_traceable}."
        )

    def create_rectangular_aa_source(self, params: RectangularSourceParams) -> str:
        self.ensure_model()
        if params.width <= 0 or params.height <= 0 or params.thickness <= 0:
            raise ValueError("Block surface source width, height and thickness must be positive")
        if params.overwrite_existing:
            self.delete_existing_source(params.entity_name)
        elif self.source_exists(params.entity_name):
            raise RuntimeError(f"Source {params.entity_name} already exists; use another prefix or clear the prefix to overwrite")
        before_sources = set(self.source_names())
        result = self.js.MakeSourceSurfaceCube(
            params.thickness,
            params.width,
            params.height,
            "",
            0,
            0,
            0,
            0,
            0,
            1,
        )
        self._check(result, f"MakeSourceSurfaceCube {params.entity_name}")
        self.refresh_pointer()
        after_sources = self.source_names()
        created_candidates = [name for name in after_sources if name not in before_sources]
        source_name = created_candidates[-1] if created_candidates else str(self._out_value(result, ""))
        if not source_name or not self.source_exists(source_name):
            raise RuntimeError(f"MakeSourceSurfaceCube did not create a detectable source for {params.entity_name}")
        source_name = self.rename_source(source_name, params.entity_name)
        if params.x or params.y or params.z:
            self.move_entity(source_name, params.x, params.y, params.z)
        try:
            self.js.SetSourcePower(source_name, float(params.power), params.flux_units, "Automatic")
        except Exception as exc:
            print(f"Warning: SetSourcePower {source_name} failed: {exc}")
        self.refresh_pointer()
        self.apply_source_default_settings(source_name, params)
        self.configure_source_spatial_grid(source_name, params.spatial_grid_file, params.emitting_surface_name)
        print(
            f"Created AA block surface source {source_name}: "
            f"RightSurface face={params.width:g} x {params.height:g} mm, "
            f"source length={params.thickness:g} mm, position=({params.x:g}, {params.y:g}, {params.z:g})."
        )
        return source_name

    def create_rgb_template_sources(self, source_params: list[RectangularSourceParams]) -> list[str]:
        self.ensure_model()
        selected_names = {params.entity_name for params in source_params}
        wavelength_by_name = {name: wavelength for name, wavelength in RGB_SOURCE_TEMPLATES}
        overwrite_mode = all(params.overwrite_existing for params in source_params)
        if overwrite_mode:
            for template_name, _wavelength in RGB_SOURCE_TEMPLATES:
                if template_name not in selected_names:
                    self.delete_existing_source(template_name)
        created = []
        for params in source_params:
            source_name = self.create_rectangular_aa_source(params)
            wavelength = params.spectrum_wavelength or wavelength_by_name.get(source_name, 0.0)
            if wavelength:
                self.set_source_monochromatic_wavelength(source_name, wavelength)
            created.append(source_name)
        return created

    def apply_rgb_source_grid_files(self, grid_files: dict[str, str]) -> list[str]:
        applied = []
        failures = []
        for source_name, grid_file in grid_files.items():
            grid_file = (grid_file or "").strip()
            if not grid_file:
                continue
            try:
                self.configure_source_spatial_grid(source_name, grid_file, "RightSurface")
                applied.append(source_name)
            except Exception as exc:
                failures.append(f"{source_name}: {exc}")
                print(f"Warning: spatial grid import failed for {source_name}: {exc}")
        if failures:
            detail = "; ".join(failures)
            if applied:
                raise RuntimeError(f"Spatial grid import partially failed. Applied: {', '.join(applied)}. Failed: {detail}")
            raise RuntimeError(f"Spatial grid import failed: {detail}")
        return applied

    def rgb_wavelength_summary(self) -> str:
        try:
            wavelength_list, status = self.lt.DbList("LENS_MANAGER[1]", "WAVELENGTH", 0)
            if int(status) != 0:
                return ""
            count = int(self.lt.ListSize(wavelength_list, 0)[0])
            values = []
            for index in range(1, count + 1):
                key = self.lt.ListAtPos(wavelength_list, index, 0)[0]
                value, value_status = self.lt.DbGet(key, "Wavelength", 0)
                if int(value_status) == 0:
                    values.append(float(value))
            required = [wavelength for _name, wavelength in RGB_SOURCE_TEMPLATES]
            missing = [value for value in required if not any(abs(value - item) < 1e-6 for item in values)]
            if missing:
                return f"; 光源光谱已设置，但全局波长表缺少: {', '.join(f'{item:g}nm' for item in missing)}"
            return "; 光源光谱已设置: Red 610nm, Green 510nm, Blue 470nm"
        except Exception as exc:
            return f"; 已跳过波长检查: {exc}"

    def source_raytraceable_state(self, source_name: str) -> str:
        source_key = self.source_named_key(source_name)
        if not source_key:
            return "No"
        try:
            value, status = self.lt.DbGet(source_key, "RAYTRACEABLE", 0, 0, 0)
            if int(status) == 0 and str(value):
                return str(value)
        except Exception:
            pass
        try:
            value, status = self.lt.DbGet(source_key, "RayTraceable", 0, 0, 0)
            if int(status) == 0 and str(value):
                return str(value)
        except Exception:
            pass
        return "No"

    def set_source_raytraceable(self, source_name: str, enabled: bool) -> None:
        value = "Yes" if enabled else "No"
        try:
            self.js.SetRayTraceable(source_name, value)
        except Exception:
            source_key = self.source_named_key(source_name)
            if source_key:
                self.lt.DbSet(source_key, "RAYTRACEABLE", value, 0, 0)

    def force_delete_source(self, source_name: str) -> None:
        for _ in range(8):
            source_key = self.source_named_key(source_name)
            if not source_key:
                return
            for target, entity_type in ((source_name, "Source"), (source_name, ""), (source_key, "Source"), (source_key, "")):
                try:
                    if entity_type:
                        self.js.DeleteEntity2(target, entity_type)
                    else:
                        self.js.DeleteEntity(target)
                except Exception:
                    pass
            self.refresh_pointer()
        if self.source_named_key(source_name):
            print(f"Warning: temporary source {source_name} could not be deleted")

    def create_temporary_point_source(self, name: str, x: float, y: float, z: float) -> str:
        self.delete_existing_source(name)
        result = self.js.MakeSourcePoint(float(x), float(y), float(z), name)
        self._check(result, f"MakeSourcePoint {name}")
        source_name = str(self._out_value(result, name)) or name
        if source_name != name:
            source_name = self.rename_source(source_name, name)
        try:
            self.js.SetSourcePower(source_name, 1.0, "Watts", "Automatic")
        except Exception:
            pass
        self.set_source_raytraceable(source_name, True)
        self.refresh_pointer()
        return source_name

    def configure_point_source_alpha(self, source_name: str, alpha: float, cone_angle: float) -> None:
        result = self.js.SetSourceAimSphere(
            source_name,
            "Aim Region",
            "No",
            float(alpha),
            0.0,
            0.0,
            float(cone_angle),
        )
        self._check_modified_count(result, f"Set {source_name} aim sphere alpha={alpha:g}")
