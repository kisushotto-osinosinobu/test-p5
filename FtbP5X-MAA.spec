# -*- mode: python ; coding: utf-8 -*-
import re
import subprocess
from pathlib import Path

from PyInstaller.utils.hooks import collect_all
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo,
    VarStruct, VSVersionInfo,
)

root = Path(SPECPATH)
version = (root / "VERSION").read_text(encoding="utf-8").strip()
if not re.fullmatch(r"\d+\.\d+\.\d+", version):
    raise ValueError("VERSION must use MAJOR.MINOR.PATCH")
revision = subprocess.check_output(
    ["git", "rev-parse", "HEAD"], cwd=root, text=True
).strip()
changes = subprocess.check_output(
    ["git", "status", "--porcelain", "--untracked-files=normal"],
    cwd=root, text=True,
)
product_version = f"{version}+{revision[:12]}" + (".dirty" if changes else "")
version_numbers = (*map(int, version.split(".")), 0)
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=version_numbers, prodvers=version_numbers),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("FileDescription", "FtbP5X-MAA"),
            StringStruct("FileVersion", version),
            StringStruct("ProductName", "FtbP5X-MAA"),
            StringStruct("ProductVersion", product_version),
            StringStruct("Comments", f"Git commit: {revision}"),
            StringStruct("OriginalFilename", "FtbP5X-MAA.exe"),
        ])]),
        VarFileInfo([VarStruct("Translation", [1033, 1200])]),
    ],
)

datas, binaries, hiddenimports = collect_all("maa")
datas += [
    ("assets/resource", "assets/resource"),
    ("assets/connection_check", "assets/connection_check"),
    ("assets/FtbP5X-MAA.svg", "assets"),
    ("gui/theme.qss", "gui"),
]

a = Analysis(
    ['desktop.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
# Codex's bundled Python adds unrelated native-tool directories to PATH.
# Their ICU and Visual C++ DLLs must not be placed beside Qt; Qt uses the
# compatible Windows/PySide copies when these unrelated binaries are absent.
a.binaries = [item for item in a.binaries
              if not ('\\codex-runtimes\\' in item[1].lower()
                      and '\\native\\' in item[1].lower())]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='FtbP5X-MAA',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version=version_info,
)
