from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from castiel.tools.registry import AppRegistry

from castiel.ui.popup_theme import style_dialog, dialog_notice


class AppRegistryDialog(QDialog):
    def __init__(self, registry: AppRegistry, parent=None) -> None:
        super().__init__(parent)
        style_dialog(self)
        self.registry = registry
        self.setWindowTitle("Разрешённые приложения")
        self.resize(650, 400)

        description = QLabel(
            "Добавленные здесь приложения Кастиэль может запускать из чата по имени или альтернативному названию. "
            "Файл выбираете вы; модель не может менять путь или передавать аргументы запуска."
        )
        description.setWordWrap(True)
        self.apps = QListWidget()
        self.add_button = QPushButton("Добавить приложение…")
        self.remove_button = QPushButton("Удалить из списка")
        self.add_button.clicked.connect(self.add_app)
        self.remove_button.clicked.connect(self.remove_selected)

        actions = QHBoxLayout()
        actions.addWidget(self.add_button)
        actions.addWidget(self.remove_button)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("Закрыть")
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)

        layout = QVBoxLayout(self)
        layout.addWidget(description)
        layout.addWidget(self.apps, 1)
        layout.addLayout(actions)
        layout.addWidget(buttons)
        self.refresh()

    def refresh(self) -> None:
        self.apps.clear()
        try:
            entries = self.registry.apps()
        except ValueError as exc:
            dialog_notice(self, "Список приложений", str(exc))
            return
        for entry in entries:
            item = QListWidgetItem(f"{entry.name}  —  {entry.path}")
            item.setData(Qt.ItemDataRole.UserRole, entry.name)
            self.apps.addItem(item)

    def add_app(self) -> None:
        file_path, _selected_filter = QFileDialog.getOpenFileName(
            self,
            "Выберите приложение или ярлык",
            str(Path.home()),
            "Приложения (*.exe *.lnk);;Все файлы (*.*)",
        )
        if not file_path:
            return

        path = Path(file_path)
        name, accepted = QInputDialog.getText(
            self,
            "Имя приложения",
            "Как Кастиэль будет находить это приложение?",
            text=path.stem,
        )
        if not accepted or not name.strip():
            return

        aliases_text, accepted = QInputDialog.getText(
            self,
            "Дополнительные названия",
            "Необязательные названия через запятую:",
        )
        if not accepted:
            return
        aliases = tuple(alias.strip() for alias in aliases_text.split(",") if alias.strip())
        try:
            self.registry.add_app(name, path, aliases)
        except (OSError, ValueError) as exc:
            dialog_notice(self, "Не удалось добавить приложение", str(exc))
            return
        self.refresh()

    def remove_selected(self) -> None:
        item = self.apps.currentItem()
        if item is None:
            return
        name = str(item.data(Qt.ItemDataRole.UserRole))
        answer = dialog_notice(
            self,
            "Удалить приложение",
            f"Убрать «{name}» из разрешённого списка? Само приложение останется на месте.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            try:
                self.registry.remove_app(name)
            except (OSError, ValueError) as exc:
                dialog_notice(self, "Не удалось удалить приложение", str(exc))
            else:
                self.refresh()
