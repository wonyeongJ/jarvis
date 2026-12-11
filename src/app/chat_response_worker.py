"""요청 라우팅과 응답 생성 흐름을 담당하는 백그라운드 워커입니다.

사용자 요청 유형을 분류하고 필요한 검색 단계를 거친 뒤,
Ollama 응답을 스트리밍 형태로 UI 에 전달합니다.
"""

import base64
import datetime
import json
import re

import requests
from PyQt5.QtCore import QThread, pyqtSignal

from core.settings import (
    get_gemini_api_key,
    get_ollama_num_ctx,
    get_ollama_num_predict,
    get_ollama_think_enabled,
)
from core.request_routing import classify_user_request, summarize_project_folder
from services.file_action_service import (
    open_url_or_safe_app,
    read_local_file_text,
    save_text_to_user_file,
)
from services.memory_service import (
    forget_fact,
    format_memories_for_prompt,
    list_memories,
    remember_fact,
)
from services.schedule_service import add_schedule, delete_schedule, list_schedules
from services.search_facade import (
    is_everything_available,
    resolve_file_selection_command,
    search_documents,
    search_local_files,
    should_use_web_search,
    web_search_with_status,
)
from services.stock_analysis_service import (
    is_stock_analysis_query,
    is_stock_price_query,
    run_stock_quote,
    run_technical_analysis,
)


MAX_HISTORY_MESSAGES = 10
MAX_PRIOR_ASSISTANT_CHARS = 1500
MAX_RAG_CONTEXT_CHARS = 3000
MAX_SEARCH_RESULT_CHARS = 3200
MAX_TOOL_STEPS = 4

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
        "description": "특정 지역의 현재 날씨 또는 내일 일기예보를 조회합니다.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "location": {"type": "STRING", "description": "조회할 지역명 (예: '서울', '세종 고운동', '부산')"},
                "is_forecast": {"type": "BOOLEAN", "description": "내일/모레 예보이면 true, 현재 날씨면 false"},
            },
            "required": ["location"],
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
        "description": "사용자의 일정·할 일·리마인더를 등록해 지정된 시각에 Windows 푸시 알림을 보냅니다. '[현재 시각]'을 기준으로 정확한 'YYYY-MM-DD HH:MM' 형식으로 변환해 전달하세요.",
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
        "description": "사용자의 선호도, 작업 환경, 호칭, 중요한 사실 등을 장기 기억에 영구 저장합니다. ('기억해줘', '앞으로 ~해줘' 요청 시 사용)",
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
                "keyword_or_id": {"type": "STRING", "description": "삭제할 기억의 키워드 또는 ID"}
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
            "parameters": _convert_schema_to_ollama(decl.get("parameters", {"type": "OBJECT", "properties": {}})),
        },
    }
    for decl in GEMINI_TOOL_DECLARATIONS
]

OLLAMA_TOOL_CAPABLE_PREFIXES = ("qwen3", "qwen2.5", "gemma4", "llama3.1", "llama3.2", "mistral")


def _normalize_attached_images(raw_images) -> list:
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


class ChatResponseWorker(QThread):
    """현재 사용자 메시지에 대한 응답을 워커 스레드에서 생성합니다."""

    finished = pyqtSignal(str)
    search_status = pyqtSignal(str)
    streaming = pyqtSignal(str)
    pc_result = pyqtSignal(list)
    pc_failed = pyqtSignal(str)
    file_action = pyqtSignal(str, str)

    def __init__(self, history, provider, model_name, system_prompt, attached_images=None, clipboard_text=""):
        """대화 이력과 모델, 첨부 이미지 및 클립보드 문맥을 보관합니다."""
        super().__init__()
        self.history = history
        self.provider = provider
        self.model_name = model_name
        self.system_prompt = system_prompt
        self.attached_images = _normalize_attached_images(attached_images)
        self.clipboard_text = clipboard_text or ""
        self.regex_mode = False
        self._collected_pc_items = []
        self._cancelled = False

    def _effective_system_prompt(self) -> str:
        """Return system prompt enriched with persistent long-term user memories."""
        mem_block = format_memories_for_prompt()
        if not mem_block:
            return self.system_prompt
        return f"{self.system_prompt}\n\n{mem_block}"

    def _supports_ollama_tools(self) -> bool:
        """Check whether the configured Ollama model supports native tool calling."""
        lowered = (self.model_name or "").lower()
        return lowered.startswith(OLLAMA_TOOL_CAPABLE_PREFIXES)

    def cancel(self):
        """사용자가 응답 중지를 요청했을 때 워커를 안전하게 중단 표시합니다."""
        self._cancelled = True

    def run(self):
        """최근 사용자 요청을 분류하고 필요한 문맥을 붙여 응답을 생성합니다."""
        last_user_message = next(
            (message["text"] for message in reversed(self.history) if message["role"] == "user"),
            "",
        )
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        request_type = classify_user_request(last_user_message)
        self._collected_pc_items = []

        # 번호 후속 파일 명령(열기/삭제/복사)은 모델과 무관하게 즉시 처리
        file_command_result = resolve_file_selection_command(last_user_message)
        if file_command_result:
            if file_command_result.startswith("__DELETE_CONFIRM__"):
                self.file_action.emit("delete", file_command_result[len("__DELETE_CONFIRM__"):])
            elif file_command_result.startswith("__COPY_TO_DESKTOP__"):
                self.file_action.emit("copy", file_command_result[len("__COPY_TO_DESKTOP__"):])
            else:
                self.finished.emit(file_command_result)
            return

        # Gemini 모드에서는 Tool Calling + 멀티모달 하이브리드 에이전트 루프로 처리
        if self.provider == "gemini":
            self.regex_mode = (request_type == "regex")
            if self._run_gemini_agent_loop(last_user_message, now_str):
                return

        # Ollama 모드에서는 주식/PC 직접 경로가 아닌 경우 Native Tool Calling 루프 우선 시도
        direct_fast_route = (
            not self.attached_images
            and (
                is_stock_price_query(last_user_message)
                or is_stock_analysis_query(last_user_message)
                or request_type == "pc"
            )
        )
        if self.provider == "ollama" and not direct_fast_route and self._supports_ollama_tools():
            self.regex_mode = (request_type == "regex")
            if self._run_ollama_agent_loop(last_user_message, now_str):
                return

        # 검색이 필요한 요청일 때만 검색어를 정제해 불필요한 LLM 호출 방지
        needs_query_refine = (
            request_type == "web"
            or should_use_web_search(last_user_message)
            or is_stock_analysis_query(last_user_message)
            or is_stock_price_query(last_user_message)
        )
        refined_query = self._refine_search_query(last_user_message) if needs_query_refine else last_user_message
        is_forecast_weather = self._is_forecast_weather_query(last_user_message) and self._is_weather_query(refined_query)
        if is_forecast_weather and not self._is_forecast_weather_query(refined_query):
            refined_query = f"{refined_query} 내일".strip()
        location_hint = self._extract_weather_location_hint(last_user_message)
        if location_hint and self._is_weather_query(last_user_message):
            hint_tokens = [t for t in location_hint.split() if t]
            has_all_hint_tokens = all(t in refined_query for t in hint_tokens) if hint_tokens else False
            if (location_hint not in refined_query) and (not has_all_hint_tokens):
                refined_query = f"{location_hint} {refined_query}".strip()
        refined_query = self._normalize_weather_query(refined_query)

        document_context = None
        search_result = None
        rag_missing_note = False

        # 주가 조회 요청은 yfinance 값으로 직접 응답 (미인식 시 웹 검색 폴백)
        if is_stock_price_query(refined_query) and not is_stock_analysis_query(refined_query):
            self.search_status.emit("📈 주가 데이터를 조회하는 중입니다...")
            quote_text, quote_error = run_stock_quote(refined_query)
            if quote_text:
                self.finished.emit(quote_text)
                return
            if quote_error and self._is_stock_dependency_error(quote_error):
                self.finished.emit(quote_error)
                return
            if quote_error:
                self.search_status.emit("🌐 주가 웹 검색으로 전환합니다...")
                handled, search_result = self._run_web_search_with_direct_answer(refined_query, last_user_message)
                if handled:
                    return

        # ★ 기술적 분석 요청은 request_type에 무관하게 최우선으로 처리
        if not search_result and is_stock_analysis_query(refined_query):
            handled, search_result, request_type = self._handle_stock_or_web_fallback(
                refined_query, last_user_message, request_type, warn_on_stock_fallback=False
            )
            if handled:
                return

        if not search_result and request_type == "pc":
            self.search_status.emit("🔎 PC 파일을 검색하는 중입니다...")
            noise_pattern = r"(\s*내\s*pc\s*에서|\s*제\s*pc\s*에서|\s*내\s*컴퓨터\s*에서|\s*제\s*컴퓨터\s*에서|\s*내\s*pc|\s*제\s*pc|\s*내\s*컴퓨터|\s*제\s*컴퓨터|찾아줘|검색해줘|어디\s*있어|있나|있어|파일|문서)"
            keyword = re.sub(noise_pattern, "", last_user_message, flags=re.IGNORECASE).strip()
            keyword = re.sub(r"\s+", " ", keyword).strip()
            if not keyword:
                self.pc_failed.emit("검색어를 인식하지 못했습니다.")
                return
            if not is_everything_available():
                self.pc_failed.emit("아직 Everything 인덱싱 중입니다. 잠시 후 다시 시도해 주세요.")
                return
            items = search_local_files(keyword)
            if items == "__TIMEOUT__":
                self.pc_failed.emit("Everything 응답 시간이 초과되었습니다. 잠시 후 다시 시도해 주세요.")
                return
            if items is None:
                self.pc_failed.emit("로컬 파일 검색 서비스에 연결하지 못했습니다.")
                return
            if not items:
                self.pc_failed.emit(f"'{keyword}' 검색 결과가 없습니다.")
                return
            self.pc_result.emit(items)
            return

        if not search_result and request_type == "rag":
            self.search_status.emit("📚 내부 문서를 검색하는 중입니다...")
            document_context = search_documents(last_user_message, top_k=3)
            if not document_context:
                explicit_internal = any(
                    k in last_user_message for k in ["사내", "회사 규정", "인사 규정", "내부 문서"]
                )
                if explicit_internal:
                    self.finished.emit(
                        "현재 내부 문서 기준으로는 질문과 정확히 맞는 내용을 찾지 못했습니다. "
                        "관련 규정이 있다면 documents 폴더에 문서가 들어 있는지 확인해 주세요."
                    )
                    return
                rag_missing_note = True
        elif not search_result and request_type == "web":
            # ★ 기술적 분석 요청이면 yfinance 분석을 먼저 시도
            if is_stock_analysis_query(refined_query):
                handled, search_result, request_type = self._handle_stock_or_web_fallback(
                    refined_query, last_user_message, request_type, warn_on_stock_fallback=True
                )
                if handled:
                    return
            else:
                self.search_status.emit("🌐 웹 검색을 진행하는 중입니다...")
                handled, search_result = self._run_web_search_with_direct_answer(refined_query, last_user_message)
                if handled:
                    return
        elif not search_result and request_type == "error":
            self.search_status.emit("🧯 오류 내용을 분석하는 중입니다...")
        elif not search_result and request_type == "sql":
            self.search_status.emit("🗄 SQL 답변을 준비하는 중입니다...")
        elif not search_result and request_type == "regex":
            self.search_status.emit("🧩 정규식을 생성하는 중입니다...")
            self.regex_mode = True
        elif not search_result and request_type == "dev":
            self.search_status.emit("💻 코드 답변을 준비하는 중입니다...")
        elif not search_result and request_type == "folder":
            path_match = re.search(r"[A-Za-z]:\\[^\s]+|/[^\s]+", last_user_message)
            self.search_status.emit("🗂 프로젝트 폴더를 분석하는 중입니다...")
            if path_match:
                search_result = summarize_project_folder(path_match.group(0))
        elif not search_result and should_use_web_search(refined_query):
            # ★ 기술적 분석 요청이면 yfinance 분석을 먼저 시도
            if is_stock_analysis_query(refined_query):
                handled, search_result, request_type = self._handle_stock_or_web_fallback(
                    refined_query, last_user_message, request_type, warn_on_stock_fallback=True
                )
                if handled:
                    return
            else:
                self.search_status.emit("🌐 웹 검색을 진행하는 중입니다...")
                handled, search_result = self._run_web_search_with_direct_answer(refined_query, last_user_message)
                if handled:
                    return
        elif not search_result and "일정" in last_user_message and any(k in last_user_message for k in ["알려", "확인", "목록", "뭐", "있어"]):
            items = list_schedules(include_past=False)
            if items:
                lines = [f"- {it['due_at']} | {it['title']}" + (f" ({it['memo']})" if it.get("memo") else "") for it in items]
                search_result = "[등록된 일정 목록]\n" + "\n".join(lines)
            else:
                search_result = "[등록된 일정 목록]\n현재 예정된 일정이 없습니다."

        if self._cancelled:
            return

        messages = self._build_messages(
            last_user_message,
            now_str,
            request_type,
            document_context,
            search_result,
            rag_missing_note=rag_missing_note,
        )
        full_response = ""

        if self.provider == "ollama":
            payload = self._build_ollama_payload(messages, stream=True)
            try:
                response = self._post_ollama_chat(payload, timeout=120, stream=True)
                for line in response.iter_lines():
                    if self._cancelled:
                        return
                    if not line:
                        continue
                    chunk = json.loads(line)
                    token = chunk.get("message", {}).get("content", "")
                    full_response += token
                    self.streaming.emit(token)
                    if chunk.get("done"):
                        break
            except Exception as error:
                if not self._cancelled:
                    self.finished.emit(f"Jarvis 오류: Ollama 연결에 실패했습니다.\n\n{error}")
                return

        if self._cancelled:
            return

        if full_response.strip():
            final_text = full_response.strip()
            # 날씨 응답은 지역/시점 누락이 잦아, 사용자 질문 기반으로 접두사를 보강합니다.
            if self._is_weather_query(last_user_message):
                location_hint = self._extract_weather_location_hint(last_user_message) or "해당 지역"
                when = "내일" if self._is_forecast_weather_query(last_user_message) else "현재"
                # 모델이 질문 지역과 다른 지역을 단정해서 말하는 경우를 차단합니다.
                # (예: '세종' 질문인데 '서울 날씨는...' 같은 답변)
                if location_hint != "해당 지역":
                    known_locations = [
                        "서울", "세종", "대전", "대구", "부산", "인천", "광주", "울산",
                        "경기", "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주",
                    ]
                    mentioned = [loc for loc in known_locations if loc in final_text]
                    # 답변에 다른 지역이 명시되고, 질문 지역이 포함되지 않으면 오답으로 간주
                    if mentioned and (location_hint not in final_text):
                        if any(loc != location_hint for loc in mentioned):
                            final_text = f"{when} {location_hint} 날씨는 검색 결과에서 확인하지 못했습니다."
                            self.finished.emit(final_text)
                            return
                # 예보(내일) 요청인데 본문이 '현재' 데이터만 포함하면 모순이 발생합니다.
                # 이 경우 예보 정보를 확인하지 못한 것으로 처리합니다.
                if when == "내일":
                    # '내일' 단어만으로는 예보 근거가 되지 않습니다(접두사/되풀이로 쉽게 포함됨).
                    # 예보임을 나타내는 구체 표식이 있어야만 예보 응답으로 인정합니다.
                    # '%'는 습도에도 포함되어 예보로 오인되기 쉬워 제외합니다.
                    forecast_markers = ["오전", "오후", "시간별", "최저", "최고", "강수", "mm", "확률"]
                    current_markers = ["현재", "현재 기온", "현재온도"]
                    has_forecast_marker = any(m in final_text for m in forecast_markers)
                    has_current_marker = any(m in final_text for m in current_markers)
                    if has_current_marker and not has_forecast_marker:
                        final_text = f"내일 {location_hint} 날씨는 검색 결과에서 예보 정보를 확인하지 못했습니다."
                        self.finished.emit(final_text)
                        return
                needs_location = location_hint not in final_text
                needs_when = when not in final_text
                if needs_location or needs_when:
                    prefix = f"{when} {location_hint} 날씨: "
                    final_text = prefix + final_text.lstrip()

                # 사용자가 데이터 검증을 할 수 있도록 스크래핑 URL을 함께 노출합니다.
                source_url = self._extract_search_source_url(search_result)
                if source_url and "출처:" not in final_text:
                    final_text += f"\n\n출처: {source_url}"
            self.finished.emit(final_text)
        else:
            self.finished.emit("응답을 생성하지 못했습니다. 다시 한 번 요청해 주세요.")

    def _describe_gemini_error(self, error: Exception) -> str:
        """Gemini API 예외 메시지를 사용자 친화적 설명으로 변환합니다."""
        error_str = str(error)
        if "429" in error_str or "Too Many Requests" in error_str:
            return "호출 한도 초과(429)"
        if "503" in error_str or "Service Unavailable" in error_str:
            return "서버 점검/응답 없음(503)"
        if "400" in error_str:
            return "잘못된 요청(400)"
        if "401" in error_str or "403" in error_str:
            return "인증 실패/권한 없음(401/403)"
        if "timeout" in error_str.lower():
            return "응답 시간 초과(Timeout)"
        return f"오류 발생({error_str[:40]})"

    def _execute_gemini_tool(self, name: str, args: dict) -> str:
        """Gemini Function Calling 요청 도구를 실행하고 문자열 결과를 반환합니다."""
        args = args or {}
        if name == "get_stock_quote":
            query = str(args.get("query", "")).strip()
            self.search_status.emit(f"📈 '{query}' 주가를 조회하는 중입니다...")
            quote_text, quote_error = run_stock_quote(query)
            if quote_text:
                return quote_text
            if quote_error and self._is_stock_dependency_error(quote_error):
                return f"ERROR: {quote_error}"
            web_res = web_search_with_status(f"{query} 주가")
            return web_res.get("content") or f"NOT_FOUND: {quote_error or '주가 데이터를 찾지 못했습니다.'}"

        if name == "get_stock_technical_analysis":
            query = str(args.get("query", "")).strip()
            self.search_status.emit(f"📈 '{query}' 기술적 지표를 분석하는 중입니다...")
            analysis_text, analysis_error = run_technical_analysis(query)
            if analysis_text:
                return analysis_text
            if analysis_error and self._is_stock_dependency_error(analysis_error):
                return f"ERROR: {analysis_error}"
            web_res = web_search_with_status(f"{query} 주가")
            return web_res.get("content") or f"NOT_FOUND: {analysis_error or '종목 기술적 데이터를 찾지 못했습니다.'}"

        if name == "get_weather":
            location = str(args.get("location", "서울")).strip() or "서울"
            is_forecast = bool(args.get("is_forecast", False))
            weather_query = f"{location} {'내일 ' if is_forecast else ''}날씨".strip()
            self.search_status.emit(f"🌤 '{location}' 날씨를 확인하는 중입니다...")
            res = web_search_with_status(weather_query)
            return res.get("content") or f"NOT_FOUND: '{location}' 날씨 정보를 찾지 못했습니다."

        if name == "search_web":
            query = str(args.get("query", "")).strip()
            self.search_status.emit(f"🌐 '{query}' 웹 검색 중입니다...")
            res = web_search_with_status(query)
            if res.get("content"):
                return self._truncate_text(res["content"], MAX_SEARCH_RESULT_CHARS)
            errors = res.get("errors") or ["검색 결과 없음"]
            return "NOT_FOUND: " + " | ".join(errors)

        if name == "search_company_docs":
            query = str(args.get("query", "")).strip()
            self.search_status.emit(f"📚 사내 문서에서 '{query}' 검색 중입니다...")
            doc_ctx = search_documents(query, top_k=4)
            if doc_ctx:
                return self._truncate_text(doc_ctx, MAX_RAG_CONTEXT_CHARS)
            return "NOT_FOUND: 사내 문서 DB(documents)에서 일치하는 내용을 찾지 못했습니다."

        if name == "search_pc_files":
            keyword = str(args.get("keyword", "")).strip()
            self.search_status.emit(f"🔎 PC에서 '{keyword}' 파일을 검색하는 중입니다...")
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
            self._collected_pc_items = items
            lines = [f"{idx}. {name_part} | {full_path}" for idx, (_icon, name_part, _folder, full_path) in enumerate(items[:12], start=1)]
            return f"FOUND {len(items)} files:\n" + "\n".join(lines)

        if name == "read_local_file":
            file_path = str(args.get("file_path", "")).strip()
            self.search_status.emit("📄 파일 내용을 읽는 중입니다...")
            content, err = read_local_file_text(file_path, max_chars=5000)
            if err:
                return f"ERROR: {err}"
            return content if content else "(파일 내용이 비어 있습니다)"

        if name == "add_schedule":
            title = str(args.get("title", "")).strip()
            due_at = str(args.get("due_at", "")).strip()
            memo = str(args.get("memo", "")).strip()
            self.search_status.emit(f"📅 '{title}' 일정을 등록하는 중입니다...")
            item, err = add_schedule(title, due_at, memo)
            if err:
                return f"ERROR: {err}"
            return f"SCHEDULE_ADDED: id={item['id']}, title={item['title']}, due_at={item['due_at']}, memo={item['memo']}"

        if name == "list_schedules":
            include_past = bool(args.get("include_past", False))
            self.search_status.emit("📅 등록된 일정을 확인하는 중입니다...")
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

        if name == "delete_schedule":
            keyword = str(args.get("keyword", "")).strip()
            self.search_status.emit(f"📅 '{keyword}' 일정을 삭제하는 중입니다...")
            removed, err = delete_schedule(keyword)
            if err:
                return f"ERROR: {err}"
            return f"SCHEDULE_DELETED: id={removed['id']}, title={removed['title']}, due_at={removed['due_at']}"

        if name == "analyze_project_folder":
            folder_path = str(args.get("folder_path", "")).strip()
            self.search_status.emit("🗂 프로젝트 폴더 구조를 분석하는 중입니다...")
            summary = summarize_project_folder(folder_path)
            if not summary:
                return f"ERROR: 유효한 폴더 경로가 아닙니다 ({folder_path})."
            return self._truncate_text(summary, MAX_SEARCH_RESULT_CHARS)

        if name == "remember_fact":
            fact = str(args.get("fact", "")).strip()
            category = str(args.get("category", "general")).strip() or "general"
            self.search_status.emit("🧠 장기 기억에 저장하는 중입니다...")
            try:
                item = remember_fact(fact, category=category)
                return f"MEMORY_SAVED: id={item['id']}, category={item['category']}, fact={item['fact']}"
            except Exception as exc:
                return f"ERROR: {exc}"

        if name == "list_memories":
            category = str(args.get("category", "")).strip()
            self.search_status.emit("🧠 장기 기억을 조회하는 중입니다...")
            items = list_memories(category=category)
            if not items:
                return "EMPTY: 저장된 장기 기억이 없습니다."
            lines = [f"- id={it['id']} | ({it['category']}) {it['fact']}" for it in items]
            return "MEMORIES:\n" + "\n".join(lines)

        if name == "forget_fact":
            keyword_or_id = str(args.get("keyword_or_id", "")).strip()
            self.search_status.emit("🧠 장기 기억을 정리하는 중입니다...")
            removed = forget_fact(keyword_or_id)
            return f"MEMORY_DELETED: count={removed}"

        if name == "save_text_to_file":
            filename = str(args.get("filename", "")).strip()
            content = str(args.get("content", ""))
            location = str(args.get("location", "desktop")).strip() or "desktop"
            self.search_status.emit(f"💾 '{filename or 'jarvis_note.txt'}' 파일로 저장하는 중입니다...")
            try:
                saved_path = save_text_to_user_file(filename, content, location=location)
                return f"FILE_SAVED: {saved_path}"
            except Exception as exc:
                return f"ERROR: {exc}"

        if name == "read_clipboard":
            self.search_status.emit("📋 클립보드 내용을 읽는 중입니다...")
            if not self.clipboard_text.strip():
                return "EMPTY: 현재 클립보드에 텍스트가 비어 있습니다."
            return self._truncate_text(self.clipboard_text, MAX_SEARCH_RESULT_CHARS)

        if name == "open_url_or_app":
            target = str(args.get("target", "")).strip()
            self.search_status.emit(f"🚀 '{target}' 실행 중입니다...")
            try:
                return open_url_or_safe_app(target)
            except Exception as exc:
                return f"ERROR: {exc}"

        return f"ERROR: 알 수 없는 도구입니다 ({name})."

    def _run_gemini_agent_loop(self, last_user_message: str, now_str: str) -> bool:
        """Gemini Native Function Calling 에이전트 루프를 실행합니다.

        성공 시 시그널로 응답을 마치고 True를 반환합니다.
        API 장애로 Ollama 폴백이 필요하면 False를 반환합니다.
        """
        api_key = get_gemini_api_key()
        if not api_key:
            self.finished.emit("Jarvis 오류: Gemini API 키가 설정되지 않았습니다. .env 파일을 확인해 주세요.")
            return True

        gemini_contents = []
        for msg in self._get_recent_history_messages():
            gemini_role = "user" if msg["role"] == "user" else "model"
            gemini_contents.append({"role": gemini_role, "parts": [{"text": msg["content"]}]})

        prompt_text = last_user_message.strip() if last_user_message else "첨부된 이미지를 분석해 주세요."
        user_parts = [{"text": f"[현재 시각: {now_str}]\n{prompt_text}"}]
        for img in self.attached_images:
            user_parts.append({"inlineData": {"mimeType": img["mime_type"], "data": img["data"]}})

        gemini_contents.append({
            "role": "user",
            "parts": user_parts,
        })

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model_name}:generateContent?key={api_key}"
        effective_prompt = self._effective_system_prompt()

        try:
            for step in range(MAX_TOOL_STEPS + 1):
                if self._cancelled:
                    return True
                payload = {
                    "contents": gemini_contents,
                    "systemInstruction": {"parts": [{"text": effective_prompt}]},
                    "generationConfig": {"temperature": 0.4},
                }
                if step < MAX_TOOL_STEPS:
                    payload["tools"] = [{"functionDeclarations": GEMINI_TOOL_DECLARATIONS}]

                response = requests.post(url, json=payload, timeout=120)
                if self._cancelled:
                    return True
                response.raise_for_status()
                body = response.json()
                candidates = body.get("candidates") or []
                if not candidates:
                    break

                content_obj = candidates[0].get("content") or {}
                parts = content_obj.get("parts") or []
                function_calls = [p["functionCall"] for p in parts if "functionCall" in p]

                if function_calls and step < MAX_TOOL_STEPS:
                    gemini_contents.append(content_obj)
                    response_parts = []
                    for fc in function_calls:
                        if self._cancelled:
                            return True
                        tool_name = fc.get("name", "")
                        tool_args = fc.get("args") or {}
                        tool_result = self._execute_gemini_tool(tool_name, tool_args)
                        response_parts.append({
                            "functionResponse": {
                                "name": tool_name,
                                "response": {"result": tool_result},
                            }
                        })
                    gemini_contents.append({"role": "user", "parts": response_parts})
                    continue

                text_parts = [p.get("text", "") for p in parts if not p.get("thought") and p.get("text")]
                final_text = "".join(text_parts).strip()

                if self._cancelled:
                    return True

                if self._collected_pc_items:
                    self.pc_result.emit(self._collected_pc_items)

                self.finished.emit(final_text or "응답을 생성하지 못했습니다. 다시 한 번 요청해 주세요.")
                return True

            if not self._cancelled:
                self.finished.emit("응답을 생성하지 못했습니다. 다시 한 번 요청해 주세요.")
            return True

        except Exception as error:
            if self._cancelled:
                return True
            from core.settings import get_ollama_model_name

            error_desc = self._describe_gemini_error(error)
            self.streaming.emit(f"\n\n⚠️ Gemini API {error_desc} - 로컬 모델(Ollama)로 자동 전환합니다...\n\n")
            self.provider = "ollama"
            self.model_name = get_ollama_model_name()
            self._collected_pc_items = []
            return False

    def _run_ollama_agent_loop(self, last_user_message: str, now_str: str) -> bool:
        """Run Ollama Native Tool Calling loop for supported local models, returning False to fallback on 400."""
        prompt_text = last_user_message.strip() if last_user_message else "첨부된 이미지를 분석해 주세요."
        ollama_messages = [{"role": "system", "content": self._effective_system_prompt()}]
        ollama_messages.extend(self._get_recent_history_messages())
        user_msg = {"role": "user", "content": f"[현재 시각: {now_str}]\n{prompt_text}"}
        if self.attached_images:
            user_msg["images"] = [img["data"] for img in self.attached_images]
        ollama_messages.append(user_msg)

        for step in range(MAX_TOOL_STEPS + 1):
            if self._cancelled:
                return True
            payload = self._build_ollama_payload(ollama_messages, stream=False)
            if step < MAX_TOOL_STEPS:
                payload["tools"] = OLLAMA_TOOL_DECLARATIONS

            try:
                response = requests.post(
                    "http://localhost:11434/api/chat",
                    json=payload,
                    timeout=120,
                    stream=False,
                )
                if response.status_code == 400 and "think" in payload:
                    payload_no_think = {k: v for k, v in payload.items() if k != "think"}
                    response = requests.post(
                        "http://localhost:11434/api/chat",
                        json=payload_no_think,
                        timeout=120,
                        stream=False,
                    )
                if response.status_code == 400:
                    return False
                response.raise_for_status()
                body = response.json()
            except Exception:
                return False

            if self._cancelled:
                return True

            msg = body.get("message") or {}
            tool_calls = msg.get("tool_calls") or []
            if tool_calls and step < MAX_TOOL_STEPS:
                ollama_messages.append(msg)
                for tc in tool_calls:
                    if self._cancelled:
                        return True
                    fn = tc.get("function") or {}
                    tool_name = fn.get("name", "")
                    raw_args = fn.get("arguments") or {}
                    if isinstance(raw_args, str):
                        try:
                            tool_args = json.loads(raw_args)
                        except json.JSONDecodeError:
                            tool_args = {}
                    else:
                        tool_args = raw_args
                    tool_result = self._execute_gemini_tool(tool_name, tool_args)
                    ollama_messages.append({
                        "role": "tool",
                        "content": tool_result,
                        "tool_name": tool_name,
                    })
                continue

            final_text = (msg.get("content") or "").strip()
            if self._collected_pc_items:
                self.pc_result.emit(self._collected_pc_items)
            if final_text:
                self.finished.emit(final_text)
                return True
            return False

        return False

    def _build_ollama_payload(self, messages, stream=True, think=None):
        """Ollama /api/chat 요청 payload를 생성합니다."""
        think_enabled = get_ollama_think_enabled() if think is None else think
        return {
            "model": self.model_name,
            "messages": messages,
            "stream": stream,
            "think": think_enabled,
            "options": {
                "num_ctx": get_ollama_num_ctx(),
                "num_predict": get_ollama_num_predict(),
            },
        }

    def _post_ollama_chat(self, payload, timeout=120, stream=True):
        """Ollama /api/chat을 호출하고, think 파라미터 미지원 시 자동으로 제거해 재시도합니다."""
        url = "http://localhost:11434/api/chat"
        response = requests.post(url, json=payload, timeout=timeout, stream=stream)
        if response.status_code == 400 and "think" in payload:
            fallback_payload = {k: v for k, v in payload.items() if k != "think"}
            response = requests.post(url, json=fallback_payload, timeout=timeout, stream=stream)
        response.raise_for_status()
        return response

    def _run_web_search_with_direct_answer(self, refined_query, last_user_message):
        """웹 검색을 수행하고, 날씨/예보 직접 응답이 가능하면 즉시 완료합니다."""
        search_result = self._run_web_search(refined_query)
        if search_result is None:
            return True, None
        direct_forecast_answer = self._build_direct_forecast_answer(last_user_message, search_result)
        if direct_forecast_answer:
            self.finished.emit(direct_forecast_answer)
            return True, None
        direct_weather_answer = self._build_direct_weather_answer(last_user_message, search_result)
        if direct_weather_answer:
            self.finished.emit(direct_weather_answer)
            return True, None
        return False, search_result

    def _handle_stock_or_web_fallback(self, refined_query, last_user_message, request_type, warn_on_stock_fallback=False):
        """주식 기술적 분석을 시도하고, 실패 시 웹 검색으로 안전하게 폴백합니다."""
        self.search_status.emit("📈 주식 기술적 분석 데이터를 수집하는 중입니다...")
        analysis_text, analysis_error = run_technical_analysis(refined_query)
        if analysis_text:
            return False, analysis_text, "stock_analysis"
        if analysis_error:
            if self._is_stock_dependency_error(analysis_error):
                self.finished.emit(analysis_error)
                return True, None, request_type
            if warn_on_stock_fallback:
                self.search_status.emit(f"⚠️ 기술적 분석 실패 ({analysis_error}) — 웹 검색으로 전환합니다...")
            handled, search_result = self._run_web_search_with_direct_answer(refined_query, last_user_message)
            return handled, search_result, request_type
        return False, None, request_type

    def _is_stock_dependency_error(self, error_message: str) -> bool:
        """yfinance 의존성 관련 오류 여부를 판단합니다."""
        lowered = (error_message or "").lower()
        return "yfinance" in lowered

    def _is_weather_query(self, query):
        """날씨 질문 여부를 간단히 판단합니다."""
        return any(keyword in query for keyword in ["날씨", "기온", "온도"])

    def _extract_weather_location_hint(self, text: str) -> str | None:
        """사용자 문장에서 날씨 지역 힌트를 간단히 추출합니다."""
        if not text:
            return None
        match = re.search(
            r"(?:내일|모레|오늘|지금|현재)?\s*([가-힣]{1,10}(?:\s+[가-힣]{1,10})?)\s*(?:날씨|기온|온도)",
            text,
        )
        if not match:
            return None
        hint = re.sub(r"\s+", " ", (match.group(1) or "").strip())
        return hint or None

    def _normalize_weather_query(self, query: str) -> str:
        """날씨 검색어에서 지역/키워드 중복을 줄입니다."""
        q = re.sub(r"\s+", " ", (query or "").strip())
        if not q:
            return q

        tokens = [t for t in q.split(" ") if t]
        # '세종특별자치시'처럼 상위 행정명이 있으면, 뒤쪽에 같은 도시의 축약형('세종')이 중복 등장하는 경우를 제거합니다.
        # (예: "세종특별자치시 고운동 세종 고운동 날씨" -> "세종특별자치시 고운동 날씨")
        full_admin_suffixes = ["특별자치시", "특별시", "광역시", "도", "시", "군"]
        full_admin_tokens = [t for t in tokens if any(t.endswith(s) for s in full_admin_suffixes)]
        short_forms = set()
        for t in full_admin_tokens:
            short = t
            for s in ["특별자치시", "특별시", "광역시"]:
                short = short.replace(s, "")
            short = short.strip()
            if short and short != t:
                short_forms.add(short)
        if short_forms:
            filtered = []
            for t in tokens:
                if t in short_forms and any(full in tokens for full in full_admin_tokens):
                    # 축약형은 제거 (full 행정명이 이미 존재)
                    continue
                filtered.append(t)
            tokens = filtered

        # 연속 중복 토큰 제거
        deduped: list[str] = []
        for t in tokens:
            if not deduped or deduped[-1] != t:
                deduped.append(t)

        # 위치 토큰은 전체 중복도 제거 (단, 시간/의도 토큰은 유지)
        keep_multi = {"내일", "모레", "오늘", "현재", "지금", "예보", "시간별", "주간", "주말", "날씨", "기온", "온도"}
        seen = set()
        final_tokens: list[str] = []
        for t in deduped:
            if t in keep_multi:
                final_tokens.append(t)
                continue
            if t in seen:
                continue
            seen.add(t)
            final_tokens.append(t)
        deduped = final_tokens

        # '날씨'는 1회만 남김
        if "날씨" in deduped:
            first = deduped.index("날씨")
            deduped = [t for i, t in enumerate(deduped) if t != "날씨" or i == first]

        return " ".join(deduped).strip()

    def _is_forecast_weather_query(self, query: str) -> bool:
        """'내일/예보'처럼 미래 날씨 요청인지 판단합니다."""
        normalized = (query or "").replace(" ", "")
        return any(k in normalized for k in ["내일", "모레", "주간", "이번주", "다음주", "주말", "예보", "시간별", "내일날씨"])

    def _extract_search_source_url(self, search_result: str | None) -> str | None:
        """검색 결과 텍스트에서 스크래핑 URL을 추출합니다."""
        if not search_result:
            return None
        match = re.search(r"^url=(\S+)\s*$", search_result, re.MULTILINE)
        return match.group(1).strip() if match else None

    def _build_direct_weather_answer(self, query, search_result):
        """네이버 현재 날씨 결과는 LLM을 거치지 않고 바로 답변합니다."""
        if not self._is_weather_query(query):
            return None
        # 예보(내일/주간 등)는 '현재' 템플릿으로 직답하면 틀리기 쉬우므로 LLM/검색 결과로 처리합니다.
        if self._is_forecast_weather_query(query):
            return None
        if not search_result or not search_result.startswith("[NAVER_WEATHER]"):
            return None

        data = {}
        source_url = None
        for line in search_result.splitlines():
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            if key == "url":
                source_url = value.strip()
                continue
            data[key.strip()] = value.strip()

        current_temp = data.get("temp")
        weather = data.get("weather")
        feels_like = data.get("feels_like")
        humidity = data.get("humidity")
        summary = data.get("summary")
        location = data.get("basis") or data.get("location") or "해당 지역"
        wind = data.get("wind")

        if not current_temp:
            return None

        parts = []
        headline = f"현재 {location} 날씨는"
        if weather:
            headline += f" {weather}, {current_temp}입니다."
        else:
            headline += f" {current_temp}입니다."
        parts.append(headline)

        details = []
        if feels_like:
            details.append(f"체감 {feels_like}")
        if humidity:
            details.append(f"습도 {humidity}")
        if wind:
            details.append(f"바람 {wind}")
        if details:
            parts.append(", ".join(details) + "입니다.")

        extras = []
        if data.get("dust"):
            extras.append(f"미세먼지 {data['dust']}")
        if data.get("ultrafine_dust"):
            extras.append(f"초미세먼지 {data['ultrafine_dust']}")
        if data.get("uv"):
            extras.append(f"자외선 {data['uv']}")
        if extras:
            parts.append(", ".join(extras) + "입니다.")
        elif summary:
            parts.append(summary + ".")

        answer = " ".join(parts)
        if source_url:
            answer += f"\n\n출처: {source_url}"
        return answer

    def _build_direct_forecast_answer(self, user_query: str, search_result: str | None) -> str | None:
        """예보(내일) 결과는 구조화된 검색 결과면 직답합니다."""
        if not self._is_weather_query(user_query):
            return None
        if not self._is_forecast_weather_query(user_query):
            return None
        if not search_result or not search_result.startswith("[OPEN_METEO_FORECAST]"):
            return None

        data: dict[str, str] = {}
        for line in search_result.splitlines():
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            data[k.strip()] = v.strip()

        def _korean_only(text: str) -> str:
            # 한글/공백만 남기고 나머지 제거 (한자/영문/괄호 등 제거 목적)
            cleaned = re.sub(r"[^가-힣\s]", " ", text or "")
            cleaned = re.sub(r"\s+", " ", cleaned).strip()
            return cleaned

        # 지명은 사용자 질문 기반 한글 힌트를 우선 사용 (Open-Meteo 지명에는 한자/영문이 섞일 수 있음)
        location_hint = self._extract_weather_location_hint(user_query)
        location = _korean_only(location_hint) if location_hint else _korean_only(data.get("location") or "")
        location = location or "해당 지역"
        date = data.get("date")
        summary = data.get("summary")
        tmin = data.get("tmin_c")
        tmax = data.get("tmax_c")
        pop = data.get("precip_prob_max")
        url = data.get("url")

        parts = [f"내일 {location} 날씨"]
        if date:
            parts[0] += f"({date})는"
        else:
            parts[0] += "는"

        details = []
        if summary:
            details.append(summary)
        if tmin and tmax:
            details.append(f"최저 {tmin}°C / 최고 {tmax}°C")
        elif tmax:
            details.append(f"최고 {tmax}°C")
        elif tmin:
            details.append(f"최저 {tmin}°C")
        if pop:
            details.append(f"강수확률 최대 {pop}%")
        if details:
            parts.append(", ".join(details) + "입니다.")
        else:
            parts.append("예보 정보를 확인하지 못했습니다.")

        answer = " ".join(parts)
        if url:
            answer += f"\n\n출처: {url}"
        return answer

    def _run_web_search(self, query):
        """웹 검색을 수행하고 실패 시 사용자에게 원인을 안내합니다."""
        search_status = web_search_with_status(query)
        if search_status.get("content"):
            return search_status["content"]

        errors = search_status.get("errors", [])
        details = "\n".join(f"- {error}" for error in errors) if errors else "- 원인을 확인하지 못했습니다."
        self.finished.emit(
            "웹 검색 결과를 가져오지 못했습니다.\n\n"
            "확인된 원인:\n"
            f"{details}"
        )
        return None

    def _truncate_text(self, text, limit):
        """너무 긴 문맥은 앞부분만 남기고 잘라냅니다."""
        normalized = text.strip()
        if len(normalized) <= limit:
            return normalized
        return normalized[:limit].rstrip() + "\n...(중략)"

    def _get_recent_history_messages(self):
        """현재 마지막 사용자 메시지를 제외한 최근 대화 이력을 반환합니다."""
        if len(self.history) <= 1:
            return []
        prior_messages = self.history[:-1][-MAX_HISTORY_MESSAGES:]
        formatted = []
        for msg in prior_messages:
            role = "user" if msg["role"] == "user" else "assistant"
            text = (msg.get("text") or "").strip()
            if not text:
                continue
            if role == "assistant" and len(text) > MAX_PRIOR_ASSISTANT_CHARS:
                text = text[:MAX_PRIOR_ASSISTANT_CHARS].rstrip() + "\n...(이하 생략)"
            formatted.append({"role": role, "content": text})
        return formatted

    def _build_messages(self, last_user_message, now_str, request_type, document_context, search_result, rag_missing_note=False):
        """현재 요청 유형에 맞는 메시지 payload 를 구성합니다 (모든 유형에서 이전 대화 문맥 유지)."""
        messages = [{"role": "system", "content": self._effective_system_prompt()}]
        messages.extend(self._get_recent_history_messages())

        if document_context:
            compact_document_context = self._truncate_text(document_context, MAX_RAG_CONTEXT_CHARS)
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"[현재 시각: {now_str}]\n\n"
                        f"사용자 질문: {last_user_message}\n\n"
                        f"[내부 문서 검색 결과]\n"
                        "아래 내용만 근거로 답변해 주세요. 없는 내용은 추측해서 추가하지 말아 주세요. "
                        "사용자가 요청하지 않으면 파일명은 굳이 언급하지 말아 주세요.\n"
                        "문서 원본에 불특정 다수(예: '여러분')를 향한 인삿말이 있어도 그대로 복사하지 말고, 반드시 '마스터'라는 호칭만을 사용하여 충성스럽게 대답하세요.\n\n"
                        f"{compact_document_context}"
                    ),
                }
            )
            return messages

        if request_type == "error":
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "다음 오류 또는 예외를 분석해 주세요.\n\n"
                        f"[오류]\n{last_user_message}\n\n"
                        "아래 형식을 그대로 지켜 답변해 주세요.\n"
                        "## 원인\n(설명)\n\n"
                        "## 해결 방법\n(구체적인 조치)\n\n"
                        "## 수정 코드\n```java 또는 sql\n(수정 코드)\n```"
                    ),
                }
            )
            return messages

        if request_type == "sql":
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "Oracle SQL 전문가처럼 답변하고 Oracle 전용 문법을 우선 사용해 주세요.\n\n"
                        f"요청: {last_user_message}\n\n"
                        "- NVL, DECODE, TO_DATE, ROWNUM, CONNECT BY 같은 Oracle 함수를 우선 사용\n"
                        "- 코드는 ```sql 블록으로 작성\n"
                        "- 쿼리 아래에 핵심 설명 추가"
                    ),
                }
            )
            return messages

        if request_type == "regex":
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "Java 정규식 전문가처럼 답변해 주세요.\n\n"
                        f"요청: {last_user_message}\n\n"
                        "아래 형식을 그대로 지켜 답변해 주세요.\n"
                        "## 정규식 패턴\n```java\nPattern.compile(\"pattern\");\n```\n\n"
                        "## 패턴 설명\n(각 부분 설명)\n\n"
                        "## 사용 예시\n```java\n(예시 코드)\n```\n\n"
                        "## 테스트 케이스\n(매칭되는 값 / 매칭되지 않는 값)"
                    ),
                }
            )
            return messages

        if request_type == "dev":
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "Java, Spring Legacy, 전자정부 프레임워크 전문가처럼 답변해 주세요.\n\n"
                        f"요청: {last_user_message}\n\n"
                        "- 엔터프라이즈 Java 와 Spring Legacy 관점 우선\n"
                        "- 필요하면 MyBatis mapper 스타일 반영\n"
                        "- 코드는 fenced code block 으로 작성\n"
                        "- 코드 주석은 한국어로 작성"
                    ),
                }
            )
            return messages

        if request_type == "stock_analysis" and search_result:
            compact_search_result = self._truncate_text(search_result, MAX_SEARCH_RESULT_CHARS)
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"[현재 시각: {now_str}]\n\n"
                        f"마스터의 질문: {last_user_message}\n\n"
                        "[실시간 기술적 분석 데이터]\n"
                        f"{compact_search_result}\n\n"
                        "---\n"
                        "위 기술적 분석 데이터를 바탕으로 아래 형식에 맞춰 답변해 주세요.\n\n"
                        "⚠️ 필수 준수 사항 (어기면 틀린 답변입니다):\n"
                        "1. 답변 전체를 반드시 순수한 한국어로만 작성하세요. 한자·중국어·일본어 등 어떤 외국 문자도 절대 포함하지 마세요.\n"
                        "2. 출처(URL, 링크, '※ 출처:' 등)는 절대 작성하지 마세요. 데이터는 이미 신뢰할 수 있는 실시간 소스에서 직접 수집되었습니다.\n"
                        "3. 위 데이터에 없는 내용은 상상하거나 지어내지 마세요.\n\n"
                        "## 종합 현황\n"
                        "(종목명(티커), 현재가, 등락 방향 한 줄 요약)\n\n"
                        "## 지표별 해석\n"
                        "- RSI: (과매수/과매도/중립 여부와 의미)\n"
                        "- MACD: (골든크로스/데드크로스 여부와 모멘텀 방향)\n"
                        "- 볼린저밴드: (밴드 내 위치와 의미)\n"
                        "- 이동평균: (정배열/역배열 여부와 추세 방향)\n"
                        "- 거래량: (평균 대비 거래량 활성도)\n\n"
                        "## 종합 의견\n"
                        "(위 지표들을 종합한 단기 기술적 현황 해석. 투자 조언은 하지 마세요.)"
                    ),
                }
            )
            return messages

        if request_type == "folder" and search_result:
            compact_search_result = self._truncate_text(search_result, MAX_SEARCH_RESULT_CHARS)
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "다음 프로젝트 구조와 파일 조각을 분석해 주세요.\n\n"
                        f"{compact_search_result}\n\n"
                        f"분석 요청: {last_user_message}\n\n"
                        "아래 항목으로 정리해 주세요.\n"
                        "1. 프로젝트 개요\n"
                        "2. 기술 스택\n"
                        "3. 구조 요약\n"
                        "4. 위험 요소 또는 개선점"
                    ),
                }
            )
            return messages

        if search_result:
            compact_search_result = self._truncate_text(search_result, MAX_SEARCH_RESULT_CHARS)
            is_forecast_request = self._is_forecast_weather_query(last_user_message)
            forecast_rule = (
                "규칙 2-1. 사용자가 '내일/모레/예보/주간/시간별'을 물었으면 예보(미래) 정보만 답변하세요. "
                "검색 결과에 현재 날씨만 있고 예보 수치가 없으면 '검색 결과에서 내일(예보) 정보를 확인하지 못했습니다.'라고만 답하세요.\n"
                if is_forecast_request
                else ""
            )
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"[현재 시각: {now_str}]\n\n"
                        f"사용자 질문: {last_user_message}\n\n"
                        "[검색 결과]\n"
                        f"{compact_search_result}\n\n"
                        "---\n"
                        "위 검색 결과만 근거로 답변하세요. 검색 결과에 없는 내용은 추측해서 추가하지 마세요.\n\n"
                        "규칙 1. 사용자가 특정 지역을 말했으면 그 지역 정보만 답변하세요. 다른 지역 이야기는 섞지 마세요.\n"
                        "규칙 2. 사용자가 '지금', '현재', '오늘'을 물었으면 현재 시점 정보만 답변하세요. 내일, 모레, 주간 예보, 과거 날짜는 사용자가 직접 묻지 않은 한 절대 꺼내지 마세요.\n"
                        f"{forecast_rule}"
                        "규칙 3. 날씨 질문이면 검색 결과 안의 현재 날씨 카드 정보만 짧고 분명하게 전달하세요. 현재 기온, 체감, 날씨 상태처럼 지금 시점 정보가 있으면 그것만 우선 답하세요.\n"
                        "규칙 4. 검색 결과에 현재 정보가 없으면 지어내지 말고 '검색 결과에서 현재 정보를 확인하지 못했습니다.'라고만 답하세요. 7~10일 예보 같은 일반론은 말하지 마세요.\n"
                        "규칙 5. 출처 URL, 링크, '검색 결과를 반영했습니다' 같은 안내 문구는 절대 쓰지 마세요. 인사말도 빼고 바로 핵심만 답하세요.\n"
                    ),
                }
            )
            return messages

        extra_note = (
            "\n\n(참고: 사내 문서 DB에서 일치하는 문서를 찾지 못했으므로 일반 지식으로 안내하되, 회사 규정은 다를 수 있음을 짧게 덧붙여 주세요.)"
            if rag_missing_note
            else ""
        )
        prompt_text = last_user_message.strip() if last_user_message else "첨부된 이미지를 분석해 주세요."
        user_msg = {
            "role": "user",
            "content": f"[현재 시각: {now_str}]\n{prompt_text}{extra_note}\n\n(반드시 한국어로만 답변해 주세요)",
        }
        if self.attached_images:
            user_msg["images"] = [img["data"] for img in self.attached_images]
        messages.append(user_msg)
        return messages

    def _refine_search_query(self, query):
        """LLM을 사용하여 사용자 질문을 웹 검색(네이버)에 최적화된 키워드로 변환합니다."""
        if self.provider != "ollama":
            return query

        # 최근 대화 문맥 추출 (최근 3개 메시지 정도)
        history_context = []
        # 현재 history 에 마지막 사용자 메시지가 이미 포함되어 있을 수 있으므로 슬라이싱에 주의
        # 보통 self.history 에는 현재 요청을 포함한 전체 이력이 들어있음
        recent_history = self.history[-4:-1] if len(self.history) > 1 else []
        for msg in recent_history:
            role_map = {"user": "사용자", "assistant": "어시스턴트", "system": "시스템"}
            role = role_map.get(msg["role"], msg["role"])
            history_context.append(f"{role}: {msg['text']}")
        
        context_str = "\n".join(history_context) if history_context else "이전 대화 없음"
        
        prompt = (
            "당신은 검색어 최적화 전문가입니다. 사용자의 질문과 대화 문맥을 분석하여 실시간 정보를 찾기 위한 '네이버 검색 키워드' 딱 하나만 출력하세요.\n\n"
            "[이전 대화 문맥]\n"
            f"{context_str}\n\n"
            "[검색어 생성 규칙]\n"
            "1. 특히 날씨나 미세먼지 질문의 경우, 네이버 날씨 카드가 반드시 나타날 수 있도록 지역명과 '날씨' 키워드를 포함하세요.\n"
            "2. 동네 이름(동/읍/면)만 있으면 상위 지자체(시/군)를 포함하여 검색어를 만드세요. (예: '고운동 날씨' -> '세종 고운동 날씨')\n"
            "3. '조치원 말고 고운동' 처럼 비교나 정정 표현이 있으면 최종 목적지인 지역만 남기세요.\n"
            "4. 이전 대화에서 날씨를 묻고 있었다면, 이번 질문에 '날씨' 단어가 없어도 자동으로 '날씨' 키워드를 붙이세요.\n"
            "5. 사용자가 '내일/모레/주간/예보/시간별'을 요청했다면 해당 키워드를 반드시 검색어에 포함하세요. (예: '내일 고운동 날씨' -> '세종 고운동 내일 날씨')\n"
            "6. 주식 종목에 대해 '분석', '예측', '전망', 'rsi', 'macd' 등을 요청했다면 해당 키워드를 반드시 검색어에 포함하세요. (예: '삼성전자 주가 분석해줘' -> '삼성전자 주가 분석')\n"
            "7. 불필요한 수식어나 '알려줘', '어때?' 같은 문장은 모두 제외하고 검색어만 단답형으로 응답하세요.\n\n"
            f"사용자 질문: {query}\n"
            "검색어:"
        )
        payload = self._build_ollama_payload(
            [{"role": "user", "content": prompt}],
            stream=False,
            think=False,
        )
        try:
            response = self._post_ollama_chat(payload, timeout=(1.0, 6.0), stream=False)
            refined = response.json().get("message", {}).get("content", "").strip()
            # 따옴표나 불필요한 공백 제거
            refined = re.sub(r'["\']', '', refined).strip()
            # 간혹 '검색어: 키워드' 형태로 나오는 경우 처리
            if ":" in refined and len(refined.split(":")[0]) < 10:
                refined = refined.split(":", 1)[1].strip()
            return refined if refined else query
        except Exception:
            pass
        return query


