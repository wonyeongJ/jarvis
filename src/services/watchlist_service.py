"""Dedicated persistent stock watchlist store."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re
import threading

from core.json_store import load_json_list, save_json_atomic
from core.paths import writable_path

_WATCHLIST_LOCK = threading.Lock()


def _get_watchlist_file() -> Path:
    """Return the path to the persistent watchlist JSON file."""
    return Path(writable_path("watchlist")) / "watchlist.json"


def _parse_stock_names(raw: str | list[str]) -> list[str]:
    """Split comma/newline/semicolon-separated stock names into unique trimmed tokens."""
    if isinstance(raw, list):
        tokens = [str(item or "").strip() for item in raw]
    else:
        tokens = [part.strip() for part in re.split(r"[,;\n]+", str(raw or ""))]
    cleaned: list[str] = []
    seen = set()
    for token in tokens:
        if not token:
            continue
        key = token.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(token)
    return cleaned


def add_watchlist_stocks(stocks: str | list[str]) -> dict:
    """Add one or more stock names to the persistent watchlist without duplicates."""
    targets = _parse_stock_names(stocks)
    if not targets:
        raise ValueError("추가할 종목명이 비어 있습니다.")

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    added: list[str] = []
    already: list[str] = []

    with _WATCHLIST_LOCK:
        path = _get_watchlist_file()
        items = load_json_list(path)
        existing_keys = {str(it.get("name", "")).strip().lower() for it in items}

        for name in targets:
            key = name.lower()
            if key in existing_keys:
                already.append(name)
                continue
            items.append({"name": name, "added_at": now})
            existing_keys.add(key)
            added.append(name)

        if added:
            save_json_atomic(path, items)
        all_names = [str(it.get("name", "")).strip() for it in items if it.get("name")]

    return {"added": added, "already": already, "all": all_names}


def remove_watchlist_stocks(stocks: str | list[str]) -> dict:
    """Remove specified stock names cleanly (case-insensitive) from the watchlist."""
    targets = _parse_stock_names(stocks)
    if not targets:
        raise ValueError("삭제할 종목명이 비어 있습니다.")

    target_map = {t.lower(): t for t in targets}
    removed: list[str] = []
    removed_keys = set()

    with _WATCHLIST_LOCK:
        path = _get_watchlist_file()
        items = load_json_list(path)
        kept = []
        for it in items:
            name = str(it.get("name", "")).strip()
            key = name.lower()
            if key in target_map:
                removed.append(name)
                removed_keys.add(key)
            else:
                kept.append(it)

        if removed:
            save_json_atomic(path, kept)
        all_names = [str(it.get("name", "")).strip() for it in kept if it.get("name")]

    not_found = [orig for k, orig in target_map.items() if k not in removed_keys]
    return {"removed": removed, "not_found": not_found, "all": all_names}


def list_watchlist_stocks() -> list[str]:
    """Return ordered list of saved watchlist stock names."""
    with _WATCHLIST_LOCK:
        items = load_json_list(_get_watchlist_file())
    return [str(it.get("name", "")).strip() for it in items if it.get("name")]


def format_watchlist_for_prompt() -> str:
    """Format saved watchlist stocks for automatic system-prompt injection."""
    names = list_watchlist_stocks()
    if not names:
        return ""
    return "[사용자 관심 종목 목록]\n- " + ", ".join(names)
