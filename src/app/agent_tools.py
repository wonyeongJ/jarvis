"""Shared tool schema declarations, attachment normalization, and tool dispatcher."""

from __future__ import annotations

import base64
from typing import Callable, Optional

from core.request_routing import summarize_project_folder
from services.file_action_service import (
    open_url_or_safe_app,
    read_local_file_text,
    save_text_to_user_file,
)
from services.location_service import detect_current_location
from services.memory_service import (
    forget_fact_with_items,
    list_memories,
    remember_fact,
)
from services.schedule_service import add_schedule_with_status, delete_schedule, list_schedules, update_schedule
from services.search_facade import (
    is_everything_available,
    search_documents,
    search_local_files,
    web_search_with_status,
)
from services.stock_analysis_service import (
    fetch_naver_stock_news,
    run_stock_quote,
    run_technical_analysis,
)
from services.watchlist_service import (
    add_watchlist_stocks,
    list_watchlist_stocks,
    remove_watchlist_stocks,
)

MAX_RAG_CONTEXT_CHARS = 3000
MAX_SEARCH_RESULT_CHARS = 3200

GEMINI_TOOL_DECLARATIONS = [
    {
        "name": "get_stock_quote",
        "description": "국내외 주식 및 지수(코스피/코스닥 등)의 최신 종가와 등락률을 yfinance에서 실시간 조회합니다. 가격/시세 질문에 사용하세요.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {"type": "STRING", "description": "조회할 종목명 또는 질의 (예: '삼성중공업 주가', 'NVDA')"}
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_stock_technical_analysis",
        "description": "종목의 기술적 지표(현재가, RSI14, MACD, 볼린저밴드, 이동평균 MA5/20/60, 거래량 비율)를 yfinance로 계산해 반환합니다. 주식 분석/예측/전략 질문에 사용하세요.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {"type": "STRING", "description": "분석할 정확한 종목명 (예: '삼성중공업', 'SK하이닉스', '애플')"}
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_weather",
        "description": "특정 지역 또는 현재 위치의 날씨 및 내일 일기예보를 조회합니다. location을 비우거나 '현재 위치'/'내 위치'로 전달하면 현재 PC 위치를 자동 감지합니다.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "location": {"type": "STRING", "description": "조회할 지역명 (예: '서울', '세종 고운동', '부산'). 생략하거나 '현재 위치'를 넘기면 현재 위치 자동 감지"},
                "is_forecast": {"type": "BOOLEAN", "description": "내일/모레 예보이면 true, 현재 날씨면 false"},
            },
        },
    },
    {
        "name": "search_web",
        "description": "최신 뉴스, 환율, 시사, 금값 등 실시간 웹 검색이 필요한 정보를 검색합니다.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {"type": "STRING", "description": "검색할 키워드 (예: '금 1돈 시세', '환율')"}
            },
            "required": ["query"],
        },
    },
    {
        "name": "search_company_docs",
        "description": "사내 규정, 연차, 복지, 법인카드, 경조사 등 내부 문서(RAG 벡터DB)를 검색합니다.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {"type": "STRING", "description": "사내 문서 검색 질의"}
            },
            "required": ["query"],
        },
    },
    {
        "name": "search_pc_files",
        "description": "사용자 PC에 저장된 파일이나 폴더를 Everything 엔진으로 검색합니다.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "keyword": {"type": "STRING", "description": "찾을 파일명 또는 확장자 키워드 (예: '회의록', 'CPU-Z', 'ext:pdf')"}
            },
            "required": ["keyword"],
        },
    },
    {
        "name": "read_local_file",
        "description": "search_pc_files로 찾은 로컬 파일의 실제 텍스트/문서 내용을 읽어 요약하거나 분석할 때 사용합니다.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "file_path": {"type": "STRING", "description": "읽을 파일의 전체 절대 경로"}
            },
            "required": ["file_path"],
        },
    },
    {
        "name": "add_schedule",
        "description": "사용자가 명시적으로 새 일정 등록·알림 예약을 요청했을 때만 호출해 지정 시각에 Windows 푸시 알림을 예약합니다. '~할 수 있나?' 같은 기능 가능 여부 질문에는 호출하지 말고, '[현재 시각]' 기준으로 정확한 'YYYY-MM-DD HH:MM' 형식을 계산해 전달하세요.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "title": {"type": "STRING", "description": "일정 제목 (예: '팀 주간 미팅')"},
                "due_at": {"type": "STRING", "description": "알림 시각 ('YYYY-MM-DD HH:MM' 형식, 예: '2026-12-11 15:00')"},
                "memo": {"type": "STRING", "description": "추가 메모 (선택)"},
            },
            "required": ["title", "due_at"],
        },
    },
    {
        "name": "list_schedules",
        "description": "등록된 일정 목록을 조회합니다.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "include_past": {"type": "BOOLEAN", "description": "이미 알림이 지난 과거 일정도 포함할지 여부 (기본 false)"}
            },
        },
    },
    {
        "name": "update_schedule",
        "description": "기존에 등록된 일정의 제목·알림 시각·메모를 수정합니다. 먼저 list_schedules로 확인한 일정 ID(sch_...)나 제목 키워드를 전달해 정확한 항목을 갱신하세요.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "schedule_id_or_keyword": {
                    "type": "STRING",
                    "description": "수정할 일정 ID(예: sch_20261224_090000_ab12) 또는 정확한 제목/날짜 키워드",
                },
                "title": {"type": "STRING", "description": "새 일정 제목 (변경할 때만 입력)"},
                "due_at": {"type": "STRING", "description": "새 알림 시각 ('YYYY-MM-DD HH:MM' 형식, 변경할 때만 입력)"},
                "memo": {"type": "STRING", "description": "새 메모 내용 (변경할 때만 입력)"},
            },
            "required": ["schedule_id_or_keyword"],
        },
    },
    {
        "name": "delete_schedule",
        "description": "등록된 일정을 제목 키워드나 ID로 삭제합니다.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "keyword": {"type": "STRING", "description": "삭제할 일정 제목 일부 또는 일정 ID"}
            },
            "required": ["keyword"],
        },
    },
    {
        "name": "analyze_project_folder",
        "description": "지정한 로컬 프로젝트 폴더 경로의 디렉터리 구조와 주요 소스 파일을 읽어 프로젝트 개요와 개선점을 분석합니다.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "folder_path": {"type": "STRING", "description": "분석할 로컬 폴더 절대 경로 (예: 'D:\\\\jarvis')"}
            },
            "required": ["folder_path"],
        },
    },
    {
        "name": "remember_fact",
        "description": "사용자의 선호도, 출퇴근·근무 시간(예: '내가 8시 출근이야'), 거주지, 작업 환경, 호칭, 중요한 사실 등을 장기 기억에 영구 저장합니다. '기억해줘' 요청은 물론 대화 중 지속적으로 활용할 개인·업무 기준이 자연스럽게 언급되면 호출하세요.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "fact": {"type": "STRING", "description": "저장할 핵심 사실 문장 (예: '관심 종목은 삼성전자와 SK하이닉스')"},
                "category": {"type": "STRING", "description": "분류 ('preference', 'work', 'profile', 'general')"},
            },
            "required": ["fact"],
        },
    },
    {
        "name": "list_memories",
        "description": "지금까지 장기 기억에 저장된 사용자 정보 및 선호도 목록을 조회합니다.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "category": {"type": "STRING", "description": "필터링할 분류 (비우면 전체 조회)"}
            },
        },
    },
    {
        "name": "forget_fact",
        "description": "장기 기억에 저장된 특정 사실을 키워드나 ID로 삭제합니다.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "keyword_or_id": {"type": "STRING", "description": "삭제할 기억의 키워드(2자 이상) 또는 ID"}
            },
            "required": ["keyword_or_id"],
        },
    },
    {
        "name": "save_text_to_file",
        "description": "생성한 요약본, 회의록, 보고서, 코드, SQL 등을 사용자의 바탕화면(desktop)이나 문서(documents) 폴더의 텍스트 파일로 저장합니다.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "filename": {"type": "STRING", "description": "저장할 파일명 (예: 'summary.md', 'query.sql')"},
                "content": {"type": "STRING", "description": "파일에 저장할 전체 내용"},
                "location": {"type": "STRING", "description": "저장 위치 ('desktop' 또는 'documents', 기본 'desktop')"},
            },
            "required": ["filename", "content"],
        },
    },
    {
        "name": "read_clipboard",
        "description": "사용자가 현재 Windows 클립보드에 복사해 둔 텍스트(오류 로그, SQL, 문장 등)를 읽어옵니다.",
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        },
    },
    {
        "name": "open_url_or_app",
        "description": "사용자가 요청한 웹 URL(http/https)을 브라우저로 열거나 안전한 기본 Windows 앱(notepad, calc, explorer, mspaint)을 실행합니다.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "target": {"type": "STRING", "description": "열 URL (https://...) 또는 앱 이름 ('notepad', 'calc', 'explorer', 'mspaint')"}
            },
            "required": ["target"],
        },
    },
    {
        "name": "get_current_location",
        "description": "사용자가 거주지를 직접 지정하지 않았을 때 현재 PC 네트워크 기준 지역/도시를 자동으로 확인합니다.",
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        },
    },
    {
        "name": "add_watchlist",
        "description": "사용자의 관심 주식 종목 목록에 하나 이상의 종목을 추가합니다.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "stocks": {"type": "STRING", "description": "추가할 종목명 (예: '삼성중공업' 또는 '삼성전자, SK하이닉스')"}
            },
            "required": ["stocks"],
        },
    },
    {
        "name": "remove_watchlist",
        "description": "사용자의 관심 주식 종목 목록에서 특정 종목을 제거합니다.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "stocks": {"type": "STRING", "description": "삭제할 종목명 (예: '삼성전자' 또는 '카카오, 네이버')"}
            },
            "required": ["stocks"],
        },
    },
    {
        "name": "list_watchlist",
        "description": "현재 등록된 사용자 관심 주식 종목 목록 전체를 조회합니다.",
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        },
    },
]


def _convert_schema_to_ollama(schema: dict) -> dict:
    """Convert Gemini UPPERCASE schema types into standard lowercase JSON Schema for Ollama."""
    if not isinstance(schema, dict):
        return schema
    converted = {}
    for k, v in schema.items():
        if k == "type" and isinstance(v, str):
            converted[k] = v.lower()
        elif isinstance(v, dict):
            converted[k] = _convert_schema_to_ollama(v)
        elif isinstance(v, list):
            converted[k] = [_convert_schema_to_ollama(item) for item in v]
        else:
            converted[k] = v
    return converted


OLLAMA_TOOL_DECLARATIONS = [
    {
        "type": "function",
        "function": {
            "name": decl["name"],
            "description": decl["description"],
            "parameters": _convert_schema_to_ollama(
                decl.get("parameters", {"type": "OBJECT", "properties": {}})
            ),
        },
    }
    for decl in GEMINI_TOOL_DECLARATIONS
]

OLLAMA_TOOL_CAPABLE_PREFIXES = ("qwen3", "qwen2.5", "gemma4", "llama3.1", "llama3.2", "mistral")


def normalize_attached_images(raw_images) -> list:
    """Normalize image attachments into dicts of {'mime_type': str, 'data': base64_str}."""
    normalized = []
    for item in raw_images or []:
        if not isinstance(item, dict):
            continue
        mime = str(item.get("mime_type") or "image/png")
        if item.get("data"):
            normalized.append({"mime_type": mime, "data": str(item["data"])})
        elif item.get("bytes"):
            encoded = base64.b64encode(item["bytes"]).decode("ascii")
            normalized.append({"mime_type": mime, "data": encoded})
    return normalized


def truncate_text(text: str, limit: int) -> str:
    """Truncate long context strings safely."""
    normalized = (text or "").strip()
    if len(normalized) <= limit:
        return normalized
    return normalized[:limit].rstrip() + "\n...(중략)"


def is_stock_dependency_error(error_message: str | None) -> bool:
    """Return True when yfinance itself is missing/broken rather than ticker lookup failing."""
    lowered = (error_message or "").lower()
    return "yfinance" in lowered


def execute_agent_tool(
    name: str,
    args: dict,
    *,
    clipboard_text: str = "",
    emit_status: Optional[Callable[[str], None]] = None,
    on_pc_items: Optional[Callable[[list], None]] = None,
) -> str:
    """Execute a registered Jarvis agent tool and return structured text output."""
    args = args or {}

    def _status(msg: str) -> None:
        if emit_status:
            emit_status(msg)

    if name == "get_stock_quote":
        query = str(args.get("query", "")).strip()
        _status(f"📈 '{query}' 주가를 조회하는 중입니다...")
        quote_text, quote_error = run_stock_quote(query)
        if quote_text:
            return quote_text
        if quote_error and is_stock_dependency_error(quote_error):
            return f"ERROR: {quote_error}"
        web_res = web_search_with_status(f"{query} 주가")
        return web_res.get("content") or f"NOT_FOUND: {quote_error or '주가 데이터를 찾지 못했습니다.'}"

    if name == "get_stock_technical_analysis":
        query = str(args.get("query", "")).strip()
        _status(f"📈 '{query}' 기술적 지표를 분석하는 중입니다...")
        analysis_text, analysis_error = run_technical_analysis(query)
        if analysis_text:
            return analysis_text
        if analysis_error and is_stock_dependency_error(analysis_error):
            return f"ERROR: {analysis_error}"
        web_res = web_search_with_status(f"{query} 주가")
        return web_res.get("content") or f"NOT_FOUND: {analysis_error or '종목 기술적 데이터를 찾지 못했습니다.'}"

    if name == "get_weather":
        raw_loc = str(args.get("location", "") or "").strip()
        auto_aliases = {"", "현재 위치", "내 위치", "여기", "우리 동네", "우리동네", "현위치", "current", "here", "my location"}
        auto_prefix = ""
        if raw_loc.lower() in auto_aliases:
            location, src = detect_current_location()
            _status(f"📍 현재 위치({location}) 날씨를 확인하는 중입니다...")
            auto_prefix = f"[자동 감지 위치: {location} ({src})]\n"
        else:
            location = raw_loc
            _status(f"🌤 '{location}' 날씨를 확인하는 중입니다...")
        is_forecast = bool(args.get("is_forecast", False))
        weather_query = f"{location} {'내일 ' if is_forecast else ''}날씨".strip()
        res = web_search_with_status(weather_query)
        content = res.get("content")
        if content:
            return f"{auto_prefix}{content}"
        return f"NOT_FOUND: '{location}' 날씨 정보를 찾지 못했습니다."

    if name == "search_web":
        query = str(args.get("query", "")).strip()
        _status(f"🌐 '{query}' 웹 검색 중입니다...")
        sections: list[str] = []
        if any(k in query for k in ("급등", "급락", "주가", "주식", "특징주", "호재", "악재", "공시", "뉴스", "이유", "원인")):
            stock_news, _news_err = fetch_naver_stock_news(query, limit=5)
            if stock_news:
                sections.append(stock_news)
        res = web_search_with_status(query)
        if res.get("content"):
            sections.append(res["content"])
        if sections:
            return truncate_text("\n\n".join(sections), MAX_SEARCH_RESULT_CHARS)
        errors = res.get("errors") or ["검색 결과 없음"]
        return "NOT_FOUND: " + " | ".join(errors)

    if name == "search_company_docs":
        query = str(args.get("query", "")).strip()
        _status(f"📚 사내 문서에서 '{query}' 검색 중입니다...")
        doc_ctx = search_documents(query, top_k=4)
        if doc_ctx:
            return truncate_text(doc_ctx, MAX_RAG_CONTEXT_CHARS)
        return "NOT_FOUND: 사내 문서 DB(documents)에서 일치하는 내용을 찾지 못했습니다."

    if name == "search_pc_files":
        keyword = str(args.get("keyword", "")).strip()
        _status(f"🔎 PC에서 '{keyword}' 파일을 검색하는 중입니다...")
        if not keyword:
            return "ERROR: 검색할 키워드가 비어 있습니다."
        if not is_everything_available():
            return "UNAVAILABLE: Everything PC 파일 검색이 아직 인덱싱 중이거나 비활성 상태입니다."
        items = search_local_files(keyword)
        if items == "__TIMEOUT__":
            return "TIMEOUT: Everything 검색 시간이 초과되었습니다."
        if items is None:
            return "UNAVAILABLE: 로컬 파일 검색 서비스에 연결할 수 없습니다."
        if not items:
            return f"NOT_FOUND: '{keyword}' 검색 결과가 없습니다."
        if on_pc_items:
            on_pc_items(items)
        lines = [
            f"{idx}. {name_part} | {full_path}"
            for idx, (_icon, name_part, _folder, full_path) in enumerate(items[:12], start=1)
        ]
        return f"FOUND {len(items)} files:\n" + "\n".join(lines)

    if name == "read_local_file":
        file_path = str(args.get("file_path", "")).strip()
        _status("📄 파일 내용을 읽는 중입니다...")
        content, err = read_local_file_text(file_path, max_chars=5000)
        if err:
            return f"ERROR: {err}"
        return content if content else "(파일 내용이 비어 있습니다)"

    if name == "add_schedule":
        title = str(args.get("title", "")).strip()
        due_at = str(args.get("due_at", "")).strip()
        memo = str(args.get("memo", "")).strip()
        _status(f"📅 '{title}' 일정을 등록하는 중입니다...")
        item, created, err = add_schedule_with_status(title, due_at, memo)
        if err:
            return f"ERROR: {err}"
        if not created:
            return (
                f"SCHEDULE_ALREADY_EXISTS: 이미 동일한 일정이 등록되어 있습니다 "
                f"(id={item['id']}, title={item['title']}, due_at={item['due_at']}, memo={item['memo']}). "
                f"중복 등록하지 않았습니다."
            )
        return f"SCHEDULE_ADDED: id={item['id']}, title={item['title']}, due_at={item['due_at']}, memo={item['memo']}"

    if name == "list_schedules":
        include_past = bool(args.get("include_past", False))
        _status("📅 등록된 일정을 확인하는 중입니다...")
        items = list_schedules(include_past=include_past)
        if not items:
            return "EMPTY: 등록된 예정 일정이 없습니다."
        lines = [
            f"- id={it['id']} | {it['due_at']} | {it['title']}"
            + (f" | 메모: {it['memo']}" if it.get("memo") else "")
            + (" [알림완료]" if it.get("notified") else "")
            for it in items
        ]
        return "SCHEDULES:\n" + "\n".join(lines)

    if name == "update_schedule":
        target = str(args.get("schedule_id_or_keyword", "")).strip()
        title = args.get("title") if "title" in args else None
        due_at = args.get("due_at") if "due_at" in args else None
        memo = args.get("memo") if "memo" in args else None
        _status(f"📅 '{target}' 일정을 수정하는 중입니다...")
        updated, err = update_schedule(
            target,
            title=str(title) if title is not None else None,
            due_at=str(due_at) if due_at is not None else None,
            memo=str(memo) if memo is not None else None,
        )
        if err:
            return f"ERROR: {err}"
        return (
            f"SCHEDULE_UPDATED: id={updated['id']}, title={updated['title']}, "
            f"due_at={updated['due_at']}, memo={updated['memo']}"
        )

    if name == "delete_schedule":
        keyword = str(args.get("keyword", "")).strip()
        _status(f"📅 '{keyword}' 일정을 삭제하는 중입니다...")
        removed, err = delete_schedule(keyword)
        if err:
            return f"ERROR: {err}"
        return f"SCHEDULE_DELETED: id={removed['id']}, title={removed['title']}, due_at={removed['due_at']}"

    if name == "analyze_project_folder":
        folder_path = str(args.get("folder_path", "")).strip()
        _status("🗂 프로젝트 폴더 구조를 분석하는 중입니다...")
        summary = summarize_project_folder(folder_path)
        if not summary:
            return f"ERROR: 유효한 폴더 경로가 아닙니다 ({folder_path})."
        return truncate_text(summary, MAX_SEARCH_RESULT_CHARS)

    if name == "remember_fact":
        fact = str(args.get("fact", "")).strip()
        category = str(args.get("category", "general")).strip() or "general"
        _status("🧠 장기 기억에 저장하는 중입니다...")
        try:
            item = remember_fact(fact, category=category)
            return f"MEMORY_SAVED: id={item['id']}, category={item['category']}, fact={item['fact']}"
        except Exception as exc:
            return f"ERROR: {exc}"

    if name == "list_memories":
        category = str(args.get("category", "")).strip()
        _status("🧠 장기 기억을 조회하는 중입니다...")
        items = list_memories(category=category)
        if not items:
            return "EMPTY: 저장된 장기 기억이 없습니다."
        lines = [f"- id={it['id']} | ({it['category']}) {it['fact']}" for it in items]
        return "MEMORIES:\n" + "\n".join(lines)

    if name == "forget_fact":
        keyword_or_id = str(args.get("keyword_or_id", "")).strip()
        _status("🧠 장기 기억을 정리하는 중입니다...")
        removed_items = forget_fact_with_items(keyword_or_id)
        if not removed_items and len(keyword_or_id) < 2:
            return "ERROR: 안전을 위해 2글자 이상 키워드 또는 정확한 기억 ID를 지정해 주세요."
        if not removed_items:
            return f"NOT_FOUND: '{keyword_or_id}'와 일치하는 장기 기억을 찾지 못했습니다."
        facts_summary = "; ".join(f"[{it['id']}] {it['fact']}" for it in removed_items)
        return f"MEMORY_DELETED: count={len(removed_items)} | {facts_summary}"

    if name == "save_text_to_file":
        filename = str(args.get("filename", "")).strip()
        content = str(args.get("content", ""))
        location = str(args.get("location", "desktop")).strip() or "desktop"
        _status(f"💾 '{filename or 'jarvis_note.txt'}' 파일로 저장하는 중입니다...")
        try:
            saved_path = save_text_to_user_file(filename, content, location=location)
            return f"FILE_SAVED: {saved_path}"
        except Exception as exc:
            return f"ERROR: {exc}"

    if name == "read_clipboard":
        _status("📋 클립보드 내용을 읽는 중입니다...")
        if not (clipboard_text or "").strip():
            return "EMPTY: 현재 클립보드에 텍스트가 비어 있습니다."
        return truncate_text(clipboard_text, MAX_SEARCH_RESULT_CHARS)

    if name == "open_url_or_app":
        target = str(args.get("target", "")).strip()
        _status(f"🚀 '{target}' 실행 중입니다...")
        try:
            return open_url_or_safe_app(target)
        except Exception as exc:
            return f"ERROR: {exc}"

    if name == "get_current_location":
        _status("📍 현재 위치 정보를 확인하는 중입니다...")
        loc, src = detect_current_location()
        return f"CURRENT_LOCATION: {loc} (source={src})"

    if name == "add_watchlist":
        stocks = str(args.get("stocks", "")).strip()
        _status("⭐ 관심 종목을 추가하는 중입니다...")
        try:
            res = add_watchlist_stocks(stocks)
            return (
                f"WATCHLIST_UPDATED: added={res['added']}, already={res['already']}, "
                f"current={res['all']}"
            )
        except Exception as exc:
            return f"ERROR: {exc}"

    if name == "remove_watchlist":
        stocks = str(args.get("stocks", "")).strip()
        _status("⭐ 관심 종목에서 삭제하는 중입니다...")
        try:
            res = remove_watchlist_stocks(stocks)
            return (
                f"WATCHLIST_UPDATED: removed={res['removed']}, not_found={res['not_found']}, "
                f"current={res['all']}"
            )
        except Exception as exc:
            return f"ERROR: {exc}"

    if name == "list_watchlist":
        _status("⭐ 관심 종목 목록을 조회하는 중입니다...")
        items = list_watchlist_stocks()
        if not items:
            return "EMPTY: 등록된 관심 종목이 없습니다."
        return "WATCHLIST: " + ", ".join(items)

    return f"ERROR: 알 수 없는 도구입니다 ({name})."
