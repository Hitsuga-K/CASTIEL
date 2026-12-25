"""Small black-and-white native Qt theme and page-specific artwork rail."""
from dataclasses import dataclass
import json
import math

from PySide6.QtCore import Property, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QWidget

from castiel.config.paths import RESOURCE_ROOT


STYLESHEET = """
QMainWindow, QWidget { background: #000000; color: #FFFFFF; font-size: 13px; }
QWidget#navigationRail { border-right: 1px solid #252525; }
QWidget#portraitRail { border-left: 1px solid #252525; }
QLabel#wordmark { font-size: 21px; font-weight: 700; letter-spacing: 3px; }
QLabel#sectionTitle { font-size: 28px; font-weight: 600; color: #FFFFFF; }
QLabel#secondary { font-size: 12px; color: #B8B8B8; }
QLabel#statusLine { color: #B8B8B8; font-size: 12px; }
QPushButton { background: #111111; color: #FFFFFF; border: 1px solid #383838;
              border-radius: 6px; padding: 8px 10px; min-height: 18px; }
QPushButton:hover { background: #242424; border-color: #777777; }
QPushButton:pressed { background: #383838; }
QPushButton:focus { border: 1px solid #FFFFFF; }
QPushButton:disabled { color: #757575; border-color: #242424; background: #0B0B0B; }
QPushButton[primary="true"] { background: #FFFFFF; color: #000000; border-color: #FFFFFF; font-weight: 600; }
QPushButton[primary="true"]:hover { background: #D8D8D8; }
QPushButton[primary="true"]:disabled { background: #2A2A2A; color: #777777; border-color: #2A2A2A; }
QPushButton[nav="true"] { text-align: left; background: #000000; border: 1px solid transparent;
                         border-radius: 4px; padding: 11px 9px; color: #C0C0C0; }
QPushButton[nav="true"]:hover { background: #171717; color: #FFFFFF; }
QPushButton[nav="true"]:checked { background: #202020; color: #FFFFFF; border-left: 2px solid #FFFFFF; }
QPushButton#backButton { background: #000000; border: 0; color: #B8B8B8; text-align: left; padding: 3px; }
QPushButton#backButton:hover { color: #FFFFFF; }
QTextBrowser, QPlainTextEdit, QLineEdit, QListWidget, QComboBox {
    background: #0D0D0D; color: #FFFFFF; border: 1px solid #353535;
    border-radius: 7px; padding: 8px; selection-background-color: #FFFFFF;
    selection-color: #000000; }
QTextBrowser#transcript { background: #000000; border: 0; padding: 10px 4px; }
QPlainTextEdit:focus, QLineEdit:focus, QListWidget:focus, QComboBox:focus { border-color: #CCCCCC; }
QComboBox::drop-down { border: 0; width: 20px; }
QComboBox QAbstractItemView { background: #111111; color: #FFFFFF; selection-background-color: #FFFFFF;
                              selection-color: #000000; border: 1px solid #444444; }
QListWidget::item { padding: 7px 4px; border-bottom: 1px solid #222222; }
QListWidget::item:selected { background: #ECECEC; color: #000000; }
QScrollBar:vertical { width: 8px; background: #000000; border: 0; }
QScrollBar::handle:vertical { background: #444444; border-radius: 4px; min-height: 25px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: #000000; }
QCheckBox { color: #B8B8B8; spacing: 6px; font-size: 12px; }
QCheckBox::indicator { width: 13px; height: 13px; border: 1px solid #777777; border-radius: 3px; }
QCheckBox::indicator:checked { background: #FFFFFF; border: 1px solid #FFFFFF; }
QToolTip { color: #FFFFFF; background: #111111; border: 1px solid #444444; }
"""


@dataclass(frozen=True)
class PageTheme:
    title: str
    character: str
    asset: str
    role: str


PAGE_THEMES = {
    "chat": PageTheme("Чат", "КАСТИЭЛЬ", "castiel", "АНГЕЛЬСКОЕ ПРИСУТСТВИЕ"),
    "archive": PageTheme("Архив", "СЭМ", "sam", "ЗНАНИЕ И ИССЛЕДОВАНИЕ"),
    "memory": PageTheme("Память", "ДИН", "dean", "ПАМЯТЬ И ВЕРНОСТЬ"),
    "model": PageTheme("Модель", "ЧАК", "chuck", "СЛОВО И СОЗНАНИЕ"),
    "file": PageTheme("Выбрать файл", "КРОУЛИ", "crowley", "НАБЛЮДАТЕЛЬ"),
}
PAGE_ORDER = tuple(PAGE_THEMES)


def _asset(theme: PageTheme, symbol: bool = False) -> QPixmap:
    base = RESOURCE_ROOT / "assets" / "interface"
    path = (base / "symbols" if symbol else base) / f"{theme.asset}.png"
    # Compatibility with the previously discussed theme directory, if supplied.
    if not path.is_file():
        fallback_name = {"castiel": "chat", "sam": "archive", "dean": "memory",
                         "chuck": "model", "crowley": "select_file"}[theme.asset]
        path = (RESOURCE_ROOT / "assets" / "theme" / "symbols" / f"{theme.asset}.png"
                if symbol else RESOURCE_ROOT / "assets" / "theme" / f"{fallback_name}.png")
    pixmap = QPixmap(str(path)) if path.is_file() else QPixmap()
    # The designer's assets intentionally have black padding. Crop only while
    # displaying, using checked bounding boxes; original PNGs remain unchanged.
    if not symbol and not pixmap.isNull() and path.parent == base:
        try:
            bounds = json.loads((base / "art_bounds.json").read_text(encoding="utf-8"))[theme.asset]
            box = QRect(*bounds)
            if pixmap.rect().contains(box) and not box.isEmpty():
                pixmap = pixmap.copy(box)
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return pixmap


def _smooth(value: float) -> float:
    p = max(0.0, min(1.0, value))
    return p * p * (3 - 2 * p)


class WorkspaceTransitionOverlay(QWidget):
    """Paint two cached page snapshots and a restrained diagonal sweep.

    The overlay is a child of the stack, not a second application window. It
    consumes clicks over the briefly hidden page; sidebar navigation stays live.
    One animation in ChatWindow supplies its progress and the rail's progress.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.old_snapshot = QPixmap()
        self.new_snapshot = QPixmap()
        self.progress = 1.0
        self.direction = 1
        self.hide()

    def begin(self, old_snapshot: QPixmap, new_snapshot: QPixmap, direction: int):
        self.old_snapshot = old_snapshot
        self.new_snapshot = new_snapshot
        self.progress = 0.0
        self.direction = 1 if direction >= 0 else -1
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.update()

    def set_progress(self, progress: float):
        self.progress = float(progress)
        self.update()

    def finish(self):
        self.hide()
        self.old_snapshot = QPixmap()
        self.new_snapshot = QPixmap()
        self.progress = 1.0

    def mousePressEvent(self, event):
        event.accept()

    def mouseReleaseEvent(self, event):
        event.accept()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#000000"))
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        width, height = self.width(), self.height()
        p = self.progress
        d = self.direction

        old_out = _smooth(p / .42)
        new_in = _smooth((p - .23) / .77)
        if not self.old_snapshot.isNull() and old_out < 1:
            painter.setOpacity(1 - old_out)
            painter.drawPixmap(QRectF(-36 * d * old_out, 0, width, height),
                               self.old_snapshot, QRectF(self.old_snapshot.rect()))
        if not self.new_snapshot.isNull() and new_in > 0:
            painter.setOpacity(new_in)
            painter.drawPixmap(QRectF(40 * d * (1 - new_in), 0, width, height),
                               self.new_snapshot, QRectF(self.new_snapshot.rect()))

        # A narrow, angled shadow/light edge, not a full-screen flash.
        sweep = (p - .14) / .60
        if 0 < sweep < 1:
            fade = math.sin(math.pi * sweep)
            x = (-width * .20 + width * 1.40 * _smooth(sweep))
            if d < 0:
                x = width - x
            tilt = height * .22 * d
            band = max(20.0, width * .073) * d
            painter.setOpacity(1.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(205, 205, 205, int(38 * fade)))
            painter.drawPolygon(QPolygonF([
                QPointF(x - tilt, 0), QPointF(x - tilt + band, 0),
                QPointF(x + tilt + band, height), QPointF(x + tilt, height),
            ]))
            painter.setPen(QPen(QColor(255, 255, 255, int(142 * fade)), 1.2))
            painter.drawLine(QPointF(x - tilt + band, 0), QPointF(x + tilt + band, height))
        painter.setOpacity(1.0)


class CharacterRail(QWidget):
    """Cached art, cross-slide/zoom and transient orbital geometric arcs."""
    DURATION = 410

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("portraitRail")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self._theme = PAGE_THEMES["chat"]
        self._portrait = _asset(self._theme)
        self._symbol = _asset(self._theme, True)
        self._previous = None
        self._progress = 1.0
        self._direction = 1

    def get_progress(self) -> float:
        return self._progress

    def set_progress(self, progress: float):
        self._progress = float(progress)
        self.update()

    progress = Property(float, get_progress, set_progress)

    def set_page(self, page: str, animated: bool, direction: int = 1):
        next_theme = PAGE_THEMES[page]
        if next_theme == self._theme:
            return
        self.stop_animation()
        if animated:
            self._previous = (self._theme, self._portrait, self._symbol)
        self._theme = next_theme
        self._portrait = _asset(next_theme)
        self._symbol = _asset(next_theme, True)
        self._direction = 1 if direction >= 0 else -1
        self._progress = 0.0 if animated else 1.0
        self.update()

    def stop_animation(self):
        self._previous = None
        self._progress = 1.0
        self.update()

    @staticmethod
    def _fit(painter: QPainter, pixmap: QPixmap, target: QRectF):
        if pixmap.isNull() or target.width() < 1 or target.height() < 1:
            return
        scale = min(target.width() / pixmap.width(), target.height() / pixmap.height())
        w, h = pixmap.width() * scale, pixmap.height() * scale
        box = QRectF(target.center().x() - w / 2, target.center().y() - h / 2, w, h)
        painter.drawPixmap(box, pixmap, QRectF(pixmap.rect()))

    def _draw(self, painter, theme, portrait, symbol, offset, opacity, zoom=1.0, ornament=1.0):
        if opacity <= 0.005:
            return
        painter.save()
        painter.setOpacity(opacity)
        painter.translate(offset, 0)
        width, height = self.width(), self.height()
        symbol_size = min(72, max(38, width * .31), max(38, height * .16))
        painter.setOpacity(opacity * ornament)
        self._fit(painter, symbol, QRectF((width - symbol_size) / 2, 20, symbol_size, symbol_size))
        picture_top = 30 + symbol_size
        picture = QRectF(8, picture_top, max(1, width - 16), max(1, height - picture_top - 70))
        painter.setOpacity(opacity)
        painter.save()
        painter.translate(picture.center())
        painter.scale(zoom, zoom)
        painter.translate(-picture.center())
        self._fit(painter, portrait, picture)
        painter.restore()
        painter.setOpacity(opacity * ornament)
        painter.setPen(QColor("#FFFFFF"))
        font = QFont("Segoe UI", 12 if width < 190 else 13)
        font.setBold(True)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2)
        painter.setFont(font)
        painter.drawText(QRectF(8, height - 68, width - 16, 25), Qt.AlignmentFlag.AlignCenter, theme.character)
        painter.setPen(QColor("#B8B8B8"))
        font = QFont("Segoe UI", 7 if width < 190 else 8)
        painter.setFont(font)
        painter.drawText(QRectF(8, height - 39, width - 16, 31), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, theme.role)
        painter.restore()

    def _orbits(self, painter: QPainter, p: float) -> None:
        # Only during the central 70% of navigation; no perpetual animation.
        phase = (p - .095) / .81
        if not 0 < phase < 1:
            return
        signal = math.sin(math.pi * phase) ** .8
        w, h = self.width(), self.height()
        cx, cy = w / 2, h * .49
        expansion = _smooth(phase)
        radius = max(18.0, min(w * .77, h * .43)) * (.24 + .76 * expansion)
        rotation = self._direction * (24 + phase * 355)

        painter.save()
        painter.fillRect(self.rect(), QColor(0, 0, 0, int(52 * signal)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        # Three different concentric arcs and a fine inner orbit. These are
        # simple original geometry, not game artwork or a blur effect.
        arcs = (
            (1.00, rotation - 32, 113, 1.6, .76),
            (1.00, rotation + 155, 64, 1.6, .54),
            (.76, -rotation + 64, 124, 6.5, .82),
            (.76, -rotation + 250, 47, 6.5, .42),
            (.56, rotation + 13, 135, 1.2, .70),
        )
        for factor, start, span, thickness, brightness in arcs:
            r = radius * factor
            color = QColor(255, 255, 255, int(255 * signal * brightness))
            pen = QPen(color, thickness)
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            painter.setPen(pen)
            painter.drawArc(QRectF(cx - r, cy - r, 2*r, 2*r), int(start * 16), int(span * 16))

        # The destination symbol briefly takes centre stage.
        disk = max(18.0, min(w*.22, h*.14)) * (.68 + .42 * signal)
        painter.setPen(QPen(QColor(255, 255, 255, int(225 * signal)), 1.2))
        painter.setBrush(QColor(0, 0, 0, int(240 * signal)))
        painter.drawEllipse(QPointF(cx, cy), disk, disk)
        painter.setOpacity(signal)
        clip = QPainterPath()
        clip.addEllipse(QPointF(cx, cy), disk-2, disk-2)
        painter.setClipPath(clip)
        self._fit(painter, self._symbol, QRectF(cx-disk*.79, cy-disk*.79, disk*1.58, disk*1.58))
        painter.restore()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#000000"))
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p = self._progress
        span = min(68, self.width() * .24) * self._direction
        if self._previous is not None:
            out = _smooth(p / .56)
            appear = _smooth((p - .22) / .78)
            self._draw(painter, *self._previous, -span * out, 1-out,
                       zoom=1 + .14 * out, ornament=(1-_smooth(p/.25)))
            self._draw(painter, self._theme, self._portrait, self._symbol,
                       span * (1-appear), appear, zoom=1+.13*(1-appear),
                       ornament=_smooth((p-.65)/.35))
            self._orbits(painter, p)
        else:
            self._draw(painter, self._theme, self._portrait, self._symbol, 0.0, 1.0)
        painter.setOpacity(1)
        painter.setPen(QColor("#252525"))
        painter.drawLine(0, 0, 0, self.height())
