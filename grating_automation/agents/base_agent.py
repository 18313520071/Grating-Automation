# -*- coding: utf-8 -*-
"""BaseAgent — shared infrastructure for all workflow agents.

Every agent holds a reference to a LightToolsLCDGrating controller and
follows the same JSON-action pattern established in agent_api.py.

Subclasses override ``_register_actions()`` to expose their own actions,
and call ``_check(result, action)`` / ``_warn(result, action)`` for
LightTools API return-code handling.
"""

from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from typing import Any

from ..controller import LightToolsLCDGrating
from ..interop import DEFAULT_LT_EXE


class BaseAgent:
    """Base class for workflow-aligned agents.

    Parameters
    ----------
    lt_exe : str
        Path to LightTools ``lt.exe``.
    """

    def __init__(self, lt_exe: str = DEFAULT_LT_EXE) -> None:
        self.lt_exe = lt_exe
        self._controller: LightToolsLCDGrating | None = None
        self._actions: dict[str, Any] = {}
        self._register_actions()

    # ------------------------------------------------------------------
    # Controller lifecycle
    # ------------------------------------------------------------------

    @property
    def controller(self) -> LightToolsLCDGrating:
        """Return the attached controller (lazy-initialised)."""
        if self._controller is None:
            self._controller = LightToolsLCDGrating(self.lt_exe)
        return self._controller

    def connect(self, connection: dict[str, Any] | None = None) -> LightToolsLCDGrating:
        """Start or attach to a LightTools session and return the controller.

        Parameters
        ----------
        connection : dict or None
            - ``{"attach_lt_id": <pid>}`` — attach to an existing session.
            - ``{"attach_existing": True}`` — auto-attach to the only open session.
            - ``None`` or ``{}`` — start a new LightTools process.
        """
        spec = dict(connection or {})
        ctrl = LightToolsLCDGrating(str(spec.get("lt_exe") or self.lt_exe))
        attach_id = spec.get("attach_lt_id", spec.get("document_id"))
        if attach_id not in (None, ""):
            ctrl.attach_to_existing_document_id(int(attach_id))
        elif spec.get("attach_existing"):
            ctrl.attach_to_existing_document_id(None)
        else:
            ctrl.start_lighttools()
        self._controller = ctrl
        return ctrl

    def disconnect(self) -> None:
        """Drop the controller reference (does *not* close LightTools)."""
        self._controller = None

    # ------------------------------------------------------------------
    # Action registry (JSON-action pattern)
    # ------------------------------------------------------------------

    def _register_actions(self) -> None:
        """Override in subclasses to populate ``self._actions``."""
        pass

    def run_action(self, action: str, **kwargs: Any) -> dict[str, Any]:
        """Dispatch *action* with the given keyword arguments.

        Returns a result dict with at least ``{"ok": bool, "action": str}``.

        Raises
        ------
        KeyError
            If *action* is not registered.
        """
        handler = self._actions.get(action)
        if handler is None:
            raise KeyError(f"Unknown action '{action}' for {type(self).__name__}")
        try:
            result = handler(**kwargs)
            return {"ok": True, "action": action, "result": self._jsonable(result)}
        except Exception as exc:
            return {
                "ok": False,
                "action": action,
                "error": {"type": type(exc).__name__, "message": str(exc)},
            }

    def run_action_json(self, text: str) -> str:
        """Parse a JSON request, dispatch the action, return JSON response."""
        request = json.loads(text)
        action = str(request.pop("action", "")).strip()
        return json.dumps(self.run_action(action, **request), ensure_ascii=False, indent=2)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _jsonable(value: Any) -> Any:
        if is_dataclass(value):
            return BaseAgent._jsonable(asdict(value))
        if isinstance(value, dict):
            return {str(k): BaseAgent._jsonable(v) for k, v in value.items()}
        if isinstance(value, (list, tuple, set)):
            return [BaseAgent._jsonable(v) for v in value]
        return value

    @staticmethod
    def _check(result, action: str) -> None:
        """Raise on non-zero LightTools return code."""
        ctrl: LightToolsLCDGrating | None = getattr(
            BaseAgent._check, "_controller", None
        )
        if ctrl is not None:
            ctrl._check(result, action)
        else:
            rc = int(result[0]) if isinstance(result, tuple) else int(result)
            if rc != 0:
                raise RuntimeError(f"{action} failed, return code = {rc}")

    @staticmethod
    def _warn(result, action: str) -> bool:
        """Log a warning on non-zero return code; return success flag."""
        rc = int(result[0]) if isinstance(result, tuple) else int(result)
        if rc == 0:
            return True
        print(f"Warning: {action} failed, return code = {rc}")
        return False

    def session_info(self) -> dict[str, Any]:
        """Return a snapshot of the current LightTools session."""
        ctrl = self._controller
        if ctrl is None:
            return {"connected": False, "session_id": None, "session_title": ""}
        return {
            "connected": ctrl.connected,
            "session_id": ctrl.session_id,
            "session_title": ctrl.session_title,
        }
