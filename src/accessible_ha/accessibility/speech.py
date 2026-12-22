"""Non-blocking screen-reader announcements for supported desktop platforms."""

from __future__ import annotations

import importlib
import platform
import threading


class ScreenReaderOutput:
    """Output short confirmations through the active screen reader when possible."""

    def __init__(self) -> None:
        self._main_thread_id = threading.main_thread().ident
        self._prism = None
        self._prism_context = None
        self._prism_backend = None

    def speak(self, message: str, *, interrupt: bool = True) -> bool:
        if not message.strip():
            return False
        system = platform.system()
        if system in {"Windows", "Linux"}:
            return self._speak_prism(message, interrupt)
        if system == "Darwin":
            return self._speak_macos(message, interrupt)
        return False

    def _speak_macos(self, message: str, interrupt: bool) -> bool:
        if threading.current_thread().ident != self._main_thread_id:
            try:
                import wx

                wx.CallAfter(self._speak_prism, message, interrupt)
                return True
            except Exception:
                pass
        return self._speak_prism(message, interrupt)

    def _speak_prism(self, message: str, interrupt: bool, *, retry: bool = True) -> bool:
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
                return self._speak_prism(message, interrupt, retry=False)
            return False

    def shutdown(self) -> None:
        self._reset_prism_backend(reset_context=True)

    def _load_prism_backend(self):
        if self._prism_backend is None:
            self._prism_backend = self._create_prism_backend()
        elif not self._prism_backend.features.is_screen_reader:
            # Prism never revisits its choice, so look for a screen reader started since.
            best = self._create_prism_backend()
            if best.features.is_screen_reader:
                self._prism_backend = best
        return self._prism_backend

    def _create_prism_backend(self):
        prism = self._prism_module()
        context = self._prism_context_object()
        try:
            voice_over = prism.BackendId.VOICE_OVER
            if context.exists(voice_over):
                return context.create(voice_over)
        except Exception:
            pass
        return context.create_best()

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
        if reset_context:
            self._prism_context = None
