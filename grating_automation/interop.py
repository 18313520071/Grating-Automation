# -*- coding: utf-8 -*-
from __future__ import annotations

try:
    import clr
except ModuleNotFoundError as exc:
    raise ModuleNotFoundError(
        "Missing dependency 'pythonnet', which provides the 'clr' module. "
        "Install it into the Python interpreter that runs this script: "
        "python -m pip install pythonnet"
    ) from exc


LTCOM64_DLL = (
    r"C:\Program Files\Common Files\Optical Research Associates"
    r"\LightTools\LTCOM64.dll"
)
DEFAULT_LT_EXE = r"C:\Program Files\Optical Research Associates\LightTools 9.0.0\lt.exe"
LTJUMPSTARTNET_DLL = r"C:\Program Files\Optical Research Associates\LightTools 9.0.0\Utilities.NET\LTJumpStartNET.dll"


clr.AddReference(LTCOM64_DLL)
clr.AddReference(LTJUMPSTARTNET_DLL)
import System  # noqa: E402
from LTCOM64 import JSNET2, LTAPIx  # noqa: E402
from LTJumpStartNET import OPUtilities, SmoothOptical as LTJS_SmoothOptical  # noqa: E402
import LightTools  # noqa: E402


class TargetLTAPI:
    def __init__(self, api) -> None:
        self.api = api

    @staticmethod
    def _success_status():
        return LightTools.LTReturnCodeEnum.ltStatusSuccess

    @staticmethod
    def _status_value(status) -> int:
        return int(status)

    def __getattr__(self, name: str):
        return getattr(self.api, name)

    def GetServerID(self):
        return self.api.GetServerID()

    def DbList(self, data_key: str, filter_name: str, _status=0):
        result = self.api.DbList(data_key, filter_name, self._success_status())
        return result[0], self._status_value(result[-1])

    def ListSize(self, list_key: str, _status=0):
        result = self.api.ListSize(list_key, self._success_status())
        return result[0], self._status_value(result[-1])

    def ListAtPos(self, list_key: str, index: int, _status=0):
        result = self.api.ListAtPos(list_key, int(index), self._success_status())
        return result[0], self._status_value(result[-1])

    def DbKeyStr(self, data_key: str, _status=0):
        result = self.api.DbKeyStr(data_key, self._success_status())
        return result[0], self._status_value(result[-1])

    def DbGet(self, data_key: str, field: str, *_unused):
        result = self.api.DbGet(data_key, field, self._success_status())
        return result[0], self._status_value(result[-1])

    def DbSet(self, data_key: str, field: str, value, *_unused):
        result = self.api.DbSet(data_key, field, value)
        return self._status_value(result[0] if isinstance(result, tuple) else result)

    def Cmd(self, command: str):
        result = self.api.Cmd(command)
        return result[0] if isinstance(result, tuple) else result

    def SetVar(self, name: str, value):
        result = self.api.SetVar(name, value)
        return result[0] if isinstance(result, tuple) else result
