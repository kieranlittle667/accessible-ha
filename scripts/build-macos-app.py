#!/usr/bin/env python3
"""Build a local macOS .app bundle with PyInstaller."""

from __future__ import annotations

import argparse
import os
import platform
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from importlib import metadata
from pathlib import Path


APP_NAME = "accessible-ha"
BUNDLE_ID = "com.kieranlittle.accessible-ha"
DEFAULT_CODESIGN_IDENTITY = "Accessible HA Local Code Signing"
MINIMUM_MACOS = "12.0"
LOCAL_NETWORK_USAGE = (
    "accessible-ha connects to your Home Assistant instance on your local network."
)
BONJOUR_SERVICES = ("_home-assistant._tcp", "_http._tcp", "_https._tcp")
NOTICE_FILES = ("LICENSE", "PRIVACY.md", "THIRD_PARTY_NOTICES.md",
                "PYTHON-LICENSE.txt", "PYTHON-THIRD-PARTY.txt")


def remove_readonly(function, path, error) -> None:
    if not isinstance(error, PermissionError) or os.stat(path).st_mode & stat.S_IWRITE:
        raise error
    os.chmod(path, stat.S_IWRITE)
    function(path)


def main() -> None:
    if sys.platform != "darwin":
        raise SystemExit("macOS app bundles can only be built on macOS.")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sign-only", type=Path, metavar="APP",
                        help="Sign an existing accessible-ha.app with Developer ID without building or running it.")
    parser.add_argument("--universal", action="store_true", help="Build for Intel and Apple silicon on an Intel Mac.")
    args = parser.parse_args()
    if args.sign_only is not None:
        sign_for_distribution(args.sign_only, os.environ.get("MACOS_CODESIGN_IDENTITY", ""))
        print(f"Signed and verified {args.sign_only}")
        return

    repo_root = Path(__file__).resolve().parents[1]
    dist_dir = repo_root / "dist" / "macos"
    build_dir = repo_root / "build" / "pyinstaller" / "macos"
    spec_dir = repo_root / "build" / "pyinstaller" / "spec"
    app_path = dist_dir / f"{APP_NAME}.app"

    for path in (app_path, build_dir):
        if path.exists():
            if path.is_dir():
                shutil.rmtree(path, onexc=remove_readonly)
            else:
                path.unlink()
    dist_dir.mkdir(parents=True, exist_ok=True)
    build_dir.mkdir(parents=True, exist_ok=True)
    spec_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--name",
        APP_NAME,
        "--windowed",
        "--noconfirm",
        f"--distpath={dist_dir}",
        f"--workpath={build_dir}",
        f"--specpath={spec_dir}",
        f"--osx-bundle-identifier={BUNDLE_ID}",
        "--collect-all",
        "prism",
        "--collect-data",
        "certifi",
        "--copy-metadata", "wxPython",
        "--copy-metadata", "certifi",
        "--copy-metadata", "websocket-client",
        "--copy-metadata", "PyYAML",
        "--copy-metadata", "cffi",
        "--copy-metadata", "cryptography",
        "--recursive-copy-metadata", "keyring",
        "--copy-metadata", "pyinstaller",
        "--recursive-copy-metadata", "pyobjc-framework-Cocoa",
        "--hidden-import",
        "keyring.backends.macOS",
        "--hidden-import",
        "wx.adv",
        str(repo_root / "src" / "accessible_ha" / "app.py"),
    ]
    if args.universal:
        build_universal(cmd, repo_root)
    else:
        subprocess.run(cmd, cwd=repo_root, check=True)

    if not app_path.exists():
        raise SystemExit(f"PyInstaller did not create {app_path}")

    if args.universal:
        check_universal_bundle(app_path)
    update_info_plist(app_path, project_version(repo_root), universal=args.universal)
    copy_notices(app_path, repo_root)
    sign_app(app_path)
    print(f"Built {app_path}")


# The other bundled libraries already ship universal binaries. Never modify the
# installed packages. Build from private copies of the native dependencies.
PACKAGES = ("wxPython", "cryptography", "prismatoid", "cffi", "PyYAML")


def universal_packages() -> tuple[str, ...]:
    # pip-audit installs compiled tomli wheels. Without pip-audit PyInstaller
    # uses setuptools' pure Python copy, which needs no extra slice.
    try:
        files = metadata.files("tomli") or ()
    except metadata.PackageNotFoundError:
        return PACKAGES
    return PACKAGES + ("tomli",) if any(path.suffix == ".so" for path in files) else PACKAGES


def prepare_universal_packages(output: Path, arm: Path) -> None:
    if platform.system() != "Darwin" or platform.machine() != "x86_64":
        raise SystemExit("Use the Intel build environment for the universal download.")
    output.mkdir()
    for name in universal_packages():
        package = metadata.distribution(name)
        matches = list(metadata.distributions(name=name, path=[str(arm)]))
        if len(matches) != 1 or matches[0].version != package.version:
            raise SystemExit(f"Expected the Apple silicon wheel for {name} {package.version}.")
        count = 0
        for entry in package.files or ():
            relative = Path(entry)
            if relative.is_absolute() or ".." in relative.parts or "__pycache__" in relative.parts:
                continue  # Skip console scripts outside site-packages and local bytecode.
            src = Path(package.locate_file(entry))
            dest = output / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            if src.suffix not in (".so", ".dylib"):
                shutil.copy2(src, dest)
                continue
            counterpart = arm / relative
            subprocess.run(["/usr/bin/lipo", "-create", "-arch", "x86_64", str(src),
                            "-arch", "arm64", str(counterpart), "-output", str(dest)], check=True)
            count += 1
        if not count:
            raise SystemExit(f"No native files found for {name}.")
        print(f"{name} {package.version}: combined {count} binaries")


def check_universal_bundle(app: Path) -> None:
    # PyInstaller checks extension modules. Include all their dependencies too.
    found = 0
    for path in app.rglob("*"):
        if not path.is_symlink() and path.is_file() and is_mach_o(path):
            result = subprocess.run(["/usr/bin/lipo", "-archs", str(path)], check=True, capture_output=True, text=True)
            if set(result.stdout.split()) != {"arm64", "x86_64"}:
                raise SystemExit(f"Missing a processor in {path}: {result.stdout.strip()}")
            found += 1
    if not found:
        raise SystemExit("No Mach-O files found.")
    print(f"Verified both architectures in {found} Mach-O files.")


def build_universal(cmd: list[str], repo_root: Path) -> None:
    # Use the same versions as the tested Intel environment, including cffi.
    with tempfile.TemporaryDirectory() as folder:
        arm = Path(folder) / "arm64"
        versions = [f"{name}=={metadata.version(name)}" for name in universal_packages()]
        subprocess.run([sys.executable, "-m", "pip", "install", "--no-deps", "--only-binary=:all:",
                        "--platform", "macosx_12_0_arm64", "--target", str(arm), *versions], check=True)
        combined = Path(folder) / "universal"
        prepare_universal_packages(combined, arm)
        subprocess.run([*cmd[:-1], "--target-architecture", "universal2", cmd[-1]], cwd=repo_root,
                       env={**os.environ, "PYTHONPATH": str(combined)}, check=True)


def project_version(repo_root: Path) -> str:
    import tomllib

    with (repo_root / "pyproject.toml").open("rb") as file:
        pyproject = tomllib.load(file)
    return pyproject["project"]["version"]


def update_info_plist(app_path: Path, version: str, *, universal: bool = False) -> None:
    plist_path = app_path / "Contents" / "Info.plist"
    with plist_path.open("rb") as file:
        plist = plistlib.load(file)

    plist.update(
        {
            "CFBundleName": APP_NAME,
            "CFBundleDisplayName": APP_NAME,
            "CFBundleIdentifier": BUNDLE_ID,
            "CFBundleShortVersionString": version,
            "CFBundleVersion": version,
            "LSMinimumSystemVersion": MINIMUM_MACOS,
            "LSApplicationCategoryType": "public.app-category.utilities",
            "NSBonjourServices": list(BONJOUR_SERVICES),
            "NSLocalNetworkUsageDescription": LOCAL_NETWORK_USAGE,
            "NSHighResolutionCapable": True,
            "NSHumanReadableCopyright": "Copyright (c) 2026 Kieran Little.",
        }
    )

    if universal:
        # Older Intel copies on Apple silicon request the x86_64 download.
        # Launch the native slice even if the old copy ran under Rosetta.
        plist["LSRequiresNativeExecution"] = True

    with plist_path.open("wb") as file:
        plistlib.dump(plist, file)


def copy_notices(app_path: Path, repo_root: Path) -> None:
    resources = app_path / "Contents" / "Resources"
    resources.mkdir(parents=True, exist_ok=True)
    for name in NOTICE_FILES:
        shutil.copy2(repo_root / name, resources / name)


def developer_id(identity: str, team: str) -> str:
    """Resolve one exact, valid identity. Never let codesign pick a partial match."""
    if not re.fullmatch(r"[A-Z0-9]{10}", team):
        raise SystemExit("Set APPLE_TEAM_ID to the 10-character Apple Developer team ID.")
    if not identity:
        raise SystemExit("Set MACOS_CODESIGN_IDENTITY to a Developer ID Application name or fingerprint.")
    result = subprocess.run(
        ["/usr/bin/security", "find-identity", "-v", "-p", "codesigning"],
        check=True, capture_output=True, text=True,
    )
    matches = set()
    for line in result.stdout.splitlines():
        entry = re.fullmatch(r'\s*\d+\)\s+([0-9A-F]{40})\s+"(Developer ID Application: .+)"\s*', line)
        if entry:
            fingerprint, name = entry.groups()
            if name.endswith(f" ({team})") and identity in (fingerprint, name):
                matches.add(fingerprint)
    if len(matches) != 1:
        raise SystemExit("Expected one valid Developer ID Application identity for APPLE_TEAM_ID. "
                         "Check MACOS_CODESIGN_IDENTITY and use its fingerprint if names are duplicated.")
    return matches.pop()


# Thin and universal Mach-O headers, in both byte orders. Python extensions and
# bundled tools don't necessarily have a .dylib suffix or an executable bit.
MACH_O_MAGIC = {
    bytes.fromhex(value) for value in (
        "feedface", "cefaedfe", "feedfacf", "cffaedfe",
        "cafebabe", "bebafeca", "cafebabf", "bfbafeca",
    )
}


def is_mach_o(path: Path) -> bool:
    with path.open("rb") as stream:
        return stream.read(4) in MACH_O_MAGIC


def signing_order(app: Path) -> list[Path]:
    """Validate the PyInstaller bundle before signing anything, innermost code first."""
    if app.is_symlink() or app.name != f"{APP_NAME}.app" or not app.is_dir():
        raise SystemExit(f"Expected a built {APP_NAME}.app directory.")
    app = app.resolve()
    main = app / "Contents" / "MacOS" / APP_NAME
    items = []
    for path in app.rglob("*"):
        if path.is_symlink():
            # PyInstaller links Resources to Frameworks. Never sign through a link.
            if not path.resolve(strict=True).is_relative_to(app):
                raise SystemExit(f"Link points outside the app: {path}")
        elif path.is_dir():
            if path.suffix in {".framework", ".app", ".xpc", ".appex"}:
                items.append(path)
            elif path.suffix == ".bundle" and (path / "Contents/MacOS").is_dir():
                items.append(path)
        elif not path.is_file() or path.stat().st_nlink != 1:
            raise SystemExit(f"Unexpected file in app: {path}")
        elif path != main and is_mach_o(path):
            items.append(path)

    with (app / "Contents" / "Info.plist").open("rb") as stream:
        info = plistlib.load(stream)
    if (info.get("CFBundleIdentifier") != BUNDLE_ID or info.get("CFBundleExecutable") != APP_NAME
            or main.is_symlink() or not main.is_file() or not is_mach_o(main)):
        raise SystemExit(f"Expected the {BUNDLE_ID} app and its {APP_NAME} executable.")
    return sorted(items, key=lambda item: (-len(item.parts), item)) + [app]


def sign_for_distribution(app_path: Path, identity: str) -> None:
    team = os.environ.get("APPLE_TEAM_ID", "")
    fingerprint = developer_id(identity, team)
    targets = signing_order(app_path)
    # Keep the innermost-first order and reuse one codesign process so Keychain
    # doesn't have to authorise a new process for every Python extension.
    subprocess.run(
        ["/usr/bin/codesign", "--force", "--timestamp", "--options", "runtime",
         "--sign", fingerprint, *map(str, targets)], check=True,
    )

    # Check the entire bundle, then require Apple's Developer ID chain, the
    # Application certificate type and our own team on the outer signature.
    # See Apple TN3127, "Inside Code Signing: Requirements".
    app = str(targets[-1])
    subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", app], check=True)
    requirement = (
        f'=identifier "{BUNDLE_ID}" and anchor apple generic '
        'and certificate 1[field.1.2.840.113635.100.6.2.6] '
        'and certificate leaf[field.1.2.840.113635.100.6.1.13] '
        f'and certificate leaf[subject.OU] = "{team}"'
    )
    subprocess.run(
        ["/usr/bin/codesign", "--verify", "--strict", "--test-requirement", requirement, app],
        check=True,
    )


def sign_app(app_path: Path) -> None:
    identity = os.environ.get("MACOS_CODESIGN_IDENTITY", DEFAULT_CODESIGN_IDENTITY)
    if identity.startswith("Developer ID") or re.fullmatch(r"[A-Fa-f0-9]{40}", identity):
        sign_for_distribution(app_path, identity)
        return

    env = os.environ.copy()
    subprocess.run(["/usr/bin/xattr", "-cr", str(app_path)], check=False, env=env)
    subprocess.run(
        ["/usr/bin/codesign", "--force", "--deep", "--sign", identity, str(app_path)],
        check=True,
        env=env,
    )

    subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(app_path)], check=True)


if __name__ == "__main__":
    main()
