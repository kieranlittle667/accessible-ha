from __future__ import annotations

from pathlib import Path
import tomllib

from accessible_ha import __version__


def test_package_version_matches_project_metadata() -> None:
    project_file = Path(__file__).resolve().parents[1] / "pyproject.toml"
    with project_file.open("rb") as file:
        project = tomllib.load(file)

    assert __version__ == project["project"]["version"]
