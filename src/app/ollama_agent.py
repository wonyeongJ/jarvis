"""Ollama native tool loop, message prompt builder, and query refinement."""

from __future__ import annotations

import json
import re

import requests

from app.agent_tools import (
    MAX_RAG_CONTEXT_CHARS,
    MAX_SEARCH_RESULT_CHARS,
    OLLAMA_TOOL_DECLARATIONS,
    truncate_text,
)
from core.app_logger import get_app_logger
from core.settings import (
    get_ollama_num_ctx,
    get_ollama_num_predict,
    get_ollama_think_enabled,
)
from services.weather_formatter import is_forecast_weather_query

MAX_TOOL_STEPS = 6
_LOGGER = get_app_logger("jarvis.ollama")


def build_ollama_payload(model_name: str, messages: list[dict], stream: bool = True, think: bool | None = None) -> dict:
    """Ollama /api/chat 요청 payload를 생성합니다."""
    think_enabled = get_ollama_think_enabled() if think is None else think
    return {
        "model": model_name,
        "messages": messages,
        "stream": stream,
        "think": think_enabled,
        "options": {
            "num_ctx": get_ollama_num_ctx(),
            "num_predict": get_ollama_num_predict(),
        },
    }


def post_ollama_chat(session, payload: dict, timeout=120, stream: bool = True, raise_for_status: bool = True):
    """Ollama /api/chat을 호출하고, think 파라미터 미지원 시 자동으로 제거해 재시도합니다."""
    url = "http://localhost:11434/api/chat"
    response = session.post(url, json=payload, timeout=timeout, stream=stream)
    if response.status_code == 400 and "think" in payload:
        fallback_payload = {k: v for k, v in payload.items() if k != "think"}
        response = session.post(url, json=fallback_payload, timeout=timeout, stream=stream)
    if raise_for_status:
        response.raise_for_status()
    return response


def synthesize_ollama_from_tool_logs(
    worker,
    last_user_message: str,
    now_str: str,
    tool_logs: list[str],
) -> str:
    """Run one tools-free Ollama pass to turn collected tool results into final prose."""
    if not tool_logs or worker._cancelled:
        return ""
    msgs = [{"role": "system", "content": worker._effective_system_prompt()}]
    msgs.extend(worker._get_recent_history_messages())
    msgs.append({"role": "user", "content": worker._build_tool_synthesis_prompt(last_user_message, now_str, tool_logs)})
    payload = build_ollama_payload(worker.model_name, msgs, stream=False)
    response = post_ollama_chat(worker._get_session(), payload, timeout=120, stream=False, raise_for_status=True)
    body = response.json()
    return str((body.get("message") or {}).get("content") or "").strip()


def run_ollama_agent_loop(worker, last_user_message: str, now_str: str) -> bool:
    """Run Ollama Native Tool Calling loop; fallback cleanly only on HTTP 400."""
    prompt_text = last_user_message.strip() if last_user_message else "첨부된 이미지를 분석해 주세요."
    ollama_messages = [{"role": "system", "content": worker._effective_system_prompt()}]
    ollama_messages.extend(worker._get_recent_history_messages())
    user_msg = {"role": "user", "content": f"[현재 시각: {now_str}]\n{prompt_text}"}
    if worker.attached_images:
        user_msg["images"] = [img["data"] for img in worker.attached_images]
    ollama_messages.append(user_msg)
    seen_calls: set[tuple[str, str]] = set()
    tool_logs: list[str] = []

    for step in range(MAX_TOOL_STEPS + 1):
        if worker._cancelled:
            return True
        payload = build_ollama_payload(worker.model_name, ollama_messages, stream=False)
        if step < MAX_TOOL_STEPS:
            payload["tools"] = OLLAMA_TOOL_DECLARATIONS

        try:
            response = post_ollama_chat(
                worker._get_session(),
                payload,
                timeout=120,
                stream=False,
                raise_for_status=False,
            )
        except (requests.ConnectionError, requests.Timeout) as error:
            worker._emit_final_response(f"Jarvis 오류: Ollama 연결에 실패했습니다.\n\n{error}")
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

        if worker._cancelled:
            return True

        msg = body.get("message") or {}
        tool_calls = msg.get("tool_calls") or []
        if tool_calls and step < MAX_TOOL_STEPS:
            ollama_messages.append(msg)
            for idx, tc in enumerate(tool_calls):
                if worker._cancelled:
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
                tool_result = worker._execute_tool_with_dedup(tool_name, tool_args, seen_calls, tool_logs)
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
            worker._looks_like_deferred_promise(final_text)
            or worker._needs_live_external_info(last_user_message)
        ):
            _LOGGER.info(
                "Ollama model skipped tools (%s); falling back to deterministic search pipeline.",
                worker.model_name,
            )
            return False
        if not final_text and tool_logs:
            try:
                final_text = synthesize_ollama_from_tool_logs(worker, last_user_message, now_str, tool_logs)
            except Exception:
                final_text = ""
        if worker._collected_pc_items:
            worker.pc_result.emit(worker._collected_pc_items)
        if final_text:
            worker._emit_final_response(final_text)
            return True
        return False

    return False


def build_ollama_messages(
    worker,
    last_user_message: str,
    now_str: str,
    request_type: str,
    document_context,
    search_result,
    rag_missing_note: bool = False,
) -> list[dict]:
    """현재 요청 유형에 맞는 메시지 payload 를 구성합니다."""
    messages = [{"role": "system", "content": worker._effective_system_prompt()}]
    messages.extend(worker._get_recent_history_messages())

    if document_context:
        compact_document_context = truncate_text(document_context, MAX_RAG_CONTEXT_CHARS)
        messages.append(
            {
                "role": "user",
                "content": (
                    f"[현재 시각: {now_str}]\n\n"
                    f"사용자 질문: {last_user_message}\n\n"
                    "[내부 문서 검색 결과]\n"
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
    if worker.attached_images:
        user_msg["images"] = [img["data"] for img in worker.attached_images]
    messages.append(user_msg)
    return messages


def refine_search_query(worker, query: str) -> str:
    """LLM을 사용하여 사용자 질문을 웹 검색(네이버)에 최적화된 키워드로 변환합니다."""
    if worker.provider != "ollama":
        return query

    history_context = []
    recent_history = worker.history[-4:-1] if len(worker.history) > 1 else []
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
    payload = build_ollama_payload(
        worker.model_name,
        [{"role": "user", "content": prompt}],
        stream=False,
        think=False,
    )
    try:
        response = post_ollama_chat(worker._get_session(), payload, timeout=(1.0, 6.0), stream=False)
        refined = response.json().get("message", {}).get("content", "").strip()
        refined = re.sub(r'["\']', "", refined).strip()
        if ":" in refined and len(refined.split(":")[0]) < 10:
            refined = refined.split(":", 1)[1].strip()
        return refined if refined else query
    except Exception:
        pass
    return query
