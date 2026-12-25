import os
import time

from PySide6.QtCore import QEvent, QPoint, QRect, QTimer, Qt, Signal
from PySide6.QtGui import QBitmap, QColor, QCursor, QImageReader, QMovie, QPalette, QPixmap, QRegion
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

from castiel.config.paths import RESOURCE_ROOT
from castiel.config.settings import AppSettings, SettingsStore
from castiel.tools.registry import AppRegistry
from castiel.ui.app_registry_dialog import AppRegistryDialog
from castiel.ui.popup_theme import COMMAND_STYLESHEET, STATE_STYLESHEET, make_menu, style_dialog


from castiel.ui.foreground_window import foreground_window
from castiel.ui.shimeji_motion import Motion, Rect
from castiel.ui.sprite_pack import SpritePack


class SettingsDialog(QDialog):
    def __init__(self, settings_store: SettingsStore, parent=None) -> None:
        super().__init__(parent)
        style_dialog(self)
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
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Сохранить")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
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
        self._sprite_pack = SpritePack(RESOURCE_ROOT / "assets" / "avatar" / "sprite_pack")
        self.motion = Motion(size=settings_store.value.avatar_size, anchors=self._sprite_pack.anchors())
        self.motion.enabled = bool(settings_store.value.avatar_walking)
        self.motion.windows_enabled = bool(settings_store.value.avatar_window_interactions)
        self._movie: QMovie | None = None
        self._frames = []
        self._frame_index = 0
        self._frame_loop = True
        self._frame_key = None
        self._frame_region = None
        self._drag_offset: QPoint | None = None
        self._press_point: QPoint | None = None
        self._dragged = False
        self._menu_open = False
        self._last_tick = time.monotonic()
        self._last_foreground_poll = 0.0
        self._foreground = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        self._motion_timer = QTimer(self)
        self._motion_timer.setInterval(500)
        self._motion_timer.timeout.connect(self._tick)
        self._animation_timer = QTimer(self)
        self._animation_timer.timeout.connect(self._advance_frame)

        self.avatar_label = QLabel()
        self.avatar_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.avatar_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.state_label = QLabel("")
        self.state_label.setObjectName("avatarState")
        self.state_label.setStyleSheet(STATE_STYLESHEET)
        self.state_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.state_label.hide()

        self.command_frame = QFrame()
        self.command_frame.setObjectName("avatarCommandPanel")
        self.command_frame.setStyleSheet(COMMAND_STYLESHEET)
        self.command_input = QLineEdit()
        self.command_input.setObjectName("avatarCommandInput")
        self.command_input.setPlaceholderText("Спросить Кастиэля…")
        self.command_input.setMinimumWidth(178)
        self.command_input.setMinimumHeight(30)
        palette = self.command_input.palette()
        palette.setColor(QPalette.ColorRole.Text, QColor("#FFFFFF"))
        palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#AAAAAA"))
        self.command_input.setPalette(palette)
        self.command_input.returnPressed.connect(self._submit)
        self.command_input.installEventFilter(self)
        self.chat_button = QPushButton("Чат")
        self.chat_button.setObjectName("avatarChatButton")
        self.chat_button.setAccessibleName("Открыть чат")
        self.close_command_button = QPushButton("×")
        self.close_command_button.setObjectName("avatarCloseButton")
        self.close_command_button.setAccessibleName("Скрыть строку команд")
        self.close_command_button.setToolTip("Скрыть строку команд")
        self.close_command_button.setFixedWidth(30)
        self.chat_button.clicked.connect(self._open_chat_from_avatar)
        self.close_command_button.clicked.connect(self.hide_command_bar)
        command_row = QHBoxLayout(self.command_frame)
        command_row.setContentsMargins(6, 6, 6, 6)
        command_row.setSpacing(6)
        command_row.addWidget(self.command_input, 1)
        command_row.addWidget(self.chat_button)
        command_row.addWidget(self.close_command_button)
        self.command_frame.hide()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(self.avatar_label, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.state_label)
        layout.addWidget(self.command_frame)
        self._apply_size(settings_store.value)
        self._set_position(settings_store.value)
        self.setWindowOpacity(settings_store.value.avatar_opacity)

    def _screen(self):
        return QApplication.screenAt(self.frameGeometry().center()) or QApplication.primaryScreen()

    @staticmethod
    def _bounds(screen):
        if screen is None:
            return None
        area = screen.availableGeometry()
        return Rect(area.x(), area.y(), area.width(), area.height())

    def _available_geometry(self) -> QRect | None:
        screen = self._screen()
        return screen.availableGeometry() if screen else None

    def _sync_motion_position(self) -> None:
        self.layout().activate()
        origin = self.mapToGlobal(self.avatar_label.pos())
        self.motion.x, self.motion.y = float(origin.x()), float(origin.y())

    def _set_position(self, settings: AppSettings) -> None:
        if settings.avatar_x is not None and settings.avatar_y is not None:
            self.move(settings.avatar_x, settings.avatar_y)
        else:
            screen = QApplication.primaryScreen()
            if screen:
                area = screen.availableGeometry()
                self.move(area.right() - self.width() - 24, area.bottom() - self.height() - 64)
        self._keep_on_screen()
        self._sync_motion_position()

    def _keep_on_screen(self, screen=None) -> None:
        area = (screen or self._screen())
        if area is None:
            return
        box = area.availableGeometry()
        self.move(
            min(max(self.x(), box.left()), max(box.left(), box.right() - self.width() + 1)),
            min(max(self.y(), box.top()), max(box.top(), box.bottom() - self.height() + 1)),
        )

    def _apply_size(self, settings: AppSettings) -> None:
        size = max(90, min(int(settings.avatar_size), 300))
        self.motion.size = size
        self.avatar_label.setFixedSize(size, size)
        self._frame_key = None
        self._render()
        self.adjustSize()
        self.layout().activate()
        self._apply_mask()

    def _apply_motion_position(self, screen=None) -> None:
        # Coordinate of the actual sprite label, not the transparent outer margin.
        self.layout().activate()
        offset = self.avatar_label.pos()
        destination = QPoint(round(self.motion.x - offset.x()), round(self.motion.y - offset.y()))
        if destination != self.pos():
            self.move(destination)
        # No resynchronization of fractional movement: preserve subpixel travel.
        # The sprite state machine clamps its label to the logical screen.

    def _stop_frames(self) -> None:
        self._animation_timer.stop()
        if self._movie is not None:
            self._movie.stop()
            self._movie.deleteLater()
            self._movie = None
        self._frames = []

    def _render(self) -> None:
        state = self.motion.render_state
        mirror = self.motion.facing < 0 and state in {"walk", "climb", "peek"}
        screen = self._screen()
        dpr = screen.devicePixelRatio() if screen else 1.0
        key = state, mirror, self.motion.size, dpr
        if key == self._frame_key:
            return
        self._frame_key = key
        self._stop_frames()
        self.avatar_label.clear()
        loaded = self._sprite_pack.load(state, self.motion.size, dpr, mirror)
        if loaded is not None:
            spec, self._frames = loaded
            self._frame_index = 0
            self._frame_loop = spec.loop
            self._show_frame()
            if len(self._frames) > 1 and self.isVisible():
                self._animation_timer.start(max(67, round(1000 / spec.fps)))
            return
        old = {
            "sleep": "sleeping_angel.png", "thinking": "thinking.webp",
            "reading": "reading_grimoire.png", "sit": "reading_grimoire.png",
            "walk": "walking_right_transparent.gif", "climb": "walking_right_transparent.gif",
        }.get(state, "castiel_idle.webp")
        path = RESOURCE_ROOT / "assets" / "avatar" / old
        if path.suffix.casefold() == ".gif":
            movie = QMovie(str(path), parent=self)
            movie.setScaledSize(self.avatar_label.size())
            if movie.isValid():
                self._movie = movie
                movie.frameChanged.connect(self._show_movie_frame)
                if self.isVisible():
                    movie.start()
                else:
                    movie.jumpToFrame(0)
                return
            movie.deleteLater()
        reader = QImageReader(str(path))
        image = reader.read()
        if image.isNull():
            image = QImageReader(str(RESOURCE_ROOT / "assets" / "avatar" / "castiel_idle.webp")).read()
        if image.isNull():
            self.avatar_label.setText("К")
            self._frame_region = None
            self._apply_mask()
            return
        self._show_legacy_image(image, mirror)

    def _show_legacy_image(self, image, mirror=False) -> None:
        if mirror:
            image = image.flipped(Qt.Orientation.Horizontal)
        image = image.scaled(self.avatar_label.size(), Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
        self.avatar_label.setPixmap(QPixmap.fromImage(image))
        offset_x = (self.avatar_label.width() - image.width()) // 2
        offset_y = (self.avatar_label.height() - image.height()) // 2
        self._frame_region = QRegion(QBitmap.fromImage(image.createAlphaMask())).translated(offset_x, offset_y)
        self._apply_mask()

    def _show_movie_frame(self, _number: int = 0) -> None:
        if self._movie is not None and not self._movie.currentImage().isNull():
            self._show_legacy_image(self._movie.currentImage(), self.motion.facing < 0)

    def _show_frame(self) -> None:
        if self._frames:
            pixmap, self._frame_region = self._frames[self._frame_index]
            self.avatar_label.setPixmap(pixmap)
            self._apply_mask()

    def _advance_frame(self) -> None:
        if not self._frames or not self.isVisible():
            self._animation_timer.stop()
            return
        next_frame = self._frame_index + 1
        if next_frame >= len(self._frames):
            if not self._frame_loop:
                self._animation_timer.stop()
                return
            next_frame = 0
        self._frame_index = next_frame
        self._show_frame()

    def _apply_mask(self) -> None:
        # Windows: transparent pixels should not consume clicks in other windows.
        # During a drag keep the input surface intact; Qt's normal press/move/release
        # only operates on the avatar, never grabs an external cursor or window.
        if os.name != "nt":
            return
        if self.command_frame.isVisible() or self.state_label.isVisible() or self._press_point is not None:
            self.clearMask()
        elif self._frame_region is not None and not self._frame_region.isEmpty():
            position = self.avatar_label.pos()
            self.setMask(self._frame_region.translated(position.x(), position.y()))
        else:
            self.clearMask()

    def _update_pause(self) -> None:
        self.motion.set_paused(
            self.command_frame.isVisible() or self._menu_open
            or self._press_point is not None or QApplication.activeModalWidget() is not None
        )

    def _tick(self) -> None:
        now = time.monotonic()
        elapsed = now - self._last_tick
        self._last_tick = now
        if not self.isVisible():
            return
        self._update_pause()
        screen = self._screen()
        bounds = self._bounds(screen)
        if bounds is None:
            return
        if (self.motion.enabled and self.motion.windows_enabled and not self.motion.paused
                and not (self.motion.sleeping or self.motion.thinking or self.motion.state == "grab")):
            if now - self._last_foreground_poll >= 0.25:
                self._foreground = foreground_window()
                self._last_foreground_poll = now
        else:
            self._foreground = None
            self._last_foreground_poll = 0.0
        window = self._foreground if self._foreground and self._foreground.screen == screen.name() else None
        before = self.motion.state
        if not self.motion.paused and not (self.motion.sleeping or self.motion.thinking or self.motion.state == "grab"):
            self.motion.tick(elapsed, bounds, window)
            self._apply_motion_position(screen)
        self._render()
        interval = self.motion.interval_ms if not self.motion.paused else 500
        if self._motion_timer.interval() != interval:
            self._motion_timer.setInterval(interval)
        if before == "fall" and self.motion.state == "land":
            self.save_position()

    def _wake_motion(self) -> None:
        self._last_tick = time.monotonic()
        if self.isVisible() and self.motion.enabled and not (self.motion.sleeping or self.motion.thinking):
            self._motion_timer.start(self.motion.interval_ms)
        else:
            self._motion_timer.stop()
        self._render()

    def set_walking(self, enabled: bool) -> None:
        self.motion.set_enabled(enabled)
        self.settings_store.update(avatar_walking=bool(enabled), avatar_x=self.x(), avatar_y=self.y())
        self._wake_motion()

    def set_window_interactions(self, enabled: bool) -> None:
        self.motion.set_windows_enabled(enabled)
        self.settings_store.update(avatar_window_interactions=bool(enabled))
        self._wake_motion()

    def set_sleeping(self, sleeping: bool) -> None:
        self.motion.set_sleeping(sleeping)
        self.state_label.setVisible(self.motion.thinking and not self.motion.sleeping)
        self.adjustSize()
        self._sync_motion_position()
        self._wake_motion()

    def save_position(self) -> None:
        self.settings_store.update(avatar_x=self.x(), avatar_y=self.y())

    def set_thinking(self, thinking: bool) -> None:
        self.motion.set_thinking(thinking)
        visible = self.motion.thinking and not self.motion.sleeping
        self.state_label.setText("Думаю…" if visible else "")
        self.state_label.setVisible(visible)
        self.adjustSize()
        self._keep_on_screen()
        self._sync_motion_position()
        self._wake_motion()

    def show_command_bar(self) -> None:
        self.command_frame.show()
        self.adjustSize()
        self._keep_on_screen()
        self._sync_motion_position()
        self._update_pause()
        self._render()
        self._apply_mask()
        self.raise_()
        self.activateWindow()
        self.command_input.setFocus()

    def hide_command_bar(self) -> None:
        self.command_frame.hide()
        self.adjustSize()
        self._sync_motion_position()
        self._update_pause()
        self._wake_motion()
        self._apply_mask()

    def _submit(self) -> None:
        text = self.command_input.text().strip()
        if text:
            self.command_input.clear()
            self.hide_command_bar()
            self.submit_command.emit(text)

    def _open_chat_from_avatar(self) -> None:
        self.hide_command_bar()
        self.open_chat.emit()

    def eventFilter(self, watched, event) -> bool:
        if (watched is self.command_input and event.type() == QEvent.Type.KeyPress
                and event.key() == Qt.Key.Key_Escape):
            self.hide_command_bar()
            return True
        return super().eventFilter(watched, event)

    def _build_context_menu(self) -> QMenu:
        menu = make_menu(self)
        menu.addAction("Открыть чат", self.open_chat.emit)
        walking_action = menu.addAction("Случайные прогулки и поведение")
        walking_action.setCheckable(True)
        walking_action.setChecked(self.motion.enabled)
        walking_action.toggled.connect(self.set_walking)
        windows_action = menu.addAction("Взаимодействие с окнами")
        windows_action.setCheckable(True)
        windows_action.setChecked(self.motion.windows_enabled)
        windows_action.toggled.connect(self.set_window_interactions)
        sleep_action = menu.addAction("Режим сна")
        sleep_action.setCheckable(True)
        sleep_action.setChecked(self.motion.sleeping)
        sleep_action.toggled.connect(self.sleep_requested.emit)
        menu.addAction("Показать строку команд", self.show_command_bar)
        menu.addAction("Память", self.open_memory.emit)
        menu.addAction("Настройки", self.open_settings.emit)
        menu.addSeparator()
        menu.addAction("Скрыть аватар", self.hide)
        menu.addAction("Выход", self.exit_requested.emit)
        return menu

    def _show_context_menu(self) -> None:
        self._menu_open = True
        self._update_pause()
        self._render()
        menu = self._build_context_menu()
        try:
            menu.exec(QCursor.pos())
        finally:
            self._menu_open = False
            self._update_pause()
            self._wake_motion()
            menu.deleteLater()

    def contextMenuEvent(self, event) -> None:
        self._show_context_menu()
        event.accept()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_point = event.globalPosition().toPoint()
            self._drag_offset = self._press_point - self.frameGeometry().topLeft()
            self._dragged = False
            self._update_pause()
            self._apply_mask()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._press_point is not None and event.buttons() & Qt.MouseButton.LeftButton:
            cursor = event.globalPosition().toPoint()
            screen = QApplication.screenAt(cursor) or self._screen()
            bounds = self._bounds(screen)
            if bounds and (self._dragged or (cursor - self._press_point).manhattanLength() > 5):
                if not self._dragged:
                    self._dragged = True
                    self.motion.begin_grab((cursor.x(), cursor.y()), bounds)
                if self.motion.state == "grab" and not self.command_frame.isVisible():
                    self.motion.drag((cursor.x(), cursor.y()), bounds)
                    self._apply_motion_position(screen)
                    self._render()
                else:
                    self.move(cursor - self._drag_offset)
                    self._keep_on_screen(screen)
                    self._sync_motion_position()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._press_point is not None:
            dragged = self._dragged
            self._press_point = None
            self._drag_offset = None
            self._dragged = False
            self._update_pause()
            if dragged:
                bounds = self._bounds(self._screen())
                if bounds:
                    self.motion.release(bounds)
                self.save_position()
                self._wake_motion()
                self._apply_mask()
            else:
                self.show_command_bar()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def event(self, event) -> bool:
        # Qt can cancel its implicit mouse grab (e.g. active window changes).
        # Never leave the avatar hanging forever after a lost release.
        if (event.type() in {QEvent.Type.UngrabMouse, QEvent.Type.WindowDeactivate}
                and getattr(self, "_press_point", None) is not None
                and not (QApplication.mouseButtons() & Qt.MouseButton.LeftButton)):
            self._press_point = None
            self._drag_offset = None
            self._dragged = False
            self._update_pause()
            bounds = self._bounds(self._screen())
            if bounds:
                self.motion.release(bounds)
            self._wake_motion()
            self._apply_mask()
        return super().event(event)

    def hideEvent(self, event) -> None:
        self._motion_timer.stop()
        self._stop_frames()
        self._frame_key = None
        self._foreground = None
        self._press_point = None
        self._drag_offset = None
        if not (self.motion.sleeping or self.motion.thinking):
            self.motion._idle(initial=True)
        super().hideEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_motion_position()
        self._frame_key = None
        self._update_pause()
        self._wake_motion()

    def restore(self) -> None:
        self.show()
        self.raise_()

    def open_settings_dialog(self) -> None:
        self.motion.set_paused(True)
        dialog = SettingsDialog(self.settings_store, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            settings = self.settings_store.value
            self._apply_size(settings)
            self.setWindowOpacity(settings.avatar_opacity)
            self._keep_on_screen()
            self._sync_motion_position()
            self.save_position()
        self._update_pause()
        self._wake_motion()
