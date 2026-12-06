"""Click-through OCR boxes aligned with LDPlayer's RenderWindow."""

from __future__ import annotations

import ctypes
import subprocess
import time
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from gui.device_connection import instance_index

_USER32 = ctypes.windll.user32
_USER32.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
_USER32.ClientToScreen.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
_USER32.IsWindow.argtypes = (wintypes.HWND,)
_USER32.IsWindowVisible.argtypes = (wintypes.HWND,)
_USER32.IsIconic.argtypes = (wintypes.HWND,)
_USER32.GetForegroundWindow.argtypes = ()
_USER32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
_USER32.GetParent.argtypes = (wintypes.HWND,)
_USER32.GetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int)
_USER32.SetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)
_USER32.SetWindowPos.argtypes = (
    wintypes.HWND,
    wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
)

_GWL_EXSTYLE = -20
_WS_EX_TRANSPARENT = 0x00000020
_WS_EX_LAYERED = 0x00080000
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_NOACTIVATE = 0x08000000
_SWP_NOACTIVATE = 0x0010
_SWP_SHOWWINDOW = 0x0040
_HWND_TOPMOST = -1


def parse_ldconsole_list2(output: str, index: int) -> tuple[int, int] | None:
    """Return LDPlayer's top window and exact 1280x720 render child."""
    for line in output.splitlines():
        fields = line.strip().split(",")
        if len(fields) < 4:
            continue
        try:
            if int(fields[0]) == index:
                top, render = int(fields[2]), int(fields[3])
                return (top, render) if top > 0 and render > 0 else None
        except ValueError:
            continue
    return None


def _class_name(hwnd: int) -> str:
    buffer = ctypes.create_unicode_buffer(128)
    _USER32.GetClassNameW(hwnd, buffer, len(buffer))
    return buffer.value


def _unique_visible_render() -> tuple[int, int] | None:
    matches = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def visit(top, _param):
        if _class_name(top) != "LDPlayerMainFrame" or not _USER32.IsWindowVisible(top):
            return True

        def child_visit(child, _child_param):
            if _class_name(child) == "RenderWindow":
                matches.append((int(top), int(child)))
            return True

        _USER32.EnumChildWindows(top, callback_type(child_visit), 0)
        return True

    _USER32.EnumWindows(callback_type(visit), 0)
    return matches[0] if len(matches) == 1 else None


def find_emulator_window(adb: str, address: str) -> tuple[int, int] | None:
    index = instance_index(address)
    if index is not None and adb:
        home = Path(adb).parent
        console = next(
            (
                home / name
                for name in ("ldconsole.exe", "dnconsole.exe")
                if (home / name).is_file()
            ),
            None,
        )
        if console is not None:
            try:
                result = subprocess.run(
                    [str(console), "list2"],
                    capture_output=True,
                    timeout=3,
                    check=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                found = parse_ldconsole_list2(
                    result.stdout.decode("gbk", errors="replace"), index
                )
                if found and all(_USER32.IsWindow(hwnd) for hwnd in found):
                    return found
            except (OSError, subprocess.SubprocessError):
                pass
    # Without an instance ID, only use the sole visible LDPlayer window.
    return _unique_visible_render() if index is None else None


def render_client_rect(render: int) -> tuple[int, int, int, int] | None:
    area = wintypes.RECT()
    origin = wintypes.POINT(0, 0)
    if not _USER32.GetClientRect(render, ctypes.byref(area)):
        return None
    if not _USER32.ClientToScreen(render, ctypes.byref(origin)):
        return None
    width, height = area.right - area.left, area.bottom - area.top
    if width < 320 or height < 180:
        return None
    return origin.x, origin.y, width, height


def _covered_by_foreground(top: int, rect: tuple[int, int, int, int]) -> bool:
    foreground = int(_USER32.GetForegroundWindow())
    if foreground == top or int(_USER32.GetParent(foreground)) == top:
        return False
    area = wintypes.RECT()
    if not foreground or not _USER32.GetWindowRect(foreground, ctypes.byref(area)):
        return False
    x, y, width, height = rect
    return (
        area.left < x + width
        and area.right > x
        and area.top < y + height
        and area.bottom > y
    )


class RecognitionOverlay(QWidget):
    """Paint in Qt's UI thread; receive already normalized recognition events."""

    def __init__(self):
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.enabled = False
        self.adb = ""
        self.address = ""
        self.target: tuple[int, int] | None = None
        self.last_search = 0.0
        self.event: dict = {"source": "OCR", "roi": None, "boxes": []}
        self.event_time = 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self._sync)

    def set_connection(self, adb: str, address: str):
        self.adb, self.address = adb, address
        self.target = None
        self.last_search = 0.0
        if self.enabled:
            self._sync()

    def set_enabled(self, enabled: bool):
        self.enabled = enabled
        if enabled:
            self.timer.start()
            self._sync()
        else:
            self.timer.stop()
            self.hide()
            self.event = {"source": "OCR", "roi": None, "boxes": []}

    def show_recognition(self, event: dict):
        if self.enabled:
            self.event = event
            self.event_time = time.monotonic()
            self.update()

    def _make_click_through(self):
        hwnd = int(self.winId())
        style = _USER32.GetWindowLongPtrW(hwnd, _GWL_EXSTYLE)
        desired = style | _WS_EX_LAYERED | _WS_EX_TRANSPARENT
        desired |= _WS_EX_TOOLWINDOW | _WS_EX_NOACTIVATE
        if style != desired:
            _USER32.SetWindowLongPtrW(hwnd, _GWL_EXSTYLE, desired)
        actual = _USER32.GetWindowLongPtrW(hwnd, _GWL_EXSTYLE)
        return actual & (_WS_EX_TRANSPARENT | _WS_EX_NOACTIVATE) == (
            _WS_EX_TRANSPARENT | _WS_EX_NOACTIVATE
        )

    def _sync(self):
        if not self.enabled:
            return
        if self.target is None or not all(_USER32.IsWindow(h) for h in self.target):
            if time.monotonic() - self.last_search < 2:
                self.hide()
                return
            self.last_search = time.monotonic()
            self.target = find_emulator_window(self.adb, self.address)
        if self.target is None:
            self.hide()
            return
        top, render = self.target
        if _USER32.IsIconic(top) or not _USER32.IsWindowVisible(top):
            self.hide()
            return
        rect = render_client_rect(render)
        if rect is None:
            self.hide()
            return
        if _covered_by_foreground(top, rect):
            self.hide()
            return
        if not self.isVisible():
            self.show()
            if not self._make_click_through():
                self.hide()
                return
        if not _USER32.SetWindowPos(
            int(self.winId()),
            _HWND_TOPMOST,
            *rect,
            _SWP_NOACTIVATE | _SWP_SHOWWINDOW,
        ):
            self.hide()
            return
        if time.monotonic() - self.event_time > 5 and self.event["boxes"]:
            self.event = {"source": "OCR", "roi": None, "boxes": []}
            self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        sx, sy = self.width() / 1280, self.height() / 720
        boxes = self.event.get("boxes", [])
        painter.fillRect(8, 8, 144, 27, QColor(0, 0, 0, 170))
        painter.setPen(QColor(80, 230, 245))
        painter.setFont(QFont("Microsoft YaHei", 9))
        painter.drawText(15, 27, f"识别框 · {len(boxes)}")
        roi = self.event.get("roi")
        if roi:
            pen = QPen(QColor(75, 220, 245, 180), 1)
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawRect(
                round(roi[0] * sx),
                round(roi[1] * sy),
                round(roi[2] * sx),
                round(roi[3] * sy),
            )
        for item in boxes:
            x, y, width, height = (
                round(item[key] * scale)
                for key, scale in (("x", sx), ("y", sy), ("w", sx), ("h", sy))
            )
            if x >= self.width() or y >= self.height():
                continue
            painter.setPen(QPen(QColor(91, 246, 133), 2))
            painter.drawRect(x, y, width, height)
            score = item.get("score")
            caption = item.get("label", "")
            if score is not None:
                caption += f" {score:.2f}"
            if caption:
                text_width = min(self.width() - x, max(40, len(caption) * 11 + 8))
                top = max(0, y - 23)
                painter.fillRect(x, top, text_width, 20, QColor(0, 0, 0, 185))
                painter.setPen(QColor(255, 255, 255))
                painter.drawText(x + 3, top + 15, caption)
