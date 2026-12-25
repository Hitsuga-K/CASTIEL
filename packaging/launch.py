"""PyInstaller entry point; lock only the installed CASTIEL process."""
import ctypes
from ctypes import wintypes
import sys

from PySide6.QtWidgets import QApplication, QMessageBox
from castiel.main import main
from castiel.ui.app_icon import set_windows_app_identity

MUTEX = r"Local\CASTIEL.InstalledApp.v1"


def run() -> int:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateMutexW
    create.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL
    handle = create(None, False, MUTEX)
    error = ctypes.get_last_error()
    if not handle or error == 183:
        if handle:
            close(handle)
        set_windows_app_identity()
        app = QApplication(sys.argv)
        QMessageBox.information(None, "CASTIEL", "CASTIEL уже работает или не удалось получить блокировку. Проверьте значок в трее.")
        return 0 if handle else 1
    try:
        return main()
    finally:
        close(handle)


if __name__ == "__main__":
    raise SystemExit(run())
