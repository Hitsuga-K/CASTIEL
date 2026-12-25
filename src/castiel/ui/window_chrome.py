"""Small frameless main-window title bar; only this application's window."""
import math
import sys
import ctypes
from ctypes import wintypes

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QToolButton, QVBoxLayout, QWidget
from castiel.config.paths import RESOURCE_ROOT


TITLE_STYLESHEET = """
QWidget#castielTitleBar { background: #080808; border-bottom: 1px solid #252525; }
QLabel#chromeName { background: transparent; color: #FFFFFF; font-size: 13px; font-weight: 600; }
QLabel#chromeIcon { background: transparent; }
QToolButton[chrome="true"] { background: #080808; color: #FFFFFF; border: 1px solid transparent;
                            border-radius: 3px; padding: 0; }
QToolButton[chrome="true"]:hover { background: #252525; }
QToolButton[chrome="true"]:pressed { background: #414141; }
QToolButton[chrome="true"]:focus { border-color: #AAAAAA; }
QToolButton#chromeClose:hover { background: #373737; }
QToolButton#chromeClose:pressed { background: #555555; }
"""

LEFT, RIGHT = Qt.Edge.LeftEdge, Qt.Edge.RightEdge
TOP, BOTTOM = Qt.Edge.TopEdge, Qt.Edge.BottomEdge


def _control_icon(name: str) -> QIcon:
    return QIcon(str(RESOURCE_ROOT / "assets" / "interface" / "ui" / f"window_{name}.svg"))


def try_system_move(window: QWidget) -> bool:
    handle = window.windowHandle()
    try:
        return bool(handle is not None and handle.startSystemMove())
    except (AttributeError, RuntimeError):
        return False


def try_system_resize(window: QWidget, edges) -> bool:
    handle = window.windowHandle()
    try:
        return bool(handle is not None and handle.startSystemResize(edges))
    except (AttributeError, RuntimeError):
        return False


def resized_geometry(start: QRect, delta: QPoint, edges, minimum: QSize, maximum: QSize) -> QRect:
    """Fallback in Qt logical pixels, anchoring the opposite edge/corner."""
    x,y,w,h = start.x(),start.y(),start.width(),start.height()
    minw,minh = max(1,minimum.width()),max(1,minimum.height())
    maxw,maxh = max(minw,maximum.width()),max(minh,maximum.height())
    if edges & LEFT:
        neww = min(maxw,max(minw,w-delta.x()))
        x += w-neww
        w = neww
    elif edges & RIGHT:
        w = min(maxw,max(minw,w+delta.x()))
    if edges & TOP:
        newh = min(maxh,max(minh,h-delta.y()))
        y += h-newh
        h = newh
    elif edges & BOTTOM:
        h = min(maxh,max(minh,h+delta.y()))
    return QRect(x,y,w,h)


def maximized_work_area(monitor: tuple[int,int,int,int], work: tuple[int,int,int,int]) -> tuple[int,int,int,int]:
    """Win32's max position is relative to that monitor, in physical pixels."""
    mx,my,_,_ = monitor
    wx,wy,wr,wb = work
    return wx-mx,wy-my,max(1,wr-wx),max(1,wb-wy)


def handle_native_maximize(window: QWidget, message) -> tuple[bool,int] | None:
    """WM_GETMINMAXINFO: frameless maximization must leave the taskbar visible.

    DWM/Win32 monitor rectangles are already device pixels. Qt minimum and
    maximum widget dimensions are logical; scale only those by the window DPI.
    No window styles or system-wide themes are modified.
    """
    if sys.platform != "win32":
        return None
    try:
        msg = wintypes.MSG.from_address(int(message))
        if msg.message != 0x0024 or not msg.lParam or not msg.hwnd:
            return None

        class MonitorInfo(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
            ]

        class MinMaxInfo(ctypes.Structure):
            _fields_ = [
                ("ptReserved", wintypes.POINT),
                ("ptMaxSize", wintypes.POINT),
                ("ptMaxPosition", wintypes.POINT),
                ("ptMinTrackSize", wintypes.POINT),
                ("ptMaxTrackSize", wintypes.POINT),
            ]

        user = ctypes.WinDLL("user32", use_last_error=True)
        user.MonitorFromWindow.argtypes = [wintypes.HWND,wintypes.DWORD]
        user.MonitorFromWindow.restype = wintypes.HANDLE
        user.GetMonitorInfoW.argtypes = [wintypes.HANDLE,ctypes.POINTER(MonitorInfo)]
        monitor = user.MonitorFromWindow(msg.hwnd,2)
        info = MonitorInfo()
        info.cbSize = ctypes.sizeof(info)
        if not monitor or not user.GetMonitorInfoW(monitor,ctypes.byref(info)):
            return None
        rect = info.rcMonitor
        work = info.rcWork
        x,y,w,h = maximized_work_area(
            (rect.left,rect.top,rect.right,rect.bottom),
            (work.left,work.top,work.right,work.bottom),
        )
        mm = MinMaxInfo.from_address(int(msg.lParam))
        mm.ptMaxPosition.x,mm.ptMaxPosition.y = x,y
        mm.ptMaxSize.x,mm.ptMaxSize.y = w,h
        get_dpi = getattr(user,"GetDpiForWindow",None)
        if get_dpi is not None:
            get_dpi.argtypes = [wintypes.HWND]
            get_dpi.restype = wintypes.UINT
            scale = (get_dpi(msg.hwnd) or 96)/96
        else:
            scale = window.devicePixelRatioF()
        mm.ptMinTrackSize.x = max(mm.ptMinTrackSize.x, math.ceil(window.minimumWidth()*scale))
        mm.ptMinTrackSize.y = max(mm.ptMinTrackSize.y, math.ceil(window.minimumHeight()*scale))
        if window.maximumWidth() < 16777215:
            mm.ptMaxTrackSize.x = min(mm.ptMaxTrackSize.x, math.ceil(window.maximumWidth()*scale))
        if window.maximumHeight() < 16777215:
            mm.ptMaxTrackSize.y = min(mm.ptMaxTrackSize.y, math.ceil(window.maximumHeight()*scale))
        return True,0
    except (AttributeError, OSError, TypeError, ValueError):
        # Let Qt handle native messages if a platform API is unavailable.
        return None


class TitleBar(QWidget):
    HEIGHT = 32
    def __init__(self, window: QWidget, parent=None):
        super().__init__(parent)
        self.window_ref = window
        self.setObjectName("castielTitleBar")
        self.setStyleSheet(TITLE_STYLESHEET)
        self.setFixedHeight(self.HEIGHT)
        self._press_global = None
        self._start_window_pos = None
        self._press_local = None
        self._manual_drag = False
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10,0,2,1)
        layout.setSpacing(3)
        icon = QLabel()
        icon.setObjectName("chromeIcon")
        icon.setFixedSize(21,21)
        pix = QPixmap(str(RESOURCE_ROOT / "assets" / "interface" / "symbols" / "castiel.png"))
        if not pix.isNull():
            ratio = self.devicePixelRatioF()
            pixels = max(1, round(21 * ratio))
            scaled = pix.scaled(pixels,pixels,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
            scaled.setDevicePixelRatio(ratio)
            icon.setPixmap(scaled)
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        name = QLabel("CASTIEL")
        name.setObjectName("chromeName")
        name.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(icon)
        layout.addWidget(name)
        layout.addStretch(1)

        self.minimize_button = self._button("minimize","Свернуть","chromeMinimize")
        self.maximize_button = self._button("maximize","Развернуть","chromeMaximize")
        self.close_button = self._button("close","Закрыть","chromeClose")
        self.minimize_button.clicked.connect(window.showMinimized)
        self.maximize_button.clicked.connect(self.toggle_maximized)
        self.close_button.clicked.connect(window.close)
        for button in (self.minimize_button,self.maximize_button,self.close_button):
            layout.addWidget(button)
        self.update_window_state()

    def _button(self, icon: str, label: str, object_name: str) -> QToolButton:
        button = QToolButton(self)
        button.setObjectName(object_name)
        button.setProperty("chrome",True)
        button.setIcon(_control_icon(icon))
        button.setIconSize(QSize(16,16))
        button.setFixedSize(44,30)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        button.setToolTip(label)
        button.setAccessibleName(label)
        return button

    def toggle_maximized(self):
        if self.window_ref.isMaximized() or self.window_ref.isFullScreen():
            self.window_ref.showNormal()
        else:
            self.window_ref.showMaximized()
        self.update_window_state()

    def update_window_state(self):
        maximized = self.window_ref.isMaximized() or self.window_ref.isFullScreen()
        label = "Восстановить" if maximized else "Развернуть"
        self.maximize_button.setIcon(_control_icon("restore" if maximized else "maximize"))
        self.maximize_button.setToolTip(label)
        self.maximize_button.setAccessibleName(label)

    def mousePressEvent(self, event):
        if event.button()==Qt.MouseButton.LeftButton:
            self._press_global=event.globalPosition().toPoint()
            self._press_local=event.position().toPoint()
            self._start_window_pos=self.window_ref.frameGeometry().topLeft()
            self._manual_drag=False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._press_global is not None and event.buttons() & Qt.MouseButton.LeftButton:
            point=event.globalPosition().toPoint()
            delta=point-self._press_global
            if not self._manual_drag:
                if delta.manhattanLength()<QApplication.startDragDistance():
                    event.accept()
                    return
                # Ask Qt/OS to drag first (native snap where supported).
                if try_system_move(self.window_ref):
                    self._press_global=None
                    event.accept()
                    return
                self._manual_drag=True
                if self.window_ref.isMaximized():
                    ratio=max(0.0,min(1.0,self._press_local.x()/max(1,self.width())))
                    self.window_ref.showNormal()
                    self._start_window_pos=point-QPoint(round(self.window_ref.width()*ratio),self._press_local.y())
                    self._press_global=point
                    delta=QPoint()
            self.window_ref.move(self._start_window_pos+delta)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button()==Qt.MouseButton.LeftButton:
            self._press_global=None
            self._manual_drag=False
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button()==Qt.MouseButton.LeftButton:
            self._press_global=None
            self._manual_drag=False
            self.toggle_maximized()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class ResizeHandle(QWidget):
    def __init__(self, owner: QWidget, edges, parent):
        super().__init__(parent)
        self.owner=owner
        self.edges=edges
        self._start=None
        self._global=None
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        if edges in (LEFT,RIGHT):
            cursor=Qt.CursorShape.SizeHorCursor
        elif edges in (TOP,BOTTOM):
            cursor=Qt.CursorShape.SizeVerCursor
        elif edges in (LEFT|TOP,RIGHT|BOTTOM):
            cursor=Qt.CursorShape.SizeFDiagCursor
        else:
            cursor=Qt.CursorShape.SizeBDiagCursor
        self.setCursor(cursor)

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton and not self.owner.isMaximized():
            self._start=None
            self._global=None
            if not try_system_resize(self.owner,self.edges):
                self._start=QRect(self.owner.geometry())
                self._global=event.globalPosition().toPoint()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self,event):
        if self._start is not None and event.buttons() & Qt.MouseButton.LeftButton:
            delta=event.globalPosition().toPoint()-self._global
            self.owner.setGeometry(resized_geometry(self._start,delta,self.edges,
                                                   self.owner.minimumSize(),self.owner.maximumSize()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            self._start=None
            self._global=None
            event.accept()
            return
        super().mouseReleaseEvent(event)


class ChromeFrame(QWidget):
    """Eight tiny edge/corner handles outside content, no global event filter."""
    BORDER=5
    def __init__(self, window: QWidget, content: QWidget):
        super().__init__()
        self.owner=window
        self.layout_box=QVBoxLayout(self)
        self.layout_box.setSpacing(0)
        self.title_bar=TitleBar(window,self)
        self.layout_box.addWidget(self.title_bar)
        self.layout_box.addWidget(content,1)
        self.handles={edges:ResizeHandle(window,edges,self)
                      for edges in (LEFT,RIGHT,TOP,BOTTOM,LEFT|TOP,RIGHT|TOP,LEFT|BOTTOM,RIGHT|BOTTOM)}
        self.update_window_state()

    def update_window_state(self):
        maxed=self.owner.isMaximized() or self.owner.isFullScreen()
        margin=0 if maxed else self.BORDER
        self.layout_box.setContentsMargins(margin,margin,margin,margin)
        self.title_bar.update_window_state()
        for handle in self.handles.values():
            handle.setVisible(not maxed)
        self._position_handles()

    def _position_handles(self):
        m=self.BORDER;w,h=self.width(),self.height()
        rectangles={
            LEFT:(0,m,m,max(0,h-2*m)), RIGHT:(max(0,w-m),m,m,max(0,h-2*m)),
            TOP:(m,0,max(0,w-2*m),m), BOTTOM:(m,max(0,h-m),max(0,w-2*m),m),
            LEFT|TOP:(0,0,m,m), RIGHT|TOP:(max(0,w-m),0,m,m),
            LEFT|BOTTOM:(0,max(0,h-m),m,m), RIGHT|BOTTOM:(max(0,w-m),max(0,h-m),m,m),
        }
        for edges,handle in self.handles.items():
            handle.setGeometry(*rectangles[edges])
            handle.raise_()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self._position_handles()
