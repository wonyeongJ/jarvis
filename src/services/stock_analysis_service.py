"""Stock quote/analysis service built on yfinance.

This module keeps stock parsing deterministic:
- price lookup requests -> direct quote text
- analysis/prediction requests -> technical indicators for LLM
"""
from __future__ import annotations

import datetime
import importlib
import re
import subprocess
import sys
from typing import Optional
from urllib.parse import quote

import requests


KOREAN_STOCK_MAP: dict[str, tuple[str, str]] = {
    "삼성바이오로직스": ("207940.KS", "삼성바이오로직스"),
    "삼성중공업": ("010140.KS", "삼성중공업"),
    "삼성sdi": ("006400.KS", "삼성SDI"),
    "삼성물산": ("028260.KS", "삼성물산"),
    "삼성생명": ("032830.KS", "삼성생명"),
    "삼성화재": ("000810.KS", "삼성화재"),
    "삼성전기": ("009150.KS", "삼성전기"),
    "삼성전자": ("005930.KS", "삼성전자"),
    "samsung": ("005930.KS", "삼성전자"),
    "sk하이닉스": ("000660.KS", "SK하이닉스"),
    "에스케이하이닉스": ("000660.KS", "SK하이닉스"),
    "하이닉스": ("000660.KS", "SK하이닉스"),
    "lg에너지솔루션": ("373220.KS", "LG에너지솔루션"),
    "lg전자": ("066570.KS", "LG전자"),
    "hd현대중공업": ("329180.KS", "HD현대중공업"),
    "한화에어로스페이스": ("012450.KS", "한화에어로스페이스"),
    "한화오션": ("042660.KS", "한화오션"),
    "두산에너빌리티": ("034020.KS", "두산에너빌리티"),
    "포스코홀딩스": ("005490.KS", "포스코홀딩스"),
    "셀트리온": ("068270.KS", "셀트리온"),
    "kb금융": ("105560.KS", "KB금융"),
    "신한지주": ("055550.KS", "신한지주"),
    "네이버": ("035420.KS", "NAVER"),
    "naver": ("035420.KS", "NAVER"),
    "카카오": ("035720.KS", "카카오"),
    "현대차": ("005380.KS", "현대차"),
    "기아": ("000270.KS", "기아"),
    "코스피": ("^KS11", "KOSPI"),
    "kospi": ("^KS11", "KOSPI"),
    "코스닥": ("^KQ11", "KOSDAQ"),
    "kosdaq": ("^KQ11", "KOSDAQ"),
    "애플": ("AAPL", "Apple"),
    "apple": ("AAPL", "Apple"),
    "aapl": ("AAPL", "Apple"),
    "엔비디아": ("NVDA", "NVIDIA"),
    "nvidia": ("NVDA", "NVIDIA"),
    "nvda": ("NVDA", "NVIDIA"),
    "테슬라": ("TSLA", "Tesla"),
    "tesla": ("TSLA", "Tesla"),
    "tsla": ("TSLA", "Tesla"),
    "마이크로소프트": ("MSFT", "Microsoft"),
    "microsoft": ("MSFT", "Microsoft"),
    "msft": ("MSFT", "Microsoft"),
    "구글": ("GOOGL", "Alphabet"),
    "아마존": ("AMZN", "Amazon"),
    "메타": ("META", "Meta"),
}

ANALYSIS_ACTION_KEYWORDS = [
    "분석",
    "기술적 분석",
    "예측",
    "전략",
    "rsi",
    "macd",
    "볼린저밴드",
]

PRICE_ACTION_KEYWORDS = [
    "주가",
    "시세",
    "가격",
    "얼마",
    "현재가",
]

STOCK_CONTEXT_KEYWORDS = [
    "주식",
    "종목",
    "주가",
    "코스피",
    "코스닥",
]


def _run_install_command(command: list[str], package_name: str) -> tuple[bool, Optional[str]]:
    try:
        result = subprocess.run(
            command + [package_name],
            capture_output=True,
            text=True,
            timeout=180,
        )
    except Exception as exc:
        return False, f"자동 설치 실행 실패: {exc}"

    if result.returncode == 0:
        return True, None

    stderr = (result.stderr or "").strip()
    stdout = (result.stdout or "").strip()
    raw_details = stderr or stdout or "원인을 확인하지 못했습니다."
    lines = [line.strip() for line in raw_details.splitlines() if line.strip()]
    details = " / ".join(lines[-3:]) if lines else raw_details
    return False, f"자동 설치 실패: {details}"


def _auto_install_package(package_name: str) -> tuple[bool, Optional[str]]:
    """Try installing a missing package in dev/runtime Python."""
    ok, error = _run_install_command([sys.executable, "-m", "pip", "install"], package_name)
    if ok:
        return True, None

    if not getattr(sys, "frozen", False):
        return False, error

    for base in (["py", "-m", "pip", "install"], ["python", "-m", "pip", "install"]):
        ok, fallback_error = _run_install_command(base, package_name)
        if ok:
            return True, None
        error = fallback_error

    return False, error


def _import_yfinance():
    """Import yfinance, attempting one-time auto install when missing."""
    try:
        return importlib.import_module("yfinance"), None
    except ImportError:
        ok, install_error = _auto_install_package("yfinance")
        if not ok:
            if install_error:
                return None, (
                    "`yfinance` 패키지가 설치되지 않았고 자동 설치에도 실패했습니다.\n"
                    f"{install_error}"
                )
            return None, "`yfinance` 패키지가 설치되지 않았습니다."
        try:
            return importlib.import_module("yfinance"), None
        except Exception as exc:
            return None, f"`yfinance` 설치 후 로드에 실패했습니다: {exc}"


def _has_stock_context(text: str) -> bool:
    t = text.lower()
    if any(k in t for k in STOCK_CONTEXT_KEYWORDS):
        return True
    return any(name in t for name in KOREAN_STOCK_MAP)


def is_stock_analysis_query(text: str) -> bool:
    t = text.lower()
    has_action = any(k in t for k in ANALYSIS_ACTION_KEYWORDS)
    return has_action and _has_stock_context(t)


def is_stock_price_query(text: str) -> bool:
    t = text.lower()
    has_action = any(k in t for k in PRICE_ACTION_KEYWORDS)
    return has_action and _has_stock_context(t)


def _extract_stock_candidate(query: str) -> str:
    """질문에서 종목명 후보만 추출합니다."""
    cleaned = query or ""
    noise_words = [
        "기술적 분석", "분석해줘", "분석", "예측해줘", "예측", "전망", "전략",
        "현재가", "알려줘", "조회해줘", "보여줘", "어때", "얼마야", "얼마",
        "주식", "주가", "시세", "종목", "오늘", "현재", "지금", "어제", "전일",
        "그제", "그저께", "해줘", "좀", "rsi", "macd", "볼린저밴드",
        "급등", "급락", "이유", "원인", "알아와", "뉴스", "속보", "특징주",
        "호재", "악재", "공시", "왜",
    ]
    for word in noise_words:
        cleaned = re.sub(re.escape(word), " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"[?!.,\"'()]", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _search_naver_stock_code(query: str) -> tuple[Optional[str], Optional[str]]:
    """네이버 증권 자동완성 API로 미등록 국내 상장 종목코드를 빠르게 검색합니다."""
    candidate = _extract_stock_candidate(query)
    if not candidate or len(candidate) < 2:
        return None, None
    try:
        resp = requests.get(
            f"https://ac.stock.naver.com/ac?q={quote(candidate)}&target=stock",
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=4,
        )
        if resp.status_code != 200:
            return None, None
        for item in resp.json().get("items") or []:
            code = str(item.get("code") or "").strip()
            name = str(item.get("name") or candidate).strip()
            type_code = str(item.get("typeCode") or "").upper()
            nation_code = str(item.get("nationCode") or "").upper()
            if not (code.isdigit() and len(code) == 6):
                continue
            if nation_code == "KOR" or type_code in ("KOSPI", "KOSDAQ", "KONEX"):
                suffix = ".KS" if type_code == "KOSPI" else ".KQ"
                return f"{code}{suffix}", name
    except Exception:
        pass
    return None, None


def _search_ticker_online(query: str, yf) -> tuple[Optional[str], Optional[str]]:
    """KOREAN_STOCK_MAP에 없는 종목을 Yahoo Finance 검색으로 찾습니다."""
    candidate = _extract_stock_candidate(query)
    if not candidate or len(candidate) < 2:
        return None, None
    try:
        search = yf.Search(candidate, max_results=5)
        quotes = getattr(search, "quotes", None) or []
        if not quotes:
            return None, None
        has_korean = bool(re.search(r"[가-힣]", candidate))
        if has_korean:
            for q in quotes:
                symbol = q.get("symbol", "")
                if symbol.endswith(".KS") or symbol.endswith(".KQ"):
                    return symbol, q.get("shortname") or q.get("longname") or candidate
        first = quotes[0]
        symbol = first.get("symbol")
        if symbol:
            return symbol, first.get("shortname") or first.get("longname") or candidate
    except Exception:
        pass
    return None, None


def _find_best_stock_in_segment(segment: str) -> tuple[Optional[str], Optional[str]]:
    """문장 조각에서 비겹침 최장·최후방 종목명을 매칭합니다."""
    q_lower = (segment or "").lower().replace(" ", "")
    if not q_lower:
        return None, None

    matches: list[tuple[int, int, int, tuple[str, str]]] = []
    occupied_spans: list[tuple[int, int]] = []

    for name in sorted(KOREAN_STOCK_MAP, key=len, reverse=True):
        key = name.replace(" ", "")
        start = 0
        while True:
            idx = q_lower.find(key, start)
            if idx == -1:
                break
            end = idx + len(key)
            overlaps = any(not (end <= s or idx >= e) for s, e in occupied_spans)
            if not overlaps:
                occupied_spans.append((idx, end))
                matches.append((end, len(key), idx, KOREAN_STOCK_MAP[name]))
            start = idx + 1

    # 단독 '삼성' 토큰(예: '삼성 주가')만 삼성전자로 해석 ('삼성중공업' 등 오매칭 방지)
    for m in re.finditer(r"(?<![가-힣a-zA-Z0-9])삼성(?![가-힣a-zA-Z0-9])", segment or ""):
        prefix_len = len((segment or "")[: m.start()].replace(" ", ""))
        end = prefix_len + 2
        overlaps = any(not (end <= s or prefix_len >= e) for s, e in occupied_spans)
        if not overlaps:
            occupied_spans.append((prefix_len, end))
            matches.append((end, 2, prefix_len, ("005930.KS", "삼성전자")))

    if not matches:
        return None, None

    # 문장 뒤쪽(가장 최근 언급)에 나온 종목을 우선 선택
    matches.sort(key=lambda item: (item[0], item[1]))
    return matches[-1][3]


def _resolve_ticker(query: str, yf=None) -> tuple[Optional[str], Optional[str]]:
    """정정 표현('말고', '아니야') 및 복수 종목 언급 시 사용자가 의도한 최종 종목을 해석합니다."""
    text = query or ""
    correction_match = re.split(r"(?:말고|아니라|아니야|대신)", text)
    if len(correction_match) > 1:
        tail = correction_match[-1].strip()
        if tail:
            ticker, official_name = _find_best_stock_in_segment(tail)
            if ticker:
                return ticker, official_name
            naver_ticker, naver_name = _search_naver_stock_code(tail)
            if naver_ticker:
                return naver_ticker, naver_name
            if yf is not None:
                online_ticker, online_name = _search_ticker_online(tail, yf)
                if online_ticker:
                    return online_ticker, online_name

    ticker, official_name = _find_best_stock_in_segment(text)
    if ticker:
        return ticker, official_name

    naver_ticker, naver_name = _search_naver_stock_code(text)
    if naver_ticker:
        return naver_ticker, naver_name

    if yf is not None:
        return _search_ticker_online(text, yf)
    return None, None


def _calc_rsi(close, period: int = 14):
    delta = close.diff()
    gain = delta.clip(lower=0).rolling(window=period).mean()
    loss = (-delta.clip(upper=0)).rolling(window=period).mean()
    rs = gain / loss.replace(0, float("inf"))
    return 100 - (100 / (1 + rs))


def _calc_macd(close, fast: int = 12, slow: int = 26, signal: int = 9):
    ema_fast = close.ewm(span=fast, adjust=False).mean()
    ema_slow = close.ewm(span=slow, adjust=False).mean()
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    return macd_line, signal_line, macd_line - signal_line


def _calc_bollinger(close, period: int = 20, std_mult: float = 2.0):
    sma = close.rolling(window=period).mean()
    std = close.rolling(window=period).std()
    return sma + std_mult * std, sma, sma - std_mult * std


def _parse_naver_number(raw_value: object) -> Optional[float]:
    """Parse comma-formatted numbers returned by Naver Finance APIs."""
    text = str(raw_value or "").replace(",", "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _fetch_naver_domestic_quote(ticker_code: str, fallback_name: str) -> Optional[dict]:
    """Fetch real-time KRX stock or index quote from Naver Finance mobile JSON API."""
    is_index = ticker_code in ("^KS11", "^KQ11")
    if is_index:
        index_code = "KOSPI" if ticker_code == "^KS11" else "KOSDAQ"
        url = f"https://m.stock.naver.com/api/index/{index_code}/basic"
    elif ticker_code.endswith((".KS", ".KQ")):
        code = ticker_code.split(".", 1)[0]
        url = f"https://m.stock.naver.com/api/stock/{code}/basic"
    else:
        return None

    try:
        resp = requests.get(
            url,
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=4,
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
    except Exception:
        return None

    price = _parse_naver_number(data.get("closePrice"))
    if price is None or price <= 0:
        return None

    raw_change_str = str(data.get("compareToPreviousClosePrice") or "").strip()
    raw_ratio_str = str(data.get("fluctuationsRatio") or "").strip()
    change_val = _parse_naver_number(raw_change_str)
    ratio_val = _parse_naver_number(raw_ratio_str)
    change_abs = abs(change_val) if change_val is not None else 0.0
    ratio_abs = abs(ratio_val) if ratio_val is not None else 0.0

    comp_obj = data.get("compareToPreviousPrice") or {}
    comp_code = str(comp_obj.get("code") or "")
    comp_name = str(comp_obj.get("name") or "").upper()

    if comp_code == "3" or comp_name == "UNCHANGED":
        sign = 0.0
    elif (
        comp_code in ("4", "5")
        or comp_name in ("FALLING", "LOWER_LIMIT")
        or raw_change_str.startswith("-")
        or raw_ratio_str.startswith("-")
    ):
        sign = -1.0
    else:
        sign = 1.0

    return {
        "name": str(data.get("stockName") or fallback_name).strip() or fallback_name,
        "price": price,
        "change": sign * change_abs,
        "change_pct": sign * ratio_abs,
        "market_status": str(data.get("marketStatus") or "").upper(),
        "traded_at": str(data.get("localTradedAt") or ""),
        "is_index": is_index,
    }


def fetch_naver_stock_news(query: str, limit: int = 5) -> tuple[Optional[str], Optional[str]]:
    """네이버 증권 종목 뉴스 API에서 특정 국내 상장 종목의 최신 기사 요약을 가져옵니다."""
    ticker_code, company_name = _resolve_ticker(query, yf=None)
    if not ticker_code or not ticker_code.endswith((".KS", ".KQ")):
        return None, None

    code = ticker_code.split(".", 1)[0]
    try:
        resp = requests.get(
            f"https://m.stock.naver.com/api/news/stock/{code}?pageSize={limit}",
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=4,
        )
        if resp.status_code != 200:
            return None, f"네이버 종목뉴스 HTTP {resp.status_code}"
        payload = resp.json()
    except Exception as exc:
        return None, f"네이버 종목뉴스 오류: {exc}"

    raw_items: list[dict] = []
    if isinstance(payload, list):
        for group in payload:
            if isinstance(group, dict) and isinstance(group.get("items"), list):
                raw_items.extend(group["items"])
            elif isinstance(group, dict) and group.get("title"):
                raw_items.append(group)

    lines: list[str] = []
    seen_titles: set[str] = set()
    for it in raw_items:
        title = " ".join(str(it.get("title") or "").split())
        if not title or title.lower() in seen_titles:
            continue
        seen_titles.add(title.lower())
        dt_raw = str(it.get("datetime") or "").strip()
        if len(dt_raw) >= 12 and dt_raw[:12].isdigit():
            dt_fmt = f"{dt_raw[:4]}-{dt_raw[4:6]}-{dt_raw[6:8]} {dt_raw[8:10]}:{dt_raw[10:12]}"
        else:
            dt_fmt = dt_raw
        office = str(it.get("officeName") or "").strip()
        body = " ".join(str(it.get("body") or "").split())[:110]
        prefix = f"[{dt_fmt} {office}]".strip() if (dt_fmt or office) else ""
        line = f"- {prefix} {title}".strip()
        if body:
            line += f" — {body}"
        lines.append(line)
        if len(lines) >= limit:
            break

    if not lines:
        return None, "네이버 종목뉴스: 관련 기사가 없습니다."
    return f"[NAVER_STOCK_NEWS ({company_name} {code})]\n" + "\n".join(lines), None


def _format_quote_line(ticker_code: str, value: float, signed: bool = False) -> str:
    """Format domestic stock (KRW), domestic index (pt), or US equity ($) values."""
    if ticker_code in ("^KS11", "^KQ11"):
        return f"{value:+,.2f}pt" if signed else f"{value:,.2f}pt"
    is_us = ticker_code.isalpha() and len(ticker_code) <= 5 and not ticker_code.startswith("^")
    if is_us:
        return f"{value:+.2f}" if signed else f"${value:,.2f}"
    return f"{value:+,.0f}원" if signed else f"{value:,.0f}원"


def run_stock_quote(query: str) -> tuple[Optional[str], Optional[str]]:
    ticker_code, company_name = _resolve_ticker(query, yf=None)
    yf = None
    if not ticker_code:
        yf, import_error = _import_yfinance()
        if import_error:
            return None, import_error
        ticker_code, company_name = _resolve_ticker(query, yf=yf)

    if not ticker_code:
        return None, "종목명을 인식하지 못했습니다. 예: '삼성전자 주가 알려줘'"

    is_yesterday = "어제" in query or "전일" in query
    is_day_before = "그제" in query or "그저께" in query

    if not is_yesterday and not is_day_before:
        live = _fetch_naver_domestic_quote(ticker_code, company_name or ticker_code)
        if live is not None:
            is_open = live["market_status"] == "OPEN"
            traded_hm = ""
            m_time = re.search(r"T(\d{2}:\d{2})", live.get("traded_at") or "")
            if m_time:
                traded_hm = f" {m_time.group(1)}"
            base_label = "현재가(장중 실시간" if is_open else "현재가(최근 종가"
            time_label = f"{base_label}{traded_hm})"
            price_str = _format_quote_line(ticker_code, live["price"], signed=False)
            delta_str = _format_quote_line(ticker_code, live["change"], signed=True)
            text = (
                f"[{live['name']} ({ticker_code})]\n"
                f"{time_label}: {price_str}\n"
                f"직전 거래일 대비: {delta_str} ({live['change_pct']:+.2f}%)"
            )
            return text, None

    if yf is None:
        yf, import_error = _import_yfinance()
        if import_error or yf is None:
            return None, import_error or "`yfinance` 패키지를 불러오지 못했습니다."

    try:
        df = yf.Ticker(ticker_code).history(period="5d", interval="1d")
        if df.empty:
            return None, "가격 데이터를 가져오지 못했습니다."

        close = df["Close"]
        if is_day_before and len(close) > 3:
            target_date = df.index[-3].strftime("%Y-%m-%d")
            current = float(close.iloc[-3])
            prev = float(close.iloc[-4])
            time_label = f"그제({target_date}) 종가"
        elif is_yesterday and len(close) > 2:
            target_date = df.index[-2].strftime("%Y-%m-%d")
            current = float(close.iloc[-2])
            prev = float(close.iloc[-3])
            time_label = f"어제({target_date}) 종가"
        else:
            current = float(close.iloc[-1])
            prev = float(close.iloc[-2]) if len(close) > 1 else current
            time_label = "현재가(최근 종가)"

        change = current - prev
        change_pct = (change / prev * 100) if prev else 0.0

        price = _format_quote_line(ticker_code, current, signed=False)
        delta = _format_quote_line(ticker_code, change, signed=True)

        text = (
            f"[{company_name} ({ticker_code})]\n"
            f"{time_label}: {price}\n"
            f"직전 거래일 대비: {delta} ({change_pct:+.2f}%)"
        )
        return text, None
    except Exception as exc:
        return None, f"yfinance quote error: {exc}"


def run_technical_analysis(query: str) -> tuple[Optional[str], Optional[str]]:
    yf, import_error = _import_yfinance()
    if import_error or yf is None:
        return None, import_error or "`yfinance` 패키지를 불러오지 못했습니다."

    ticker_code, company_name = _resolve_ticker(query, yf=yf)
    if not ticker_code:
        return None, "종목명을 인식하지 못했습니다. 예: '삼성전자 주가 예상해줘'"

    try:
        df = yf.Ticker(ticker_code).history(period="3mo")
        if df.empty:
            return None, "가격 데이터를 가져오지 못했습니다."

        close = df["Close"].copy()
        live = _fetch_naver_domestic_quote(ticker_code, company_name or ticker_code)
        if live is not None:
            company_name = live["name"]
            current = float(live["price"])
            change = float(live["change"])
            change_pct = float(live["change_pct"])
            # Sync today's live price into close series for up-to-date RSI/MACD/BB/MA
            today_kst = datetime.datetime.now().strftime("%Y-%m-%d")
            last_bar_date = df.index[-1].strftime("%Y-%m-%d")
            if last_bar_date == today_kst:
                close.iloc[-1] = current
            else:
                import pandas as pd  # type: ignore

                next_idx = df.index[-1] + pd.Timedelta(days=1)
                close = pd.concat([close, pd.Series([current], index=[next_idx])])
        else:
            current = float(close.iloc[-1])
            prev = float(close.iloc[-2])
            change = current - prev
            change_pct = (change / prev) * 100 if prev else 0.0

        rsi_val = float(_calc_rsi(close).iloc[-1])
        macd_line, signal_line, hist = _calc_macd(close)
        macd_v = float(macd_line.iloc[-1])
        sig_v = float(signal_line.iloc[-1])
        hist_v = float(hist.iloc[-1])
        upper, mid, lower = _calc_bollinger(close)
        ma5 = float(close.rolling(window=5).mean().iloc[-1])
        ma20 = float(close.rolling(window=20).mean().iloc[-1])
        ma60 = float(close.rolling(window=60).mean().iloc[-1]) if len(close) >= 60 else float(close.mean())

        vol_series = df["Volume"] if "Volume" in df.columns else None
        vol_line = "Volume=unavailable"
        if vol_series is not None and len(vol_series) > 0:
            cur_vol = float(vol_series.iloc[-1])
            avg_vol20 = float(vol_series.tail(20).mean())
            vol_ratio = (cur_vol / avg_vol20 * 100) if avg_vol20 > 0 else 0.0
            vol_line = f"Volume={cur_vol:,.0f}, Avg20Vol={avg_vol20:,.0f} ({vol_ratio:.1f}%)"

        lines = [
            f"[{company_name} ({ticker_code}) technical]",
            f"close={current:.2f}, change={change:+.2f} ({change_pct:+.2f}%)",
            f"RSI14={rsi_val:.2f}",
            f"MACD={macd_v:.4f}, SIGNAL={sig_v:.4f}, HIST={hist_v:.4f}",
            f"BB_UPPER={float(upper.iloc[-1]):.2f}, BB_MID={float(mid.iloc[-1]):.2f}, BB_LOWER={float(lower.iloc[-1]):.2f}",
            f"MA5={ma5:.2f}, MA20={ma20:.2f}, MA60={ma60:.2f}",
            vol_line,
            "Use only the values above. State the exact stock name and ticker. No investment advice.",
        ]
        return "\n".join(lines), None
    except Exception as exc:
        return None, f"yfinance analysis error: {exc}"
