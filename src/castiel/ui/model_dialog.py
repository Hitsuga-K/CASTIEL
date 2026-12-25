from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QVBoxLayout,
)

from castiel.llm.models import MODEL_OPTIONS, get_model_option

from castiel.ui.popup_theme import style_dialog, dialog_notice


class ModelSelectionDialog(QDialog):
    def __init__(self, current_model_id: str, parent=None) -> None:
        super().__init__(parent)
        style_dialog(self)
        self.setWindowTitle("Модель CASTIEL")
        self.resize(520, 230)

        self.model_combo = QComboBox()
        for model in MODEL_OPTIONS:
            self.model_combo.addItem(model.name, model.id)

        current_index = self.model_combo.findData(current_model_id)
        self.model_combo.setCurrentIndex(max(0, current_index))
        self.description = QLabel()
        self.description.setWordWrap(True)
        self.model_combo.currentIndexChanged.connect(self._update_description)

        note = QLabel(
            "Удалённые модели скачиваются при первом запросе и остаются в кэше. "
            "Модели 14B и крупнее требуют много RAM и места; для ПК с 12 ГБ RAM "
            "лучше начать с Qwen3 0.6B–4B."
        )
        note.setWordWrap(True)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Выберите модель:"))
        layout.addWidget(self.model_combo)
        layout.addWidget(self.description)
        layout.addWidget(note)
        layout.addWidget(buttons)
        self._update_description()

    @property
    def model_id(self) -> str:
        return str(self.model_combo.currentData())

    def _update_description(self) -> None:
        model = get_model_option(self.model_id)
        self.description.setText(model.description)
