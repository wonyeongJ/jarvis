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
from ui.chat_widgets import ChatMessageBubble
from ui.hud_widgets import JarvisCoreVisualizer
from ui.markdown_renderer import MarkdownRenderer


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

    def test_long_user_bubble_expand_and_collapse(self):
        short_bubble = ChatMessageBubble("짧은 질문입니다.", is_user=True)
        self.assertIsNone(short_bubble.expand_button)
        short_bubble.deleteLater()

        long_text = "\n".join(f"{i}. 연속된 영업적자와 실적 악화 및 지배구조 변동 요약 문장입니다." for i in range(1, 22))
        long_bubble = ChatMessageBubble(long_text, is_user=True)
        self.assertIsNotNone(long_bubble.expand_button)
        collapsed_h = long_bubble._user_label.height()
        long_bubble.expand_button.click()
        expanded_h = long_bubble._user_label.height()
        self.assertGreater(expanded_h, collapsed_h)
        self.assertEqual(long_bubble.expand_button.text(), "▲ 접기")
        long_bubble.expand_button.click()
        self.assertEqual(long_bubble._user_label.height(), collapsed_h)
        long_bubble.deleteLater()

    def test_markdown_cuddled_lists_and_line_breaks(self):
        sample = (
            "### 1. 📅 오늘 일정\n"
            "현재 시점 기준 예정된 일정 목록입니다.\n"
            "- **대표님 소집**: 2026-12-23 16:00\n"
            "- **연차**: 2026-12-24 09:00\n\n"
            "첫째 줄\n"
            "둘째 줄\n\n"
            "```python\n"
            "x = 1\n"
            "```"
        )
        html = MarkdownRenderer.render(sample)
        self.assertIn("<ul>", html)
        self.assertIn("<li><strong>대표님 소집</strong>", html)
        self.assertIn("<li><strong>연차</strong>", html)
        self.assertIn("<br", html)
        self.assertIn('class="code-wrapper"', html)
        self.assertIn('class="codehilite"', html)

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

                    model_items = [win.model_selector.itemData(i) for i in range(win.model_selector.count())]
                    self.assertIn({"provider": "gemini", "model": "gemini-3.5-flash-lite"}, model_items)
                    self.assertIn({"provider": "gemini", "model": "gemini-4-hydrogen"}, model_items)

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

                    # First finalized assistant bubble must NOT stay temp=True or vanish on next turn
                    with patch("app.main_window.ChatResponseWorker") as mock_worker_cls:
                        mock_w1 = MagicMock()
                        mock_w1.isRunning.return_value = False
                        mock_w1._cancelled = False
                        mock_w1.provider = "gemini"
                        mock_w1.model_name = "gemini-2.5-flash"
                        mock_w1.regex_mode = False
                        mock_w2 = MagicMock()
                        mock_w2.isRunning.return_value = False
                        mock_w2._cancelled = False
                        mock_w2.provider = "gemini"
                        mock_w2.model_name = "gemini-2.5-flash"
                        mock_w2.regex_mode = False
                        mock_worker_cls.side_effect = [mock_w1, mock_w2]

                        win._submit_user_request("브리핑 실행", display_text="☀️ 오늘의 브리핑 실행")
                        win.response_worker = mock_w1
                        win.handle_response_finished("첫 번째 브리핑 답변 내용")
                        first_bubble = win.chat_layout.itemAt(win.chat_layout.count() - 2).widget()
                        self.assertFalse(first_bubble.property("temp"))

                        win._submit_user_request("두 번째 질문")
                        remaining_texts = [
                            getattr(win.chat_layout.itemAt(i).widget(), "text", "")
                            for i in range(win.chat_layout.count() - 1)
                        ]
                        self.assertIn("첫 번째 브리핑 답변 내용", remaining_texts)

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
