# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build of the engine (FastAPI sidecar) for the desktop app.

Run through scripts/build_api_sidecar.sh. Two things keep the engine quick to start:

- On Windows it is built as a folder: a small manpower-api.exe plus a manpower-engine folder.
  The installer puts both next to the app, so every launch starts straight away. A single-file
  build unpacked about 475 MB into the Temp folder on every launch (20-50 s while the
  antivirus scanned it) and left that copy behind each time the app closed.
- It carries only what the engine imports, the same packages the Azure web version runs on
  (packaging/azure/requirements-azure.txt). Packages that happen to be installed on the build
  machine (Jupyter, matplotlib, scipy, pyarrow, pandas' own tests) are kept out.

Set MANPOWER_SIDECAR_ONEFILE=1 for a single-file build (macOS / Linux development).
"""
import os

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules
from pulp.apis import core as pulp_core

ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))
ONEFILE = os.environ.get("MANPOWER_SIDECAR_ONEFILE") == "1"
# Folder next to manpower-api.exe that holds the engine's files (tauri.windows.conf.json).
CONTENTS_DIRECTORY = "manpower-engine"

# PuLP's bundled CBC solver, for this platform only (PuLP looks in solverdir/cbc/<os>/<arch>).
cbc_os = pulp_core.operating_system
cbc_arch = "i64" if cbc_os == "osx" else pulp_core.arch
datas = collect_data_files("pulp", includes=[f"solverdir/cbc/{cbc_os}/{cbc_arch}/*"])
hiddenimports = collect_submodules("pulp", filter=lambda name: ".tests" not in name)

# pandas imports some of its modules from compiled code, which PyInstaller can't follow:
# take all of pandas except its own test suite.
hiddenimports += collect_submodules(
    "pandas", filter=lambda name: not (name.startswith("pandas.tests") or name == "pandas.conftest")
)

openpyxl_datas, openpyxl_binaries, openpyxl_hiddenimports = collect_all("openpyxl")
datas += openpyxl_datas
hiddenimports += openpyxl_hiddenimports

# Not used by the engine. Most come in through pandas' optional imports when they are
# installed on the build machine; the Azure web version runs without any of them.
excludes = [
    "pandas.tests",
    "pandas.conftest",
    "pulp.tests",
    "pyarrow",
    "matplotlib",
    "scipy",
    "sklearn",
    "numba",
    "llvmlite",
    "IPython",
    "ipykernel",
    "jedi",
    "parso",
    "prompt_toolkit",
    "nbformat",
    "jupyter_client",
    "jupyter_core",
    "zmq",
    "tornado",
    "jsonschema",
    "jsonschema_specifications",
    "tkinter",
    "_tkinter",
    "PIL",
    "lxml",
    "contourpy",
    "kiwisolver",
    "streamlit",
    "plotly",
    "altair",
    "pytest",
    "sqlalchemy",
    "tables",
    "numexpr",
    "bottleneck",
    "xarray",
    "fsspec",
    "botocore",
    "boto3",
    "xlsxwriter",
    "xlrd",
    "pyxlsb",
    "odf",
    "python_calamine",
]

a = Analysis(
    [os.path.join(ROOT, "manpower_api", "run.py")],
    pathex=[ROOT],
    binaries=openpyxl_binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

if ONEFILE:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name="manpower-api",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        runtime_tmpdir=None,
        console=True,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="manpower-api",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=True,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        contents_directory=CONTENTS_DIRECTORY,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        name="manpower-api",
    )
