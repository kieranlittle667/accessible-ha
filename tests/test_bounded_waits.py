import io
import threading
import unittest
from unittest.mock import patch

import wx

from accessible_ha.gui.network_task import NetworkTaskCancelled, run_network_task
from accessible_ha.homeassistant.rest_client import (
    HomeAssistantRequestError,
    _CHUNK,
    _read_with_deadline,
)
from tests.wx_test_app import get_wx_app


class _Trickle:
    """Returns full chunks forever, as a server that never finishes would."""

    def read1(self, amount):
        return b"x" * amount


class DeadlineTests(unittest.TestCase):
    def test_small_and_empty_bodies_read_normally(self) -> None:
        self.assertEqual(_read_with_deadline(io.BytesIO(b"[1,2]"), 1024, 5), b"[1,2]")
        self.assertEqual(_read_with_deadline(io.BytesIO(b""), 1024, 5), b"")

    def test_body_spanning_chunks_is_reassembled(self) -> None:
        body = b"a" * (_CHUNK * 2 + 10)
        self.assertEqual(_read_with_deadline(io.BytesIO(body), 10 * _CHUNK, 5), body)

    def test_size_cap_still_applies(self) -> None:
        with self.assertRaisesRegex(HomeAssistantRequestError, "oversized"):
            _read_with_deadline(_Trickle(), _CHUNK * 3, 5)

    def test_endless_slow_body_is_cut_off_by_the_deadline(self) -> None:
        with patch("accessible_ha.homeassistant.rest_client.time.monotonic", side_effect=[0, 0, 100, 100, 100]):
            with self.assertRaisesRegex(HomeAssistantRequestError, "too long"):
                _read_with_deadline(_Trickle(), 10**9, 5)


class CancelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = get_wx_app()

    def test_normal_result_still_returned(self) -> None:
        parent = wx.Frame(None)
        self.assertEqual(run_network_task(parent, lambda: 42), 42)
        parent.Destroy()

    def test_errors_still_propagate(self) -> None:
        parent = wx.Frame(None)
        with self.assertRaises(HomeAssistantRequestError):
            run_network_task(parent, lambda: (_ for _ in ()).throw(HomeAssistantRequestError("x")))
        parent.Destroy()

    def test_cancelling_stops_waiting_without_hanging_and_ignores_the_late_result(self) -> None:
        parent = wx.Frame(None)
        release = threading.Event()
        finished = threading.Event()

        def slow():
            release.wait(5)
            finished.set()
            return "late"

        def press_cancel():
            for window in wx.GetTopLevelWindows():
                button = window.FindWindowById(wx.ID_CANCEL)
                if button is not None and window.GetTitle() == "Home Assistant":
                    wx.PostEvent(button, wx.CommandEvent(wx.EVT_BUTTON.typeId, wx.ID_CANCEL))
                    return

        wx.CallLater(200, press_cancel)
        with self.assertRaises(NetworkTaskCancelled) as caught:
            run_network_task(parent, slow)
        self.assertIsInstance(caught.exception, HomeAssistantRequestError)
        self.assertIn("may still have completed", str(caught.exception))
        release.set()
        self.assertTrue(finished.wait(5))
        wx.Yield()  # the late CallAfter must not touch the destroyed dialog
        parent.Destroy()


if __name__ == "__main__":
    unittest.main()
