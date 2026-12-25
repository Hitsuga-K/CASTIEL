"""Load designer-provided RGBA frame packs without new runtime dependencies."""
from dataclasses import dataclass
import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImageReader, QPixmap, QRegion, QBitmap


ALIASES = {
    "grab": ("grab", "drag"),
    "sit": ("sit", "window_sit"),
    "climb": ("climb", "window_climb"),
    "peek": ("peek", "window_peek"),
    "sleep": ("sleep", "sleeping"),
}
FPS = {"walk": 10, "climb": 10, "grab": 3, "fall": 7, "land": 7}
FALLBACKS = {
    "window_stand": "idle", "grab": "idle", "fall": "idle", "land": "idle",
    "sit": "reading", "climb": "walk", "peek": "thinking",
}
DEFAULT_ANCHOR = (128, 232)


@dataclass(frozen=True)
class SpriteSpec:
    frames: tuple[Path, ...]
    fps: float
    anchor: tuple[int, int]
    loop: bool


class SpritePack:
    MAX_FRAMES = 32

    def __init__(self, path: Path):
        self.path = path
        self.states = {}
        try:
            manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
            if manifest.get("size", [256, 256]) == [256, 256] and isinstance(manifest.get("states"), dict):
                self.states = manifest["states"]
        except (OSError, ValueError, AttributeError):
            pass

    @staticmethod
    def _anchor(value, default):
        if (isinstance(value, (list, tuple)) and len(value) == 2
                and all(isinstance(n, int) and 0 <= n <= 256 for n in value)):
            return tuple(value)
        return default

    def spec(self, state: str) -> SpriteSpec | None:
        for folder in ALIASES.get(state, (state,)):
            source = self.path / folder
            try:
                frames = tuple(sorted(p for p in source.glob("*.png")
                                      if p.is_file() and len(p.stem) == 4 and p.stem.isdigit()))
            except OSError:
                continue
            if (not frames or len(frames) > self.MAX_FRAMES
                    or any(p.stem != f"{i:04d}" for i, p in enumerate(frames, 1))):
                continue
            metadata = self.states.get(folder, {})
            if not isinstance(metadata, dict):
                metadata = {}
            n = metadata.get("frames", len(frames))
            if isinstance(n, int) and n != len(frames):
                continue
            try:
                fps = max(1.0, min(15.0, float(metadata.get("fps", FPS.get(state, 2)))))
            except (TypeError, ValueError):
                fps = float(FPS.get(state, 2))
            default = (128, 20) if state == "grab" else (232, 128) if state in {"climb", "peek"} else DEFAULT_ANCHOR
            anchor = self._anchor(metadata.get("anchor"), default)
            return SpriteSpec(frames, fps, anchor, bool(metadata.get("loop", state != "land")))
        return None

    def anchors(self) -> dict[str, tuple[int, int]]:
        result = {}
        for state in ("idle", "walk", "reading", "sleep", "thinking", "grab", "fall", "land",
                      "window_stand", "sit", "climb", "peek"):
            spec = self.spec(state)
            if spec is not None:
                result[state] = spec.anchor
        return result

    def load(self, state: str, size: int, dpr: float,
             mirror: bool) -> tuple[SpriteSpec, list[tuple[QPixmap, QRegion]]] | None:
        # Never combine frames from different sets within one animation.
        for candidate in (state, FALLBACKS.get(state)):
            if not candidate:
                continue
            spec = self.spec(candidate)
            if spec is None:
                continue
            result = []
            for path in spec.frames:
                reader = QImageReader(str(path))
                if reader.size().width() != 256 or reader.size().height() != 256:
                    result.clear()
                    break
                image = reader.read()
                if image.isNull() or not image.hasAlphaChannel():
                    result.clear()
                    break
                if mirror:
                    image = image.flipped(Qt.Orientation.Horizontal)
                pixel_size = max(1, round(size * dpr))
                scaled = image.scaled(pixel_size, pixel_size, Qt.AspectRatioMode.KeepAspectRatio,
                                      Qt.TransformationMode.SmoothTransformation)
                pixmap = QPixmap.fromImage(scaled)
                pixmap.setDevicePixelRatio(dpr)
                # Mask is in logical QWidget pixels, not device pixels.
                logical = image.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
                mask = QRegion(QBitmap.fromImage(logical.createAlphaMask()))
                result.append((pixmap, mask))
            if result and len(result) == len(spec.frames):
                return spec, result
        return None
