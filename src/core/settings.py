"""애플리케이션 환경설정을 읽는 공용 모듈입니다.

민감정보나 환경별 설정값을 소스코드에 직접 넣지 않고
프로젝트 루트의 .env 파일에서 읽어오도록 합니다.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None


PROJECT_ROOT = Path(__file__).resolve().parents[2]
_ENV_LOADED = False


DEFAULT_OLLAMA_MODEL_NAME = "gemma4:e4b"
DEFAULT_OLLAMA_NUM_CTX = 4096
DEFAULT_OLLAMA_NUM_PREDICT = 1024
DEFAULT_GEMINI_MODEL_NAME = "gemini-3.5-flash-lite"
DEFAULT_GEMINI_MODELS = ("gemini-3.5-flash-lite", "gemini-4-hydrogen")
DEFAULT_EVERYTHING_PORT = 8888
DEFAULT_RAG_COLLECTION_NAME = "jarvis_docs"
DEFAULT_RAG_EMBEDDING_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"
DEFAULT_JARVIS_HOTKEY = "ctrl+shift+j"


def _iter_env_paths():
    """실행 환경에 따라 우선순위가 있는 .env 후보 경로를 반환합니다."""
    candidates = []

    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / ".env")
        if hasattr(sys, "_MEIPASS"):
            candidates.append(Path(sys._MEIPASS) / ".env")

    candidates.append(PROJECT_ROOT / ".env")

    seen = set()
    for candidate in candidates:
        normalized = str(candidate.resolve()) if candidate.exists() else str(candidate)
        if normalized in seen:
            continue
        seen.add(normalized)
        yield candidate


def load_app_env():
    """앱 전체에서 .env 를 한 번만 읽도록 보장합니다."""
    global _ENV_LOADED
    if _ENV_LOADED:
        return

    if load_dotenv is not None:
        for env_path in _iter_env_paths():
            if env_path.exists():
                load_dotenv(env_path)
                break

    _ENV_LOADED = True


def get_env(name: str, default: str | None = None):
    """문자열 형태의 환경변수 값을 반환합니다."""
    load_app_env()
    return os.getenv(name, default)


def get_int_env(name: str, default: int) -> int:
    """정수형 환경변수를 읽고 실패하면 기본값을 반환합니다."""
    value = get_env(name)
    if value in (None, ""):
        return default
    try:
        return int(value)
    except ValueError:
        return default


def get_ollama_model_name() -> str:
    """Ollama 모델명을 반환합니다."""
    return get_env("OLLAMA_MODEL_NAME", DEFAULT_OLLAMA_MODEL_NAME)


def get_ollama_num_ctx() -> int:
    """Ollama 컨텍스트 윈도우 크기를 반환합니다."""
    return get_int_env("OLLAMA_NUM_CTX", DEFAULT_OLLAMA_NUM_CTX)


def get_ollama_num_predict() -> int:
    """Ollama 최대 생성 토큰 수를 반환합니다."""
    return get_int_env("OLLAMA_NUM_PREDICT", DEFAULT_OLLAMA_NUM_PREDICT)


def get_ollama_think_enabled() -> bool:
    """Thinking 지원 Ollama 모델의 추론 모드 활성화 여부를 반환합니다."""
    value = (get_env("OLLAMA_THINK", "false") or "false").strip().lower()
    return value in ("1", "true", "yes", "on")


def get_everything_port() -> int:
    """Everything HTTP 포트를 반환합니다."""
    return get_int_env("EVERYTHING_PORT", DEFAULT_EVERYTHING_PORT)


def get_rag_collection_name() -> str:
    """Chroma 컬렉션 이름을 반환합니다."""
    return get_env("RAG_COLLECTION_NAME", DEFAULT_RAG_COLLECTION_NAME)


def get_rag_embedding_model() -> str:
    """RAG 임베딩 모델명을 반환합니다."""
    return get_env("RAG_EMBEDDING_MODEL", DEFAULT_RAG_EMBEDDING_MODEL)


def get_gemini_api_key() -> str | None:
    """Google Gemini API 키를 반환합니다."""
    return get_env("GEMINI_API_KEY")


def get_gemini_model_name() -> str:
    """사용할 기본 Gemini 모델명을 반환합니다."""
    return (get_env("GEMINI_MODEL_NAME", DEFAULT_GEMINI_MODEL_NAME) or DEFAULT_GEMINI_MODEL_NAME).strip()


def get_gemini_model_choices() -> list[str]:
    """상단 드롭다운에 표시할 중복 없는 Gemini 모델 목록을 반환합니다."""
    choices: list[str] = []
    for candidate in (get_gemini_model_name(), *DEFAULT_GEMINI_MODELS):
        clean = (candidate or "").strip()
        if clean and clean not in choices:
            choices.append(clean)
    return choices


def get_default_llm_provider() -> str:
    """기본 LLM Provider를 반환합니다 (ollama 또는 gemini)."""
    return get_env("LLM_PROVIDER", "ollama")


def get_jarvis_hotkey() -> str:
    """전역 호출 단축키 설정을 반환합니다 (기본 ctrl+shift+j)."""
    return (get_env("JARVIS_HOTKEY", DEFAULT_JARVIS_HOTKEY) or DEFAULT_JARVIS_HOTKEY).strip().lower()

