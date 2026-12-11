import json
import os
import tempfile
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, List

from core.paths import writable_path

_MEMORY_LOCK = threading.Lock()


def _get_memory_file() -> Path:
    """Return the path to the persistent JSON memory store."""
    return Path(writable_path("memory")) / "memory.json"


def _load_memories_unlocked() -> List[Dict]:
    path = _get_memory_file()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_memories_unlocked(items: List[Dict]) -> None:
    path = _get_memory_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix="memory_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            json.dump(items, fp, ensure_ascii=False, indent=2)
        os.replace(tmp_path, str(path))
    except Exception:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


def remember_fact(fact: str, category: str = "general") -> Dict:
    """Save a persistent user preference or personal fact, deduplicating exact text."""
    clean_fact = " ".join((fact or "").strip().split())
    if not clean_fact:
        raise ValueError("기억할 내용이 비어 있습니다.")

    clean_category = (category or "general").strip().lower() or "general"
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    with _MEMORY_LOCK:
        items = _load_memories_unlocked()
        for item in items:
            if item.get("fact", "").strip().lower() == clean_fact.lower():
                item["category"] = clean_category
                item["updated_at"] = now
                _save_memories_unlocked(items)
                return dict(item)

        new_item = {
            "id": uuid.uuid4().hex[:6],
            "fact": clean_fact,
            "category": clean_category,
            "created_at": now,
            "updated_at": now,
        }
        items.append(new_item)
        _save_memories_unlocked(items)
        return dict(new_item)


def list_memories(category: str = "") -> List[Dict]:
    """Return saved persistent memories, optionally filtered by category."""
    clean_category = (category or "").strip().lower()
    with _MEMORY_LOCK:
        items = _load_memories_unlocked()
    if clean_category:
        items = [item for item in items if (item.get("category") or "").lower() == clean_category]
    return [dict(item) for item in items]


def forget_fact(keyword_or_id: str) -> int:
    """Delete matching memories by ID or substring keyword and return removed count."""
    query = (keyword_or_id or "").strip().lower()
    if not query:
        return 0

    with _MEMORY_LOCK:
        items = _load_memories_unlocked()
        kept = [
            item
            for item in items
            if item.get("id", "").lower() != query and query not in item.get("fact", "").lower()
        ]
        removed = len(items) - len(kept)
        if removed > 0:
            _save_memories_unlocked(kept)
        return removed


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
