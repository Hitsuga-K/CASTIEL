import random
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QRect, QTimer, Qt, Signal
from PySide6.QtGui import QCursor, QImageReader, QMovie, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from castiel.config.paths import PROJECT_ROOT
from castiel.config.settings import AppSettings, SettingsStore
from castiel.tools.registry import AppRegistry
from castiel.ui.app_registry_dialog import AppRegistryDialog


_WALK_DIRECTIONS = (
    (1.0, 0.0),
    (-1.0, 0.0),
    (0.0, 1.0),
    (0.0, -1.0),
    (0.7071067812, 0.7071067812),
    (0.7071067812, -0.7071067812),
    (-0.7071067812, 0.7071067812),
    (-0.7071067812, -0.7071067812),
)


class SettingsDialog(QDialog):
    def __init__(self, settings_store: SettingsStore, parent=None) -> None:
        super().__init__(parent)
        self.settings_store = settings_store
        settings = settings_store.value
        self.setWindowTitle("Настройки Кастиэля")
        self.resize(460, 290)

        self.size_slider = QSlider(Qt.Orientation.Horizontal)
        self.size_slider.setRange(90, 300)
        self.size_slider.setValue(settings.avatar_size)
        self.size_label = QLabel(f"Размер аватара: {settings.avatar_size} px")
        self.size_slider.valueChanged.connect(
            lambda value: self.size_label.setText(f"Размер аватара: {value} px")
        )

        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(35, 100)
        self.opacity_slider.setValue(round(settings.avatar_opacity * 100))
        self.opacity_label = QLabel(
            f"Непрозрачность: {round(settings.avatar_opacity * 100)}%"
        )
        self.opacity_slider.valueChanged.connect(
            lambda value: self.opacity_label.setText(f"Непрозрачность: {value}%")
        )

        registry_label = QLabel(
            "Выберите приложения, которые Кастиэль сможет открыть по вашей просьбе."
        )
        registry_label.setWordWrap(True)
        self.app_registry_button = QPushButton("Разрешённые приложения…")
        self.app_registry_button.clicked.connect(self.open_app_registry)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.size_label)
        layout.addWidget(self.size_slider)
        layout.addWidget(self.opacity_label)
        layout.addWidget(self.opacity_slider)
        layout.addWidget(registry_label)
        layout.addWidget(self.app_registry_button)
        layout.addWidget(buttons)

    def accept(self) -> None:
        self.settings_store.update(
            avatar_size=self.size_slider.value(),
            avatar_opacity=self.opacity_slider.value() / 100,
        )
        super().accept()

    def open_app_registry(self) -> None:
        dialog = AppRegistryDialog(AppRegistry(), self)
        dialog.exec()


class AvatarWindow(QWidget):
    open_chat = Signal()
    submit_command = Signal(str)
    open_memory = Signal()
    open_settings = Signal()
    sleep_requested = Signal(bool)
    exit_requested = Signal()

    def __init__(self, settings_store: SettingsStore) -> None:
        super().__init__()
        self.settings_store = settings_store
        self._walking_enabled = bool(settings_store.value.avatar_walking)
        self._sleeping = False
        self._walk_active = False
        self._state = "idle"
        self._walk_direction = 1
        self._walk_vector = (1.0, 0.0)
        self._movie: QMovie | None = None
        self._last_walk_tick = time.monotonic()
        self._drag_offset: QPoint | None = None
        self._dragged = False

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)

        self._walk_timer = QTimer(self)
        self._walk_timer.setInterval(30)
        self._walk_timer.timeout.connect(self._advance_walk)
        self._walk_schedule_timer = QTimer(self)
        self._walk_schedule_timer.setSingleShot(True)
        self._walk_schedule_timer.timeout.connect(self._start_random_walk)
        self._walk_burst_timer = QTimer(self)
        self._walk_burst_timer.setSingleShot(True)
        self._walk_burst_timer.timeout.connect(self._end_random_walk)

        self.avatar_label = QLabel()
        self.avatar_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.avatar_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        self.state_label = QLabel("")
        self.state_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.command_frame = QFrame()
        self.command_frame.setStyleSheet(
            "QFrame { background: #17212b; border: 1px solid #58758b; border-radius: 7px; }"
        )
        self.command_input = QLineEdit()
        self.command_input.setPlaceholderText("Спросить или дать поручение…")
        self.command_input.returnPressed.connect(self._submit)
        self.command_input.installEventFilter(self)
        self.chat_button = QPushButton("Чат")
        self.close_command_button = QPushButton("×")
        self.chat_button.clicked.connect(self._open_chat_from_avatar)
        self.close_command_button.clicked.connect(self.hide_command_bar)
        command_row = QHBoxLayout(self.command_frame)
        command_row.setContentsMargins(6, 6, 6, 6)
        command_row.addWidget(self.command_input, 1)
        command_row.addWidget(self.chat_button)
        command_row.addWidget(self.close_command_button)
        self.command_frame.hide()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(self.avatar_label)
        layout.addWidget(self.state_label)
        layout.addWidget(self.command_frame)
        self._apply_size(settings_store.value)
        self._set_position(settings_store.value)
        self.setWindowOpacity(settings_store.value.avatar_opacity)
        if self._walking_enabled:
            self._schedule_random_walk(initial=True)

    def _apply_size(self, settings: AppSettings) -> None:
        size = max(90, min(int(settings.avatar_size), 300))
        self.avatar_label.setFixedSize(size, size)
        self._set_image()
        self.adjustSize()

    def _set_position(self, settings: AppSettings) -> None:
        if settings.avatar_x is not None and settings.avatar_y is not None:
            self.move(settings.avatar_x, settings.avatar_y)
            self._keep_on_screen()
            return
        screen = QApplication.primaryScreen()
        if screen:
            area = screen.availableGeometry()
            self.move(area.right() - self.width() - 24, area.bottom() - self.height() - 64)
            self._keep_on_screen()

    def _available_geometry(self) -> QRect | None:
        screen = QApplication.screenAt(self.frameGeometry().center())
        if screen is None:
            screen = QApplication.primaryScreen()
        return screen.availableGeometry() if screen else None

    def _keep_on_screen(self) -> None:
        area = self._available_geometry()
        if area is None:
            return
        max_x = max(area.left(), area.right() - self.width() + 1)
        max_y = max(area.top(), area.bottom() - self.height() + 1)
        self.move(
            min(max(self.x(), area.left()), max_x),
            min(max(self.y(), area.top()), max_y),
        )

    def _image_path(self) -> Path:
        if self._state == "sleeping":
            return PROJECT_ROOT / "assets" / "avatar" / "sleeping_angel.png"
        if self._state == "walking":
            return PROJECT_ROOT / "assets" / "avatar" / "walking_right_transparent.gif"
        if self._state == "thinking":
            return PROJECT_ROOT / "assets" / "avatar" / "thinking.webp"
        return PROJECT_ROOT / "assets" / "avatar" / "castiel_idle.webp"

    def _set_image(self) -> None:
        if self._movie is not None:
            self._movie.stop()
            self._movie.deleteLater()
            self._movie = None
        self.avatar_label.clear()

        path = self._image_path()
        if self._state == "walking":
            movie = QMovie(str(path), parent=self)
            movie.setCacheMode(QMovie.CacheMode.CacheAll)
            movie.setScaledSize(self.avatar_label.size())
            if movie.isValid():
                self._movie = movie
                movie.frameChanged.connect(self._display_walking_frame)
                movie.start()
                return
            movie.deleteLater()
            path = PROJECT_ROOT / "assets" / "avatar" / "castiel_idle.webp"

        reader = QImageReader(str(path))
        image = reader.read()
        if image.isNull():
            fallback = PROJECT_ROOT / "assets" / "avatar" / "reading_grimoire.png"
            image = QImageReader(str(fallback)).read()
        if image.isNull():
            self.avatar_label.setPixmap(QPixmap())
            self.avatar_label.setText("К")
            return
        self.avatar_label.setText("")
        pixmap = QPixmap.fromImage(image)
        self.avatar_label.setPixmap(
            pixmap.scaled(
                self.avatar_label.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def _display_walking_frame(self, _frame_number: int = 0) -> None:
        if self._movie is None:
            return
        image = self._movie.currentImage()
        if image.isNull():
            return
        if self._walk_direction < 0:
            image = image.mirrored(True, False)
        self.avatar_label.setPixmap(
            QPixmap.fromImage(image).scaled(
                self.avatar_label.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def _schedule_random_walk(self, *, initial: bool = False) -> None:
        if not self._walking_enabled or self._state in {"thinking", "sleeping"}:
            return
        low, high = (8_000, 20_000) if initial else (20_000, 55_000)
        self._walk_schedule_timer.start(random.randint(low, high))

    def _start_random_walk(self) -> None:
        if not self._walking_enabled or self._state in {"thinking", "sleeping"}:
            return
        if self.command_frame.isVisible() or QApplication.activeModalWidget() is not None:
            self._schedule_random_walk()
            return
        self._walk_vector = random.choice(_WALK_DIRECTIONS)
        horizontal_direction = self._walk_vector[0]
        if horizontal_direction:
            self._walk_direction = 1 if horizontal_direction > 0 else -1
        self._walk_active = True
        self._state = "walking"
        self._last_walk_tick = time.monotonic()
        self._set_image()
        self._walk_timer.start()
        self._walk_burst_timer.start(random.randint(2_000, 5_000))

    def _end_random_walk(self) -> None:
        self._walk_timer.stop()
        self._walk_active = False
        if self._state == "walking":
            self._state = "idle"
            self._set_image()
        self._schedule_random_walk()

    def _advance_walk(self) -> None:
        now = time.monotonic()
        elapsed = min(max(now - self._last_walk_tick, 0.0), 0.1)
        self._last_walk_tick = now
        if (
            not self._walk_active
            or self._state != "walking"
            or self._drag_offset is not None
            or self.command_frame.isVisible()
            or QApplication.activeModalWidget() is not None
        ):
            return

        area = self._available_geometry()
        if area is None:
            return
        left = area.left()
        right = max(left, area.right() - self.width() + 1)
        top = area.top()
        bottom = max(top, area.bottom() - self.height() + 1)
        direction_x, direction_y = self._walk_vector
        step = 90 * elapsed
        next_x = self.x() + direction_x * step
        next_y = self.y() + direction_y * step

        if direction_x > 0 and next_x >= right:
            next_x = right
            direction_x = -direction_x
        elif direction_x < 0 and next_x <= left:
            next_x = left
            direction_x = -direction_x
        if direction_y > 0 and next_y >= bottom:
            next_y = bottom
            direction_y = -direction_y
        elif direction_y < 0 and next_y <= top:
            next_y = top
            direction_y = -direction_y

        self._walk_vector = (direction_x, direction_y)
        if direction_x:
            new_facing = 1 if direction_x > 0 else -1
            if new_facing != self._walk_direction:
                self._walk_direction = new_facing
                self._display_walking_frame()

        self.move(round(next_x), round(next_y))

    def set_walking(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._walking_enabled:
            return
        self._walking_enabled = enabled
        self.settings_store.update(
            avatar_walking=enabled,
            avatar_x=self.x(),
            avatar_y=self.y(),
        )
        if enabled:
            self._schedule_random_walk(initial=True)
        else:
            self._walk_schedule_timer.stop()
            self._walk_burst_timer.stop()
            self._walk_timer.stop()
            self._walk_active = False
            if self._state == "walking":
                self._state = "idle"
                self._set_image()

    def set_sleeping(self, sleeping: bool) -> None:
        sleeping = bool(sleeping)
        if sleeping == self._sleeping:
            return
        self._sleeping = sleeping
        if sleeping:
            self._walk_schedule_timer.stop()
            self._walk_burst_timer.stop()
            self._walk_timer.stop()
            self._walk_active = False
            self._state = "sleeping"
        else:
            self._state = "idle"
        self._set_image()
        if not sleeping and self._walking_enabled:
            self._schedule_random_walk(initial=True)

    def save_position(self) -> None:
        self.settings_store.update(avatar_x=self.x(), avatar_y=self.y())

    def set_thinking(self, thinking: bool) -> None:
        if self._sleeping:
            return
        if thinking:
            self._walk_schedule_timer.stop()
            self._walk_burst_timer.stop()
            self._walk_timer.stop()
            self._walk_active = False
            self._state = "thinking"
        else:
            self._state = "idle"
        self.state_label.setText("Думаю…" if thinking else "")
        self._set_image()
        if not thinking and self._walking_enabled:
            self._schedule_random_walk(initial=True)

    def show_command_bar(self) -> None:
        self.command_frame.show()
        self.command_input.setFocus()
        self.adjustSize()

    def hide_command_bar(self) -> None:
        self.command_frame.hide()
        self.adjustSize()

    def _submit(self) -> None:
        text = self.command_input.text().strip()
        if text:
            self.command_input.clear()
            self.hide_command_bar()
            self.submit_command.emit(text)

    def _open_chat_from_avatar(self) -> None:
        self.hide_command_bar()
        self.open_chat.emit()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt event naming
        if (
            watched is self.command_input
            and event.type() == QEvent.Type.KeyPress
            and event.key() == Qt.Key.Key_Escape
        ):
            self.hide_command_bar()
            return True
        return super().eventFilter(watched, event)

    def _show_context_menu(self, _position) -> None:
        menu = QMenu(self)
        menu.addAction("Открыть чат", self.open_chat.emit)
        walking_action = menu.addAction("Случайные прогулки")
        walking_action.setCheckable(True)
        walking_action.setChecked(self._walking_enabled)
        walking_action.toggled.connect(self.set_walking)
        sleep_action = menu.addAction("Режим сна")
        sleep_action.setCheckable(True)
        sleep_action.setChecked(self._sleeping)
        sleep_action.toggled.connect(self.sleep_requested.emit)
        menu.addAction("Показать строку команд", self.show_command_bar)
        menu.addAction("Память", self.open_memory.emit)
        menu.addAction("Настройки", self.open_settings.emit)
        menu.addSeparator()
        menu.addAction("Скрыть аватар", self.hide)
        menu.addAction("Выход", self.exit_requested.emit)
        menu.exec(QCursor.pos())

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt event naming
        self._show_context_menu(event.pos())
        event.accept()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt event naming
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._dragged = False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt event naming
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            new_position = event.globalPosition().toPoint() - self._drag_offset
            if (new_position - self.pos()).manhattanLength() > 3:
                self._dragged = True
                self.move(new_position)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt event naming
        if event.button() == Qt.MouseButton.LeftButton:
            if self._drag_offset is None or not self._dragged:
                self.show_command_bar()
            self._drag_offset = None
            self.save_position()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def restore(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()

    def open_settings_dialog(self) -> None:
        dialog = SettingsDialog(self.settings_store, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            settings = self.settings_store.value
            self._apply_size(settings)
            self.setWindowOpacity(settings.avatar_opacity)
            self._keep_on_screen()
            self.save_position()
