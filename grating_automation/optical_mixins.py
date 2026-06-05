# -*- coding: utf-8 -*-
from __future__ import annotations

import re
from .controller_support import *


class OpticalModelMixin:
    def solid_names_with_keys(self) -> dict[str, str]:
        self.refresh_pointer()
        solids: dict[str, str] = {}
        try:
            solid_list, status = self.lt.DbList("LENS_MANAGER[1]", "SOLID", 0)
            if int(status) != 0:
                return solids
            count = int(self.lt.ListSize(solid_list, 0)[0])
            for index in range(1, count + 1):
                key = str(self.lt.ListAtPos(solid_list, index, 0)[0])
                name = ""
                try:
                    name_result = self.lt.DbGet(key, "Name", 0, 0, 0)
                    if isinstance(name_result, tuple) and int(name_result[1]) == 0:
                        name = str(name_result[0])
                except Exception:
                    pass
                if name:
                    solids[name] = key
        except Exception:
            pass
        return solids

    def model_object_names_with_keys(self) -> dict[str, str]:
        self.refresh_pointer()
        objects: dict[str, str] = {}
        filters = (
            "SOLID",
            "Solid",
            "SURFACE",
            "Surface",
            "SHEET",
            "Sheet",
            "CAD_PART",
            "CAD Part",
            "CAD_FILE",
            "CAD File",
            "ENTITY",
            "Entity",
            "MESH",
            "Mesh",
        )
        for root_key in ("LENS_MANAGER[1]", "COMPONENTS[1]"):
            for filter_name in filters:
                try:
                    item_list, status = self.lt.DbList(root_key, filter_name, 0)
                except Exception:
                    continue
                if int(status) != 0:
                    continue
                try:
                    count = int(self.lt.ListSize(item_list, 0)[0])
                except Exception:
                    continue
                for index in range(1, count + 1):
                    try:
                        key = str(self.lt.ListAtPos(item_list, index, 0)[0])
                    except Exception:
                        continue
                    name = ""
                    try:
                        result = self.lt.DbGet(key, "Name", 0, 0, 0)
                        if isinstance(result, tuple) and int(result[1]) == 0:
                            name = str(result[0]).strip()
                    except Exception:
                        pass
                    if name:
                        objects[name] = key
        return objects

    def imported_solid_names(self) -> set[str]:
        generated_names = {item[2] for item in DEFAULT_LAYERS} | {
            "LCD_05_Grating",
            "DummyPlane",
            "Eyebox_DummyPlane_Receiver",
            "Red",
            "Green",
            "Blue",
        }
        names = set(self.solid_names_with_keys()) | set(self.model_object_names_with_keys())
        return {name for name in names if name not in generated_names}

    def surface_details_for_solid(self, solid_key: str) -> list[tuple[str, str]]:
        details: list[tuple[str, str]] = []
        for surface_filter in ("Surface", "SURFACE"):
            try:
                surface_list, status = self.lt.DbList(solid_key, surface_filter, 0)
            except Exception:
                continue
            if int(status) != 0:
                continue
            try:
                count = int(self.lt.ListSize(surface_list, 0)[0])
            except Exception:
                continue
            for index in range(1, count + 1):
                try:
                    surface_key = str(self.lt.ListAtPos(surface_list, index, 0)[0])
                except Exception:
                    continue
                try:
                    surface_name = str(self.lt.DbGet(surface_key, "Name", 0, 0, 0)[0])
                except Exception:
                    surface_name = ""
                details.append((surface_name, surface_key))
            if details:
                break
        return details

    def surface_zone_details_for_solid(self, solid_key: str) -> list[tuple[str, str, str]]:
        details: list[tuple[str, str, str]] = []
        for surface_filter in ("Surface", "SURFACE"):
            try:
                surface_list, status = self.lt.DbList(solid_key, surface_filter, 0)
            except Exception:
                continue
            if int(status) != 0:
                continue
            try:
                count = int(self.lt.ListSize(surface_list, 0)[0])
            except Exception:
                continue
            for index in range(1, count + 1):
                try:
                    surface_key = str(self.lt.ListAtPos(surface_list, index, 0)[0])
                except Exception:
                    continue
                try:
                    surface_name = str(self.lt.DbGet(surface_key, "Name", 0, 0, 0)[0])
                except Exception:
                    continue
                try:
                    zone_list, zone_status = self.lt.DbList(surface_key, "ZONE", 0)
                except Exception:
                    continue
                if int(zone_status) != 0:
                    continue
                try:
                    zone_count = int(self.lt.ListSize(zone_list, 0)[0])
                except Exception:
                    continue
                for zone_index in range(1, zone_count + 1):
                    try:
                        zone_key = str(self.lt.ListAtPos(zone_list, zone_index, 0)[0])
                    except Exception:
                        continue
                    try:
                        zone_name = str(self.lt.DbGet(zone_key, "Name", 0, 0, 0)[0])
                    except Exception:
                        zone_name = "BareSurface"
                    details.append((surface_name, zone_name or "BareSurface", zone_key))
            if details:
                break
        return details

    def zone_details_for_object(self, object_key: str) -> list[tuple[str, str, str]]:
        details = self.surface_zone_details_for_solid(object_key)
        if details:
            return details
        direct_details: list[tuple[str, str, str]] = []
        for zone_filter in ("ZONE", "Zone"):
            try:
                zone_list, status = self.lt.DbList(object_key, zone_filter, 0)
            except Exception:
                continue
            if int(status) != 0:
                continue
            try:
                zone_count = int(self.lt.ListSize(zone_list, 0)[0])
            except Exception:
                continue
            for zone_index in range(1, zone_count + 1):
                try:
                    zone_key = str(self.lt.ListAtPos(zone_list, zone_index, 0)[0])
                except Exception:
                    continue
                try:
                    zone_name = str(self.lt.DbGet(zone_key, "Name", 0, 0, 0)[0])
                except Exception:
                    zone_name = "BareSurface"
                direct_details.append(("", zone_name or "BareSurface", zone_key))
            if direct_details:
                return direct_details
        return []

    def surface_zone_names_for_solid(self, solid_key: str) -> list[tuple[str, str]]:
        pairs: list[tuple[str, str]] = []
        for surface_filter in ("Surface", "SURFACE"):
            try:
                surface_list, status = self.lt.DbList(solid_key, surface_filter, 0)
            except Exception:
                continue
            if int(status) != 0:
                continue
            count = int(self.lt.ListSize(surface_list, 0)[0])
            for index in range(1, count + 1):
                surface_key = str(self.lt.ListAtPos(surface_list, index, 0)[0])
                try:
                    surface_name = str(self.lt.DbGet(surface_key, "Name", 0, 0, 0)[0])
                except Exception:
                    continue
                try:
                    zone_list, zone_status = self.lt.DbList(surface_key, "ZONE", 0)
                except Exception:
                    continue
                if int(zone_status) != 0:
                    continue
                zone_count = int(self.lt.ListSize(zone_list, 0)[0])
                for zone_index in range(1, zone_count + 1):
                    zone_key = str(self.lt.ListAtPos(zone_list, zone_index, 0)[0])
                    try:
                        zone_name = str(self.lt.DbGet(zone_key, "Name", 0, 0, 0)[0])
                    except Exception:
                        zone_name = "BareSurface"
                    pairs.append((surface_name, zone_name or "BareSurface"))
            if pairs:
                break
        return pairs

    def set_surface_zone_optical_role(self, solid_name: str, surface_name: str, zone_name: str, role: str) -> bool:
        role = (role or "reflect").strip().lower()
        if role == "reflect":
            result = self.js.SetSurfaceProperties(
                solid_name,
                surface_name,
                zone_name,
                "Reflectance",
                "Reflective",
                100.0,
                0.0,
            )
        elif role == "absorb":
            result = self.js.SetSurfaceProperties(
                solid_name,
                surface_name,
                zone_name,
                "Reflectance",
                "Optical Absorber",
                0.0,
                0.0,
            )
        else:
            raise ValueError("角色只能填 reflect 或 absorb")
        ok = self._status_value(result) == 0
        if not ok:
            print(
                f"Warning: Set optical role {role} failed for "
                f"{solid_name}.{surface_name}.{zone_name}, return code = {self._status_value(result)}"
            )
        return ok

    @staticmethod
    def normalized_lighttools_name(text: str) -> str:
        value = str(text or "").lower()
        value = re.sub(r"\.[0-9]+$", "", value)
        return re.sub(r"[^0-9a-zA-Z_\u4e00-\u9fff]+", "", value)

    def matched_model_property_name(self, object_name: str, property_names: set[str] | None = None) -> str:
        if property_names is None:
            property_names = self.model_property_names()
        object_token = self.normalized_lighttools_name(object_name)
        if not object_token:
            return ""
        normalized_properties = {
            self.normalized_lighttools_name(property_name): property_name
            for property_name in property_names
            if self.normalized_lighttools_name(property_name)
        }
        if object_token in normalized_properties:
            return normalized_properties[object_token]
        candidates = [
            property_name
            for property_token, property_name in normalized_properties.items()
            if property_token and (property_token in object_token or object_token in property_token)
        ]
        if not candidates:
            return ""
        return sorted(candidates, key=lambda name: len(self.normalized_lighttools_name(name)), reverse=True)[0]

    def db_set_first_success(
        self,
        key: str,
        fields: tuple[str, ...],
        values: tuple[object, ...],
        action: str,
        warn: bool = True,
    ) -> bool:
        for field in fields:
            for value in values:
                try:
                    result = self.lt.DbSet(key, field, value, 0, 0)
                except Exception:
                    continue
                if self._status_value(result) == 0:
                    return True
        if warn:
            print(f"Warning: {action} failed for {key}; tried fields={fields}")
        return False

    def set_zone_model_property(self, zone_key: str, property_name: str) -> bool:
        property_key = self.model_property_keys_by_name().get(property_name, "")
        values: tuple[object, ...] = (property_name, property_key) if property_key else (property_name,)
        return self.db_set_first_success(
            zone_key,
            (
                "Optical Property",
                "OpticalProperty",
                "Optical Properties",
                "OpticalProperties",
                "Model Property",
                "ModelProperty",
                "Model Properties",
                "Surface Property",
                "SurfaceProperty",
                "Surface Properties",
                "Property",
                "PropertyName",
                "OpticalPropertyName",
                "Property Key",
            ),
            values,
            f"Set zone model property to {property_name}",
        )

    def apply_matched_optical_properties_to_solids(self, solid_names: list[str] | set[str]) -> int:
        self.refresh_pointer()
        property_names = self.model_property_names()
        if not property_names:
            print("Warning: no LightTools model properties are available for name matching")
            return 0
        object_map = self.solid_names_with_keys() | self.model_object_names_with_keys()
        modified = 0
        for solid_name in solid_names:
            object_key = object_map.get(solid_name)
            if not object_key:
                continue
            property_name = self.matched_model_property_name(solid_name, property_names)
            if not property_name:
                print(f"No same-name optical property matched imported part: {solid_name}")
                continue
            zone_modified = 0
            zone_details = self.zone_details_for_object(object_key)
            if not zone_details and self.set_zone_model_property(object_key, property_name):
                modified += 1
                zone_modified += 1
            for _surface_name, _zone_name, zone_key in zone_details:
                if self.set_zone_model_property(zone_key, property_name):
                    modified += 1
                    zone_modified += 1
            print(f"Matched optical property: {solid_name} -> {property_name}; zones={zone_modified}")
        if modified:
            self.repaint()
        return modified

    def set_double_sided_ray_trace_fields(self, key: str, label: str) -> bool:
        return self.db_set_first_success(
            key,
            (
                "DOUBLESIDEDNESS",
                "DoubleSidedness",
                "Double Sidedness",
                "Ray Traceable On Both Sides",
                "RayTraceableOnBothSides",
                "Ray Trace Both Sides",
                "RayTraceBothSides",
                "Trace Rays On Both Sides",
                "TraceRaysOnBothSides",
                "Trace Both Sides",
                "TraceBothSides",
                "Trace On Both Sides",
                "TraceOnBothSides",
                "Both Sides Ray Trace",
                "BothSidesRayTrace",
                "Double Sided Ray Trace",
                "DoubleSidedRayTrace",
                "Double-Side Ray Trace",
                "DoubleSideRayTrace",
                "Double Sided",
                "Double-Sided",
                "DoubleSided",
                "Two Sided",
                "Two-Sided",
                "TwoSided",
                "Two Sided Ray Trace",
                "TwoSidedRayTrace",
                "Ray Trace Double Sided",
                "RayTraceDoubleSided",
                "Ray Trace From Both Sides",
                "RayTraceFromBothSides",
                "Ray Trace Direction",
            ),
            ("Yes", "True", "On", "Both", "Both Sides", 1, True),
            f"Enable double-sided ray tracing for {label}",
            warn=False,
        )

    def set_ray_trace_acceleration_fields(self, key: str, label: str) -> bool:
        override_set = self.db_set_first_success(
            key,
            ("OVERRIDERTAPREFERENCE", "Override RTA Preference", "OverrideRTAPreference"),
            ("Yes", "True", 1, True),
            f"Enable local ray trace settings for {label}",
            warn=False,
        )
        mode_set = self.db_set_first_success(
            key,
            ("PRECISE MODE", "Precise Mode", "PreciseMode"),
            ("Accelerated",),
            f"Set ray trace mode to accelerated for {label}",
            warn=False,
        )
        if override_set and mode_set:
            return True
        return self.db_set_first_success(
            key,
            (
                "Ray Trace Acceleration",
                "RayTraceAcceleration",
                "Use Ray Trace Acceleration",
                "UseRayTraceAcceleration",
                "Accelerate Ray Trace",
                "AccelerateRayTrace",
                "Fast Ray Trace",
                "FastRayTrace",
                "Ray Traceable Acceleration",
                "RayTraceableAcceleration",
            ),
            ("Yes", "True", 1, True),
            f"Enable ray trace acceleration for {label}",
            warn=False,
        )

    def configure_double_sided_ray_tracing(self, object_names: list[str] | set[str] | None = None) -> int:
        solid_map = self.solid_names_with_keys()
        object_map = self.model_object_names_with_keys()
        if object_names is None:
            candidate_names = sorted(set(solid_map) | set(object_map))
        else:
            candidate_names = sorted(set(object_names))

        configured = 0
        for object_name in candidate_names:
            object_key = solid_map.get(object_name) or object_map.get(object_name)
            if not object_key:
                continue
            try:
                self.js.SetRayTraceable(object_name, "Yes")
            except Exception:
                pass

            touched = False
            if self.set_ray_trace_acceleration_fields(object_key, object_name):
                touched = True
            if self.set_double_sided_ray_trace_fields(object_key, object_name):
                touched = True
            if touched:
                configured += 1
        if configured:
            self.repaint()
        return configured

    def configure_imported_sheet_tracing(self, object_names: list[str] | set[str]) -> int:
        return self.configure_double_sided_ray_tracing(object_names)

    def apply_optical_role_to_solids(self, solid_names: list[str] | set[str], role: str) -> int:
        self.refresh_pointer()
        solid_map = self.solid_names_with_keys()
        modified = 0
        for solid_name in solid_names:
            solid_key = solid_map.get(solid_name)
            if not solid_key:
                continue
            for surface_name, zone_name in self.surface_zone_names_for_solid(solid_key):
                if self.set_surface_zone_optical_role(solid_name, surface_name, zone_name, role):
                    modified += 1
        if modified:
            self.repaint()
        return modified

    def fallback_transmitting_property_name(self, property_names: set[str] | None = None) -> str:
        if property_names is None:
            property_names = self.model_property_names()
        normalized = {
            self.normalized_lighttools_name(name): name
            for name in property_names
            if self.normalized_lighttools_name(name)
        }
        for token in ("transmitting", "transmit", "transmission"):
            if token in normalized:
                return normalized[token]
        for token, name in normalized.items():
            if "transmit" in token or "transmission" in token:
                return name
        return "Transmitting"

    def apply_model_property_to_solids(self, solid_names: list[str] | set[str], property_name: str) -> int:
        if not property_name:
            return 0
        object_map = self.solid_names_with_keys() | self.model_object_names_with_keys()
        modified = 0
        for solid_name in solid_names:
            object_key = object_map.get(solid_name)
            if not object_key:
                continue
            zone_modified = 0
            zone_details = self.zone_details_for_object(object_key)
            if not zone_details and self.set_zone_model_property(object_key, property_name):
                modified += 1
                zone_modified += 1
            for _surface_name, _zone_name, zone_key in zone_details:
                if self.set_zone_model_property(zone_key, property_name):
                    modified += 1
                    zone_modified += 1
            print(f"Fallback optical property: {solid_name} -> {property_name}; zones={zone_modified}")
        if modified:
            self.repaint()
        return modified

    def apply_named_or_role_optical_properties_to_solids(self, solid_names: list[str] | set[str], role: str) -> int:
        self.load_project_resource_libraries()
        role = (role or "auto").strip().lower()
        if role in {"name", "named", "match", "absorbtion", "absorption"}:
            role = "auto"
        if role not in {"auto", "reflect", "absorb"}:
            raise ValueError("role must be auto, reflect or absorb")

        self.refresh_pointer()
        property_names = self.model_property_names()
        object_map = self.solid_names_with_keys() | self.model_object_names_with_keys()
        unmatched: list[str] = []
        modified = 0
        for solid_name in solid_names:
            object_key = object_map.get(solid_name)
            if not object_key:
                continue
            property_name = self.matched_model_property_name(solid_name, property_names)
            if not property_name:
                unmatched.append(solid_name)
                continue
            zone_modified = 0
            zone_details = self.zone_details_for_object(object_key)
            if not zone_details and self.set_zone_model_property(object_key, property_name):
                modified += 1
                zone_modified += 1
            for _surface_name, _zone_name, zone_key in zone_details:
                if self.set_zone_model_property(zone_key, property_name):
                    modified += 1
                    zone_modified += 1
            print(f"Matched optical property: {solid_name} -> {property_name}; zones={zone_modified}")

        if unmatched:
            print(f"No same-name optical property matched: {', '.join(unmatched[:8])}" + (" ..." if len(unmatched) > 8 else ""))
            if role in {"reflect", "absorb"}:
                modified += self.apply_optical_role_to_solids(unmatched, role)
            else:
                fallback_property = self.fallback_transmitting_property_name(property_names)
                modified += self.apply_model_property_to_solids(unmatched, fallback_property)
        if modified:
            self.repaint()
        return modified

    def import_optical_model_file(self, file_path: str, role: str = "auto") -> tuple[list[str], int]:
        self.ensure_model()
        self.load_project_resource_libraries()
        path = Path(file_path).expanduser().resolve()
        if not path.exists():
            raise FileNotFoundError(f"Optical model file does not exist: {path}")
        suffix = path.suffix.lower()
        quoted_path = self.lt_command_string(str(path))
        if suffix == ".catpart":
            command = f"ImportCATIAv5File {quoted_path} 1 1 1"
        elif suffix in {".stp", ".step"}:
            command = f"ImportSTEPFile {quoted_path} 1 1 0 1 0"
        else:
            raise ValueError("Only .CATPart, .stp and .step optical model files are supported")

        before_solids = set(self.solid_names_with_keys())
        before_objects = set(self.model_object_names_with_keys())
        if not self.lt_command(command, f"Import optical model {path.name}", warn=True):
            raise RuntimeError(f"LightTools import failed: {path.name}")
        System.Threading.Thread.Sleep(300)
        self.refresh_pointer()
        after_solids = set(self.solid_names_with_keys())
        after_objects = set(self.model_object_names_with_keys())
        imported = sorted(after_solids - before_solids)
        imported_objects = sorted(after_objects - before_objects)
        imported_targets = sorted(set(imported) | set(imported_objects))
        modified = self.apply_named_or_role_optical_properties_to_solids(imported_targets, role) if imported_targets else 0
        double_sided_configured = self.configure_double_sided_ray_tracing(imported_targets) if imported_targets else 0
        self.repaint()
        print(
            f"Imported optical model {path.name}; role={role}; "
            f"new solids={len(imported)}; new objects={len(imported_objects)}; "
            f"optical zones modified={modified}; double-sided tracing configured={double_sided_configured}"
        )
        return imported_targets, modified

    @staticmethod
    def project_directory() -> Path:
        # Resource folders live beside build_lighttools_model.py, one level above this package.
        return Path(__file__).resolve().parent.parent

    @classmethod
    def first_existing_resource_directory(cls, *names: str) -> Path | None:
        base = cls.project_directory()
        for name in names:
            path = base / name
            if path.exists() and path.is_dir():
                return path
        return None

    @staticmethod
    def _nonempty_resource_files(directory: Path | None, suffixes: tuple[str, ...] = ()) -> list[Path]:
        if directory is None:
            return []
        files: list[Path] = []
        normalized_suffixes = tuple(item.lower() for item in suffixes)
        for path in sorted(directory.rglob("*")):
            if not path.is_file():
                continue
            if normalized_suffixes and path.suffix.lower() not in normalized_suffixes:
                continue
            if path.name.startswith("~") or path.name.startswith("."):
                continue
            files.append(path)
        return files

    @staticmethod
    def optical_property_name_from_opr(path: Path) -> str:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
            match = re.search(r'setName:\s*"([^"]+)"', text)
            if match and match.group(1).strip():
                return match.group(1).strip()
        except Exception:
            pass
        stem = path.stem
        if "." in stem:
            stem = stem.split(".", 1)[0]
        return stem or path.stem

    @staticmethod
    def material_name_from_mat(path: Path) -> str:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
            match = re.search(r'setName:\s*"([^"]+)"', text)
            if match and match.group(1).strip():
                return match.group(1).strip()
        except Exception:
            pass
        stem = path.stem
        if "." in stem:
            stem = stem.split(".", 1)[0]
        return stem or path.stem

    def material_names(self) -> set[str]:
        self.refresh_pointer()
        names: set[str] = set()
        try:
            material_list, status = self.lt.DbList("LENS_MANAGER[1]", "MATERIAL", 0)
            if int(status) != 0:
                return names
            count = int(self.lt.ListSize(material_list, 0)[0])
            for index in range(1, count + 1):
                key = str(self.lt.ListAtPos(material_list, index, 0)[0])
                result = self.lt.DbGet(key, "Name", 0, 0, 0)
                if isinstance(result, tuple) and int(result[1]) == 0 and str(result[0]):
                    names.add(str(result[0]))
        except Exception:
            pass
        return names

    def load_material_library_files(self) -> list[str]:
        directory = self.first_existing_resource_directory("\u6750\u6599", "grating_materials")
        loaded: list[str] = []
        for path in self._nonempty_resource_files(directory, (".mat",)):
            material_name = self.material_name_from_mat(path)
            try:
                result = self.js.LoadMaterial(str(path))
            except Exception as exc:
                print(f"Warning: LoadMaterial {path.name} failed: {exc}")
                continue
            rc = self._status_value(result)
            if rc == 0 or material_name in self.material_names():
                loaded.append(material_name)
            else:
                print(f"Warning: LoadMaterial {path.name} failed, return code = {rc}")
        return loaded

    def model_property_keys_by_name(self) -> dict[str, str]:
        self.refresh_pointer()
        properties: dict[str, str] = {}
        try:
            property_list, status = self.lt.DbList("LENS_MANAGER[1]", "PROPERTY", 0)
            if int(status) != 0:
                return properties
            count = int(self.lt.ListSize(property_list, 0)[0])
            for index in range(1, count + 1):
                key = str(self.lt.ListAtPos(property_list, index, 0)[0])
                result = self.lt.DbGet(key, "Name", 0, 0, 0)
                if isinstance(result, tuple) and int(result[1]) == 0 and str(result[0]):
                    properties[str(result[0])] = key
        except Exception:
            pass
        return properties

    def model_property_names(self) -> set[str]:
        self.refresh_pointer()
        names: set[str] = set()
        try:
            property_list, status = self.lt.DbList("LENS_MANAGER[1]", "PROPERTY", 0)
            if int(status) != 0:
                return names
            count = int(self.lt.ListSize(property_list, 0)[0])
            for index in range(1, count + 1):
                key = str(self.lt.ListAtPos(property_list, index, 0)[0])
                result = self.lt.DbGet(key, "Name", 0, 0, 0)
                if isinstance(result, tuple) and int(result[1]) == 0 and str(result[0]):
                    names.add(str(result[0]))
        except Exception:
            pass
        return names

    def ensure_model_property_exists(self, property_name: str) -> None:
        property_name = str(property_name).strip()
        if not property_name:
            raise ValueError("模型属性名称不能为空")
        if property_name in self.model_property_names():
            return
        try:
            OPUtilities.AddNewOpticalProperty(self.lt.api, property_name)
        except Exception as exc:
            raise RuntimeError(f"创建模型属性 {property_name} 失败: {exc}") from exc
        self.refresh_pointer()
        if property_name not in self.model_property_names():
            raise RuntimeError(f"创建模型属性 {property_name} 后未能在模型属性列表中读回")

    def load_optical_property_files(self) -> list[str]:
        directory = self.first_existing_resource_directory("\u5149\u5b66\u5c5e\u6027", "grating_optical properties")
        loaded: list[str] = []
        loader = LTJS_SmoothOptical()
        for path in self._nonempty_resource_files(directory, (".opr",)):
            property_name = self.optical_property_name_from_opr(path)
            try:
                self.ensure_model_property_exists(property_name)
                result = loader.LoadOPRToProperty(self.lt.api, property_name, str(path))
            except Exception as exc:
                print(f"Warning: LoadOPRToProperty {path.name} failed: {exc}")
                continue
            rc = self._status_value(result)
            if rc == 0 and property_name in self.model_property_names():
                loaded.append(property_name)
            else:
                print(f"Warning: LoadOPRToProperty {property_name} failed, return code = {rc}")
        return loaded

    def load_project_resource_libraries(self) -> tuple[list[str], list[str]]:
        materials = self.load_material_library_files()
        optical_properties = self.load_optical_property_files()
        if materials or optical_properties:
            print(
                "Loaded project resource libraries: "
                f"materials={materials or 'none'}, optical_properties={optical_properties or 'none'}"
            )
        else:
            print("No project material or optical-property resource files were found to load.")
        self.refresh_pointer()
        return materials, optical_properties

    def coordinate_system_names_with_keys(self) -> dict[str, str]:
        self.refresh_pointer()
        systems: dict[str, str] = {}
        for root_key in ("LENS_MANAGER[1]", "COMPONENTS[1]"):
            try:
                cs_list, status = self.lt.DbList(root_key, "COORDINATE_SYSTEM", 0)
            except Exception:
                continue
            if int(status) != 0:
                continue
            try:
                count = int(self.lt.ListSize(cs_list, 0)[0])
            except Exception:
                continue
            for index in range(1, count + 1):
                try:
                    key = str(self.lt.ListAtPos(cs_list, index, 0)[0])
                    name = str(self.lt.DbGet(key, "Name", 0, 0, 0)[0])
                except Exception:
                    continue
                if name and name not in systems:
                    systems[name] = key
        return systems

    def find_coordinate_system_key(self, name_hint: str = "eyebox") -> tuple[str, str]:
        systems = self.coordinate_system_names_with_keys()
        if not systems:
            raise RuntimeError("当前档案没有识别到导入坐标系")
        hint = (name_hint or "eyebox").strip().lower()
        for name, key in systems.items():
            if name.lower() == hint:
                return name, key
        for name, key in systems.items():
            if hint in name.lower():
                return name, key
        available = ", ".join(systems) or "none"
        raise RuntimeError(f"没有找到包含 {name_hint!r} 的坐标系；当前坐标系: {available}")

    def coordinate_system_pose(self, coord_key: str) -> tuple[float, float, float, float, float, float]:
        values: list[float] = []
        for field in ("X", "Y", "Z", "Alpha", "Beta", "Gamma"):
            result = self.lt.DbGet(coord_key, field, 0, 0, 0)
            if not isinstance(result, tuple) or int(result[1]) != 0:
                raise RuntimeError(f"无法读取坐标系字段 {field}")
            values.append(float(result[0]))
        return values[0], values[1], values[2], values[3], values[4], values[5]

    def set_entity_pose(
        self,
        entity_name: str,
        x: float,
        y: float,
        z: float,
        alpha: float = 0.0,
        beta: float = 0.0,
        gamma: float = 0.0,
    ) -> None:
        for field, value in (
            ("X", x),
            ("Y", y),
            ("Z", z),
            ("Alpha", alpha),
            ("Beta", beta),
            ("Gamma", gamma),
        ):
            self._check(self.lt.DbSet(entity_name, field, float(value), 0, 0), f"Set {entity_name}.{field}")
        self.refresh_pointer()

    def create_dummy_plane_receiver(
        self,
        plane_name: str,
        receiver_name: str,
        x: float,
        y: float,
        z: float,
        alpha: float,
        beta: float,
        gamma: float,
        width: float,
        height: float,
    ) -> str:
        self.delete_existing_named_entity(receiver_name)
        self.delete_existing_named_entity(plane_name)
        result = self.js.MakeDummyPlane(
            float(x),
            float(y),
            float(z),
            0.0,
            0.0,
            1.0,
            "No",
            "Rectangle",
            float(width),
            float(height),
            plane_name,
            0.0,
            0.0,
            0.0,
        )
        self._check(result, f"MakeDummyPlane {plane_name}")
        actual_plane_name = str(self._out_value(result, plane_name)) or plane_name
        self.refresh_pointer()
        self.set_entity_pose(actual_plane_name, x, y, z, alpha, beta, gamma)
        receiver_result = self.js.MakeReceiver(actual_plane_name, "", receiver_name)
        self._check(receiver_result, f"MakeReceiver {receiver_name}")
        actual_receiver_name = str(self._out_value(receiver_result, receiver_name)) or receiver_name
        self.refresh_pointer()
        print(
            f"Created dummy-plane receiver {actual_receiver_name}: plane={actual_plane_name}, "
            f"size={width:g} x {height:g} mm, center=({x:g}, {y:g}, {z:g}), "
            f"angles=({alpha:g}, {beta:g}, {gamma:g})."
        )
        return actual_receiver_name

    def create_eyebox_receiver_from_coordinate(
        self,
        coord_hint: str = "eyebox",
        width: float = 300.0,
        height: float = 300.0,
        thickness: float = 0.01,
    ) -> tuple[str, str]:
        self.ensure_model()
        coord_name, coord_key = self.find_coordinate_system_key(coord_hint or "eyebox")
        x, y, z, alpha, beta, gamma = self.coordinate_system_pose(coord_key)
        receiver_name = self.create_dummy_plane_receiver(
            "DummyPlane",
            "Eyebox_DummyPlane_Receiver",
            x,
            y,
            z,
            alpha,
            beta,
            gamma,
            width,
            height,
        )
        self.repaint()
        print(
            f"Created eyebox receiver on DummyPlane from coordinate system {coord_name}: "
            f"origin=({x:g}, {y:g}, {z:g}), angles=({alpha:g}, {beta:g}, {gamma:g}), "
            f"size={width:g} x {height:g} mm."
        )
        return receiver_name, coord_name

    def report_optical_contacts(self) -> None:
        self.lt_command("ReportOpticalContacts", "Report optical contacts", warn=False)
        self.refresh_pointer()

    def current_optical_contact_count(self) -> float | None:
        try:
            manager_list, status = self.lt.DbList("LENS_MANAGER[1]", "CONTACT_MANAGER", 0)
            if int(status) != 0:
                return None
            size_result = self.lt.ListSize(manager_list, 0)
            size = int(size_result[0] if isinstance(size_result, tuple) else size_result)
            if size < 1:
                return None
            manager_key = self.lt.ListAtPos(manager_list, 1, 0)[0]
            count_result = self.lt.DbGet(manager_key, "NumberOfContacts", 0, 0, 0)
            count = count_result[0] if isinstance(count_result, tuple) else count_result
            return float(count)
        except Exception:
            return None

    def declare_optical_contact_pair(self, lower_solid: str, upper_solid: str) -> bool:
        self.refresh_pointer()
        try:
            self.js.SelectEntity2(lower_solid, "Solid")
            self.js.SelectMore2(upper_solid, "Solid")
        except Exception as exc:
            print(f"Warning: could not select optical contact pair {lower_solid} / {upper_solid}: {exc}")
            return False

        ok = self.lt_command(
            "AutoDeclareContacts",
            f"Auto declare optical contact {lower_solid} to {upper_solid}",
            warn=False,
        )
        if not ok:
            ok = self.lt_command(
                "DeclareContact",
                f"Declare optical contact {lower_solid} to {upper_solid}",
                warn=True,
            )
        self.report_optical_contacts()
        return ok

    def apply_optical_contact_between_layers(self, layer_names: list[str], grating_name: str) -> None:
        stack = [name for name in layer_names if name]
        if grating_name:
            stack.append(grating_name)
        if len(stack) < 2:
            return

        declared_count = 0
        for lower_solid, upper_solid in zip(stack, stack[1:]):
            if self.declare_optical_contact_pair(lower_solid, upper_solid):
                declared_count += 1
        total_count = self.current_optical_contact_count()
        if total_count is None:
            print(f"Declared optical contact on {declared_count} layer interfaces.")
        else:
            print(
                f"Declared optical contact on {declared_count} layer interfaces; "
                f"LightTools reports {total_count:g} optical contacts."
            )
