"""Limit PyInstaller-specific DLL/plugin search paths to CASTIEL itself."""
from contextlib import contextmanager
import ctypes
import os
from pathlib import Path
import subprocess
import sys
from threading import RLock

from castiel.config.paths import PACKAGED, RESOURCE_ROOT

_LOCK = RLock()
_PLUGIN_VARIABLES = ("PATH", "QT_PLUGIN_PATH", "QML2_IMPORT_PATH", "QML_IMPORT_PATH")


def sanitized_environment(environment: dict[str, str], root: Path) -> dict[str, str]:
    """Remove only entries anchored inside this bundle; retain user/system paths."""
    result = dict(environment)
    root = root.resolve()
    for key in _PLUGIN_VARIABLES:
        if key not in result:
            continue
        kept = []
        for entry in result[key].split(os.pathsep):
            try:
                in_bundle = bool(entry) and Path(entry.strip('"')).resolve().is_relative_to(root)
            except (OSError, RuntimeError, ValueError):
                in_bundle = False
            if not in_bundle:
                kept.append(entry)
        if kept:
            result[key] = os.pathsep.join(kept)
        else:
            result.pop(key, None)
    return result


@contextmanager
def external_search_paths():
    """Restore standard DLL search briefly when launching outside helper programs."""
    if not PACKAGED or sys.platform != "win32":
        yield
        return
    with _LOCK:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        setter = kernel.SetDllDirectoryW
        setter.argtypes = [ctypes.c_wchar_p]
        setter.restype = ctypes.c_int
        old = {key: os.environ.get(key) for key in _PLUGIN_VARIABLES}
        new = sanitized_environment(dict(os.environ), RESOURCE_ROOT)
        if not setter(None):
            raise OSError("Unable to reset external DLL search path")
        try:
            for key in _PLUGIN_VARIABLES:
                if key in new:
                    os.environ[key] = new[key]
                else:
                    os.environ.pop(key,None)
            yield
        finally:
            setter(str(RESOURCE_ROOT))
            for key, value in old.items():
                if value is None:
                    os.environ.pop(key,None)
                else:
                    os.environ[key] = value


def external_popen(*args, **kwargs):
    if PACKAGED and sys.platform == "win32" and kwargs.get("env") is not None:
        kwargs["env"] = sanitized_environment(kwargs["env"], RESOURCE_ROOT)
    with external_search_paths():
        return subprocess.Popen(*args, **kwargs)


def external_startfile(path: str):
    with external_search_paths():
        return os.startfile(path)  # type: ignore[attr-defined]
