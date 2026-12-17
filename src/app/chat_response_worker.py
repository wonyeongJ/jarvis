"""요청 라우팅과 응답 생성 흐름을 담당하는 백그라운드 워커입니다."""

from __future__ import annotations

import datetime
import json
import re
import time

import requests
from PyQt5.QtCore import QThread, pyqtSignal

from app.agent_tools import (
    MAX_SEARCH_RESULT_CHARS,
    OLLAMA_TOOL_CAPABLE_PREFIXES,
    execute_agent_tool,
    is_stock_dependency_error,
    normalize_attached_images,
    truncate_text,
)
from app.gemini_agent import (
    post_gemini_with_retry,
    run_gemini_agent_loop,
    synthesize_gemini_from_tool_logs,
)
from app.ollama_agent import (
    build_ollama_messages,
    build_ollama_payload,
    post_ollama_chat,
    refine_search_query,
    run_ollama_agent_loop,
)
from core.request_routing import classify_user_request, summarize_project_folder
from core.settings import get_gemini_api_key
from services.memory_service import format_memories_for_prompt
from services.schedule_service import format_schedules_for_prompt, list_schedules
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
        """Return system prompt enriched with persistent memories, watchlist, and live schedules."""
        sections = [self.system_prompt]
        mem_block = format_memories_for_prompt()
        if mem_block:
            sections.append(mem_block)
        watchlist_block = format_watchlist_for_prompt()
        if watchlist_block:
            sections.append(watchlist_block)
        schedule_block = format_schedules_for_prompt()
        if schedule_block:
            sections.append(schedule_block)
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
        return post_gemini_with_retry(self, url, payload, sleep_fn=time.sleep, max_retries=max_retries)

    def _synthesize_gemini_from_tool_logs(
        self,
        url: str,
        effective_prompt: str,
        last_user_message: str,
        now_str: str,
        tool_logs: list[str],
    ) -> str:
        """Run one pure-text Gemini generation pass when tool loop stops without text output."""
        return synthesize_gemini_from_tool_logs(
            self,
            url,
            effective_prompt,
            last_user_message,
            now_str,
            tool_logs,
            sleep_fn=time.sleep,
        )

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
        return run_gemini_agent_loop(
            self,
            last_user_message,
            now_str,
            api_key=get_gemini_api_key(),
            sleep_fn=time.sleep,
        )

    def _run_ollama_agent_loop(self, last_user_message: str, now_str: str) -> bool:
        """Run Ollama Native Tool Calling loop; fallback cleanly only on HTTP 400."""
        return run_ollama_agent_loop(self, last_user_message, now_str)

    def _build_ollama_payload(self, messages, stream=True, think=None):
        """Ollama /api/chat 요청 payload를 생성합니다."""
        return build_ollama_payload(self.model_name, messages, stream=stream, think=think)

    def _post_ollama_chat(self, payload, timeout=120, stream=True, raise_for_status=True):
        """Ollama /api/chat을 호출하고, think 파라미터 미지원 시 자동으로 제거해 재시도합니다."""
        return post_ollama_chat(
            self._get_session(),
            payload,
            timeout=timeout,
            stream=stream,
            raise_for_status=raise_for_status,
        )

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
        return build_ollama_messages(
            self,
            last_user_message,
            now_str,
            request_type,
            document_context,
            search_result,
            rag_missing_note=rag_missing_note,
        )

    def _refine_search_query(self, query):
        """LLM을 사용하여 사용자 질문을 웹 검색(네이버)에 최적화된 키워드로 변환합니다."""
        return refine_search_query(self, query)
