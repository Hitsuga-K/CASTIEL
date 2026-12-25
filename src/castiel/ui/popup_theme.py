"""Monochrome styling for CASTIEL-owned popups; no desktop or OS-dialog changes."""
import sys
from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QColor, QCursor, QPalette
from PySide6.QtWidgets import QMenu, QMessageBox, QSystemTrayIcon
from castiel.config.paths import RESOURCE_ROOT

_ARROW = (RESOURCE_ROOT / "assets/interface/ui/menu_arrow.svg").as_posix()
_CHECK = (RESOURCE_ROOT / "assets/interface/ui/menu_check.svg").as_posix()
MENU_STYLESHEET = """
QMenu { background-color: #0D0D0D; color: #FFFFFF; border: 1px solid #525252;
        border-radius: 6px; padding: 5px; font-size: 13px; }
QMenu::item { background-color: transparent; color: #F5F5F5;
             padding: 8px 26px 8px 28px; border-radius: 4px; }
QMenu::item:selected { background-color: #292929; color: #FFFFFF; }
QMenu::item:disabled { color: #888888; background-color: transparent; }
QMenu::separator { height: 1px; background: #373737; margin: 4px 8px; }
QMenu::indicator { width: 13px; height: 13px; left: 8px;
                   border: 1px solid #888888; border-radius: 3px; }
QMenu::indicator:unchecked { background: transparent; }
QMenu::indicator:checked { image: url("__CHECK__"); background: #FFFFFF; border-color: #FFFFFF; }
QMenu::indicator:checked:disabled { background: #777777; border-color: #777777; }
QMenu::right-arrow { width: 12px; height: 12px; right: 7px; image: url("__ARROW__"); }
""".replace("__ARROW__", _ARROW).replace("__CHECK__", _CHECK)

DIALOG_STYLESHEET = """
QDialog#castielDialog, QMessageBox, QInputDialog { background: #000000; color: #FFFFFF; }
QLabel { color: #EEEEEE; background: transparent; font-size: 13px; }
QPushButton { background: #111111; color: #FFFFFF; border: 1px solid #444444;
              border-radius: 6px; padding: 7px 12px; min-height: 18px; font-size: 13px; }
QPushButton:hover { background: #252525; border-color: #777777; }
QPushButton:pressed { background: #383838; }
QPushButton:focus { border-color: #FFFFFF; }
QPushButton:default { background: #FFFFFF; color: #000000; border-color: #FFFFFF; font-weight: 600; }
QPushButton:default:hover { background: #DDDDDD; }
QPushButton:disabled { color: #888888; background: #151515; border-color: #333333; }
QLineEdit, QPlainTextEdit, QTextEdit, QListWidget, QComboBox {
    background: #111111; color: #FFFFFF; border: 1px solid #444444; border-radius: 6px;
    padding: 7px; selection-background-color: #FFFFFF; selection-color: #000000;
    placeholder-text-color: #AAAAAA; font-size: 13px; }
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QListWidget:focus, QComboBox:focus {
    border-color: #CCCCCC; }
QListWidget::item { padding: 7px 4px; border-bottom: 1px solid #262626; }
QListWidget::item:selected { background: #FFFFFF; color: #000000; }
QComboBox QAbstractItemView { background: #111111; color: #FFFFFF;
    selection-background-color: #FFFFFF; selection-color: #000000; border: 1px solid #444444; }
QSlider::groove:horizontal { height: 4px; background: #353535; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #B8B8B8; border-radius: 2px; }
QSlider::handle:horizontal { width: 14px; margin: -5px 0; background: #FFFFFF; border-radius: 7px; }
QSlider::handle:horizontal:hover { background: #D0D0D0; }
QScrollBar:vertical { width: 7px; background: #000000; border: 0; }
QScrollBar::handle:vertical { background: #444444; border-radius: 3px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: #000000; }
QDialogButtonBox { background: transparent; }
"""

# Scope global selectors to actual popups (never QWidget: chibi is transparent).
POPUP_STYLESHEET = MENU_STYLESHEET + """
QMessageBox, QInputDialog { background: #000000; color: #FFFFFF; }
QMessageBox QLabel, QInputDialog QLabel { background: transparent; color: #EEEEEE; }
QMessageBox QPushButton, QInputDialog QPushButton {
    background: #111111; color: #FFFFFF; border: 1px solid #444444;
    border-radius: 6px; padding: 7px 12px; min-height: 18px; }
QMessageBox QPushButton:default, QInputDialog QPushButton:default {
    background: #FFFFFF; color: #000000; border-color: #FFFFFF; }
QMessageBox QPushButton:hover, QInputDialog QPushButton:hover { border-color: #AAAAAA; }
QInputDialog QLineEdit, QInputDialog QPlainTextEdit, QInputDialog QTextEdit {
    background: #111111; color: #FFFFFF; border: 1px solid #555555;
    border-radius: 5px; padding: 5px; selection-background-color: #FFFFFF; selection-color: #000000; }
QToolTip { color: #FFFFFF; background: #111111; border: 1px solid #555555; }
"""

COMMAND_STYLESHEET = """
QFrame#avatarCommandPanel { background: #090909; border: 1px solid #555555;
                           border-radius: 8px; }
QLineEdit#avatarCommandInput { background: #111111; color: #FFFFFF;
    placeholder-text-color: #AAAAAA; border: 1px solid #404040; border-radius: 5px;
    padding: 6px 8px; font-size: 13px; selection-background-color: #FFFFFF; selection-color: #000000; }
QLineEdit#avatarCommandInput:focus { border-color: #B8B8B8; }
QPushButton#avatarChatButton { background: #FFFFFF; color: #000000; border: 1px solid #FFFFFF;
    border-radius: 5px; padding: 6px 10px; font-size: 13px; font-weight: 600; }
QPushButton#avatarChatButton:hover { background: #D9D9D9; }
QPushButton#avatarChatButton:pressed { background: #BEBEBE; }
QPushButton#avatarChatButton:disabled { background: #333333; color: #888888; border-color: #333333; }
QPushButton#avatarCloseButton { background: #111111; color: #FFFFFF; border: 1px solid #3D3D3D;
    border-radius: 5px; padding: 3px; font-size: 17px; font-weight: 500; }
QPushButton#avatarCloseButton:hover { background: #292929; border-color: #A0A0A0; }
QPushButton#avatarCloseButton:pressed { background: #444444; }
QPushButton#avatarCloseButton:focus { border-color: #AAAAAA; }
QPushButton#avatarChatButton:focus { border: 1px solid #999999; }
"""
STATE_STYLESHEET = """
QLabel#avatarState { background: #090909; color: #FFFFFF; border: 1px solid #555555;
    border-radius: 5px; padding: 3px 7px; font-size: 12px; }
"""

def _palette(widget):
    palette = widget.palette()
    for role, value in (
        (QPalette.ColorRole.Window, "#000000"), (QPalette.ColorRole.WindowText, "#FFFFFF"),
        (QPalette.ColorRole.Base, "#111111"), (QPalette.ColorRole.Text, "#FFFFFF"),
        (QPalette.ColorRole.Button, "#111111"), (QPalette.ColorRole.ButtonText, "#FFFFFF"),
        (QPalette.ColorRole.Highlight, "#FFFFFF"), (QPalette.ColorRole.HighlightedText, "#000000"),
        (QPalette.ColorRole.PlaceholderText, "#AAAAAA"),
    ):
        palette.setColor(role, QColor(value))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor("#888888"))
    widget.setPalette(palette)

def install_popup_theme(app) -> None:
    app.setStyleSheet(app.styleSheet() + "\n" + POPUP_STYLESHEET)

def style_dialog(dialog):
    dialog.setObjectName("castielDialog")
    _palette(dialog)
    dialog.setStyleSheet(DIALOG_STYLESHEET)
    return dialog

def style_menu(menu: QMenu) -> QMenu:
    _palette(menu)
    menu.setStyleSheet(MENU_STYLESHEET)
    return menu

def make_menu(parent=None) -> QMenu:
    return style_menu(QMenu(parent))

def bind_tray_menu(tray, menu: QMenu, *, windows: bool | None = None) -> None:
    """Windows: use the actual Qt popup, not a native HMENU."""
    if windows is None:
        windows = sys.platform == "win32"
    if not windows:
        tray.setContextMenu(menu)
        return
    tray.setContextMenu(None)
    def popup():
        if not menu.isVisible():
            menu.popup(QCursor.pos())
    def on_context(reason):
        if reason == QSystemTrayIcon.ActivationReason.Context:
            QTimer.singleShot(0, popup)
    tray.activated.connect(on_context)

def dialog_notice(parent, title: str, text: str,
                  buttons=QMessageBox.StandardButton.Ok,
                  default=QMessageBox.StandardButton.NoButton):
    box = QMessageBox(parent)
    if hasattr(QMessageBox, "Option") and hasattr(QMessageBox.Option, "DontUseNativeDialog"):
        box.setOption(QMessageBox.Option.DontUseNativeDialog, True)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(text)
    box.setStandardButtons(buttons)
    if default != QMessageBox.StandardButton.NoButton:
        box.setDefaultButton(default)
    style_dialog(box)
    box.exec()
    clicked = box.clickedButton()
    return box.standardButton(clicked) if clicked else QMessageBox.StandardButton.NoButton
