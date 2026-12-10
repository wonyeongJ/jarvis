"""로컬 일정 관리 및 Windows 알림(푸시) 스케줄링 서비스입니다."""

from __future__ import annotations

import datetime
import json
import os
import threading
import uuid
from pathlib import Path

from core.paths import writable_path


_SCHEDULE_LOCK = threading.Lock()


def _get_schedule_file_path() -> Path:
    """일정 데이터를 저장하는 JSON 파일 경로를 반환합니다."""
    schedules_dir = Path(writable_path("schedules"))
    schedules_dir.mkdir(parents=True, exist_ok=True)
    return schedules_dir / "schedules.json"


def _load_schedules_unlocked() -> list[dict]:
    """잠금 상태에서 일정 목록을 읽어옵니다."""
    path = _get_schedule_file_path()
    if not path.exists():
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_schedules_unlocked(items: list[dict]) -> None:
    """임시 파일 + os.replace()로 일정 목록을 원자적으로 저장합니다."""
    path = _get_schedule_file_path()
    tmp_path = path.with_suffix(".json.tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)


def _parse_due_datetime(raw: str) -> datetime.datetime | None:
    """다양한 날짜/시각 문자열을 datetime 객체로 파싱합니다."""
    text = (raw or "").strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M"):
        try:
            return datetime.datetime.strptime(text, fmt)
        except ValueError:
            continue
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            d = datetime.datetime.strptime(text, fmt)
            return d.replace(hour=9, minute=0, second=0, microsecond=0)
        except ValueError:
            continue
    return None


def add_schedule(title: str, due_at: str, memo: str = "") -> tuple[dict | None, str | None]:
    """새 일정을 등록합니다."""
    clean_title = (title or "").strip()
    if not clean_title:
        return None, "일정 제목을 입력해 주세요."

    parsed_dt = _parse_due_datetime(due_at)
    if parsed_dt is None:
        return None, f"날짜/시각 형식을 이해하지 못했습니다 ('{due_at}'). 예: '2026-12-11 14:00'"

    normalized_due = parsed_dt.strftime("%Y-%m-%d %H:%M")
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    item = {
        "id": f"sch_{parsed_dt.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}",
        "title": clean_title,
        "due_at": normalized_due,
        "memo": (memo or "").strip(),
        "notified": False,
        "created_at": now_str,
    }

    with _SCHEDULE_LOCK:
        items = _load_schedules_unlocked()
        items.append(item)
        items.sort(key=lambda x: x.get("due_at", ""))
        _save_schedules_unlocked(items)

    return item, None


def list_schedules(include_past: bool = False) -> list[dict]:
    """등록된 일정 목록을 시간순으로 반환합니다."""
    with _SCHEDULE_LOCK:
        items = _load_schedules_unlocked()

    if not include_past:
        items = [item for item in items if not item.get("notified", False)]

    items.sort(key=lambda x: x.get("due_at", ""))
    return items


def delete_schedule(keyword_or_id: str) -> tuple[dict | None, str | None]:
    """ID 또는 제목 일부 일치로 일정을 삭제합니다."""
    target = (keyword_or_id or "").strip()
    if not target:
        return None, "삭제할 일정 ID 또는 제목 키워드를 지정해 주세요."

    with _SCHEDULE_LOCK:
        items = _load_schedules_unlocked()
        removed = None
        remaining = []
        for item in items:
            if removed is None and (
                item.get("id") == target or target.lower() in (item.get("title") or "").lower()
            ):
                removed = item
                continue
            remaining.append(item)

        if removed is None:
            return None, f"'{target}'에 해당하는 일정을 찾지 못했습니다."

        _save_schedules_unlocked(remaining)
        return removed, None


def pop_due_schedules(now: datetime.datetime | None = None) -> list[dict]:
    """알림 시각이 도래한 미알림 일정을 반환하고 notified=True 로 갱신합니다."""
    current = now or datetime.datetime.now()
    due_items: list[dict] = []

    with _SCHEDULE_LOCK:
        items = _load_schedules_unlocked()
        changed = False
        for item in items:
            if item.get("notified"):
                continue
            dt = _parse_due_datetime(item.get("due_at", ""))
            if dt is not None and dt <= current:
                item["notified"] = True
                due_items.append(dict(item))
                changed = True
        if changed:
            _save_schedules_unlocked(items)

    return due_items
