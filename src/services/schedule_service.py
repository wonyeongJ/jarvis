"""로컬 일정 관리 및 Windows 알림(푸시) 스케줄링 서비스입니다."""

from __future__ import annotations

import datetime
import threading
import uuid
from pathlib import Path

from core.json_store import load_json_list, save_json_atomic
from core.paths import writable_path


_SCHEDULE_LOCK = threading.Lock()


def _get_schedule_file_path() -> Path:
    """일정 데이터를 저장하는 JSON 파일 경로를 반환합니다."""
    schedules_dir = Path(writable_path("schedules"))
    schedules_dir.mkdir(parents=True, exist_ok=True)
    return schedules_dir / "schedules.json"


def _load_schedules_unlocked() -> list[dict]:
    """잠금 상태에서 일정 목록을 읽어옵니다."""
    return load_json_list(_get_schedule_file_path())


def _save_schedules_unlocked(items: list[dict]) -> None:
    """임시 파일 + os.replace()로 일정 목록을 원자적으로 저장합니다."""
    save_json_atomic(_get_schedule_file_path(), items)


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


def update_schedule(
    keyword_or_id: str,
    *,
    title: str | None = None,
    due_at: str | None = None,
    memo: str | None = None,
) -> tuple[dict | None, str | None]:
    """ID, 정확 제목, 또는 부분 키워드로 기존 일정의 제목·일시·메모를 수정합니다."""
    target = (keyword_or_id or "").strip()
    if not target:
        return None, "수정할 일정 ID 또는 제목 키워드를 지정해 주세요."

    new_title = title.strip() if isinstance(title, str) and title.strip() else None
    has_due = isinstance(due_at, str) and bool(due_at.strip())
    has_memo = memo is not None
    if new_title is None and not has_due and not has_memo:
        return None, "변경할 제목, 일시, 또는 메모 중 하나 이상을 지정해 주세요."

    parsed_dt = None
    if has_due:
        parsed_dt = _parse_due_datetime(due_at)
        if parsed_dt is None:
            return None, f"날짜/시각 형식을 이해하지 못했습니다 ('{due_at}'). 예: '2026-12-11 14:00'"

    target_lower = target.lower()
    with _SCHEDULE_LOCK:
        items = _load_schedules_unlocked()
        matched = next((it for it in items if it.get("id") == target), None)
        if matched is None:
            exact_matches = [
                it for it in items if (it.get("title") or "").strip().lower() == target_lower
            ]
            if len(exact_matches) == 1:
                matched = exact_matches[0]
            elif len(exact_matches) > 1:
                summary = ", ".join(
                    f"{it['id']}({it.get('due_at', '')} {it.get('title', '')})"
                    for it in exact_matches
                )
                return None, f"일치하는 일정이 여러 개입니다. 정확한 ID로 지정해 주세요: {summary}"

        if matched is None:
            partial_matches = [
                it
                for it in items
                if target_lower in (it.get("title") or "").lower()
                or target in (it.get("due_at") or "")
            ]
            if len(partial_matches) == 1:
                matched = partial_matches[0]
            elif len(partial_matches) > 1:
                summary = ", ".join(
                    f"{it['id']}({it.get('due_at', '')} {it.get('title', '')})"
                    for it in partial_matches
                )
                return None, f"일치하는 일정이 여러 개입니다. 정확한 ID로 지정해 주세요: {summary}"

        if matched is None:
            return None, f"'{target}'에 해당하는 일정을 찾지 못했습니다."

        if new_title is not None:
            matched["title"] = new_title
        if parsed_dt is not None:
            matched["due_at"] = parsed_dt.strftime("%Y-%m-%d %H:%M")
            if parsed_dt > datetime.datetime.now():
                matched["notified"] = False
        if has_memo:
            matched["memo"] = (memo or "").strip()

        items.sort(key=lambda x: x.get("due_at", ""))
        _save_schedules_unlocked(items)
        return dict(matched), None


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
