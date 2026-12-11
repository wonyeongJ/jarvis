"""Windows system tray residency and global hotkey controller."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import os
import sys

from PyQt5.QtCore import QObject
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import QAction, QApplication, QMenu, QSystemTrayIcon

from core.paths import resource_path
from core.settings import get_jarvis_hotkey


class TrayHotkeyController(QObject):
    """Manage system tray notifications, close-to-tray behavior, and Windows global hotkey."""

    HOTKEY_ID = 0x4A56
    _MOD_ALT = 0x0001
    _MOD_CONTROL = 0x0002
    _MOD_SHIFT = 0x0004
    _MOD_NOREPEAT = 0x4000
    _VK_SPACE = 0x20
    _VK_J = 0x4A

    def __init__(self, window, *, on_show, on_quit):
        super().__init__(window)
        self.window = window
        self._on_show = on_show
        self._on_quit = on_quit
        self.tray_icon: QSystemTrayIcon | None = None
        self.hotkey_registered = False
        self.hotkey_label = ""
        self._tray_close_notified = False

    def init_tray(self) -> QSystemTrayIcon | None:
        """Initialize the Windows system tray icon and context menu."""
        try:
            if not QSystemTrayIcon.isSystemTrayAvailable():
                return None
            icon_path = resource_path("images/pngegg.png")
            if not os.path.exists(icon_path):
                icon_path = resource_path("images/jarvis_icon.jpg")
            icon = QIcon(icon_path) if os.path.exists(icon_path) else self.window.windowIcon()
            tray = QSystemTrayIcon(icon, self.window)
            tray.setToolTip("Jarvis AI 비서")
            menu = QMenu(self.window)
            action_show = QAction("Jarvis 열기", self.window)
            action_show.triggered.connect(self._on_show)
            action_quit = QAction("완전 종료", self.window)
            action_quit.triggered.connect(self._on_quit)
            menu.addAction(action_show)
            menu.addAction(action_quit)
            tray.setContextMenu(menu)
            tray.activated.connect(self._on_activated)
            tray.show()
            self.tray_icon = tray
            return tray
        except Exception:
            self.tray_icon = None
            return None

    def _on_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self._on_show()

    def show_notification(self, title: str, message: str, msec: int = 8000) -> None:
        if self.tray_icon and self.tray_icon.isVisible():
            self.tray_icon.showMessage(title, message, QSystemTrayIcon.Information, msec)

    def register_hotkey(self) -> bool:
        """Register Windows global hotkey (preferred from settings, fallback to alternate)."""
        if sys.platform != "win32" or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return False

        preferred = get_jarvis_hotkey()
        if preferred in ("alt+space", "alt_space"):
            candidates = [
                ("Alt+Space", self._MOD_ALT | self._MOD_NOREPEAT, self._VK_SPACE),
                ("Ctrl+Shift+J", self._MOD_CONTROL | self._MOD_SHIFT | self._MOD_NOREPEAT, self._VK_J),
            ]
        else:
            candidates = [
                ("Ctrl+Shift+J", self._MOD_CONTROL | self._MOD_SHIFT | self._MOD_NOREPEAT, self._VK_J),
                ("Alt+Space", self._MOD_ALT | self._MOD_NOREPEAT, self._VK_SPACE),
            ]

        try:
            hwnd = int(self.window.winId())
            user32 = ctypes.windll.user32
            for label, mods, vk in candidates:
                if user32.RegisterHotKey(hwnd, self.HOTKEY_ID, mods, vk):
                    self.hotkey_registered = True
                    self.hotkey_label = label
                    return True
        except Exception:
            pass
        self.hotkey_registered = False
        self.hotkey_label = ""
        return False

    def unregister_hotkey(self) -> None:
        if not self.hotkey_registered or sys.platform != "win32":
            return
        try:
            hwnd = int(self.window.winId())
            ctypes.windll.user32.UnregisterHotKey(hwnd, self.HOTKEY_ID)
        except Exception:
            pass
        finally:
            self.hotkey_registered = False

    def handle_native_event(self, message) -> bool:
        """Return True if a WM_HOTKEY message was handled."""
        if not self.hotkey_registered or sys.platform != "win32":
            return False
        try:
            msg = ctypes.wintypes.MSG.from_address(int(message))
            if msg.message == 0x0312 and msg.wParam == self.HOTKEY_ID:
                if self.window.isVisible() and not self.window.isMinimized() and self.window.isActiveWindow():
                    self.window.hide()
                else:
                    self._on_show()
                return True
        except Exception:
            pass
        return False

    def handle_close_event(self, event, force_quit: bool) -> bool:
        """Hide to tray on regular close when visible; return True if window minimized to tray."""
        if (
            not force_quit
            and self.tray_icon
            and self.tray_icon.isVisible()
            and os.environ.get("QT_QPA_PLATFORM") != "offscreen"
        ):
            self.window.hide()
            event.ignore()
            if not self._tray_close_notified:
                self._tray_close_notified = True
                hint = (
                    f"{self.hotkey_label} 또는 트레이 아이콘으로 다시 열 수 있습니다."
                    if self.hotkey_label
                    else "트레이 아이콘으로 다시 열 수 있습니다."
                )
                self.tray_icon.showMessage(
                    "Jarvis 백그라운드 실행 중",
                    f"창이 트레이로 최소화되었습니다. {hint}",
                    QSystemTrayIcon.Information,
                    4000,
                )
            return True
        return False

    def quit_app(self) -> None:
        self.window.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def cleanup(self) -> None:
        self.unregister_hotkey()
        if self.tray_icon:
            self.tray_icon.hide()
