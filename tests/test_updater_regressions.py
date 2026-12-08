import os
from pathlib import Path
import platform
from unittest.mock import patch

import pytest

from accessible_ha.updater import _apply_downloaded_update, _wait_for_process_exit


@pytest.mark.skipif(platform.system() != "Windows", reason="Windows process handles")
def test_windows_wait_does_not_signal_or_terminate_running_process():
    # Wait on our own process with a zero timeout. The previous os.kill call
    # would terminate the test runner, so guard it even in regression runs.
    with patch("accessible_ha.updater.os.kill", side_effect=AssertionError("must not signal Windows process")):
        with pytest.raises(TimeoutError, match="still running"):
            _wait_for_process_exit(os.getpid(), timeout=0)


def test_posix_wait_does_not_treat_permission_failure_as_exit():
    with patch("accessible_ha.updater.platform.system", return_value="Darwin"), \
         patch("accessible_ha.updater.os.kill", side_effect=PermissionError("denied")):
        with pytest.raises(PermissionError):
            _wait_for_process_exit(123)


def test_update_rejects_unencrypted_download_before_network_or_file_changes(tmp_path: Path):
    with patch("accessible_ha.updater.urlopen") as request:
        with pytest.raises(ValueError, match="signed update"):
            _apply_downloaded_update(b'{}', tmp_path / "app", tmp_path / "helper")
    request.assert_not_called()
    assert not (tmp_path / "helper").exists()
