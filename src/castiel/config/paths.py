import os
import sys
from pathlib import Path


def _is_project_root(path: Path) -> bool:
    return (path / "pyproject.toml").is_file() and (path / "assets" / "avatar").is_dir()


def _find_project_root() -> Path:
    configured = os.environ.get("CASTIEL_HOME")
    if configured:
        candidate = Path(configured).expanduser().resolve()
        if _is_project_root(candidate):
            return candidate

    for candidate in Path(__file__).resolve().parents:
        if _is_project_root(candidate):
            return candidate

    # When installed into this project's .venv, the checkout is its parent.
    prefix_parent = Path(sys.prefix).resolve().parent
    if _is_project_root(prefix_parent):
        return prefix_parent

    return Path(__file__).resolve().parents[3]


PACKAGED = bool(getattr(sys, "frozen", False))


def packaged_roots(bundle: Path, local_app_data: Path) -> tuple[Path, Path]:
    """Resources are installed separately; private data remains in the user profile."""
    return bundle.resolve(), (local_app_data / "CASTIEL").resolve()


if PACKAGED:
    # PyInstaller's _MEIPASS points to the onedir _internal directory.
    RESOURCE_ROOT, PROJECT_ROOT = packaged_roots(
        Path(sys._MEIPASS), Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    )
else:
    PROJECT_ROOT = _find_project_root()
    RESOURCE_ROOT = PROJECT_ROOT

SOURCE_ROOT = RESOURCE_ROOT / "src" / "castiel"
PERSONALITY_FILE = SOURCE_ROOT / "personality" / "profile.md"
ALLOWED_APPS_FILE = PROJECT_ROOT / "config" / "allowed_apps.json"
SETTINGS_FILE = PROJECT_ROOT / "data" / "settings.json"
MEMORY_DB_FILE = PROJECT_ROOT / "data" / "memory" / "castiel.sqlite3"
KNOWLEDGE_DB_FILE = PROJECT_ROOT / "data" / "knowledge" / "archive.sqlite3"
LOG_DIR = PROJECT_ROOT / "data" / "logs"
MODEL_FILE = PROJECT_ROOT / "models" / "qwen3-0.6b-q4_k_m.gguf"
LLAMA_SERVER_FILE = RESOURCE_ROOT / "tools" / "llama.cpp" / "llama-server.exe"


def is_within_project(path: Path) -> bool:
    """Return whether a resolved path is inside the project directory."""
    root = PROJECT_ROOT.resolve()
    candidate = path.resolve()
    return candidate == root or root in candidate.parents
