"""Automatic current location detection service for local weather queries."""

from __future__ import annotations

import threading
import time
from typing import Tuple

import requests

_LOCATION_LOCK = threading.Lock()
_CACHED_RESULT: Tuple[str, str] | None = None
_CACHED_AT: float = 0.0
_CACHE_TTL_SECONDS = 600.0

_ENGLISH_CITY_TO_KO = {
    "seoul": "서울",
    "sejong": "세종",
    "sejong-si": "세종",
    "busan": "부산",
    "daejeon": "대전",
    "daegu": "대구",
    "incheon": "인천",
    "gwangju": "광주",
    "ulsan": "울산",
    "suwon": "수원",
    "yongin": "용인",
    "seongnam": "성남",
    "goyang": "고양",
    "changwon": "창원",
    "cheongju": "청주",
    "jeonju": "전주",
    "cheonan": "천안",
    "jeju": "제주",
    "jeju city": "제주시",
    "gyeonggi-do": "경기도",
    "chungcheongnam-do": "충남",
    "chungcheongbuk-do": "충북",
    "gangwon-do": "강원",
    "seo-gu": "서구",
    "jung-gu": "중구",
    "dong-gu": "동구",
    "nam-gu": "남구",
    "buk-gu": "북구",
    "yuseong-gu": "유성구",
    "daedeok-gu": "대덕구",
    "gangnam-gu": "강남구",
    "seocho-gu": "서초구",
    "songpa-gu": "송파구",
    "yeongdeungpo-gu": "영등포구",
    "mapo-gu": "마포구",
    "jongno-gu": "종로구",
    "gangseo-gu": "강서구",
    "haeundae-gu": "해운대구",
    "suyeong-gu": "수영구",
    "bundang-gu": "분당구",
    "suseong-gu": "수성구",
}


def clear_location_cache() -> None:
    """Clear the cached detected location (useful in unit tests)."""
    global _CACHED_RESULT, _CACHED_AT
    with _LOCATION_LOCK:
        _CACHED_RESULT = None
        _CACHED_AT = 0.0


def _map_name_to_korean(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    mapped = _ENGLISH_CITY_TO_KO.get(text.lower())
    return mapped or text


def _normalize_korean_region_city(region_name: str, city: str) -> str:
    region = _map_name_to_korean(region_name)
    city_ko = _map_name_to_korean(city)

    # Drop unmapped ASCII district names when a clean Korean region is already known
    if region and city_ko and city_ko.isascii() and not region.isascii():
        city_ko = ""

    # Trim common suffixes like '특별시'/'광역시' only when checking containment
    if region and city_ko:
        r_base = region.replace("특별자치시", "").replace("특별시", "").replace("광역시", "").strip()
        c_base = city_ko.replace("특별자치시", "").replace("특별시", "").replace("광역시", "").strip()
        if r_base and c_base and (r_base == c_base or c_base in r_base or r_base in c_base):
            return city_ko if len(city_ko) <= len(region) else region
        return f"{region} {city_ko}".strip()
    return city_ko or region


def detect_current_location(force_refresh: bool = False) -> Tuple[str, str]:
    """Detect user's approximate Korean region/city automatically with TTL caching."""
    global _CACHED_RESULT, _CACHED_AT

    now = time.monotonic()
    with _LOCATION_LOCK:
        if not force_refresh and _CACHED_RESULT is not None and (now - _CACHED_AT) < _CACHE_TTL_SECONDS:
            return _CACHED_RESULT

    detected: Tuple[str, str] | None = None

    try:
        resp = requests.get(
            "http://ip-api.com/json/?lang=ko&fields=status,country,regionName,city",
            timeout=2.5,
        )
        if resp.status_code == 200:
            data = resp.json()
            if data.get("status") == "success":
                loc = _normalize_korean_region_city(
                    str(data.get("regionName") or ""),
                    str(data.get("city") or ""),
                )
                if loc:
                    detected = (loc, "ip-api")
    except Exception:
        pass

    if detected is None:
        try:
            resp = requests.get("https://ipinfo.io/json", timeout=2.5)
            if resp.status_code == 200:
                data = resp.json()
                loc = _normalize_korean_region_city(
                    str(data.get("region") or ""),
                    str(data.get("city") or ""),
                )
                if loc:
                    detected = (loc, "ipinfo")
        except Exception:
            pass

    if detected is None:
        detected = ("서울", "fallback")

    with _LOCATION_LOCK:
        _CACHED_RESULT = detected
        _CACHED_AT = time.monotonic()
    return detected
