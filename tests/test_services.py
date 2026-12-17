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
from services import (
    file_action_service,
    local_file_search_service,
    location_service,
    memory_service,
    schedule_service,
    stock_analysis_service,
    voice_service,
    watchlist_service,
    web_search_service,
    weather_formatter,
)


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

    def test_schedule_update_by_id_exact_title_and_ambiguity(self):
        with tempfile.TemporaryDirectory() as tmp:
            sch_file = Path(tmp) / "schedules.json"
            with patch.object(schedule_service, "_get_schedule_file_path", return_value=sch_file):
                item1, err1 = schedule_service.add_schedule("연차", "2026-12-24 09:00", "")
                item2, err2 = schedule_service.add_schedule("연차 (쉐보레 서비스센터)", "2026-12-28 09:00", "9시 예약")
                self.assertIsNone(err1)
                self.assertIsNone(err2)

                # Mark item1 notified first to ensure rescheduling into future resets notified=False
                due = schedule_service.pop_due_schedules(datetime.datetime(2026, 12, 24, 9, 5))
                self.assertEqual([d["id"] for d in due], [item1["id"]])

                # Exact title match targets only "연차" without ambiguity
                updated, up_err = schedule_service.update_schedule(
                    "연차",
                    due_at="2099-12-24 08:00",
                    memo="8시 출근 기준",
                )
                self.assertIsNone(up_err)
                self.assertEqual(updated["id"], item1["id"])
                self.assertEqual(updated["due_at"], "2099-12-24 08:00")
                self.assertEqual(updated["memo"], "8시 출근 기준")
                self.assertFalse(updated["notified"])

                # Update by exact ID
                updated2, up_err2 = schedule_service.update_schedule(
                    item2["id"],
                    title="연차 - 서비스센터",
                )
                self.assertIsNone(up_err2)
                self.assertEqual(updated2["title"], "연차 - 서비스센터")

                # Ambiguous partial substring across both schedules must report IDs clearly
                ambig, ambig_err = schedule_service.update_schedule("차", due_at="2099-12-29 09:00")
                self.assertIsNone(ambig)
                self.assertIn("일치하는 일정이 여러 개입니다", ambig_err)
                self.assertIn(item1["id"], ambig_err)
                self.assertIn(item2["id"], ambig_err)

    def test_schedule_duplicate_prevention_and_prompt_formatting(self):
        with tempfile.TemporaryDirectory() as tmp:
            sch_file = Path(tmp) / "schedules.json"
            with patch.object(schedule_service, "_get_schedule_file_path", return_value=sch_file):
                empty_prompt = schedule_service.format_schedules_for_prompt()
                self.assertIn("[현재 등록된 예정 일정 (자동 Windows 푸시 대기 중)]", empty_prompt)
                self.assertIn("현재 등록된 예정 일정이 없습니다.", empty_prompt)

                item1, c1, err1 = schedule_service.add_schedule_with_status("연차", "2026-12-24 09:00", "연차")
                self.assertIsNone(err1)
                self.assertTrue(c1)

                # Exact duplicate must not create a second entry
                dup1, c_dup1, err_dup1 = schedule_service.add_schedule_with_status("연차", "2026-12-24 09:00")
                self.assertIsNone(err_dup1)
                self.assertFalse(c_dup1)
                self.assertEqual(dup1["id"], item1["id"])

                # Phrasing variant duplicate ("및" vs parentheses) at the same timestamp must be blocked
                item2, c2, err2 = schedule_service.add_schedule_with_status(
                    "연차 및 쉐보레서비스센터 예약", "2026-12-28 09:00", "9시 예약"
                )
                self.assertIsNone(err2)
                self.assertTrue(c2)
                dup2, c_dup2, err_dup2 = schedule_service.add_schedule_with_status(
                    "연차 (쉐보레서비스센터 예약)", "2026-12-28 09:00"
                )
                self.assertIsNone(err_dup2)
                self.assertFalse(c_dup2)
                self.assertEqual(dup2["id"], item2["id"])

                # Different title at the same timestamp must still be allowed
                item3, c3, err3 = schedule_service.add_schedule_with_status("팀 회의", "2026-12-28 09:00")
                self.assertIsNone(err3)
                self.assertTrue(c3)
                self.assertEqual(len(schedule_service.list_schedules()), 3)

                prompt = schedule_service.format_schedules_for_prompt()
                self.assertIn(item1["id"], prompt)
                self.assertIn(item2["id"], prompt)
                self.assertIn(item3["id"], prompt)
                self.assertIn("자동으로 Windows 푸시 알림이 발송됩니다", prompt)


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


class WatchlistServiceTests(unittest.TestCase):
    def test_watchlist_add_dedup_remove_and_prompt(self):
        with tempfile.TemporaryDirectory() as tmp:
            wl_file = Path(tmp) / "watchlist.json"
            with patch.object(watchlist_service, "_get_watchlist_file", return_value=wl_file):
                res1 = watchlist_service.add_watchlist_stocks("삼성중공업, SK하이닉스")
                self.assertEqual(res1["added"], ["삼성중공업", "SK하이닉스"])
                self.assertEqual(res1["all"], ["삼성중공업", "SK하이닉스"])

                res2 = watchlist_service.add_watchlist_stocks("SK하이닉스, NAVER")
                self.assertEqual(res2["added"], ["NAVER"])
                self.assertEqual(res2["already"], ["SK하이닉스"])
                self.assertIn("삼성중공업, SK하이닉스, NAVER", watchlist_service.format_watchlist_for_prompt())

                rm = watchlist_service.remove_watchlist_stocks("SK하이닉스")
                self.assertEqual(rm["removed"], ["SK하이닉스"])
                self.assertEqual(watchlist_service.list_watchlist_stocks(), ["삼성중공업", "NAVER"])


class LocationServiceTests(unittest.TestCase):
    def test_location_ip_api_ipinfo_and_offline_fallback(self):
        location_service.clear_location_cache()

        fake_ko = unittest.mock.MagicMock(status_code=200)
        fake_ko.json.return_value = {"status": "success", "regionName": "세종특별자치시", "city": "세종"}
        with patch("services.location_service.requests.get", return_value=fake_ko):
            loc, src = location_service.detect_current_location(force_refresh=True)
        self.assertEqual(loc, "세종")
        self.assertEqual(src, "ip-api")

        location_service.clear_location_cache()
        fake_district = unittest.mock.MagicMock(status_code=200)
        fake_district.json.return_value = {"status": "success", "regionName": "대전", "city": "Seo-gu"}
        with patch("services.location_service.requests.get", return_value=fake_district):
            loc_d, src_d = location_service.detect_current_location(force_refresh=True)
        self.assertEqual(loc_d, "대전 서구")
        self.assertEqual(src_d, "ip-api")

        location_service.clear_location_cache()
        fake_en = unittest.mock.MagicMock(status_code=200)
        fake_en.json.return_value = {"region": "Gyeonggi-do", "city": "Suwon"}
        with patch("services.location_service.requests.get", side_effect=[RuntimeError("down"), fake_en]):
            loc2, src2 = location_service.detect_current_location(force_refresh=True)
        self.assertEqual(loc2, "경기도 수원")
        self.assertEqual(src2, "ipinfo")

        location_service.clear_location_cache()
        with patch("services.location_service.requests.get", side_effect=RuntimeError("offline")):
            loc3, src3 = location_service.detect_current_location(force_refresh=True)
        self.assertEqual(loc3, "서울")
        self.assertEqual(src3, "fallback")


class StockQuoteTests(unittest.TestCase):
    def test_naver_domestic_quote_parsing_and_run_stock_quote(self):
        rising_resp = unittest.mock.MagicMock(status_code=200)
        rising_resp.json.return_value = {
            "stockName": "삼성전자",
            "closePrice": "178,500",
            "compareToPreviousClosePrice": "2,600",
            "fluctuationsRatio": "1.48",
            "compareToPreviousPrice": {"code": "2", "name": "RISING"},
            "marketStatus": "OPEN",
            "localTradedAt": "2026-12-14T09:20:00+09:00",
        }
        with patch("services.stock_analysis_service.requests.get", return_value=rising_resp):
            quote_text, err = stock_analysis_service.run_stock_quote("삼성전자 주가")
        self.assertIsNone(err)
        self.assertIn("178,500원", quote_text)
        self.assertIn("+2,600원 (+1.48%)", quote_text)
        self.assertIn("장중 실시간 09:20", quote_text)

        falling_resp = unittest.mock.MagicMock(status_code=200)
        falling_resp.json.return_value = {
            "stockName": "카카오",
            "closePrice": "45,000",
            "compareToPreviousClosePrice": "1,500",
            "fluctuationsRatio": "3.23",
            "compareToPreviousPrice": {"code": "5", "name": "FALLING"},
            "marketStatus": "CLOSE",
        }
        with patch("services.stock_analysis_service.requests.get", return_value=falling_resp):
            parsed = stock_analysis_service._fetch_naver_domestic_quote("035720.KS", "카카오")
        self.assertEqual(parsed["change"], -1500.0)
        self.assertEqual(parsed["change_pct"], -3.23)

        kospi_resp = unittest.mock.MagicMock(status_code=200)
        kospi_resp.json.return_value = {
            "stockName": "코스피",
            "closePrice": "5,164.32",
            "compareToPreviousClosePrice": "100.00",
            "fluctuationsRatio": "1.97",
            "compareToPreviousPrice": {"code": "2", "name": "RISING"},
            "marketStatus": "OPEN",
        }
        with patch("services.stock_analysis_service.requests.get", return_value=kospi_resp):
            idx_text, idx_err = stock_analysis_service.run_stock_quote("코스피 주가")
        self.assertIsNone(idx_err)
        self.assertIn("5,164.32pt", idx_text)
        self.assertIn("+100.00pt (+1.97%)", idx_text)

    def test_naver_autocomplete_stock_news_and_google_news_rss(self):
        ac_resp = unittest.mock.MagicMock(status_code=200)
        ac_resp.json.return_value = {
            "items": [
                {"code": "141080", "name": "리가켐바이오", "typeCode": "KOSDAQ", "nationCode": "KOR"}
            ]
        }
        news_resp = unittest.mock.MagicMock(status_code=200)
        news_resp.json.return_value = [
            {
                "items": [
                    {
                        "datetime": "202612141100",
                        "officeName": "아주경제",
                        "title": "[특징주] 리가켐바이오 15% 급등",
                        "body": "차세대 ADC 플랫폼 비임상 성과 공개",
                    }
                ]
            }
        ]
        with patch("services.stock_analysis_service.requests.get", side_effect=[ac_resp, ac_resp, news_resp]):
            ticker, name = stock_analysis_service._search_naver_stock_code("리가캠바이오 급등 이유")
            self.assertEqual(ticker, "141080.KQ")
            self.assertEqual(name, "리가켐바이오")

            news_text, news_err = stock_analysis_service.fetch_naver_stock_news("리가켐바이오", limit=3)
            self.assertIsNone(news_err)
            self.assertIn("[NAVER_STOCK_NEWS (리가켐바이오 141080)]", news_text)
            self.assertIn("리가켐바이오 15% 급등", news_text)

        rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <rss><channel>
          <item>
            <title>옛날 기사 - 신문A</title>
            <pubDate>Sun, 13 Dec 2026 10:00:00 GMT</pubDate>
          </item>
          <item>
            <title>방금 나온 속보 - 신문B</title>
            <pubDate>Mon, 14 Dec 2026 02:35:00 GMT</pubDate>
          </item>
        </channel></rss>"""
        rss_resp = unittest.mock.MagicMock(status_code=200, text=rss_xml)
        with patch("services.web_search_service.requests.get", return_value=rss_resp):
            rss_res = web_search_service.web_search_with_status("리가켐바이오 급등 이유")
        self.assertEqual(rss_res["provider"], "google_news_rss")
        self.assertIn("[GOOGLE_NEWS_RSS]", rss_res["content"])
        # Newest article appears before older article, converted to KST
        self.assertLess(
            rss_res["content"].index("2026-12-14 11:35 | 방금 나온 속보"),
            rss_res["content"].index("2026-12-13 19:00 | 옛날 기사"),
        )


class FileSelectionCommandTests(unittest.TestCase):
    def tearDown(self):
        local_file_search_service.clear_recent_file_search_paths()

    def test_numbered_non_file_followup_is_never_intercepted(self):
        local_file_search_service.clear_recent_file_search_paths()
        self.assertIsNone(
            local_file_search_service.resolve_file_selection_command("2번 연차는 굳이 따지면 8시야")
        )

        local_file_search_service.RECENT_FILE_SEARCH_PATHS.extend(
            [r"C:\docs\report1.pdf", r"C:\docs\report2.pdf"]
        )
        msg = "2번 연차는 굳이 따지면 8시야\n내가 8시 출근이야"
        self.assertIsNone(
            local_file_search_service.resolve_file_selection_command(msg, allow_implicit_open=True)
        )
        self.assertIsNone(
            local_file_search_service.resolve_file_selection_command(msg, allow_implicit_open=False)
        )

        # Without active PC search context, bare/short number action requires explicit file keyword
        self.assertIsNone(
            local_file_search_service.resolve_file_selection_command("2번 지워줘", allow_implicit_open=False)
        )
        self.assertEqual(
            local_file_search_service.resolve_file_selection_command("2번 파일 삭제해줘", allow_implicit_open=False),
            r"__DELETE_CONFIRM__C:\docs\report2.pdf",
        )

        # With active PC search context, short numbered file commands work as expected
        self.assertEqual(
            local_file_search_service.resolve_file_selection_command("2번 삭제해줘", allow_implicit_open=True),
            r"__DELETE_CONFIRM__C:\docs\report2.pdf",
        )
        self.assertEqual(
            local_file_search_service.resolve_file_selection_command("1번 복사해줘", allow_implicit_open=True),
            r"__COPY_TO_DESKTOP__C:\docs\report1.pdf",
        )


if __name__ == "__main__":
    unittest.main()
