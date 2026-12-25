"""Read-only, best-effort Win32 foreground window geometry for Shimeji."""
import ctypes
from ctypes import wintypes
import os

from PySide6.QtGui import QGuiApplication
from castiel.ui.shimeji_motion import Rect, WindowEdge, physical_to_logical


def _qt_rect(rect):
    return Rect(rect.x(), rect.y(), rect.width(), rect.height())


class MonitorInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


def _rect(rect):
    return Rect(rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)


def _screen_name(name: str) -> str:
    return name.replace("\\\\.\\", "").casefold()


def foreground_window() -> WindowEdge | None:
    if os.name != "nt":
        return None
    try:
        # DWM extended frame bounds are physical pixels. Read monitor geometry
        # under per-monitor-aware-v2 context and restore the Qt thread context.
        user = ctypes.WinDLL("user32", use_last_error=True)
        dwm = ctypes.WinDLL("dwmapi", use_last_error=True)
        user.GetForegroundWindow.restype = wintypes.HWND
        user.GetShellWindow.restype = wintypes.HWND
        user.IsWindowVisible.argtypes = [wintypes.HWND]
        user.IsIconic.argtypes = [wintypes.HWND]
        user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        user.MonitorFromWindow.restype = wintypes.HANDLE
        user.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
        user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        dwm.DwmGetWindowAttribute.restype = ctypes.c_long
        change_dpi = getattr(user, "SetThreadDpiAwarenessContext", None)
        if change_dpi is None:
            return None
        change_dpi.argtypes = [ctypes.c_void_p]
        change_dpi.restype = ctypes.c_void_p
        old_dpi = change_dpi(ctypes.c_void_p(-4))
        if not old_dpi:
            return None
        try:
            hwnd = user.GetForegroundWindow()
            if not hwnd or hwnd == user.GetShellWindow() or not user.IsWindowVisible(hwnd) or user.IsIconic(hwnd):
                return None
            pid = wintypes.DWORD()
            user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == os.getpid():
                return None
            # Cloaked windows are not usable surfaces.
            cloaked = wintypes.DWORD()
            if (dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0
                    and cloaked.value):
                return None
            monitor = user.MonitorFromWindow(hwnd, 2)
            info = MonitorInfo()
            info.cbSize = ctypes.sizeof(info)
            if not monitor or not user.GetMonitorInfoW(monitor, ctypes.byref(info)):
                return None
            physical = wintypes.RECT()
            if dwm.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(physical), ctypes.sizeof(physical)) != 0:
                if not user.GetWindowRect(hwnd, ctypes.byref(physical)):
                    return None
            screens = QGuiApplication.screens()
            screen = next((s for s in screens if _screen_name(s.name()) == _screen_name(info.szDevice)), None)
            if screen is None and len(screens) == 1:
                screen = screens[0]
            if screen is None:
                return None
            logical = physical_to_logical(_rect(physical), _rect(info.rcMonitor), _qt_rect(screen.geometry()))
            if logical.width < 1 or logical.height < 1:
                return None
            return WindowEdge(int(hwnd), logical, screen.name())
        finally:
            change_dpi(old_dpi)
    except (AttributeError, OSError, TypeError, ValueError):
        return None
