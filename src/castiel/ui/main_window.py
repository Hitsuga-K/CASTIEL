import html
from pathlib import Path

from PySide6.QtCore import QEvent, QEasingCurve, QTimer, Qt, Signal, QVariantAnimation
from PySide6.QtGui import QFont, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QLabel, QMainWindow,
    QPlainTextEdit, QPushButton, QStackedWidget, QTextBrowser, QVBoxLayout, QWidget,
)

from castiel.config.paths import RESOURCE_ROOT
from castiel.config.settings import SettingsStore
from castiel.core.chat_service import ChatService
from castiel.knowledge.store import KnowledgeStore
from castiel.llm.models import ModelOption
from castiel.memory.store import MemoryStore
from castiel.ui.app_icon import castiel_icon
from castiel.ui.monochrome_theme import CharacterRail, PAGE_ORDER, PAGE_THEMES, STYLESHEET, WorkspaceTransitionOverlay
from castiel.ui.workspace_pages import ArchivePage, FilePage, MemoryPage, ModelPage, secondary, title
from castiel.ui.workers import ChatWorker
from castiel.ui.window_chrome import ChromeFrame, handle_native_maximize


class ChatWindow(QMainWindow):
    thinking_changed = Signal(bool)
    model_selection_changed = Signal(object)
    page_changed = Signal(str)

    def __init__(
        self,
        service: ChatService,
        memory: MemoryStore,
        knowledge: KnowledgeStore,
        settings_store: SettingsStore | None = None,
    ) -> None:
        super().__init__()
        self.service = service
        self.memory = memory
        self.knowledge = knowledge
        self.settings_store = settings_store
        self._worker: ChatWorker | None = None
        self._allow_close = False
        self._sleeping = False
        self._selected_file: tuple[str, str] | None = None
        self._current_page = "chat"
        self._history: list[str] = []
        self._transition = None

        self.setWindowTitle("CASTIEL")
        self.setWindowIcon(castiel_icon())
        self.setWindowFlags(
            Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowSystemMenuHint | Qt.WindowType.WindowMinMaxButtonsHint
        )
        self.setMinimumSize(760, 540)
        self.resize(1060, 660)
        self.setStyleSheet(STYLESHEET)

        # The sidebar, stack and image rail are permanent. Navigation never
        # constructs additional windows or destroys the current page/draft.
        central = QWidget()
        shell = QHBoxLayout(central)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        nav = QWidget()
        nav.setObjectName("navigationRail")
        nav.setFixedWidth(166)
        nav_layout = QVBoxLayout(nav)
        nav_layout.setContentsMargins(12, 24, 10, 14)
        nav_layout.setSpacing(8)
        wordmark = QLabel("CASTIEL")
        wordmark.setObjectName("wordmark")
        nav_layout.addWidget(wordmark)
        nav_layout.addWidget(secondary("ЛОКАЛЬНЫЙ ИИ"))
        nav_layout.addSpacing(20)
        self.nav_buttons = {}
        for page in PAGE_ORDER:
            theme = PAGE_THEMES[page]
            button = QPushButton(theme.title)
            button.setProperty("nav", True)
            button.setCheckable(True)
            # Small symbolic identifier beside the label, separate from portrait.
            icon = RESOURCE_ROOT / "assets" / "interface" / "symbols" / f"{theme.asset}.png"
            if icon.is_file():
                button.setIcon(QIcon(str(icon)))
            button.clicked.connect(lambda _checked=False, key=page: self.navigate(key))
            self.nav_buttons[page] = button
            nav_layout.addWidget(button)
        # Preserve the publicly used names for the existing tray/main/test code.
        self.memory_button = self.nav_buttons["memory"]
        self.knowledge_button = self.nav_buttons["archive"]
        self.model_button = self.nav_buttons["model"]
        self.attach_file_button = self.nav_buttons["file"]
        self.nav_buttons["chat"].setChecked(True)
        nav_layout.addStretch(1)

        self.animations = QCheckBox("Переходы")
        self.animations.setToolTip("Плавное переключение страниц. Можно отключить для слабого ПК.")
        self.animations.setChecked(bool(settings_store.value.ui_animations) if settings_store else True)
        self.animations.toggled.connect(self._set_animations)
        nav_layout.addWidget(self.animations)
        nav_layout.addWidget(secondary("Локальная память\nБез платного API"))
        shell.addWidget(nav)

        workspace = QWidget()
        workspace_layout = QVBoxLayout(workspace)
        workspace_layout.setContentsMargins(20, 17, 18, 12)
        workspace_layout.setSpacing(10)
        top = QHBoxLayout()
        self.back_button = QPushButton("‹  Назад")
        self.back_button.setObjectName("backButton")
        self.back_button.clicked.connect(self.go_back)
        self.back_button.hide()
        top.addWidget(self.back_button)
        top.addStretch(1)
        self.status = QLabel(f"Модель: {self.service.llm.model.name}")
        self.status.setObjectName("statusLine")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        top.addWidget(self.status, 1)
        workspace_layout.addLayout(top)
        self.stack = QStackedWidget()
        self.chat_page = self._build_chat_page()
        self.memory_page = MemoryPage(memory)
        self.archive_page = ArchivePage(knowledge)
        self.model_page = ModelPage(self.service.llm.model.id, downloads=getattr(self.service.llm, "model_downloads", None))
        self.file_page = FilePage()
        self.pages = {
            "chat": self.chat_page, "archive": self.archive_page,
            "memory": self.memory_page, "model": self.model_page, "file": self.file_page,
        }
        for page in PAGE_ORDER:
            self.stack.addWidget(self.pages[page])
        self.transition_overlay = WorkspaceTransitionOverlay(self.stack)
        workspace_layout.addWidget(self.stack, 1)
        shell.addWidget(workspace, 1)
        self.character_rail = CharacterRail()
        self.character_rail.setFixedWidth(295)
        shell.addWidget(self.character_rail)
        self._chrome = ChromeFrame(self, central)
        self.title_bar = self._chrome.title_bar
        self.setCentralWidget(self._chrome)

        # Windows and Linux can use different font metrics. Keep every sidebar
        # label and its symbol fully visible without forcing a fixed text width.
        for button in self.nav_buttons.values():
            button.ensurePolished()
        nav.setFixedWidth(max(166, 22 + max(
            button.fontMetrics().horizontalAdvance(button.text()) + 44
            for button in self.nav_buttons.values()
        )))

        self.model_page.requested.connect(self._apply_model)
        self.file_page.attached.connect(self._attach_file)
        self.file_page.cleared.connect(self._remove_attachment)
        self.chat_shortcut = QShortcut(QKeySequence("Ctrl+Return"), self.chat_page)
        self.chat_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.chat_shortcut.activated.connect(self.send_message)
        self.back_shortcut = QShortcut(QKeySequence("Alt+Left"), self)
        self.back_shortcut.activated.connect(self.go_back)
        self._load_history()
        self.input.setFocus(Qt.FocusReason.OtherFocusReason)

    def _build_chat_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 4, 2, 2)
        layout.setSpacing(10)
        layout.addWidget(title("Разговор"))
        layout.addWidget(secondary("Кастиэль • Задайте вопрос или дайте поручение."))
        self.transcript = QTextBrowser()
        self.transcript.setOpenExternalLinks(False)
        self.transcript.setObjectName("transcript")
        # No colored chat bubbles: typography, spacing and muted white labels.
        self.transcript.document().setDefaultStyleSheet(
            "p { color:#ffffff; margin:0 0 16px 0; line-height:1.35; }"
        )
        self.transcript.setFont(QFont("Segoe UI", 10))
        layout.addWidget(self.transcript, 1)

        self.file_label = secondary("Файл не выбран")
        self.file_label.setToolTip("Файл используется только в следующем сообщении.")
        self.file_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.clear_file_button = QPushButton("Убрать")
        self.clear_file_button.clicked.connect(self.clear_selected_file)
        self.clear_file_button.hide()
        quick_file = QPushButton("Файл…")
        quick_file.clicked.connect(self.select_file)
        self.quick_file_button = quick_file
        row = QHBoxLayout()
        row.addWidget(self.file_label, 1)
        row.addWidget(quick_file)
        row.addWidget(self.clear_file_button)
        layout.addLayout(row)
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("Напишите Кастиэлю…")
        self.input.setMinimumHeight(72)
        self.input.setMaximumHeight(108)
        layout.addWidget(self.input)
        bottom = QHBoxLayout()
        bottom.addWidget(secondary("Ctrl + Enter"), 1)
        self.send_button = QPushButton("Отправить")
        self.send_button.setProperty("primary", True)
        self.send_button.clicked.connect(self.send_message)
        bottom.addWidget(self.send_button)
        layout.addLayout(bottom)
        return page

    @property
    def current_page(self) -> str:
        return self._current_page

    def _set_animations(self, enabled: bool):
        if not enabled:
            self._stop_transition()
            self.character_rail.stop_animation()
        if self.settings_store is not None:
            try:
                self.settings_store.update(ui_animations=bool(enabled))
            except (OSError, ValueError) as exc:
                self.status.setText(f"Настройка не сохранена: {exc}")

    def _stop_transition(self) -> None:
        if self._transition is not None:
            animation = self._transition
            self._transition = None
            animation.stop()
            animation.deleteLater()
        if hasattr(self, "transition_overlay"):
            self.transition_overlay.finish()
        if hasattr(self, "character_rail"):
            self.character_rail.stop_animation()

    def _animate_page(self, old_snapshot, new_snapshot, direction: int):
        # A single progress source drives both cached-page drawing and the
        # character/ring painting. The live widgets are not blurred or rerendered
        # through graphics effects on every frame.
        self.transition_overlay.begin(old_snapshot, new_snapshot, direction)
        animation = QVariantAnimation(self)
        self._transition = animation
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setDuration(CharacterRail.DURATION)
        animation.setEasingCurve(QEasingCurve.Type.Linear)
        animation.valueChanged.connect(self._set_transition_progress)
        animation.finished.connect(self._stop_transition)
        animation.start()

    def _set_transition_progress(self, value):
        self.transition_overlay.set_progress(float(value))
        self.character_rail.set_progress(float(value))

    def navigate(self, page: str, *, record: bool = True) -> None:
        if page not in self.pages:
            return
        if page == "model":
            self.model_page.refresh()
        if page == self._current_page:
            self.nav_buttons[page].setChecked(True)
            return
        previous = self._current_page
        if record:
            self._history.append(previous)
            if len(self._history) > 30:
                self._history.pop(0)
        direction = 1 if PAGE_ORDER.index(page) >= PAGE_ORDER.index(previous) else -1
        self._stop_transition()
        animated = self.animations.isChecked() and self.isVisible()
        old_snapshot = self.stack.currentWidget().grab() if animated else None
        self._current_page = page
        if page == "memory":
            self.memory_page.refresh()
        elif page == "archive":
            self.archive_page.refresh()
        self.stack.setCurrentWidget(self.pages[page])
        for key, button in self.nav_buttons.items():
            button.setChecked(key == page)
        self.back_button.setVisible(page != "chat")
        self.character_rail.set_page(page, animated, direction)
        if animated:
            self._animate_page(old_snapshot, self.stack.currentWidget().grab(), direction)
        self.page_changed.emit(page)

    def go_back(self):
        if self._current_page == "chat":
            return
        previous = self._history.pop() if self._history else "chat"
        self.navigate(previous, record=False)

    def open_chat_page(self):
        self.navigate("chat")
        self._show_workspace()
        if not self._sleeping:
            self.input.setFocus(Qt.FocusReason.OtherFocusReason)

    def _show_workspace(self):
        self.show()
        self.raise_()
        self.activateWindow()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "_chrome"):
            self._chrome.update_window_state()

    def nativeEvent(self, event_type, message):
        result = handle_native_maximize(self, message)
        if result is not None:
            return result
        return super().nativeEvent(event_type, message)

    def resizeEvent(self, event):
        if getattr(self, "_transition", None) is not None:
            self._stop_transition()
        scrollbar = self.transcript.verticalScrollBar() if hasattr(self, "transcript") else None
        at_end = scrollbar is not None and scrollbar.maximum() - scrollbar.value() <= 2
        super().resizeEvent(event)
        if hasattr(self, "character_rail"):
            # Expand the portrait on comfortable windows, preserve inputs at 760px.
            self.character_rail.setFixedWidth(max(175, min(310, round(175 + (self.width()-760)*.4))))
        if at_end:
            QTimer.singleShot(0, lambda: scrollbar.setValue(scrollbar.maximum()))

    def _load_history(self) -> None:
        for message in self.memory.recent_chat(limit=100):
            self._append_message(message["role"], message["content"])

    def _append_message(self, role: str, content: str) -> None:
        label = "ВЫ" if role == "user" else "КАСТИЭЛЬ"
        color = "#B8B8B8" if role == "user" else "#FFFFFF"
        safe = html.escape(content).replace("\n", "<br>")
        self.transcript.append(
            f'<p style="color:#ffffff;"><span style="font-size:9pt;color:{color};font-weight:bold;">'
            f'{label}</span><br>{safe}</p>'
        )
        self.transcript.verticalScrollBar().setValue(self.transcript.verticalScrollBar().maximum())

    def submit_text(self, text: str) -> None:
        if text.strip():
            self.navigate("chat")
            # Preserve the old external avatar command behavior: do not force
            # the full window open if it was hidden.
            if self.is_busy:
                self.status.setText("Я ещё отвечаю.")
                return
            self.input.setPlainText(text)
            self.send_message()

    @property
    def is_busy(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def set_sleeping(self, sleeping: bool) -> None:
        self._sleeping = bool(sleeping)
        self.input.setEnabled(not self._sleeping)
        self.send_button.setEnabled(not self._sleeping and not self.is_busy)
        self.file_page.attach_button.setEnabled(not self._sleeping)
        self.quick_file_button.setEnabled(not self._sleeping)
        if self._sleeping:
            self.status.setText("Кастиэль отдыхает. Разбудите его через меню.")
        else:
            self.status.setText(f"Модель: {self.service.llm.model.name}")

    def choose_model(self) -> None:
        self.navigate("model")
        self._show_workspace()

    def _apply_model(self, model_id: str) -> None:
        if self.is_busy:
            self.model_page.notice.setText("Дождитесь ответа Кастиэля, прежде чем менять модель.")
            return
        try:
            selected = self.service.llm.select_model(model_id)
        except (ValueError, RuntimeError, OSError) as exc:
            self.model_page.notice.setText(f"Не удалось выбрать модель: {exc}")
            return
        self.update_model_selection(selected)
        self.model_page.notice.setText("Модель выбрана. Запустится при следующем сообщении.")

    def update_model_selection(self, model: ModelOption) -> None:
        if not self._sleeping:
            self.status.setText(f"Модель: {model.name}")
        self.model_button.setToolTip(model.description)
        self.model_page.set_active(model.id)
        self.model_selection_changed.emit(model)

    def select_file(self) -> None:
        self.navigate("file")

    def _attach_file(self, relative: str, content: str) -> None:
        if self._sleeping:
            self.file_page.notice.setText("Разбудите Кастиэля, прежде чем прикреплять файл.")
            return
        self._selected_file = (relative, content)
        self.file_label.setText(f"Файл: {relative}")
        self.file_label.setToolTip("Используется только в следующем сообщении; в долговременную память содержимое не сохраняется.")
        self.clear_file_button.show()
        self.navigate("chat")
        self.input.setFocus()

    def _remove_attachment(self) -> None:
        self._selected_file = None
        self.file_label.setText("Файл не выбран")
        self.file_label.setToolTip("Файл используется только в следующем сообщении.")
        self.clear_file_button.hide()

    def clear_selected_file(self) -> None:
        self._remove_attachment()
        self.file_page.clear(emit=False)

    def send_message(self) -> None:
        if self._sleeping:
            self.status.setText("Кастиэль отдыхает. Разбудите его через меню.")
            return
        if self.is_busy:
            self.status.setText("Я ещё отвечаю.")
            return
        message = self.input.toPlainText().strip()
        selected_file = self._selected_file
        if not message and selected_file is None:
            return
        if not message and selected_file is not None:
            message = f"Проанализируй выбранный файл {Path(selected_file[0]).name}."
        self.input.clear()
        display_message = message
        if selected_file is not None:
            display_message += f"\n[Файл: {selected_file[0]}]"
        self._append_message("user", display_message)
        self.clear_selected_file()
        self.status.setText("Думаю…")
        self.send_button.setEnabled(False)
        self.model_page.set_busy(True)
        self.thinking_changed.emit(True)
        self._worker = ChatWorker(self.service, message, selected_file)
        self._worker.completed.connect(self._on_response)
        self._worker.failed.connect(self._on_error)
        self._worker.finished.connect(self._on_worker_finished)
        self._worker.start()

    def _on_response(self, response: str) -> None:
        self._append_message("assistant", response)
        self.status.setText("Готов.")
        self.thinking_changed.emit(False)

    def _on_error(self, message: str) -> None:
        self._append_message("assistant", message)
        self.status.setText("Нужна проверка модели или локального сервера.")
        self.thinking_changed.emit(False)

    def _on_worker_finished(self) -> None:
        self.send_button.setEnabled(not self._sleeping)
        if self._worker is not None:
            self._worker.deleteLater()
            self._worker = None
        self.model_page.set_busy(False)

    # Keep these entry point names for tray and avatar, but navigate in-place.
    def open_memory_dialog(self) -> None:
        self.navigate("memory")
        self._show_workspace()

    def open_knowledge_dialog(self) -> None:
        self.navigate("archive")
        self._show_workspace()

    def closeEvent(self, event) -> None:
        self._stop_transition()
        self.character_rail.stop_animation()
        if self._allow_close:
            event.accept()
        else:
            self.hide()
            event.ignore()

    def shutdown_window(self) -> None:
        self._allow_close = True
        self.close()

    def wait_for_worker(self) -> None:
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.wait()
        self.archive_page.wait_for_worker()
        self.model_page.wait_for_worker()
