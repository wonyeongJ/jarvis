"""Persistent long-term user memory store."""

from __future__ import annotations

import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, List

from core.json_store import load_json_list, save_json_atomic
from core.paths import writable_path

_MEMORY_LOCK = threading.Lock()


def _get_memory_file() -> Path:
    """Return the path to the persistent JSON memory store."""
    return Path(writable_path("memory")) / "memory.json"


def remember_fact(fact: str, category: str = "general") -> Dict:
    """Save a persistent user preference or personal fact, deduplicating exact text."""
    clean_fact = " ".join((fact or "").strip().split())
    if not clean_fact:
        raise ValueError("기억할 내용이 비어 있습니다.")

    clean_category = (category or "general").strip().lower() or "general"
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    with _MEMORY_LOCK:
        path = _get_memory_file()
        items = load_json_list(path)
        for item in items:
            if item.get("fact", "").strip().lower() == clean_fact.lower():
                item["category"] = clean_category
                item["updated_at"] = now
                save_json_atomic(path, items)
                return dict(item)

        new_item = {
            "id": uuid.uuid4().hex[:6],
            "fact": clean_fact,
            "category": clean_category,
            "created_at": now,
            "updated_at": now,
        }
        items.append(new_item)
        save_json_atomic(path, items)
        return dict(new_item)


def list_memories(category: str = "") -> List[Dict]:
    """Return saved persistent memories, optionally filtered by category."""
    clean_category = (category or "").strip().lower()
    with _MEMORY_LOCK:
        items = load_json_list(_get_memory_file())
    if clean_category:
        items = [item for item in items if (item.get("category") or "").lower() == clean_category]
    return [dict(item) for item in items]


def forget_fact_with_items(keyword_or_id: str) -> List[Dict]:
    """Delete matching memories safely (exact ID first, >=2 char keyword otherwise) and return removed items."""
    query = (keyword_or_id or "").strip().lower()
    if not query:
        return []

    with _MEMORY_LOCK:
        path = _get_memory_file()
        items = load_json_list(path)

        # 1) Exact ID match takes precedence so short/overlapping words aren't wiped
        exact_matches = [item for item in items if item.get("id", "").lower() == query]
        if exact_matches:
            kept = [item for item in items if item.get("id", "").lower() != query]
            save_json_atomic(path, kept)
            return [dict(item) for item in exact_matches]

        # 2) Refuse 1-character substring deletions to prevent accidental mass wipe
        if len(query) < 2:
            return []

        removed = [item for item in items if query in item.get("fact", "").lower()]
        if removed:
            kept = [item for item in items if query not in item.get("fact", "").lower()]
            save_json_atomic(path, kept)
        return [dict(item) for item in removed]


def forget_fact(keyword_or_id: str) -> int:
    """Delete matching memories by ID or keyword and return removed count."""
    return len(forget_fact_with_items(keyword_or_id))


def format_memories_for_prompt(max_items: int = 20) -> str:
    """Format stored long-term facts for system-prompt injection."""
    items = list_memories()
    if not items:
        return ""
    selected = items[-max_items:]
    lines = ["[사용자 장기 기억 (항상 참고하고 존중할 것)]"]
    for item in selected:
        cat = item.get("category", "general")
        lines.append(f"- ({cat}) {item.get('fact', '')}")
    return "\n".join(lines)
