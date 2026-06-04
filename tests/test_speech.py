import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from accessible_ha.accessibility import speech as speech_module
from accessible_ha.accessibility.speech import ScreenReaderOutput, _tolk_candidates


class CallableMock:
    def __init__(self, return_value=None) -> None:
        self.return_value = return_value
        self.calls = []

    def __call__(self, *args):
        self.calls.append(args)
        return self.return_value


class FakeTolk:
    def __init__(self) -> None:
        self.Tolk_Load = CallableMock()
        self.Tolk_IsLoaded = CallableMock(True)
        self.Tolk_Unload = CallableMock()
        self.Tolk_TrySAPI = CallableMock()
        self.Tolk_PreferSAPI = CallableMock()
        self.Tolk_Output = CallableMock(True)


class FakePrismBackend:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.spoken = []
        self.brailled = []

    def speak(self, message: str, interrupt: bool) -> None:
        if self.fail:
            raise RuntimeError("speech failed")
        self.spoken.append((message, interrupt))

    def braille(self, message: str) -> None:
        self.brailled.append(message)


class FakePrismContext:
    def __init__(self, backend: FakePrismBackend, *, has_voice_over: bool = True) -> None:
        self.backend = backend
        self.has_voice_over = has_voice_over
        self.created = []

    def exists(self, backend_id) -> bool:
        return self.has_voice_over and backend_id == "voice_over"

    def create(self, backend_id):
        self.created.append(backend_id)
        return self.backend

    def create_best(self):
        self.created.append("best")
        return self.backend


class FakePrismModule:
    BackendId = SimpleNamespace(VOICE_OVER="voice_over")

    def __init__(self, context: FakePrismContext) -> None:
        self._context = context

    def Context(self) -> FakePrismContext:
        return self._context


class SpeechTests(unittest.TestCase):
    @patch("accessible_ha.accessibility.speech.platform.system", return_value="Darwin")
    def test_blank_message_returns_false(self, _system) -> None:
        speech = ScreenReaderOutput()
        self.assertFalse(speech.speak("   "))

    @patch("accessible_ha.accessibility.speech.platform.system", return_value="Darwin")
    def test_macos_uses_voiceover_prism_backend(self, _system) -> None:
        backend = FakePrismBackend()
        context = FakePrismContext(backend)
        with patch.object(speech_module.importlib, "import_module", return_value=FakePrismModule(context)):
            speech = ScreenReaderOutput()

            self.assertTrue(speech.speak("Done", interrupt=False))

        self.assertEqual(context.created, ["voice_over"])
        self.assertEqual(backend.spoken, [("Done", False)])
        self.assertEqual(backend.brailled, ["Done"])

    @patch("accessible_ha.accessibility.speech.platform.system", return_value="Darwin")
    def test_macos_speech_failures_are_swallowed(self, _system) -> None:
        context = FakePrismContext(FakePrismBackend(fail=True))
        with patch.object(speech_module.importlib, "import_module", return_value=FakePrismModule(context)):
            speech = ScreenReaderOutput()

            self.assertFalse(speech.speak("Done"))

    @patch("accessible_ha.accessibility.speech.platform.system", return_value="Darwin")
    def test_macos_off_main_thread_uses_wx_call_after(self, _system) -> None:
        call_after = Mock()
        fake_wx = SimpleNamespace(CallAfter=call_after)
        with (
            patch.dict("sys.modules", {"wx": fake_wx}),
            patch.object(speech_module.threading, "main_thread", return_value=SimpleNamespace(ident=1)),
            patch.object(speech_module.threading, "current_thread", return_value=SimpleNamespace(ident=2)),
        ):
            speech = ScreenReaderOutput()

            self.assertTrue(speech.speak("Done"))

        call_after.assert_called_once()
        callback, message, interrupt = call_after.call_args.args
        self.assertEqual(callback, speech._speak_macos_on_main)
        self.assertEqual(message, "Done")
        self.assertTrue(interrupt)

    @patch("accessible_ha.accessibility.speech.platform.system", return_value="Windows")
    def test_windows_tolk_output_still_loads_from_candidates(self, _system) -> None:
        fake_tolk = FakeTolk()
        with patch.object(speech_module.ctypes, "CDLL", return_value=fake_tolk) as cdll:
            speech = ScreenReaderOutput()

            self.assertTrue(speech.speak("Done", interrupt=False))

        cdll.assert_called_once_with(str(_tolk_candidates()[0]))
        self.assertEqual(fake_tolk.Tolk_TrySAPI.calls, [(True,)])
        self.assertEqual(fake_tolk.Tolk_PreferSAPI.calls, [(False,)])
        self.assertEqual(fake_tolk.Tolk_Output.calls, [("Done", False)])


if __name__ == "__main__":
    unittest.main()
