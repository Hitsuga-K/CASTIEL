from PySide6.QtCore import QThread, Signal

from castiel.core.chat_service import ChatService


class ChatWorker(QThread):
    completed = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        service: ChatService,
        message: str,
        selected_file: tuple[str, str] | None = None,
    ) -> None:
        super().__init__()
        self._service = service
        self._message = message
        self._selected_file = selected_file

    def run(self) -> None:
        try:
            self.completed.emit(
                self._service.respond(self._message, selected_file=self._selected_file)
            )
        except Exception as exc:
            self.failed.emit(str(exc))
