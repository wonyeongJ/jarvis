"""Unit tests for agent tool schemas, execution, multimodal payloads, and fallback handling."""

from __future__ import annotations

import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image
import requests

SRC_DIR = str(Path(__file__).resolve().parents[1] / "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from app.agent_tools import (
    GEMINI_TOOL_DECLARATIONS,
    OLLAMA_TOOL_DECLARATIONS,
    execute_agent_tool,
)
from app.chat_response_worker import ChatResponseWorker
from services import memory_service, watchlist_service


class AgentWorkerTests(unittest.TestCase):
    def _sample_png_bytes(self) -> bytes:
        buf = io.BytesIO()
        Image.new("RGB", (16, 16), color=(255, 0, 0)).save(buf, format="PNG")
        return buf.getvalue()

    def test_tool_schema_parity_and_execution(self):
        self.assertEqual(len(GEMINI_TOOL_DECLARATIONS), len(OLLAMA_TOOL_DECLARATIONS))
        self.assertEqual(len(GEMINI_TOOL_DECLARATIONS), 21)
        self.assertEqual(execute_agent_tool("read_clipboard", {}, clipboard_text="CLIP_ABC"), "CLIP_ABC")

        with tempfile.TemporaryDirectory() as tmp:
            mem_file = Path(tmp) / "memory.json"
            wl_file = Path(tmp) / "watchlist.json"
            with patch.object(memory_service, "_get_memory_file", return_value=mem_file), patch.object(
                watchlist_service, "_get_watchlist_file", return_value=wl_file
            ):
                saved_msg = execute_agent_tool("remember_fact", {"fact": "선호 언어는 Python", "category": "work"})
                self.assertIn("MEMORY_SAVED", saved_msg)
                short_err = execute_agent_tool("forget_fact", {"keyword_or_id": "선"})
                self.assertIn("ERROR:", short_err)
                deleted_msg = execute_agent_tool("forget_fact", {"keyword_or_id": "Python"})
                self.assertIn("MEMORY_DELETED: count=1", deleted_msg)

                add_wl = execute_agent_tool("add_watchlist", {"stocks": "삼성중공업, 카카오"})
                self.assertIn("WATCHLIST_UPDATED", add_wl)
                self.assertIn("삼성중공업", execute_agent_tool("list_watchlist", {}))
                rm_wl = execute_agent_tool("remove_watchlist", {"stocks": "카카오"})
                self.assertIn("removed=['카카오']", rm_wl)
                self.assertEqual(execute_agent_tool("list_watchlist", {}), "WATCHLIST: 삼성중공업")

        with patch("app.agent_tools.detect_current_location", return_value=("대전", "ip-api")), patch(
            "app.agent_tools.web_search_with_status", return_value={"content": "[NAVER_WEATHER]\ntemp=6°C"}
        ) as mock_web:
            loc_res = execute_agent_tool("get_current_location", {})
            self.assertIn("CURRENT_LOCATION: 대전", loc_res)
            w_res = execute_agent_tool("get_weather", {"location": ""})
            self.assertIn("[자동 감지 위치: 대전 (ip-api)]", w_res)
            mock_web.assert_called_with("대전 날씨")

    def test_multimodal_payload_and_ollama_tool_support(self):
        w = ChatResponseWorker(
            [{"role": "user", "text": "test"}],
            "ollama",
            "qwen3.5:9b",
            "SYS",
            attached_images=[{"mime_type": "image/png", "bytes": self._sample_png_bytes()}],
            clipboard_text="CLIP_SAMPLE",
        )
        self.assertTrue(w._supports_ollama_tools())
        msgs = w._build_messages("분석해줘", "2026-12-11 11:00", "chat", None, None)
        self.assertEqual(len(msgs[-1]["images"]), 1)

    def test_gemini_fallback_preserves_notice_and_ollama_offline_single_attempt(self):
        w = ChatResponseWorker(
            [{"role": "user", "text": "안녕"}],
            "gemini",
            "gemini-2.5-flash",
            "SYS",
        )
        outputs = []
        w.finished.connect(outputs.append)

        fake_session = MagicMock()
        gemini_fail = requests.HTTPError("429 Too Many Requests")
        fake_session.post.side_effect = [
            gemini_fail,
            requests.ConnectionError("Connection refused"),
        ]

        with patch.object(w, "_get_session", return_value=fake_session), patch(
            "app.chat_response_worker.get_gemini_api_key", return_value="fake-key"
        ):
            w.run()

        self.assertEqual(len(outputs), 1)
        self.assertIn("Gemini API 호출 한도 초과(429)", outputs[0])
        self.assertIn("Ollama 연결에 실패했습니다", outputs[0])
        # Only 2 HTTP calls total: 1 failed Gemini + 1 failed Ollama (no duplicate offline retry!)
        self.assertEqual(fake_session.post.call_count, 2)


if __name__ == "__main__":
    unittest.main()
