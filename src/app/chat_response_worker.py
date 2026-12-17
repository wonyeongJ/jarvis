"""요청 라우팅과 응답 생성 흐름을 담당하는 백그라운드 워커입니다."""

from __future__ import annotations

import datetime
import json
import re
import time

import requests
from PyQt5.QtCore import QThread, pyqtSignal

from app.agent_tools import (
    GEMINI_TOOL_DECLARATIONS,
    MAX_RAG_CONTEXT_CHARS,
    MAX_SEARCH_RESULT_CHARS,
    OLLAMA_TOOL_CAPABLE_PREFIXES,
    OLLAMA_TOOL_DECLARATIONS,
    execute_agent_tool,
    is_stock_dependency_error,
    normalize_attached_images,
    truncate_text,
)
from core.app_logger import get_app_logger
from core.request_routing import classify_user_request, summarize_project_folder
from core.settings import (
    get_gemini_api_key,
    get_ollama_num_ctx,
    get_ollama_num_predict,
    get_ollama_think_enabled,
)
from services.memory_service import format_memories_for_prompt
from services.schedule_service import list_schedules
from services.watchlist_service import format_watchlist_for_prompt
from services.search_facade import (
    is_everything_available,
    resolve_file_selection_command,
    search_documents,
    search_local_files,
    should_use_web_search,
    web_search_with_status,
)
from services.stock_analysis_service import (
    fetch_naver_stock_news,
    is_stock_analysis_query,
    is_stock_price_query,
    run_stock_quote,
    run_technical_analysis,
)
from services.weather_formatter import (
    build_direct_forecast_answer,
    build_direct_weather_answer,
    extract_weather_location_hint,
    is_forecast_weather_query,
    is_weather_query,
    normalize_weather_query,
    postprocess_weather_response,
)

MAX_HISTORY_MESSAGES = 10
MAX_PRIOR_ASSISTANT_CHARS = 1500
MAX_TOOL_STEPS = 6
_RETRYABLE_GEMINI_STATUS = {500, 502, 503, 504}
_LOGGER = get_app_logger("jarvis.worker")


class ChatResponseWorker(QThread):
    """현재 사용자 메시지에 대한 응답을 워커 스레드에서 생성합니다."""

    finished = pyqtSignal(str)
    search_status = pyqtSignal(str)
    streaming = pyqtSignal(str)
    pc_result = pyqtSignal(list)
    pc_failed = pyqtSignal(str)
    file_action = pyqtSignal(str, str)

    def __init__(
        self,
        history,
        provider,
        model_name,
        system_prompt,
        attached_images=None,
        clipboard_text="",
        pc_search_context_active: bool = False,
    ):
        """대화 이력과 모델, 첨부 이미지 및 클립보드 문맥을 보관합니다."""
        super().__init__()
        self.history = history
        self.provider = provider
        self.model_name = model_name
        self.system_prompt = system_prompt
        self.attached_images = normalize_attached_images(attached_images)
        self.clipboard_text = clipboard_text or ""
        self.pc_search_context_active = bool(pc_search_context_active)
        self.regex_mode = False
        self._collected_pc_items = []
        self._cancelled = False
        self._fallback_notice = ""
        self._http = None

    def _get_session(self) -> requests.Session:
        if self._http is None:
            self._http = requests.Session()
        return self._http

    def _effective_system_prompt(self) -> str:
        """Return system prompt enriched with persistent memories and stock watchlist."""
        sections = [self.system_prompt]
        mem_block = format_memories_for_prompt()
        if mem_block:
            sections.append(mem_block)
        watchlist_block = format_watchlist_for_prompt()
        if watchlist_block:
            sections.append(watchlist_block)
        return "\n\n".join(sections)

    def _supports_ollama_tools(self) -> bool:
        """Check whether the configured Ollama model supports native tool calling."""
        lowered = (self.model_name or "").lower()
        return lowered.startswith(OLLAMA_TOOL_CAPABLE_PREFIXES)

    def cancel(self):
        """사용자가 응답 중지를 요청했을 때 워커를 안전하게 중단 표시합니다."""
        self._cancelled = True

    def _emit_final_response(self, text: str) -> None:
        """Emit final text to UI, prepending any saved Gemini->Ollama fallback notice."""
        if self._cancelled:
            return
        body = (text or "").strip()
        if self._fallback_notice:
            notice = self._fallback_notice
            self._fallback_notice = ""
            body = f"{notice}{body}" if body else notice.strip()
        self.finished.emit(body or "응답을 생성하지 못했습니다. 다시 한 번 요청해 주세요.")

    def run(self):
        """최근 사용자 요청을 분류하고 필요한 문맥을 붙여 응답을 생성합니다."""
        try:
            self._run_internal()
        finally:
            if self._http is not None:
                try:
                    self._http.close()
                except Exception:
                    pass
                self._http = None

    def _run_internal(self):
        last_user_message = next(
            (message["text"] for message in reversed(self.history) if message["role"] == "user"),
            "",
        )
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        request_type = classify_user_request(last_user_message)
        self._collected_pc_items = []
        self._fallback_notice = ""

        # 번호 후속 파일 명령(열기/삭제/복사)은 모델과 무관하게 즉시 처리
        file_command_result = resolve_file_selection_command(
            last_user_message,
            allow_implicit_open=self.pc_search_context_active,
        )
        if file_command_result:
            if file_command_result.startswith("__DELETE_CONFIRM__"):
                self.file_action.emit("delete", file_command_result[len("__DELETE_CONFIRM__"):])
            elif file_command_result.startswith("__COPY_TO_DESKTOP__"):
                self.file_action.emit("copy", file_command_result[len("__COPY_TO_DESKTOP__"):])
            else:
                self._emit_final_response(file_command_result)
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
            or self._needs_live_external_info(last_user_message)
            or is_stock_analysis_query(last_user_message)
            or is_stock_price_query(last_user_message)
        )
        refined_query = self._refine_search_query(last_user_message) if needs_query_refine else last_user_message
        is_forecast = is_forecast_weather_query(last_user_message) and is_weather_query(refined_query)
        if is_forecast and not is_forecast_weather_query(refined_query):
            refined_query = f"{refined_query} 내일".strip()
        location_hint = extract_weather_location_hint(last_user_message)
        if location_hint and is_weather_query(last_user_message):
            hint_tokens = [t for t in location_hint.split() if t]
            has_all_hint_tokens = all(t in refined_query for t in hint_tokens) if hint_tokens else False
            if (location_hint not in refined_query) and (not has_all_hint_tokens):
                refined_query = f"{location_hint} {refined_query}".strip()
        refined_query = normalize_weather_query(refined_query)

        document_context = None
        search_result = None
        rag_missing_note = False

        if is_stock_price_query(refined_query) and not is_stock_analysis_query(refined_query):
            self.search_status.emit("📈 주가 데이터를 조회하는 중입니다...")
            quote_text, quote_error = run_stock_quote(refined_query)
            if quote_text:
                self._emit_final_response(quote_text)
                return
            if quote_error and is_stock_dependency_error(quote_error):
                self._emit_final_response(quote_error)
                return
            if quote_error:
                self.search_status.emit("🌐 주가 웹 검색으로 전환합니다...")
                handled, search_result = self._run_web_search_with_direct_answer(refined_query, last_user_message)
                if handled:
                    return

        if not search_result and is_stock_analysis_query(refined_query):
            handled, search_result, request_type = self._handle_stock_or_web_fallback(
                refined_query, last_user_message, request_type, warn_on_stock_fallback=False
            )
            if handled:
                return

        if not search_result and request_type == "pc":
            self._handle_pc_search_route(last_user_message)
            return

        if not search_result and request_type == "rag":
            self.search_status.emit("📚 내부 문서를 검색하는 중입니다...")
            document_context = search_documents(last_user_message, top_k=3)
            if not document_context:
                explicit_internal = any(
                    k in last_user_message for k in ["사내", "회사 규정", "인사 규정", "내부 문서"]
                )
                if explicit_internal:
                    self._emit_final_response(
                        "현재 내부 문서 기준으로는 질문과 정확히 맞는 내용을 찾지 못했습니다. "
                        "관련 규정이 있다면 documents 폴더에 문서가 들어 있는지 확인해 주세요."
                    )
                    return
                rag_missing_note = True
        elif not search_result and request_type == "web":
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
        elif not search_result and self._needs_live_external_info(refined_query):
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
                self._emit_final_response(f"Jarvis 오류: Ollama 연결에 실패했습니다.\n\n{error}")
                return

        if self._cancelled:
            return

        if full_response.strip():
            final_text = postprocess_weather_response(
                last_user_message,
                full_response.strip(),
                search_result,
            )
            self._emit_final_response(final_text)
        else:
            self._emit_final_response("응답을 생성하지 못했습니다. 다시 한 번 요청해 주세요.")

    def _handle_pc_search_route(self, last_user_message: str) -> None:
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
        """등록된 Jarvis 에이전트 도구를 실행하고 문자열 결과를 반환합니다."""
        return execute_agent_tool(
            name,
            args,
            clipboard_text=self.clipboard_text,
            emit_status=self.search_status.emit,
            on_pc_items=lambda items: setattr(self, "_collected_pc_items", items),
        )

    def _build_tool_synthesis_prompt(
        self,
        last_user_message: str,
        now_str: str,
        tool_logs: list[str],
    ) -> str:
        """Compile gathered tool outputs into a plain-text synthesis prompt without functionCall parts."""
        joined = truncate_text("\n\n".join(tool_logs), MAX_SEARCH_RESULT_CHARS * 2)
        return (
            f"[현재 시각: {now_str}]\n\n"
            f"마스터 질문: {last_user_message}\n\n"
            "[수집된 검색/조회 결과]\n"
            f"{joined}\n\n"
            "---\n"
            "위 조회 결과만 근거로 마스터의 질문에 명확하고 깔끔한 한국어로 답변해 주세요. "
            "내부 도구/함수 이름은 출력하지 말고, 근거 없는 내용은 추측하지 마세요."
        )

    def _post_gemini_with_retry(self, url: str, payload: dict, max_retries: int = 2) -> requests.Response:
        """Call Gemini endpoint with cancellable backoff retries on transient 5xx responses."""
        session = self._get_session()
        last_response = None
        for attempt in range(max_retries + 1):
            if self._cancelled:
                raise InterruptedError("cancelled")
            response = session.post(url, json=payload, timeout=120)
            last_response = response
            if response.status_code not in _RETRYABLE_GEMINI_STATUS:
                if response.status_code >= 400:
                    _LOGGER.error(
                        "Gemini API error status=%s body=%s",
                        response.status_code,
                        response.text[:300],
                    )
                response.raise_for_status()
                return response

            _LOGGER.warning(
                "Gemini transient HTTP %s (attempt %s/%s): %s",
                response.status_code,
                attempt + 1,
                max_retries + 1,
                response.text[:250],
            )
            if attempt >= max_retries:
                response.raise_for_status()

            self.search_status.emit(
                f"⏳ Gemini 서버 일시 혼잡({response.status_code}) — 재시도 중 ({attempt + 1}/{max_retries})..."
            )
            delay = 1.2 * (attempt + 1)
            slept = 0.0
            while slept < delay:
                if self._cancelled:
                    raise InterruptedError("cancelled")
                time.sleep(0.1)
                slept += 0.1

        assert last_response is not None
        last_response.raise_for_status()
        return last_response

    def _synthesize_gemini_from_tool_logs(
        self,
        url: str,
        effective_prompt: str,
        last_user_message: str,
        now_str: str,
        tool_logs: list[str],
    ) -> str:
        """Run one pure-text Gemini generation pass when tool loop stops without text output."""
        if not tool_logs or self._cancelled:
            return ""
        synth_contents = []
        for msg in self._get_recent_history_messages():
            synth_contents.append({
                "role": "user" if msg["role"] == "user" else "model",
                "parts": [{"text": msg["content"]}],
            })
        synth_contents.append({
            "role": "user",
            "parts": [{"text": self._build_tool_synthesis_prompt(last_user_message, now_str, tool_logs)}],
        })
        payload = {
            "contents": synth_contents,
            "systemInstruction": {"parts": [{"text": effective_prompt}]},
            "generationConfig": {"temperature": 0.4},
        }
        response = self._post_gemini_with_retry(url, payload)
        if self._cancelled:
            return ""
        body = response.json()
        candidates = body.get("candidates") or []
        if not candidates:
            return ""
        parts = (candidates[0].get("content") or {}).get("parts") or []
        return "".join(p.get("text", "") for p in parts if not p.get("thought") and p.get("text")).strip()

    def _synthesize_ollama_from_tool_logs(
        self,
        last_user_message: str,
        now_str: str,
        tool_logs: list[str],
    ) -> str:
        """Run one tools-free Ollama pass to turn collected tool results into final prose."""
        if not tool_logs or self._cancelled:
            return ""
        msgs = [{"role": "system", "content": self._effective_system_prompt()}]
        msgs.extend(self._get_recent_history_messages())
        msgs.append({"role": "user", "content": self._build_tool_synthesis_prompt(last_user_message, now_str, tool_logs)})
        payload = self._build_ollama_payload(msgs, stream=False)
        response = self._post_ollama_chat(payload, timeout=120, stream=False, raise_for_status=True)
        body = response.json()
        return str((body.get("message") or {}).get("content") or "").strip()

    def _execute_tool_with_dedup(
        self,
        tool_name: str,
        tool_args: dict,
        seen_calls: set[tuple[str, str]],
        tool_logs: list[str],
    ) -> str:
        """Execute a tool once per unique (name, args) pair and record output for synthesis fallback."""
        try:
            args_key = json.dumps(tool_args or {}, ensure_ascii=False, sort_keys=True)
        except Exception:
            args_key = str(tool_args)
        call_key = (tool_name, args_key)
        if call_key in seen_calls:
            return "ALREADY_CALLED: 이미 동일한 조건으로 조회했습니다. 앞서 반환된 결과를 활용해 답변하세요."

        tool_result = self._execute_gemini_tool(tool_name, tool_args)
        seen_calls.add(call_key)
        tool_logs.append(f"[{tool_name}] {truncate_text(tool_result, 1800)}")
        return tool_result

    @staticmethod
    def _looks_like_deferred_promise(text: str) -> bool:
        """Detect hollow assistant replies that ask the user to wait instead of executing a tool."""
        normalized = re.sub(r"\s+", " ", (text or "").strip())
        if not normalized:
            return False
        markers = (
            "잠시만 기다려",
            "잠시 기다려",
            "기다려 주십시오",
            "기다려 주세요",
            "검색을 통해",
            "검색해 보겠",
            "검색해보겠",
            "확인해 보겠",
            "확인해보겠",
            "조회해 보겠",
            "조회해보겠",
            "찾아보겠",
            "파악해 보겠",
            "파악해보겠",
            "알아보겠",
        )
        return any(m in normalized for m in markers)

    @staticmethod
    def _needs_live_external_info(query: str) -> bool:
        """Return True if the prompt asks about live prices, breaking news, or current weather."""
        q = query or ""
        if should_use_web_search(q):
            return True
        live_triggers = (
            "급등", "급락", "떨어지", "하락", "오르", "상승",
            "주가", "주식", "시세", "뉴스", "속보", "공시", "특징주", "이슈", "날씨",
        )
        return any(tok in q for tok in live_triggers)

    def _run_gemini_agent_loop(self, last_user_message: str, now_str: str) -> bool:
        """Gemini Native Function Calling 에이전트 루프를 실행합니다."""
        api_key = get_gemini_api_key()
        if not api_key:
            self._emit_final_response("Jarvis 오류: Gemini API 키가 설정되지 않았습니다. .env 파일을 확인해 주세요.")
            return True

        gemini_contents = []
        for msg in self._get_recent_history_messages():
            gemini_role = "user" if msg["role"] == "user" else "model"
            gemini_contents.append({"role": gemini_role, "parts": [{"text": msg["content"]}]})

        prompt_text = last_user_message.strip() if last_user_message else "첨부된 이미지를 분석해 주세요."
        user_parts = [{"text": f"[현재 시각: {now_str}]\n{prompt_text}"}]
        for img in self.attached_images:
            user_parts.append({"inlineData": {"mimeType": img["mime_type"], "data": img["data"]}})

        gemini_contents.append({"role": "user", "parts": user_parts})
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model_name}:generateContent?key={api_key}"
        effective_prompt = self._effective_system_prompt()
        seen_calls: set[tuple[str, str]] = set()
        tool_logs: list[str] = []
        deferred_nudged = False

        try:
            final_text = ""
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

                response = self._post_gemini_with_retry(url, payload)
                if self._cancelled:
                    return True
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
                    for idx, fc in enumerate(function_calls):
                        if self._cancelled:
                            return True
                        tool_name = fc.get("name", "")
                        tool_args = fc.get("args") or {}
                        tool_result = self._execute_tool_with_dedup(tool_name, tool_args, seen_calls, tool_logs)
                        if step == MAX_TOOL_STEPS - 1 and idx == len(function_calls) - 1:
                            tool_result += (
                                "\n\n[안내: 이번이 마지막 도구 결과입니다. "
                                "추가 도구를 호출하지 말고 지금까지 수집한 정보만으로 즉시 답변을 작성하세요.]"
                            )
                        response_parts.append({
                            "functionResponse": {
                                "name": tool_name,
                                "response": {"result": tool_result},
                            }
                        })
                    gemini_contents.append({"role": "user", "parts": response_parts})
                    continue

                text_parts = [p.get("text", "") for p in parts if not p.get("thought") and p.get("text")]
                candidate_text = "".join(text_parts).strip()
                if (
                    not tool_logs
                    and self._looks_like_deferred_promise(candidate_text)
                    and not deferred_nudged
                    and step < MAX_TOOL_STEPS
                ):
                    deferred_nudged = True
                    _LOGGER.info("Gemini emitted deferred-promise text without tool calls; nudging to invoke tool.")
                    gemini_contents.append(content_obj)
                    gemini_contents.append({
                        "role": "user",
                        "parts": [{
                            "text": (
                                "[시스템 안내: '잠시만 기다려 주십시오'처럼 대기 문구만 출력하지 말고, "
                                "지금 즉시 필요한 도구(search_web, get_stock_quote 등)를 실제로 호출해 결과를 확인한 뒤 답변하세요.]"
                            )
                        }],
                    })
                    continue

                final_text = candidate_text
                break

            if self._cancelled:
                return True

            if not final_text and tool_logs:
                self.search_status.emit("📝 수집한 정보를 정리하고 있습니다...")
                final_text = self._synthesize_gemini_from_tool_logs(
                    url,
                    effective_prompt,
                    last_user_message,
                    now_str,
                    tool_logs,
                )

            if self._cancelled:
                return True
            if self._collected_pc_items:
                self.pc_result.emit(self._collected_pc_items)

            self._emit_final_response(final_text or "응답을 생성하지 못했습니다. 다시 한 번 요청해 주세요.")
            return True

        except Exception as error:
            if self._cancelled:
                return True
            from core.settings import get_ollama_model_name

            _LOGGER.warning("Gemini agent loop failed; falling back to Ollama: %s", error)
            error_desc = self._describe_gemini_error(error)
            self.provider = "ollama"
            self.model_name = get_ollama_model_name()
            self._fallback_notice = (
                f"⚠️ Gemini API {error_desc} — 로컬 모델({self.model_name})로 자동 전환했습니다.\n\n"
            )
            self.search_status.emit(f"⚠️ Gemini API {error_desc} — 로컬 모델({self.model_name})로 전환 중...")
            self._collected_pc_items = []
            return False

    def _run_ollama_agent_loop(self, last_user_message: str, now_str: str) -> bool:
        """Run Ollama Native Tool Calling loop; fallback cleanly only on HTTP 400."""
        prompt_text = last_user_message.strip() if last_user_message else "첨부된 이미지를 분석해 주세요."
        ollama_messages = [{"role": "system", "content": self._effective_system_prompt()}]
        ollama_messages.extend(self._get_recent_history_messages())
        user_msg = {"role": "user", "content": f"[현재 시각: {now_str}]\n{prompt_text}"}
        if self.attached_images:
            user_msg["images"] = [img["data"] for img in self.attached_images]
        ollama_messages.append(user_msg)
        seen_calls: set[tuple[str, str]] = set()
        tool_logs: list[str] = []

        for step in range(MAX_TOOL_STEPS + 1):
            if self._cancelled:
                return True
            payload = self._build_ollama_payload(ollama_messages, stream=False)
            if step < MAX_TOOL_STEPS:
                payload["tools"] = OLLAMA_TOOL_DECLARATIONS

            try:
                response = self._post_ollama_chat(
                    payload,
                    timeout=120,
                    stream=False,
                    raise_for_status=False,
                )
            except (requests.ConnectionError, requests.Timeout) as error:
                self._emit_final_response(f"Jarvis 오류: Ollama 연결에 실패했습니다.\n\n{error}")
                return True
            except Exception:
                return False

            if response.status_code == 400:
                return False
            try:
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
                for idx, tc in enumerate(tool_calls):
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
                    tool_result = self._execute_tool_with_dedup(tool_name, tool_args, seen_calls, tool_logs)
                    if step == MAX_TOOL_STEPS - 1 and idx == len(tool_calls) - 1:
                        tool_result += (
                            "\n\n[안내: 이번이 마지막 도구 결과입니다. "
                            "추가 도구를 호출하지 말고 지금까지 수집한 정보만으로 즉시 답변을 작성하세요.]"
                        )
                    ollama_messages.append({
                        "role": "tool",
                        "content": tool_result,
                        "tool_name": tool_name,
                    })
                continue

            final_text = (msg.get("content") or "").strip()
            if not tool_logs and (
                self._looks_like_deferred_promise(final_text)
                or self._needs_live_external_info(last_user_message)
            ):
                _LOGGER.info(
                    "Ollama model skipped tools (%s); falling back to deterministic search pipeline.",
                    self.model_name,
                )
                return False
            if not final_text and tool_logs:
                try:
                    final_text = self._synthesize_ollama_from_tool_logs(last_user_message, now_str, tool_logs)
                except Exception:
                    final_text = ""
            if self._collected_pc_items:
                self.pc_result.emit(self._collected_pc_items)
            if final_text:
                self._emit_final_response(final_text)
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

    def _post_ollama_chat(self, payload, timeout=120, stream=True, raise_for_status=True):
        """Ollama /api/chat을 호출하고, think 파라미터 미지원 시 자동으로 제거해 재시도합니다."""
        url = "http://localhost:11434/api/chat"
        session = self._get_session()
        response = session.post(url, json=payload, timeout=timeout, stream=stream)
        if response.status_code == 400 and "think" in payload:
            fallback_payload = {k: v for k, v in payload.items() if k != "think"}
            response = session.post(url, json=fallback_payload, timeout=timeout, stream=stream)
        if raise_for_status:
            response.raise_for_status()
        return response

    def _run_web_search_with_direct_answer(self, refined_query, last_user_message):
        """웹 검색(및 주식 이슈 시 종목 뉴스 보강)을 수행하고 날씨 직답이 가능하면 즉시 완료합니다."""
        stock_issue_markers = ("급등", "급락", "떨어지", "하락", "오르", "상승", "주가", "주식", "특징주", "호재", "악재", "공시", "뉴스", "이유", "원인")
        stock_news = None
        if any(k in (last_user_message or "") or k in (refined_query or "") for k in stock_issue_markers):
            stock_news, _ = fetch_naver_stock_news(last_user_message or refined_query, limit=5)

        search_result = self._run_web_search(refined_query) if not stock_news else (web_search_with_status(refined_query).get("content") or None)
        if stock_news and search_result:
            search_result = f"{stock_news}\n\n{search_result}"
        elif stock_news:
            search_result = stock_news
        if search_result is None:
            return True, None
        direct_forecast_answer = build_direct_forecast_answer(last_user_message, search_result)
        if direct_forecast_answer:
            self._emit_final_response(direct_forecast_answer)
            return True, None
        direct_weather_answer = build_direct_weather_answer(last_user_message, search_result)
        if direct_weather_answer:
            self._emit_final_response(direct_weather_answer)
            return True, None
        return False, search_result

    def _handle_stock_or_web_fallback(self, refined_query, last_user_message, request_type, warn_on_stock_fallback=False):
        """주식 기술적 분석을 시도하고, 실패 시 웹 검색으로 안전하게 폴백합니다."""
        self.search_status.emit("📈 주식 기술적 분석 데이터를 수집하는 중입니다...")
        analysis_text, analysis_error = run_technical_analysis(refined_query)
        if analysis_text:
            return False, analysis_text, "stock_analysis"

        if analysis_error and is_stock_dependency_error(analysis_error):
            self._emit_final_response(analysis_error)
            return True, None, request_type

        if analysis_error and not warn_on_stock_fallback:
            self._emit_final_response(analysis_error)
            return True, None, request_type

        self.search_status.emit("🌐 종목 웹 검색으로 보완하는 중입니다...")
        search_result = self._run_web_search(refined_query)
        if search_result is None:
            return True, None, request_type
        if warn_on_stock_fallback and analysis_error:
            search_result = f"[종목 API 조회 실패: {analysis_error}]\n\n{search_result}"
        return False, search_result, request_type

    def _run_web_search(self, query):
        """웹 검색을 수행하고 실패 시 사용자에게 원인을 안내합니다."""
        search_status = web_search_with_status(query)
        if search_status.get("content"):
            return search_status["content"]

        errors = search_status.get("errors", [])
        details = "\n".join(f"- {error}" for error in errors) if errors else "- 원인을 확인하지 못했습니다."
        self._emit_final_response(
            "웹 검색 결과를 가져오지 못했습니다.\n\n"
            "확인된 원인:\n"
            f"{details}"
        )
        return None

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
        """현재 요청 유형에 맞는 메시지 payload 를 구성합니다."""
        messages = [{"role": "system", "content": self._effective_system_prompt()}]
        messages.extend(self._get_recent_history_messages())

        if document_context:
            compact_document_context = truncate_text(document_context, MAX_RAG_CONTEXT_CHARS)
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
            compact_search_result = truncate_text(search_result, MAX_SEARCH_RESULT_CHARS)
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
            compact_search_result = truncate_text(search_result, MAX_SEARCH_RESULT_CHARS)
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
            compact_search_result = truncate_text(search_result, MAX_SEARCH_RESULT_CHARS)
            is_forecast_request = is_forecast_weather_query(last_user_message)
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

        history_context = []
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
            refined = re.sub(r'["\']', "", refined).strip()
            if ":" in refined and len(refined.split(":")[0]) < 10:
                refined = refined.split(":", 1)[1].strip()
            return refined if refined else query
        except Exception:
            pass
        return query
