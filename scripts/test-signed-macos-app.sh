#!/bin/bash
# Test a signed Mac download without signing credentials.
# Usage: test-signed-macos-app.sh FOLDER ARCH SHA256
set -euo pipefail
scripts=$(cd "$(dirname "$0")" && pwd)
folder=$1 arch=$2 expected=$3
cd "$folder"
name=accessible-ha-macOS-$arch
[[ $expected =~ ^[0-9a-f]{64}$ ]]
printf '%s  %s\n' "$expected" "$name.zip" | shasum -a 256 -c -
ditto -x -k "$name.zip" check
app=check/accessible-ha.app
codesign --verify --deep --strict --all-architectures "$app"
if [[ $arch == x86_64 ]]; then
  [[ $(plutil -extract LSRequiresNativeExecution raw "$app/Contents/Info.plist") == true ]]
  slices=$(lipo -archs "$app/Contents/MacOS/accessible-ha")
  [[ "$slices" == "x86_64 arm64" || "$slices" == "arm64 x86_64" ]]
fi
/usr/bin/python3 -I -S "$scripts/smoke-build.py" "$app/Contents/MacOS/accessible-ha"
