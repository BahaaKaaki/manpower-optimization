#!/usr/bin/env bash
# Builds the engine (FastAPI sidecar) for the desktop app with packaging/desktop/manpower-api.spec.
#
# Windows: a folder build. desktop/src-tauri/binaries/ gets manpower-api-x86_64-pc-windows-msvc.exe
# (the small start-up exe, bundled as the sidecar) and manpower-engine/ (its files, which
# tauri.windows.conf.json installs next to it). macOS / Linux: a single file, as before.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

# python.org installs on Windows have no working python3 command (it opens the Microsoft Store),
# so fall back to python. Set PYTHON to choose another interpreter.
if [[ -z "${PYTHON:-}" ]]; then
  if python3 -c "" >/dev/null 2>&1; then PYTHON=python3; else PYTHON=python; fi
fi

case "$(uname -s)-$(uname -m)" in
  Darwin-arm64|Darwin-aarch64)
    TARGET_NAME="manpower-api-aarch64-apple-darwin"
    ;;
  Darwin-x86_64)
    TARGET_NAME="manpower-api-x86_64-apple-darwin"
    ;;
  Linux-x86_64)
    TARGET_NAME="manpower-api-x86_64-unknown-linux-gnu"
    ;;
  Linux-aarch64|Linux-arm64)
    TARGET_NAME="manpower-api-aarch64-unknown-linux-gnu"
    ;;
  MINGW64_NT*-x86_64|MSYS_NT*-x86_64|CYGWIN_NT*-x86_64)
    TARGET_NAME="manpower-api-x86_64-pc-windows-msvc.exe"
    ;;
  *)
    echo "Unsupported platform for automatic Tauri sidecar naming: $(uname -s)-$(uname -m)" >&2
    exit 1
    ;;
esac

"$PYTHON" -m pip install -r requirements-desktop.txt

BINARIES=desktop/src-tauri/binaries
mkdir -p "$BINARIES"
# Earlier builds left a single file at dist/manpower-api(.exe); the folder build needs the name.
rm -rf dist/manpower-api dist/manpower-api.exe "$BINARIES/manpower-engine"

if [[ "$TARGET_NAME" == *.exe ]]; then
  "$PYTHON" -m PyInstaller --noconfirm --clean packaging/desktop/manpower-api.spec
  cp "dist/manpower-api/manpower-api.exe" "$BINARIES/$TARGET_NAME"
  cp -R "dist/manpower-api/manpower-engine" "$BINARIES/manpower-engine"
  echo "Sidecar created at $BINARIES/$TARGET_NAME, its files in $BINARIES/manpower-engine"
else
  MANPOWER_SIDECAR_ONEFILE=1 "$PYTHON" -m PyInstaller --noconfirm --clean packaging/desktop/manpower-api.spec
  cp "dist/manpower-api" "$BINARIES/$TARGET_NAME"
  chmod +x "$BINARIES/$TARGET_NAME"
  echo "Sidecar created at $BINARIES/$TARGET_NAME"
fi
