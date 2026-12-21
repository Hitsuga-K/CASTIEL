import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QActionGroup, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QMenu,
    QMessageBox,
    QStyle,
    QSystemTrayIcon,
)

from castiel.config.paths import KNOWLEDGE_DB_FILE, PROJECT_ROOT
from castiel.config.settings import SettingsStore
from castiel.core.chat_service import ChatService
from castiel.knowledge.store import KnowledgeStore
from castiel.llm.client import LlamaCppClient
from castiel.llm.models import MODEL_OPTIONS
from castiel.memory.store import MemoryStore
from castiel.tools.registry import AppRegistry
from castiel.ui.avatar_window import AvatarWindow
from castiel.ui.main_window import ChatWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("CASTIEL")
    app.setQuitOnLastWindowClosed(False)

    try:
        settings_store = SettingsStore()
        settings = settings_store.value
        database_path = settings_store.resolve_project_path(settings.database_path)
        memory = MemoryStore(database_path)
        knowledge = KnowledgeStore(KNOWLEDGE_DB_FILE)
        llm = LlamaCppClient(settings, settings_store)
        service = ChatService(llm, memory, AppRegistry(), knowledge=knowledge)
    except Exception as exc:
        QMessageBox.critical(None, "CASTIEL", f"Не удалось запустить приложение:\n{exc}")
        return 1

    chat = ChatWindow(service, memory, knowledge)
    avatar = AvatarWindow(settings_store)
    avatar.open_chat.connect(chat.show)
    avatar.open_chat.connect(chat.raise_)
    avatar.open_chat.connect(chat.activateWindow)
    avatar.submit_command.connect(chat.submit_text)
    avatar.open_memory.connect(chat.open_memory_dialog)
    avatar.open_settings.connect(avatar.open_settings_dialog)
    avatar.exit_requested.connect(app.quit)
    chat.thinking_changed.connect(avatar.set_thinking)

    icon_path = PROJECT_ROOT / "assets" / "avatar" / "castiel_idle.webp"
    tray_icon = QIcon(str(icon_path))
    if tray_icon.isNull():
        tray_icon = app.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
    tray = QSystemTrayIcon(tray_icon, app)
    tray.setToolTip("CASTIEL")

    menu = QMenu()
    show_chat_action = menu.addAction("Открыть чат")
    show_avatar_action = menu.addAction("Показать аватар")
    hide_avatar_action = menu.addAction("Скрыть аватар")
    menu.addAction("Память", chat.open_memory_dialog)
    menu.addAction("Ангельский архив", chat.open_knowledge_dialog)
    menu.addAction("Настройки", avatar.open_settings_dialog)
    model_menu = menu.addMenu("Модели Qwen")
    model_group = QActionGroup(model_menu)
    model_group.setExclusive(True)
    model_actions = {}
    for model_option in MODEL_OPTIONS:
        action = model_menu.addAction(model_option.name)
        action.setCheckable(True)
        action.setChecked(model_option.id == llm.model.id)
        action.setToolTip(model_option.description)
        model_group.addAction(action)
        model_actions[model_option.id] = action

        action.triggered.connect(
            lambda _checked=False, model_id=model_option.id: select_model_from_tray(model_id)
        )
    chat.model_selection_changed.connect(
        lambda model: model_actions[model.id].setChecked(True)
    )

    sleep_action = menu.addAction("Режим сна")
    sleep_action.setCheckable(True)
    menu.addSeparator()
    exit_action = menu.addAction("Выход")
    tray.setContextMenu(menu)

    show_chat_action.triggered.connect(chat.show)
    show_chat_action.triggered.connect(chat.raise_)
    show_chat_action.triggered.connect(chat.activateWindow)
    show_avatar_action.triggered.connect(avatar.restore)
    hide_avatar_action.triggered.connect(avatar.hide)
    exit_action.triggered.connect(app.quit)

    def select_model_from_tray(model_id: str) -> None:
        if chat.is_busy:
            model_actions[llm.model.id].setChecked(True)
            QMessageBox.information(
                chat,
                "Модель CASTIEL",
                "Дождитесь ответа Кастиэля, прежде чем менять модель.",
            )
            return
        try:
            selected = llm.select_model(model_id)
        except ValueError as exc:
            model_actions[llm.model.id].setChecked(True)
            QMessageBox.warning(chat, "Модель CASTIEL", str(exc))
            return
        model_actions[selected.id].setChecked(True)
        chat.update_model_selection(selected)

    def set_sleep_mode(sleeping: bool) -> None:
        if sleeping and chat.is_busy:
            QMessageBox.information(
                chat,
                "CASTIEL",
                "Дождитесь ответа Кастиэля, прежде чем включать режим сна.",
            )
            sleep_action.blockSignals(True)
            sleep_action.setChecked(False)
            sleep_action.blockSignals(False)
            return
        if sleeping:
            llm.shutdown()
        chat.set_sleeping(sleeping)
        avatar.set_sleeping(sleeping)
        sleep_action.blockSignals(True)
        sleep_action.setChecked(sleeping)
        sleep_action.blockSignals(False)

    sleep_action.toggled.connect(set_sleep_mode)
    avatar.sleep_requested.connect(set_sleep_mode)
    tray.activated.connect(
        lambda reason: chat.show()
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick
        else None
    )

    if not QSystemTrayIcon.isSystemTrayAvailable():
        QMessageBox.information(
            None,
            "CASTIEL",
            "Системный трей недоступен. Полный чат открыт, чтобы приложение можно было вернуть.",
        )
        chat.show()
    else:
        tray.show()
        avatar.show()

    def cleanup() -> None:
        tray.hide()
        avatar.save_position()
        llm.shutdown()
        chat.wait_for_worker()
        chat.shutdown_window()
        memory.close()
        knowledge.close()

    app.aboutToQuit.connect(cleanup)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
