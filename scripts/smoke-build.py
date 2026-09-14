#!/usr/bin/env python3
"""Check that a packaged demo app stays running; never connect to a real HA server."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main() -> None:
    executable = Path(sys.argv[1]).resolve(strict=True)
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith(("_PYI_", "DYLD_"))
                   and key not in {"PYTHONHOME", "PYTHONPATH"}}
    environment["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    options = {}
    if sys.platform == "win32":
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = subprocess.SW_HIDE
        options["startupinfo"] = startup
    with tempfile.TemporaryFile(mode="w+b") as output:
        process = subprocess.Popen([str(executable), "--demo"], cwd=executable.parent,
                                   env=environment, stdout=output, stderr=output, **options)
        try:
            try:
                result = process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                print("Packaged demo app remained running for eight seconds.")
            else:
                output.seek(0)
                print(output.read(16000).decode("utf-8", errors="replace"))
                raise SystemExit(f"Packaged app exited during startup (status {result}).")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)


if __name__ == "__main__":
    main()
