#!/usr/bin/env python3
"""Check release provenance before importing any signing credentials."""

import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import tomllib


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    version = tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]
    expected_python = (root / ".python-version").read_text(encoding="utf-8").strip()
    if platform.python_version() != expected_python:
        raise SystemExit(f"Release builds require Python {expected_python}; found {platform.python_version()}.")
    ref = os.environ.get("GITHUB_REF", "")
    if ref not in (f"refs/tags/v{version}", "refs/heads/main"):
        raise SystemExit("Release builds run from main or a vMAJOR.MINOR.PATCH tag matching the package version.")
    subprocess.run(["git", "merge-base", "--is-ancestor", "HEAD", "origin/main"], cwd=root, check=True)
    if args.record:
        import wx

        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
        packages = json.loads(subprocess.check_output(
            [os.sys.executable, "-m", "pip", "list", "--format=json"], text=True))
        args.record.write_text(json.dumps({"commit": commit, "tag": f"v{version}",
            "system": platform.system(), "architecture": platform.machine(),
            "python": platform.python_version(), "wx_runtime": wx.version(),
            "packages": packages}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
