# PyInstaller build is performed on Windows, not cross-compiled.
from pathlib import Path
root = Path(SPECPATH).resolve().parent
a = Analysis(
    [str(root / "packaging" / "launch.py")],
    pathex=[str(root / "src")],
    binaries=[],
    datas=[
        (str(root / "assets"), "assets"),
        (str(root / "src/castiel/personality/profile.md"), "src/castiel/personality"),
    ],
    hiddenimports=["PySide6.QtSvg"],
    excludes=["PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQml", "PySide6.QtQuick"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True, name="CASTIEL", debug=False,
    bootloader_ignore_signals=False, strip=False, upx=False, console=False,
    icon=str(root / "assets/interface/icon/castiel.ico"),
    contents_directory="_internal",
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="CASTIEL")
