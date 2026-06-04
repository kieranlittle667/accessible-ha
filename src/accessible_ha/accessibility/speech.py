"""Non-blocking screen-reader announcements for supported desktop platforms."""

from __future__ import annotations

import ctypes
import importlib
import os
from pathlib import Path
import platform
import sys
import threading


class ScreenReaderOutput:
    """Output short confirmations through the active screen reader when possible."""

    def __init__(self) -> None:
        self._attempted = False
        self._tolk: ctypes.CDLL | None = None
        self._dll_directory = None
        self._main_thread_id = threading.main_thread().ident
        self._prism = None
        self._prism_context = None
        self._prism_backend = None
        self._prism_backend_id = None

    def speak(self, message: str, *, interrupt: bool = True) -> bool:
        if not message.strip():
            return False
        system = platform.system()
        if system == "Windows":
            return self._speak_windows(message, interrupt)
        if system == "Darwin":
            return self._speak_macos(message, interrupt)
        return False

    def _speak_windows(self, message: str, interrupt: bool) -> bool:
        if not self._load_tolk():
            return False
        assert self._tolk is not None
        try:
            return bool(self._tolk.Tolk_Output(message, interrupt))
        except (OSError, ValueError):
            return False

    def _speak_macos(self, message: str, interrupt: bool) -> bool:
        if threading.current_thread().ident != self._main_thread_id:
            try:
                import wx

                wx.CallAfter(self._speak_macos_on_main, message, interrupt)
                return True
            except Exception:
                pass
        return self._speak_macos_on_main(message, interrupt)

    def _speak_macos_on_main(self, message: str, interrupt: bool, *, retry: bool = True) -> bool:
        try:
            backend = self._load_prism_backend()
            backend.speak(message, interrupt)
            try:
                backend.braille(message)
            except Exception:
                pass
            return True
        except Exception:
            self._reset_prism_backend(reset_context=not retry)
            if retry:
                return self._speak_macos_on_main(message, interrupt, retry=False)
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
        self._reset_prism_backend(reset_context=True)

    def _load_tolk(self) -> bool:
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

    def _load_prism_backend(self):
        if self._prism_backend is not None:
            return self._prism_backend
        prism = self._prism_module()
        context = self._prism_context_object()
        try:
            voice_over = prism.BackendId.VOICE_OVER
            if context.exists(voice_over):
                self._prism_backend = context.create(voice_over)
                self._prism_backend_id = voice_over
                return self._prism_backend
        except Exception:
            pass
        self._prism_backend = context.create_best()
        self._prism_backend_id = getattr(self._prism_backend, "id", None)
        return self._prism_backend

    def _prism_module(self):
        if self._prism is None:
            self._prism = importlib.import_module("prism")
        return self._prism

    def _prism_context_object(self):
        if self._prism_context is None:
            self._prism_context = self._prism_module().Context()
        return self._prism_context

    def _reset_prism_backend(self, *, reset_context: bool = False) -> None:
        self._prism_backend = None
        self._prism_backend_id = None
        if reset_context:
            self._prism_context = None


def _tolk_candidates() -> list[Path]:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[3]))
    executable_dir = Path(sys.executable).resolve().parent
    return [
        executable_dir / "Tolk.dll",
        base / "Tolk.dll",
        base / "resources" / "Tolk.dll",
    ]
