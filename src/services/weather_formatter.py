"""Weather query normalization, direct answer formatting, and response validation helpers."""

from __future__ import annotations

import re


def is_weather_query(query: str) -> bool:
    """날씨 질문 여부를 간단히 판단합니다."""
    return any(keyword in (query or "") for keyword in ["날씨", "기온", "온도"])


def extract_weather_location_hint(text: str) -> str | None:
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


def normalize_weather_query(query: str) -> str:
    """날씨 검색어에서 지역/키워드 중복을 줄입니다."""
    q = re.sub(r"\s+", " ", (query or "").strip())
    if not q:
        return q

    tokens = [t for t in q.split(" ") if t]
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
        tokens = [
            t
            for t in tokens
            if not (t in short_forms and any(full in tokens for full in full_admin_tokens))
        ]

    deduped: list[str] = []
    for t in tokens:
        if not deduped or deduped[-1] != t:
            deduped.append(t)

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

    if "날씨" in deduped:
        first = deduped.index("날씨")
        deduped = [t for i, t in enumerate(deduped) if t != "날씨" or i == first]

    return " ".join(deduped).strip()


def is_forecast_weather_query(query: str) -> bool:
    """'내일/예보'처럼 미래 날씨 요청인지 판단합니다."""
    normalized = (query or "").replace(" ", "")
    return any(k in normalized for k in ["내일", "모레", "주간", "이번주", "다음주", "주말", "예보", "시간별", "내일날씨"])


def extract_search_source_url(search_result: str | None) -> str | None:
    """검색 결과 텍스트에서 스크래핑 URL을 추출합니다."""
    if not search_result:
        return None
    match = re.search(r"^url=(\S+)\s*$", search_result, re.MULTILINE)
    return match.group(1).strip() if match else None


def build_direct_weather_answer(query: str, search_result: str | None) -> str | None:
    """네이버 현재 날씨 결과는 LLM을 거치지 않고 바로 답변합니다."""
    if not is_weather_query(query):
        return None
    if is_forecast_weather_query(query):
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


def build_direct_forecast_answer(user_query: str, search_result: str | None) -> str | None:
    """예보(내일) 결과는 구조화된 검색 결과면 직답합니다."""
    if not is_weather_query(user_query):
        return None
    if not is_forecast_weather_query(user_query):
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
        cleaned = re.sub(r"[^가-힣\s]", " ", text or "")
        return re.sub(r"\s+", " ", cleaned).strip()

    location_hint = extract_weather_location_hint(user_query)
    location = _korean_only(location_hint) if location_hint else _korean_only(data.get("location") or "")
    location = location or "해당 지역"
    date = data.get("date")
    summary = data.get("summary")
    tmin = data.get("tmin_c")
    tmax = data.get("tmax_c")
    pop = data.get("precip_prob_max")
    url = data.get("url")

    parts = [f"내일 {location} 날씨"]
    parts[0] += f"({date})는" if date else "는"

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


def postprocess_weather_response(
    last_user_message: str,
    final_text: str,
    search_result: str | None,
) -> str:
    """Validate region/time coherence of LLM weather answers and append verified source URL."""
    if not is_weather_query(last_user_message):
        return final_text

    location_hint = extract_weather_location_hint(last_user_message) or "해당 지역"
    when = "내일" if is_forecast_weather_query(last_user_message) else "현재"

    if location_hint != "해당 지역":
        known_locations = [
            "서울", "세종", "대전", "대구", "부산", "인천", "광주", "울산",
            "경기", "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주",
        ]
        mentioned = [loc for loc in known_locations if loc in final_text]
        if mentioned and (location_hint not in final_text):
            if any(loc != location_hint for loc in mentioned):
                return f"{when} {location_hint} 날씨는 검색 결과에서 확인하지 못했습니다."

    if when == "내일":
        forecast_markers = ["오전", "오후", "시간별", "최저", "최고", "강수", "mm", "확률"]
        current_markers = ["현재", "현재 기온", "현재온도"]
        if any(m in final_text for m in current_markers) and not any(m in final_text for m in forecast_markers):
            return f"내일 {location_hint} 날씨는 검색 결과에서 예보 정보를 확인하지 못했습니다."

    if location_hint not in final_text or when not in final_text:
        final_text = f"{when} {location_hint} 날씨: " + final_text.lstrip()

    source_url = extract_search_source_url(search_result)
    if source_url and "출처:" not in final_text:
        final_text += f"\n\n출처: {source_url}"
    return final_text
