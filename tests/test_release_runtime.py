import importlib.util
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest
from accessible_ha import __version__


def release_script():
    script = Path(__file__).resolve().parents[1] / 'scripts/check-release.py'
    spec = importlib.util.spec_from_file_location('release_guard', script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_release_rejects_old_interpreter_before_provenance_or_signing(monkeypatch):
    module = release_script()
    monkeypatch.setattr(sys, 'argv', ['check-release.py'])
    monkeypatch.setattr(module.platform, 'python_version', lambda: '3.12.10')
    run = Mock()
    monkeypatch.setattr(module.subprocess, 'run', run)
    with pytest.raises(SystemExit, match='Release builds require Python'):
        module.main()
    run.assert_not_called()


def test_pinned_runtime_still_requires_main_ancestry(monkeypatch):
    module = release_script()
    pinned = (Path(module.__file__).resolve().parents[1] / '.python-version').read_text().strip()
    monkeypatch.setattr(sys, 'argv', ['check-release.py'])
    monkeypatch.setattr(module.platform, 'python_version', lambda: pinned)
    monkeypatch.setenv('GITHUB_REF', 'refs/tags/v' + __version__)
    run = Mock()
    monkeypatch.setattr(module.subprocess, 'run', run)
    module.main()
    assert run.call_args.args[0] == ['git', 'merge-base', '--is-ancestor', 'HEAD', 'origin/main']
    assert run.call_args.kwargs['check'] is True


def test_release_workflow_runs_from_main(monkeypatch):
    module = release_script()
    pinned = (Path(module.__file__).resolve().parents[1] / '.python-version').read_text().strip()
    monkeypatch.setattr(sys, 'argv', ['check-release.py'])
    monkeypatch.setattr(module.platform, 'python_version', lambda: pinned)
    monkeypatch.setenv('GITHUB_REF', 'refs/heads/main')
    run = Mock()
    monkeypatch.setattr(module.subprocess, 'run', run)
    module.main()
    assert run.call_args.args[0] == ['git', 'merge-base', '--is-ancestor', 'HEAD', 'origin/main']


def test_other_branches_cannot_release(monkeypatch):
    module = release_script()
    pinned = (Path(module.__file__).resolve().parents[1] / '.python-version').read_text().strip()
    monkeypatch.setattr(sys, 'argv', ['check-release.py'])
    monkeypatch.setattr(module.platform, 'python_version', lambda: pinned)
    monkeypatch.setenv('GITHUB_REF', 'refs/heads/feature')
    with pytest.raises(SystemExit, match='main'):
        module.main()
