"""Gemini native function calling loop, retry backoff, and synthesis fallback."""

from __future__ import annotations

import time

import requests

from app.agent_tools import GEMINI_TOOL_DECLARATIONS
from core.app_logger import get_app_logger
from core.settings import get_ollama_model_name

RETRYABLE_GEMINI_STATUS = {500, 502, 503, 504}
MAX_TOOL_STEPS = 6
_LOGGER = get_app_logger("jarvis.gemini")


def describe_gemini_error(error: Exception) -> str:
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


def post_gemini_with_retry(
    worker,
    url: str,
    payload: dict,
    *,
    sleep_fn=time.sleep,
    max_retries: int = 2,
) -> requests.Response:
    """Call Gemini endpoint with cancellable backoff retries on transient 5xx responses."""
    session = worker._get_session()
    last_response = None
    for attempt in range(max_retries + 1):
        if worker._cancelled:
            raise InterruptedError("cancelled")
        response = session.post(url, json=payload, timeout=120)
        last_response = response
        if response.status_code not in RETRYABLE_GEMINI_STATUS:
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

        worker.search_status.emit(
            f"⏳ Gemini 서버 일시 혼잡({response.status_code}) — 재시도 중 ({attempt + 1}/{max_retries})..."
        )
        delay = 1.2 * (attempt + 1)
        slept = 0.0
        while slept < delay:
            if worker._cancelled:
                raise InterruptedError("cancelled")
            sleep_fn(0.1)
            slept += 0.1

    assert last_response is not None
    last_response.raise_for_status()
    return last_response


def synthesize_gemini_from_tool_logs(
    worker,
    url: str,
    effective_prompt: str,
    last_user_message: str,
    now_str: str,
    tool_logs: list[str],
    *,
    sleep_fn=time.sleep,
) -> str:
    """Run one pure-text Gemini generation pass when tool loop stops without text output."""
    if not tool_logs or worker._cancelled:
        return ""
    synth_contents = []
    for msg in worker._get_recent_history_messages():
        synth_contents.append({
            "role": "user" if msg["role"] == "user" else "model",
            "parts": [{"text": msg["content"]}],
        })
    synth_contents.append({
        "role": "user",
        "parts": [{"text": worker._build_tool_synthesis_prompt(last_user_message, now_str, tool_logs)}],
    })
    payload = {
        "contents": synth_contents,
        "systemInstruction": {"parts": [{"text": effective_prompt}]},
        "generationConfig": {"temperature": 0.4},
    }
    response = post_gemini_with_retry(worker, url, payload, sleep_fn=sleep_fn)
    if worker._cancelled:
        return ""
    body = response.json()
    candidates = body.get("candidates") or []
    if not candidates:
        return ""
    parts = (candidates[0].get("content") or {}).get("parts") or []
    return "".join(p.get("text", "") for p in parts if not p.get("thought") and p.get("text")).strip()


def run_gemini_agent_loop(
    worker,
    last_user_message: str,
    now_str: str,
    *,
    api_key: str,
    sleep_fn=time.sleep,
) -> bool:
    """Gemini Native Function Calling 에이전트 루프를 실행합니다."""
    if not api_key:
        worker._emit_final_response("Jarvis 오류: Gemini API 키가 설정되지 않았습니다. .env 파일을 확인해 주세요.")
        return True

    gemini_contents = []
    for msg in worker._get_recent_history_messages():
        gemini_role = "user" if msg["role"] == "user" else "model"
        gemini_contents.append({"role": gemini_role, "parts": [{"text": msg["content"]}]})

    prompt_text = last_user_message.strip() if last_user_message else "첨부된 이미지를 분석해 주세요."
    user_parts = [{"text": f"[현재 시각: {now_str}]\n{prompt_text}"}]
    for img in worker.attached_images:
        user_parts.append({"inlineData": {"mimeType": img["mime_type"], "data": img["data"]}})

    gemini_contents.append({"role": "user", "parts": user_parts})
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{worker.model_name}:generateContent?key={api_key}"
    effective_prompt = worker._effective_system_prompt()
    seen_calls: set[tuple[str, str]] = set()
    tool_logs: list[str] = []
    deferred_nudged = False

    try:
        final_text = ""
        for step in range(MAX_TOOL_STEPS + 1):
            if worker._cancelled:
                return True
            payload = {
                "contents": gemini_contents,
                "systemInstruction": {"parts": [{"text": effective_prompt}]},
                "generationConfig": {"temperature": 0.4},
            }
            if step < MAX_TOOL_STEPS:
                payload["tools"] = [{"functionDeclarations": GEMINI_TOOL_DECLARATIONS}]

            response = post_gemini_with_retry(worker, url, payload, sleep_fn=sleep_fn)
            if worker._cancelled:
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
                    if worker._cancelled:
                        return True
                    tool_name = fc.get("name", "")
                    tool_args = fc.get("args") or {}
                    tool_result = worker._execute_tool_with_dedup(tool_name, tool_args, seen_calls, tool_logs)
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
                and worker._looks_like_deferred_promise(candidate_text)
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

        if worker._cancelled:
            return True

        if not final_text and tool_logs:
            worker.search_status.emit("📝 수집한 정보를 정리하고 있습니다...")
            final_text = synthesize_gemini_from_tool_logs(
                worker,
                url,
                effective_prompt,
                last_user_message,
                now_str,
                tool_logs,
                sleep_fn=sleep_fn,
            )

        if worker._cancelled:
            return True
        if worker._collected_pc_items:
            worker.pc_result.emit(worker._collected_pc_items)

        worker._emit_final_response(final_text or "응답을 생성하지 못했습니다. 다시 한 번 요청해 주세요.")
        return True

    except Exception as error:
        if worker._cancelled:
            return True
        _LOGGER.warning("Gemini agent loop failed; falling back to Ollama: %s", error)
        error_desc = describe_gemini_error(error)
        worker.provider = "ollama"
        worker.model_name = get_ollama_model_name()
        worker._fallback_notice = (
            f"⚠️ Gemini API {error_desc} — 로컬 모델({worker.model_name})로 자동 전환했습니다.\n\n"
        )
        worker.search_status.emit(f"⚠️ Gemini API {error_desc} — 로컬 모델({worker.model_name})로 전환 중...")
        worker._collected_pc_items = []
        return False
