"""Headless PyQt5 UI regression tests running under QT_QPA_PLATFORM=offscreen."""

from __future__ import annotations

import io
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

SRC_DIR = str(Path(__file__).resolve().parents[1] / "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from PIL import Image
from PyQt5.QtWidgets import QApplication

import app.main_window as main_window_mod
from app.attachment_controller import AttachmentController
from app.main_window import JarvisMainWindow
from repositories.chat_repository import ChatRepository
from ui.hud_widgets import JarvisCoreVisualizer


class UiOffscreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _sample_png_bytes(self) -> bytes:
        buf = io.BytesIO()
        Image.new("RGB", (24, 24), color=(0, 128, 255)).save(buf, format="PNG")
        return buf.getvalue()

    def test_visualizer_standby_stops_burst_timer(self):
        vis = JarvisCoreVisualizer()
        vis.trigger_response_burst()
        self.assertTrue(vis._burst_timer.isActive())
        vis.set_state("standby")
        self.assertFalse(vis._burst_timer.isActive())
        self.assertEqual(vis._burst_phase, "idle")
        vis.stop_animation()
        vis.deleteLater()

    def test_main_window_lifecycle_attachments_and_tags(self):
        with tempfile.TemporaryDirectory() as tmp_chats:
            with patch.object(main_window_mod, "CHAT_STORAGE_DIR", tmp_chats), patch(
                "app.main_window.launch_everything"
            ), patch("app.main_window.warm_up_rag_backend"):
                win = JarvisMainWindow()
                try:
                    self.assertTrue(hasattr(win, "image_button"))
                    self.assertTrue(hasattr(win, "mic_button"))
                    self.assertTrue(hasattr(win, "tts_button"))
                    self.assertTrue(hasattr(win.home_dashboard, "briefing_button"))

                    # New tool HUD tags
                    self.assertEqual(win._map_status_to_core_tag("🧠 기억 저장 중"), "MEMORY // CORE")
                    self.assertEqual(win._map_status_to_core_tag("📍 현재 위치 날씨"), "SCANNING // LOCATION")
                    self.assertEqual(win._map_status_to_core_tag("⭐ 관심 종목 조회"), "WATCHLIST // MARKET")
                    self.assertEqual(win._map_status_to_core_tag("💾 파일 저장 중"), "WRITING // FILE")
                    self.assertEqual(win._map_status_to_core_tag("📋 클립보드 읽기"), "READING // CLIPBOARD")
                    self.assertEqual(win._map_status_to_core_tag("🚀 앱 실행"), "LAUNCHING // ACTION")

                    # Attachment add/clear bar toggle
                    img_bytes = self._sample_png_bytes()
                    win._add_pending_image(img_bytes, "image/png")
                    self.assertEqual(len(win._pending_images), 1)
                    self.assertFalse(win.attachment_bar.isHidden())
                    win._clear_pending_images()
                    self.assertTrue(win.attachment_bar.isHidden())

                    # Chat image persistence + reload
                    chat_id = win.chat_session.current_chat_id
                    with patch("app.attachment_controller.writable_path", return_value=tmp_chats):
                        refs = AttachmentController.persist_images(
                            chat_id, [{"bytes": img_bytes, "mime_type": "image/png"}]
                        )
                        self.assertEqual(len(refs), 1)
                        self.assertTrue(Path(refs[0]["path"]).exists())
                        loaded = AttachmentController.load_persisted_images(refs)
                        self.assertEqual(len(loaded), 1)
                        self.assertEqual(loaded[0]["bytes"], img_bytes)

                    # Retiring active worker unlocks input and stops burst state
                    fake_worker = MagicMock()
                    fake_worker.isRunning.return_value = True
                    win.response_worker = fake_worker
                    win.input.setEnabled(False)
                    win.stop_button.show()
                    win._retire_active_worker()
                    fake_worker.cancel.assert_called_once()
                    self.assertIsNone(win.response_worker)
                    self.assertTrue(win.input.isEnabled())
                    self.assertTrue(win.stop_button.isHidden())
                    # Clear mocked non-QThread object before closeEvent wait()
                    win._retired_workers.clear()
                finally:
                    win._force_quit = True
                    win.close()


if __name__ == "__main__":
    unittest.main()
