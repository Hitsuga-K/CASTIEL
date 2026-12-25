"""One brand icon for CASTIEL windows, tray, and Windows taskbar grouping."""
from __future__ import annotations

import ctypes
import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QStyle

from castiel.config.paths import RESOURCE_ROOT

APP_USER_MODEL_ID = "CASTIEL.DesktopAssistant"


def set_windows_app_identity() -> bool:
    """Set only this process's shell identity, before creating QApplication."""
    if sys.platform != "win32":
        return False
    try:
        shell = ctypes.WinDLL("shell32", use_last_error=True)
        setter = shell.SetCurrentProcessExplicitAppUserModelID
        setter.argtypes = [ctypes.c_wchar_p]
        setter.restype = ctypes.c_long  # HRESULT
        return setter(APP_USER_MODEL_ID) == 0
    except (AttributeError, OSError):
        # Older Windows / nonstandard environments can still use the Qt icon.
        return False


def castiel_icon(root: Path = RESOURCE_ROOT) -> QIcon:
    """Prefer the multi-resolution ICO; keep a PNG/legacy fallback."""
    for relative in (
        "assets/interface/icon/castiel.ico",
        "assets/interface/icon/castiel.png",
        "assets/interface/symbols/castiel.png",
        "assets/avatar/castiel_idle.webp",
    ):
        icon = QIcon(str(root / relative))
        if not icon.isNull():
            return icon
    app = QApplication.instance()
    return app.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon) if app else QIcon()
