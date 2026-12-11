"""Unit tests for core stores and service modules."""

from __future__ import annotations

import datetime
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SRC_DIR = str(Path(__file__).resolve().parents[1] / "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from core.json_store import load_json_list, save_json_atomic
from services import file_action_service, memory_service, schedule_service, voice_service, weather_formatter


class JsonStoreTests(unittest.TestCase):
    def test_load_missing_or_corrupt_and_atomic_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "items.json"
            self.assertEqual(load_json_list(target), [])

            target.write_text("{broken json", encoding="utf-8")
            self.assertEqual(load_json_list(target), [])

            save_json_atomic(target, [{"id": "1", "val": "ok"}])
            self.assertEqual(load_json_list(target), [{"id": "1", "val": "ok"}])


class MemoryServiceTests(unittest.TestCase):
    def test_memory_crud_exact_id_and_short_query_protection(self):
        with tempfile.TemporaryDirectory() as tmp:
            mem_file = Path(tmp) / "memory.json"
            with patch.object(memory_service, "_get_memory_file", return_value=mem_file):
                item1 = memory_service.remember_fact("삼성전자 주식을 선호함", category="preference")
                item2 = memory_service.remember_fact("삼성중공업 뉴스도 확인함", category="work")

                self.assertEqual(len(memory_service.list_memories()), 2)
                self.assertIn("삼성전자 주식을 선호함", memory_service.format_memories_for_prompt())

                # 1-char substring delete must be rejected safely
                self.assertEqual(memory_service.forget_fact("삼"), 0)
                self.assertEqual(len(memory_service.list_memories()), 2)

                # Exact ID delete removes only item1 even if item2 contains overlapping words
                removed = memory_service.forget_fact_with_items(item1["id"])
                self.assertEqual(len(removed), 1)
                self.assertEqual(removed[0]["id"], item1["id"])
                remaining = memory_service.list_memories()
                self.assertEqual(len(remaining), 1)
                self.assertEqual(remaining[0]["id"], item2["id"])


class ScheduleServiceTests(unittest.TestCase):
    def test_schedule_add_list_pop_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            sch_file = Path(tmp) / "schedules.json"
            with patch.object(schedule_service, "_get_schedule_file_path", return_value=sch_file):
                item, err = schedule_service.add_schedule("주간 보고", "2026-12-11 09:00", "회의실 A")
                self.assertIsNone(err)
                self.assertIsNotNone(item)
                self.assertEqual(len(schedule_service.list_schedules()), 1)

                due = schedule_service.pop_due_schedules(
                    datetime.datetime(2026, 12, 11, 9, 5)
                )
                self.assertEqual(len(due), 1)
                self.assertEqual(len(schedule_service.list_schedules(include_past=False)), 0)
                self.assertEqual(len(schedule_service.list_schedules(include_past=True)), 1)

                deleted, del_err = schedule_service.delete_schedule(item["id"])
                self.assertIsNone(del_err)
                self.assertEqual(deleted["id"], item["id"])


class FileActionAndVoiceTests(unittest.TestCase):
    def test_save_text_to_user_file_and_app_allowlist(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp)
            with patch("services.file_action_service.Path.home", return_value=fake_home):
                saved = file_action_service.save_text_to_user_file(
                    "../bad:name.md", "# Title", location="desktop"
                )
                self.assertTrue(Path(saved).exists())
                self.assertIn("Desktop", saved)
                self.assertTrue(saved.endswith(".md"))

                exe_saved = file_action_service.save_text_to_user_file(
                    "script.exe", "echo hi", location="documents"
                )
                self.assertTrue(exe_saved.endswith(".txt"))

        with self.assertRaises(ValueError):
            file_action_service.open_url_or_safe_app("cmd.exe")

    def test_voice_helpers(self):
        speech = voice_service.clean_text_for_speech("```python\nprint(1)\n```\n완료")
        self.assertIn("화면", speech)
        self.assertIn("완료", speech)
        wav = voice_service.build_wav_bytes(b"\x00\x01" * 100, sample_rate=48000, channels=1, sample_width=2)
        self.assertEqual(wav[:4], b"RIFF")

    def test_weather_formatter_validation(self):
        res = weather_formatter.postprocess_weather_response(
            "세종 날씨 알려줘",
            "서울 날씨는 맑음입니다.",
            None,
        )
        self.assertIn("세종", res)
        self.assertIn("확인하지 못했습니다", res)

        direct = weather_formatter.build_direct_weather_answer(
            "서울 날씨",
            "[NAVER_WEATHER]\nlocation=서울\ntemp=5°C\nweather=맑음\nurl=https://example.com",
        )
        self.assertIn("5°C", direct)
        self.assertIn("출처: https://example.com", direct)


if __name__ == "__main__":
    unittest.main()
