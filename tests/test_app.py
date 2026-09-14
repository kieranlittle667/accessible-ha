from unittest.mock import Mock, patch

from accessible_ha.app import main


def test_demo_does_not_reconnect_to_a_real_home_or_check_updates():
    wx_module = Mock()
    with patch("sys.argv", ["accessible-ha", "--demo"]), \
         patch("accessible_ha.updater.cleanup_stale_updaters"), \
         patch("accessible_ha.gui.main_frame.MainFrame") as frame, \
         patch.dict("sys.modules", {"wx": wx_module}):
        main()
    wx_module.CallAfter.assert_called_once_with(frame.return_value.activate_initial_focus)
