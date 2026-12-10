"""Stock quote/analysis service built on yfinance.

This module keeps stock parsing deterministic:
- price lookup requests -> direct quote text
- analysis/prediction requests -> technical indicators for LLM
"""
from __future__ import annotations

import importlib
import re
import subprocess
import sys
from typing import Optional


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
    "카카오": ("035720.KQ", "카카오"),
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
    ]
    for word in noise_words:
        cleaned = re.sub(re.escape(word), " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"[?!.,\"'()]", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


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


def _resolve_ticker(query: str, yf=None) -> tuple[Optional[str], Optional[str]]:
    q_lower = (query or "").lower().replace(" ", "")
    for name in sorted(KOREAN_STOCK_MAP, key=len, reverse=True):
        if name.replace(" ", "") in q_lower:
            return KOREAN_STOCK_MAP[name]

    # 단독 '삼성' 토큰(예: '삼성 주가')만 삼성전자로 해석 ('삼성중공업' 등 오매칭 방지)
    if re.search(r"(?<![가-힣a-zA-Z0-9])삼성(?![가-힣a-zA-Z0-9])", query or ""):
        return ("005930.KS", "삼성전자")

    if yf is not None:
        return _search_ticker_online(query, yf)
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


def run_stock_quote(query: str) -> tuple[Optional[str], Optional[str]]:
    yf, import_error = _import_yfinance()
    if import_error:
        return None, import_error

    ticker_code, company_name = _resolve_ticker(query, yf=yf)
    if not ticker_code:
        return None, "종목명을 인식하지 못했습니다. 예: '삼성전자 주가 알려줘'"

    try:
        df = yf.Ticker(ticker_code).history(period="5d", interval="1d")
        if df.empty:
            return None, "가격 데이터를 가져오지 못했습니다."

        close = df["Close"]
        
        is_yesterday = "어제" in query or "전일" in query
        is_day_before = "그제" in query or "그저께" in query
        
        if is_day_before and len(close) > 3:
            target_date = df.index[-3].strftime('%Y-%m-%d')
            current = float(close.iloc[-3])
            prev = float(close.iloc[-4])
            time_label = f"그제({target_date}) 종가"
        elif is_yesterday and len(close) > 2:
            target_date = df.index[-2].strftime('%Y-%m-%d')
            current = float(close.iloc[-2])
            prev = float(close.iloc[-3])
            time_label = f"어제({target_date}) 종가"
        else:
            current = float(close.iloc[-1])
            prev = float(close.iloc[-2]) if len(close) > 1 else current
            time_label = "현재가(최근 종가)"

        change = current - prev
        change_pct = (change / prev * 100) if prev else 0.0

        is_us = ticker_code.isalpha() and len(ticker_code) <= 5 and not ticker_code.startswith("^")
        if is_us:
            price = f"${current:,.2f}"
            delta = f"{change:+.2f}"
        else:
            price = f"{current:,.0f}원"
            delta = f"{change:+,.0f}원"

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
    if import_error:
        return None, import_error

    ticker_code, company_name = _resolve_ticker(query, yf=yf)
    if not ticker_code:
        return None, "종목명을 인식하지 못했습니다. 예: '삼성전자 주가 예상해줘'"

    try:
        df = yf.Ticker(ticker_code).history(period="3mo")
        if df.empty:
            return None, "가격 데이터를 가져오지 못했습니다."

        close = df["Close"]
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
