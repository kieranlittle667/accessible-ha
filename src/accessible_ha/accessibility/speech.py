"""Non-blocking screen-reader announcements through Tolk on Windows."""

from __future__ import annotations

import ctypes
import os
from pathlib import Path
import platform
import sys


class ScreenReaderOutput:
    """Output short confirmations through the active screen reader when possible."""

    def __init__(self) -> None:
        self._attempted = False
        self._tolk: ctypes.CDLL | None = None
        self._dll_directory = None

    def speak(self, message: str, *, interrupt: bool = True) -> bool:
        if not message.strip() or not self._load():
            return False
        assert self._tolk is not None
        try:
            return bool(self._tolk.Tolk_Output(message, interrupt))
        except (OSError, ValueError):
            return False

    def shutdown(self) -> None:
        if self._tolk is not None:
            try:
                self._tolk.Tolk_Unload()
            except OSError:
                pass
        self._tolk = None
        if self._dll_directory is not None:
            self._dll_directory.close()
            self._dll_directory = None

    def _load(self) -> bool:
        if self._tolk is not None:
            return True
        if self._attempted or platform.system() != "Windows":
            return False
        self._attempted = True
        for path in _tolk_candidates():
            try:
                if self._dll_directory is None and hasattr(os, "add_dll_directory"):
                    self._dll_directory = os.add_dll_directory(str(path.parent))
                tolk = ctypes.CDLL(str(path))
                tolk.Tolk_Load.argtypes = []
                tolk.Tolk_Load.restype = None
                tolk.Tolk_IsLoaded.argtypes = []
                tolk.Tolk_IsLoaded.restype = ctypes.c_bool
                tolk.Tolk_Unload.argtypes = []
                tolk.Tolk_Unload.restype = None
                tolk.Tolk_TrySAPI.argtypes = [ctypes.c_bool]
                tolk.Tolk_TrySAPI.restype = None
                tolk.Tolk_PreferSAPI.argtypes = [ctypes.c_bool]
                tolk.Tolk_PreferSAPI.restype = None
                tolk.Tolk_Output.argtypes = [ctypes.c_wchar_p, ctypes.c_bool]
                tolk.Tolk_Output.restype = ctypes.c_bool
                tolk.Tolk_TrySAPI(True)
                tolk.Tolk_PreferSAPI(False)
                tolk.Tolk_Load()
                if tolk.Tolk_IsLoaded():
                    self._tolk = tolk
                    return True
            except (OSError, AttributeError):
                if self._dll_directory is not None:
                    self._dll_directory.close()
                    self._dll_directory = None
                continue
        return False


def _tolk_candidates() -> list[Path]:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[3]))
    executable_dir = Path(sys.executable).resolve().parent
    return [
        executable_dir / "Tolk.dll",
        base / "Tolk.dll",
        base / "resources" / "Tolk.dll",
    ]
