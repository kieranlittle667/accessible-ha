import subprocess
import sys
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


def test_certificates_are_loaded_before_anything_sets_up_a_connection():
    # In a fresh interpreter, as the other tests have already imported these modules.
    script = """
import sys
from accessible_ha import tls
from accessible_ha.app import main

def check():
    early = [name for name in ("accessible_ha.updater", "accessible_ha.homeassistant.rest_client",
                               "accessible_ha.homeassistant.auth") if name in sys.modules]
    print(early)
    raise SystemExit

tls.use_bundled_certificates = check
main()
"""
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=60)
    assert result.stdout.strip() == "[]", result.stderr
