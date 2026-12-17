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
from services import local_file_search_service, memory_service, schedule_service, watchlist_service


class AgentWorkerTests(unittest.TestCase):
    def _sample_png_bytes(self) -> bytes:
        buf = io.BytesIO()
        Image.new("RGB", (16, 16), color=(255, 0, 0)).save(buf, format="PNG")
        return buf.getvalue()

    def test_tool_schema_parity_and_execution(self):
        self.assertEqual(len(GEMINI_TOOL_DECLARATIONS), len(OLLAMA_TOOL_DECLARATIONS))
        self.assertEqual(len(GEMINI_TOOL_DECLARATIONS), 22)
        self.assertEqual(execute_agent_tool("read_clipboard", {}, clipboard_text="CLIP_ABC"), "CLIP_ABC")

        with tempfile.TemporaryDirectory() as tmp:
            mem_file = Path(tmp) / "memory.json"
            wl_file = Path(tmp) / "watchlist.json"
            sch_file = Path(tmp) / "schedules.json"
            with patch.object(memory_service, "_get_memory_file", return_value=mem_file), patch.object(
                watchlist_service, "_get_watchlist_file", return_value=wl_file
            ), patch.object(schedule_service, "_get_schedule_file_path", return_value=sch_file):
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

                add_sch = execute_agent_tool(
                    "add_schedule", {"title": "연차", "due_at": "2026-12-24 09:00"}
                )
                self.assertIn("SCHEDULE_ADDED", add_sch)
                dup_sch = execute_agent_tool(
                    "add_schedule", {"title": "연차", "due_at": "2026-12-24 09:00"}
                )
                self.assertIn("SCHEDULE_ALREADY_EXISTS", dup_sch)
                worker = ChatResponseWorker([{"role": "user", "text": "일정"}], "gemini", "gemini-3.5-flash-lite", "SYS")
                self.assertIn("[현재 등록된 예정 일정 (자동 Windows 푸시 대기 중)]", worker._effective_system_prompt())
                upd_sch = execute_agent_tool(
                    "update_schedule",
                    {"schedule_id_or_keyword": "연차", "due_at": "2026-12-24 08:00"},
                )
                self.assertIn("SCHEDULE_UPDATED", upd_sch)
                self.assertIn("due_at=2026-12-24 08:00", upd_sch)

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

    def test_gemini_max_tool_steps_triggers_clean_text_synthesis_and_dedup(self):
        w = ChatResponseWorker(
            [{"role": "user", "text": "리가캠바이오 급등 이유 알아와"}],
            "gemini",
            "gemini-2.5-flash",
            "SYS",
        )
        outputs = []
        w.finished.connect(outputs.append)

        fc_payload = {
            "candidates": [{
                "content": {
                    "role": "model",
                    "parts": [{"functionCall": {"name": "read_clipboard", "args": {}}}],
                }
            }]
        }
        fc_resp = MagicMock(status_code=200)
        fc_resp.json.return_value = fc_payload

        synth_resp = MagicMock(status_code=200)
        synth_resp.json.return_value = {
            "candidates": [{
                "content": {
                    "role": "model",
                    "parts": [{"text": "수집한 자료 기준 요약 답변입니다."}],
                }
            }]
        }

        fake_session = MagicMock()
        # MAX_TOOL_STEPS (6) + 1 loop steps all return functionCall, then final synthesis returns clean text
        fake_session.post.side_effect = [fc_resp] * 7 + [synth_resp]

        with patch.object(w, "_get_session", return_value=fake_session), patch(
            "app.chat_response_worker.get_gemini_api_key", return_value="fake-key"
        ), patch.object(w, "_execute_gemini_tool", return_value="CLIP_NEWS_DATA") as mock_tool:
            w.run()

        self.assertEqual(outputs, ["수집한 자료 기준 요약 답변입니다."])
        # Duplicate identical read_clipboard calls must only execute once across all loop steps
        self.assertEqual(mock_tool.call_count, 1)
        last_call_json = fake_session.post.call_args_list[-1].kwargs["json"]
        self.assertNotIn("tools", last_call_json)
        self.assertIn("수집된 검색/조회 결과", last_call_json["contents"][-1]["parts"][0]["text"])

    def test_gemini_503_auto_retry_succeeds_without_fallback(self):
        w = ChatResponseWorker(
            [{"role": "user", "text": "테스트 질문"}],
            "gemini",
            "gemini-2.5-flash",
            "SYS",
        )
        outputs = []
        w.finished.connect(outputs.append)

        resp_503 = MagicMock(status_code=503, text="Service Unavailable")
        resp_200 = MagicMock(status_code=200)
        resp_200.json.return_value = {
            "candidates": [{
                "content": {"role": "model", "parts": [{"text": "재시도 후 정상 응답입니다."}]}
            }]
        }
        fake_session = MagicMock()
        fake_session.post.side_effect = [resp_503, resp_200]

        with patch.object(w, "_get_session", return_value=fake_session), patch(
            "app.chat_response_worker.get_gemini_api_key", return_value="fake-key"
        ), patch("app.chat_response_worker.time.sleep"):
            w.run()

        self.assertEqual(outputs, ["재시도 후 정상 응답입니다."])
        self.assertEqual(w.provider, "gemini")
        self.assertEqual(fake_session.post.call_count, 2)

    def test_ollama_hollow_wait_promise_falls_back_to_real_search(self):
        w = ChatResponseWorker(
            [{"role": "user", "text": "리가켐바이오 왜 떨어지고 있어?"}],
            "ollama",
            "gemma4:e4b",
            "SYS",
        )
        outputs = []
        w.finished.connect(outputs.append)

        # 1st call: Ollama tool loop returns hollow waiting message without tool_calls
        hollow_resp = MagicMock(status_code=200)
        hollow_resp.json.return_value = {
            "message": {
                "role": "assistant",
                "content": "웹 검색을 통해 원인을 파악해보겠습니다. 잠시만 기다려 주십시오.",
                "tool_calls": [],
            }
        }
        # 2nd call: _refine_search_query
        refine_resp = MagicMock(status_code=200)
        refine_resp.json.return_value = {"message": {"content": "리가켐바이오 주가 하락 이유"}}
        # 3rd call: final grounded Ollama stream
        stream_resp = MagicMock(status_code=200)
        stream_resp.iter_lines.return_value = [
            b'{"message": {"content": "\xec\x8b\xa4\xec\xa0\x9c \xea\xb2\x80\xec\x83\x89 \xea\xb8\xb0\xeb\xb0\x98 \xeb\x8b\xb5\xeb\xb3\x80\xec\x9e\x85\xeb\x8b\x88\xeb\x8b\xa4."}, "done": true}'
        ]

        fake_session = MagicMock()
        fake_session.post.side_effect = [hollow_resp, refine_resp, stream_resp]

        with patch.object(w, "_get_session", return_value=fake_session), patch(
            "app.chat_response_worker.fetch_naver_stock_news", return_value=("[NAVER_STOCK_NEWS]\n- 차익실현 매물 출회", None)
        ), patch(
            "app.chat_response_worker.web_search_with_status", return_value={"content": "[GOOGLE_NEWS_RSS]\n- 리가켐바이오 하락세", "errors": []}
        ) as mock_web:
            w.run()

        self.assertTrue(mock_web.called)
        self.assertEqual(outputs, ["실제 검색 기반 답변입니다."])

    def test_gemini_hollow_wait_promise_is_nudged_to_call_tool(self):
        w = ChatResponseWorker(
            [{"role": "user", "text": "최신 소식 확인해줘"}],
            "gemini",
            "gemini-2.5-flash",
            "SYS",
        )
        outputs = []
        w.finished.connect(outputs.append)

        hollow_resp = MagicMock(status_code=200)
        hollow_resp.json.return_value = {
            "candidates": [{
                "content": {
                    "role": "model",
                    "parts": [{"text": "확인해 보겠습니다. 잠시만 기다려 주십시오."}],
                }
            }]
        }
        grounded_resp = MagicMock(status_code=200)
        grounded_resp.json.return_value = {
            "candidates": [{
                "content": {
                    "role": "model",
                    "parts": [{"text": "최신 확인 결과입니다."}],
                }
            }]
        }

        fake_session = MagicMock()
        fake_session.post.side_effect = [hollow_resp, grounded_resp]

        with patch.object(w, "_get_session", return_value=fake_session), patch(
            "app.chat_response_worker.get_gemini_api_key", return_value="fake-key"
        ):
            w.run()

        self.assertEqual(outputs, ["최신 확인 결과입니다."])
        self.assertEqual(fake_session.post.call_count, 2)

    def test_numbered_followup_message_is_not_hijacked_by_file_selector(self):
        local_file_search_service.clear_recent_file_search_paths()
        local_file_search_service.RECENT_FILE_SEARCH_PATHS.extend(
            [r"C:\docs\a.txt", r"C:\docs\b.txt"]
        )
        try:
            w = ChatResponseWorker(
                [
                    {"role": "assistant", "text": "1. 전직원 소집\n2. 연차 (2026-12-24 09:00)"},
                    {"role": "user", "text": "2번 연차는 굳이 따지면 8시야\n내가 8시 출근이야"},
                ],
                "gemini",
                "gemini-2.5-flash",
                "SYS",
                pc_search_context_active=True,
            )
            outputs = []
            w.finished.connect(outputs.append)

            gemini_resp = MagicMock(status_code=200)
            gemini_resp.json.return_value = {
                "candidates": [{
                    "content": {
                        "role": "model",
                        "parts": [{"text": "연차 일정을 오전 8시로 수정하고 출근 시간도 기억해 두었습니다."}],
                    }
                }]
            }
            fake_session = MagicMock()
            fake_session.post.return_value = gemini_resp

            with patch.object(w, "_get_session", return_value=fake_session), patch(
                "app.chat_response_worker.get_gemini_api_key", return_value="fake-key"
            ):
                w.run()

            self.assertEqual(len(outputs), 1)
            self.assertNotIn("해당 번호에 맞는 파일이 없습니다", outputs[0])
            self.assertEqual(outputs[0], "연차 일정을 오전 8시로 수정하고 출근 시간도 기억해 두었습니다.")
            self.assertEqual(fake_session.post.call_count, 1)
        finally:
            local_file_search_service.clear_recent_file_search_paths()


if __name__ == "__main__":
    unittest.main()
