# -*- coding: utf-8 -*-
from __future__ import annotations

import os
from .controller_support import *
from .geometry_mixins import GeometryMixin
from .optical_mixins import OpticalModelMixin
from .parametric_mixins import ParametricControlMixin
from .simulation_mixins import SimulationMixin
from .source_mixins import SourceMixin


class LightToolsLCDGrating(
    SourceMixin,
    OpticalModelMixin,
    SimulationMixin,
    GeometryMixin,
    ParametricControlMixin,
    ):
    """LightTools wrapper focused on LCD grating model creation and editing."""

    def __init__(self, lt_exe: str = DEFAULT_LT_EXE) -> None:
        self.lt_exe = lt_exe
        self.js = JSNET2()
        self.lt = LTAPIx()
        self.connected = False
        self.has_model = False
        self.session_id: int | None = None
        self.session_title: str = ""
        self.current_entities: list[str] = []
        self.current_grating_entity: str = ""
        self.current_layers: dict[str, LayerParams] = {}
        self.current_grating: GratingParams | None = None

    @staticmethod
    def _status_value(result) -> int:
        if isinstance(result, tuple):
            return int(result[0])
        return int(result)

    @staticmethod
    def _out_value(result, fallback):
        if isinstance(result, tuple) and len(result) >= 2:
            return result[1]
        return fallback

    def _check(self, result, action: str) -> None:
        rc = self._status_value(result)
        if rc != 0:
            raise RuntimeError(f"{action} failed, return code = {rc}")

    def _check_modified_count(self, result, action: str) -> None:
        count = self._status_value(result)
        if count <= 0:
            raise RuntimeError(f"{action} did not modify any LightTools object, return value = {count}")

    def _warn_if_failed(self, result, action: str) -> bool:
        rc = self._status_value(result)
        if rc == 0:
            return True
        print(f"Warning: {action} failed, return code = {rc}")
        return False

    def extended_ltapi(self) -> LTAPIx:
        api = LTAPIx()
        if self.session_id is not None:
            api.LTPID = int(self.session_id)
        try:
            api.UpdateLTPointer()
        except Exception:
            pass
        if self.session_id is not None:
            server_id = int(api.GetServerID())
            if server_id != int(self.session_id):
                raise RuntimeError(f"Extended LTAPI pointer mismatch: target PID {self.session_id}, attached PID {server_id}")
        return api

    def start_lighttools(self) -> None:
        if self.connected:
            return
        if not os.path.exists(self.lt_exe):
            raise FileNotFoundError(f"LightTools executable was not found: {self.lt_exe}")

        result = self.js.StartLightTools(self.lt_exe, 0)
        if isinstance(result, tuple):
            pid, status = result[0], int(result[1])
        else:
            pid, status = result, 0
        if status != 0:
            raise RuntimeError(f"StartLightTools failed, status = {status}")

        self.session_id = int(pid)
        self.session_title = self.process_title(int(pid))
        self.lt = self.ltapi_from_pid(int(pid))
        self.update_lt_pointer()
        self.connected = True
        server_id = int(self.lt.GetServerID())
        if server_id != self.session_id:
            raise RuntimeError(f"Started LightTools PID {self.session_id}, but API attached to PID {server_id}")
        print(f"Connected to LightTools, PID = {pid}")

    @staticmethod
    def lighttools_processes() -> list:
        processes = []
        for process in System.Diagnostics.Process.GetProcesses():
            try:
                name = str(process.ProcessName).lower()
            except Exception:
                continue
            if name == "lt" or name == "lighttools" or name.startswith("lt"):
                processes.append(process)
        try:
            processes.sort(key=lambda item: item.StartTime, reverse=True)
        except Exception:
            pass
        return processes

    @classmethod
    def lighttools_process_ids(cls) -> list[int]:
        return [int(process.Id) for process in cls.lighttools_processes()]

    @classmethod
    def open_lighttools_sessions(cls) -> list[tuple[int, str]]:
        sessions: list[tuple[int, str]] = []
        for process in cls.lighttools_processes():
            try:
                title = str(process.MainWindowTitle or "")
            except Exception:
                title = ""
            sessions.append((int(process.Id), title))
        return sessions

    @classmethod
    def open_lighttools_sessions_text(cls) -> str:
        sessions = cls.open_lighttools_sessions()
        if not sessions:
            return "No open LightTools sessions were found."
        return "\n".join(f"{pid}: {title or '(no title)'}" for pid, title in sessions)

    @classmethod
    def single_open_lighttools_id(cls) -> int | None:
        sessions = cls.open_lighttools_sessions()
        return sessions[0][0] if len(sessions) == 1 else None

    @staticmethod
    def process_title(pid: int) -> str:
        try:
            process = System.Diagnostics.Process.GetProcessById(int(pid))
            return str(process.MainWindowTitle or "")
        except Exception:
            return ""

    def ltapi_from_pid(self, pid: int):
        result = self.js.GetLTAPIFromPID(int(pid), 0)
        if isinstance(result, tuple):
            api = result[0]
            status = int(result[1]) if len(result) > 1 else 0
        else:
            api = result
            status = 0
        if status != 0:
            raise RuntimeError(f"GetLTAPIFromPID {pid} failed, status = {status}")
        return TargetLTAPI(api)

    def attach_to_open_lighttools(self, pid: int | None = None) -> None:
        candidate_pids = [pid] if pid is not None else self.lighttools_process_ids()
        errors: list[str] = []
        for candidate_pid in candidate_pids:
            try:
                candidate_pid = int(candidate_pid)
                if self.connected and self.session_id == candidate_pid:
                    self.update_lt_pointer()
                    print(f"Already attached to LightTools, PID = {candidate_pid}")
                    return
                self.session_id = candidate_pid
                self.js.LTPID = candidate_pid
                self.lt = self.ltapi_from_pid(candidate_pid)
                self.update_lt_pointer()
                server_id = int(self.lt.GetServerID())
                if server_id != candidate_pid:
                    errors.append(f"PID {candidate_pid}: attached server id {server_id}")
                    continue
                self.connected = True
                self.has_model = True
                self.session_title = self.process_title(candidate_pid)
                print(f"Attached to open LightTools, PID = {candidate_pid}")
                return
            except Exception as exc:
                errors.append(f"PID {candidate_pid}: {exc}")
        detail = "; ".join(errors) if errors else "no LightTools process was found"
        raise RuntimeError(f"Could not attach to an open LightTools session: {detail}")

    def attach_to_existing_document_id(self, document_id: int | str | None = None) -> None:
        if document_id is None or str(document_id).strip() == "":
            single_id = self.single_open_lighttools_id()
            if single_id is None:
                raise RuntimeError("\u8bf7\u8f93\u5165 LightTools \u6863\u6848ID\uff1b\u5f53\u524d\u6ca1\u6709\u552f\u4e00\u53ef\u81ea\u52a8\u8bc6\u522b\u7684\u6253\u5f00\u6863\u6848\u3002")
            document_id = single_id
        self.attach_to_open_lighttools(int(str(document_id).strip()))

    def connected_session_label(self) -> str:
        if self.session_id is None:
            return "\u672a\u8fde\u63a5 LightTools"
        title = f" {self.session_title}" if self.session_title else ""
        return f"\u5df2\u8fde\u63a5 LightTools \u6863\u6848ID {self.session_id}{title}"

    def new_model(self) -> None:
        self.start_lighttools()
        self._check(self.js.NewV3D(), "NewV3D")
        self.has_model = True
        self.current_entities = []
        self.current_grating_entity = ""
        self.current_layers = {}
        self.current_grating = None

    def repaint(self) -> None:
        self.js.RepaintV3DViews()

    def delete_entity(self, name: str) -> None:
        try:
            self.js.DeleteEntity(name)
        except Exception:
            pass

    def delete_existing_named_entity(self, name: str) -> None:
        self.refresh_pointer()
        for _ in range(20):
            if not self.db_key_exists(name):
                return
            self.delete_entity(name)
            self.refresh_pointer()
        raise RuntimeError(f"Could not remove existing LightTools entity: {name}")

    def message(self, text: str) -> None:
        try:
            self.lt.Message(text)
        except Exception:
            print(text)

    def update_lt_pointer(self) -> None:
        target_pid = self.session_id
        if target_pid is not None:
            try:
                self.js.LTPID = int(target_pid)
            except Exception:
                pass
        try:
            self.js.UpdateLTPointer()
        except Exception:
            pass
        updater = getattr(self.lt, "UpdateLTPointer", None)
        if updater is not None:
            updater()
        if target_pid is not None:
            try:
                server_id = int(self.lt.GetServerID())
            except Exception:
                return
            if server_id != int(target_pid):
                self.js.LTPID = int(target_pid)
                self.lt = self.ltapi_from_pid(int(target_pid))
                try:
                    self.js.UpdateLTPointer()
                except Exception:
                    pass
                server_id = int(self.lt.GetServerID())
                if server_id != int(target_pid):
                    raise RuntimeError(f"LightTools API pointer mismatch: target PID {target_pid}, attached PID {server_id}")

    def refresh_pointer(self) -> None:
        self.update_lt_pointer()

    def rename_entity(self, old_name: str, new_name: str) -> str:
        self.refresh_pointer()
        if old_name == new_name and self.db_key_exists(new_name):
            return new_name
        try:
            result = self.js.RenameLastEntity(new_name, "Solid")
            if self._status_value(result) == 0:
                self.refresh_pointer()
                return str(self._out_value(result, new_name)) or new_name
        except Exception:
            pass
        try:
            result = self.lt.DbSet(old_name, "Name", new_name, 0, 0)
            if self._status_value(result) == 0:
                self.refresh_pointer()
                return new_name
        except Exception:
            pass
        print(f"Warning: could not rename {old_name} to {new_name}")
        return old_name

    def set_entity_material(self, name: str, material: str) -> bool:
        if not material:
            return True
        self.refresh_pointer()
        try:
            ok = self._warn_if_failed(
                self.lt.DbSet(name, "Material", material, 0, 0),
                f"Set Material {name}",
            )
            return ok
        except Exception as exc:
            print(f"Warning: Set Material {name} failed: {exc}")
            return False
        finally:
            self.refresh_pointer()

    def db_get_text(self, key: str, field: str) -> str:
        try:
            result = self.lt.DbGet(key, field, 0, 0, 0)
        except Exception:
            return ""
        if isinstance(result, tuple) and len(result) >= 2 and int(result[1]) == 0:
            return str(result[0])
        return ""

    def db_get_value(self, key: str, field: str, default=None):
        try:
            result = self.lt.DbGet(key, field, 0, 0, 0)
        except Exception:
            return default
        if isinstance(result, tuple) and len(result) >= 2 and int(result[1]) == 0:
            return result[0]
        return default

    def db_set(self, key: str, field: str, value) -> None:
        self._check(self.lt.DbSet(key, field, value, 0, 0), f"DbSet {key}.{field}")

    def db_key_exists(self, key: str) -> bool:
        for attempt in range(2):
            try:
                result = self.lt.DbKeyStr(key, 0)
                return isinstance(result, tuple) and len(result) >= 2 and int(result[1]) == 0
            except Exception:
                if attempt == 0:
                    self.refresh_pointer()
        return False

    def selected_tag_name(self) -> str:
        contexts = [""]
        try:
            active_view = self.lt.GetActiveView()
            if isinstance(active_view, tuple) and len(active_view) >= 2 and int(active_view[1]) == 0:
                contexts.append(str(active_view[0]))
        except Exception:
            pass

        for context in contexts:
            try:
                result = self.lt.SelectedTagName(context, 0)
            except Exception:
                continue
            if isinstance(result, tuple) and len(result) >= 2 and int(result[1]) == 0:
                tag = str(result[0]).strip()
                if tag:
                    return tag
        return ""

    def resolve_data_key(self, tag_or_key: str) -> str:
        text = tag_or_key.strip()
        if not text:
            raise ValueError("对象名或 Key 不能为空")
        if self.db_key_exists(text):
            return text
        candidates = [
            f"LENS_MANAGER[1].NS_RAYS[Rays].NS_FAN[{text}]",
            f"LENS_MANAGER[1].NS_RAYS[{text}]",
        ]
        for candidate in candidates:
            if self.db_key_exists(candidate):
                return candidate
        raise ValueError(f"没有找到可用的 LightTools Key: {text}")
