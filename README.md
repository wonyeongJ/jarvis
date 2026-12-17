# Jarvis: 업무용 데스크톱 비서

Jarvis는 Windows 환경에서 업무 효율을 높여주는 개인용 AI 도우미입니다. 사내 규정 확인부터 PC 내 파일 검색, 실시간 정보 확인까지 한곳에서 처리합니다.

![Jarvis Main Screenshot](assets/images/main_screenshot.png)

## 📌 1. 프로젝트 개요

**Jarvis**는 흩어져 있는 정보(사내 PDF 규정, 로컬 파일, 웹 실시간 데이터)를 하나로 연결해 주는 어시스턴트입니다. 단순히 챗봇과 대화하는 것을 넘어, 실제 업무에 필요한 데이터를 즉시 찾아주는 데 초점을 맞췄습니다.

### 주요 기능

- 🤖 **하이브리드 에이전트 루프 (Gemini + Ollama Tool Calling)**: Gemini (`gemini-3.5-flash-lite` 기본 · `gemini-4-hydrogen` 선택 가능)와 로컬 Ollama 모델(`qwen3.5:9b`, `gemma4:e4b` 등) 모두 통합 **22종 도구**(주가·날씨·자동 위치 감지·관심 종목·웹 검색·RAG·PC 파일·일정 등록/조회/수정/삭제·장기 기억·파일 저장·클립보드·URL/앱 실행)를 자율 호출합니다. 또한 Gemini 일시 장애(`500/502/503/504`) 시 취소 가능한 자동 재시도 후 Ollama 폴백, 도구 루프 텍스트 합성 폴백, 빈 대기 문구 차단까지 지원합니다.
- 🖼️ **멀티모달 이미지·스크린샷 분석**: 입력창에서 `Ctrl+V`로 스크린샷을 바로 붙여넣거나 `🖼️` 버튼으로 이미지를 첨부해 화면 오류·차트·문서를 분석할 수 있습니다.
- 🧠 **유기적 장기 기억 & 일정 등록·수정·알림**: `"내가 8시 출근이야"` 같은 생활·업무 기준을 대화 중 자연스럽게 기억(`remember_fact` → `data/memory/memory.json`)하고, 후속 번호 참조(`"2번 연차는 8시야"`)로 기존 일정을 바로 수정(`update_schedule`)하며, 지정 시각에 Windows 트레이 푸시 알림을 띄웁니다.
- 🎤 **음성 대화 (STT + TTS) & 아크 리액터 HUD**: `🎤` 마이크로 음성 입력(Gemini STT)을 받고 `🔊/🔇` 버튼으로 Windows TTS 음성 출력을 제어하며, 좌측 하단 홀로그램 코어(`JarvisCoreVisualizer`)가 상태에 맞춰 반응합니다.
- ⌨️ **트레이 상주 & 전역 단축키**: 창을 닫아도 시스템 트레이에서 백그라운드 대기하며, `Ctrl+Shift+J`(또는 `.env` `JARVIS_HOTKEY=alt+space` 설정)로 언제든 즉시 호출할 수 있습니다.
- 📚 **사내 문서 RAG & PC 초고속 검색**: DOCX·PDF·Markdown 사내 규정 검색과 Everything 기반 PC 파일 검색/요약을 제공하며, 대시보드의 `☀️ 오늘의 브리핑` 버튼으로 일정·날씨·증시 요약을 한 번에 받아볼 수 있습니다. PC 파일 검색 결과 직후가 아닌 일반 대화에서는 `"2번 ..."` 문구가 파일 명령으로 오인되지 않도록 문맥을 구분합니다.
- 📈 **실시간 증시 & 뉴스 통합 분석**: 국내 종목/지수(코스피·코스닥)는 네이버 증권 실시간 API(`0지연`)로 즉시 조회하고, `yfinance` 기술적 지표(RSI, MACD, 볼린저밴드, MA5/20/60, 거래량 비율)와 네이버 종목 뉴스·Google News 한국어 RSS(KST 최신순)를 결합해 분석합니다.
- 💬 **가독성 중심 채팅 UI & 진단 로그**: 어시스턴트 응답의 마크다운 목록(`cuddled-lists`) 및 단일 줄바꿈(`break-on-newline`)을 깔끔하게 렌더링하며, 긴 사용자 질문은 자동 접힘 토글(`▼ 전체 보기 / ▲ 접기`)로 정리되고 실행 로그는 `data/logs/jarvis.log`에 회전 저장됩니다.

### 🛠️ 사용한 기술 (Tech Stack)

**Core & GUI**

- **Python 3.12.2 / PyQt5**: 메인 로직 및 Hologram Blueprint HUD 데스크톱 인터페이스 구현
- **PyQt5.QtMultimedia / Windows System.Speech (SAPI)**: 마이크 음성 녹음 및 비동기 TTS 음성 출력
- **ctypes (Windows `RegisterHotKey`)**: 시스템 트레이 상주 및 전역 단축키 호출
- **Pillow (`PIL`) / QThreadPool**: 이미지 첨부 처리 및 비동기 마크다운 렌더링으로 UI 버벅임 방지

**AI & NLP**

- **Gemini (`gemini-3.5-flash-lite` / `gemini-4-hydrogen`)**: 메인 언어 모델 코어 (API 연동). 평상시에는 토큰 효율이 높은 `gemini-3.5-flash-lite`를 기본으로 사용하고, 고난도 코딩·추론 시 드롭다운에서 `gemini-4-hydrogen`으로 전환할 수 있습니다.
- **Ollama (`gemma4:e4b` / `qwen3.5:9b`)**: 오프라인/로컬용 언어 모델. `OLLAMA_NUM_CTX`, `OLLAMA_NUM_PREDICT`, `OLLAMA_THINK` 환경변수로 컨텍스트·생성 길이·Thinking 모드를 제어하며, 설치된 로컬 모델을 상단 드롭다운에서 바로 선택할 수 있습니다.
- **ChromaDB**: 문서 검색을 위한 벡터 데이터베이스
- **SentenceTransformers**: 텍스트 문맥 분석 및 실시간 임베딩

**데이터 수집**

- **Everything**: 윈도우 파일 시스템 기반의 고속 탐색 엔진
- **Naver Finance API / Google News RSS**: 국내 실시간 주가·지수·종목 뉴스 및 한국어 최신 이슈 수집
- **BeautifulSoup4 / Open-Meteo / yfinance / Tavily API**: 날씨·일기예보, 기술적 지표 및 글로벌 웹 검색 연동

---

## 🚀 2. 시작하기

### 🥇 일반 사용자용 (실행 파일)

개발 환경 설정이 번거롭다면 빌드된 파일을 바로 사용하세요.

1. **Ollama (선택)**: `https://ollama.com`에서 다운로드 후 터미널에서 `ollama pull gemma4:e4b` (또는 `ollama pull qwen3.5:9b`) 실행 (로컬 모델 사용 시에만 필요)
2. **Jarvis 실행**: 배포 폴더 내의 `jarvis.exe` 실행 (앱 시작 시 전용 Everything 인스턴스가 백그라운드에서 사용자·드라이브 폴더 인덱싱을 자동 준비합니다)

### 🥈 개발자용 (소스 구현)

직접 코드를 수정하거나 기능을 확장하고 싶다면 아래 과정을 따르세요.

```powershell
# 1. 가상환경 및 패키지 설치
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt

# 2. 환경 설정
copy .env.example .env  # .env 파일에 필요한 API Key 입력

# 3. 앱 실행
python scripts\jarvis.py

# 4. 회귀 테스트 실행
$env:QT_QPA_PLATFORM="offscreen"; $env:PYTHONPATH="src"; python -m unittest discover -s tests -v
```

---

## 👤 3. 주요 활용 가이드

- **웹 검색 · 날씨 · 실시간 이슈**: `"세종 일기예보 알려줘"`, `"리가켐바이오 급등 이유 알아와"`처럼 질문하면 네이버 뉴스·Google News RSS·Open-Meteo 예보를 결합해 최신 KST 기준으로 정리합니다.
- **주식 지표 확인**: "`삼성중공업 분석해줘`", "`NVDA 주가 알려줘`" 등으로 질문하면 실시간 시세·등락률과 RSI·MACD·볼린저밴드·이동평균·거래량 지표를 계산해 해석합니다.
- **사내 문서 질문 (RAG)**: `"회사 연차 규정 알려줘"`처럼 `data/documents` 폴더의 DOCX 표 데이터와 PDF·Markdown 규정을 바탕으로 근거를 찾아줍니다.
- **PC 파일 검색 · 읽기**: `"내 PC에서 회의록 찾아서 요약해줘"`처럼 Everything으로 파일을 찾고 PDF·DOCX·텍스트 내용까지 바로 읽어 요약합니다.
- **유기적 일정 등록·수정 & Windows 푸시**: `"12월 24일 연차 등록해줘"` 후 `"2번 연차는 8시야. 내가 8시 출근이야"`처럼 자연스럽게 이어 말하면 기존 일정을 수정(`update_schedule`)하고 출근 시간도 장기 기억에 저장합니다. 지정 시각에는 Windows 트레이 푸시 알림이 뜹니다.
- **스크린샷 · 이미지 질문**: 에러 화면이나 문서를 캡처한 뒤 입력창에 `Ctrl+V`로 붙여넣거나 `🖼️` 버튼으로 첨부해 바로 분석을 요청할 수 있습니다.
- **장기 기억 · 관심 종목 · 실행 도구**: `"관심 종목에 삼성중공업 넣어줘"`, `"삼성전자 빼줘"`로 관심 종목 리스트를 관리하고, `"내 위치 기억해줘"`, `"summary.md로 저장해줘"` 같은 지시를 직접 실행합니다.
- **음성 대화 & 오늘의 브리핑 & 전역 단축키**: `🎤` 마이크로 음성 입력, `🔊/🔇` 버튼으로 음성 답변을 제어하고, 대시보드 상단 **`☀️ 오늘의 브리핑`** 버튼(일정·현재 위치 날씨·관심 종목 시세 요약)과 **`Ctrl+Shift+J`** 전역 단축키로 언제든 Jarvis를 활용할 수 있습니다.

---

## 🤖 3.5. Gemini & 로컬 LLM 모델 연동

로컬 AI 모델(`gemma4:e4b`, `qwen3.5:9b`) 외에도 Google의 **Gemini (`gemini-3.5-flash-lite`, `gemini-4-hydrogen`)** 클라우드 모델을 사용할 수 있습니다.

1. **API 키 발급**: [Google AI Studio](https://aistudio.google.com/)에서 API 키를 발급받습니다.
2. **환경변수 등록**: 프로젝트 루트의 `.env` 파일에 발급받은 키와 로컬 모델 옵션을 기입합니다.
   ```env
   GEMINI_API_KEY=AIzaSy...
   LLM_PROVIDER=gemini
   OLLAMA_MODEL_NAME=gemma4:e4b
   OLLAMA_NUM_CTX=4096
   OLLAMA_NUM_PREDICT=1024
   OLLAMA_THINK=false
   JARVIS_HOTKEY=ctrl+shift+j  # 또는 alt+space
   ```
3. **모델 스위칭**: Jarvis 앱 실행 후 우측 상단의 모델 선택 드롭다운에서 설치된 **로컬 Ollama 모델** 또는 **`Gemini (gemini-3.5-flash-lite) (API)` / `Gemini (gemini-4-hydrogen) (API)`**를 실시간으로 전환하며 대화할 수 있습니다. Gemini 5xx 일시 장애 시 최대 2회 자동 재시도한 뒤에도 실패하거나 한도를 초과하면 로컬 모델로 안전하게 전환됩니다.

---

## 💻 4. 개발자 참고 사항

### 저장소 및 폴더 구조

```text
Root/
├── jarvis.py                 # 루트 호환 실행 진입점 (scripts/jarvis.py 위임)
├── src/                      # 메인 소스 코드
│   ├── app/                  # 메인 창, 응답 워커, Gemini/Ollama 에이전트, 22종 도구 및 컨트롤러
│   │   ├── main_window.py
│   │   ├── chat_response_worker.py
│   │   ├── gemini_agent.py
│   │   ├── ollama_agent.py
│   │   ├── agent_tools.py
│   │   ├── tray_hotkey_controller.py
│   │   ├── voice_controller.py
│   │   ├── attachment_controller.py
│   │   ├── chat_session.py
│   │   └── chat_stream_state.py
│   ├── core/                 # 로그, 설정(.env), 프롬프트, JSON 저장소, 경로, 요청 라우팅, RAG 코어
│   │   ├── app_logger.py
│   │   ├── json_store.py
│   │   ├── prompts.py
│   │   ├── settings.py
│   │   ├── paths.py
│   │   ├── request_routing.py
│   │   └── rag_ingestion.py / rag_retrieval.py / rag_runtime.py
│   ├── services/             # 장기 기억, 일정, 위치 감지, 관심 종목, 음성(STT/TTS), 날씨, 주식, PC/웹/문서 검색
│   │   ├── document_search_service.py
│   │   ├── file_action_service.py
│   │   ├── forecast_service.py
│   │   ├── local_file_search_service.py
│   │   ├── location_service.py
│   │   ├── memory_service.py
│   │   ├── schedule_service.py
│   │   ├── search_facade.py
│   │   ├── stock_analysis_service.py
│   │   ├── voice_service.py
│   │   ├── watchlist_service.py
│   │   ├── weather_formatter.py
│   │   └── web_search_service.py
│   ├── repositories/         # 채팅 로그 및 이력 저장소
│   ├── ui/                   # UI 빌더, 홀로그램 코어 HUD, 채팅 위젯, 마크다운 렌더러, 스타일
│   │   ├── main_window_builder.py
│   │   ├── hud_widgets.py
│   │   ├── chat_widgets.py
│   │   ├── markdown_renderer.py
│   │   └── styles.py
│   └── rag/                  # 문서 색인 및 RAG 워커 스크립트
├── tests/                    # 단위·워커·헤드리스 UI 회귀 테스트 스위트 (24개 테스트)
│   ├── test_services.py
│   ├── test_agent_worker.py
│   └── test_ui_offscreen.py
├── data/                     # 사용자 데이터 (Git 제외)
│   ├── documents/            # 학습용 사내 문서(PDF/DOCX/MD) 원본
│   ├── vectordb/             # 분석된 문서 조각 데이터 (Chroma DB)
│   ├── model_cache/          # 오프라인 구동을 위한 AI 모델 캐시
│   ├── chats/                # 대화 이력 및 첨부 이미지(`attachments/`)
│   ├── memory/               # 영구 장기 기억 (`memory.json`)
│   ├── watchlist/            # 관심 주식 종목 (`watchlist.json`)
│   ├── schedules/            # 일정 및 알림 상태 (`schedules.json`)
│   └── logs/                 # 회전 애플리케이션 로그 (`jarvis.log`)
├── assets/                   # 아이콘 및 Everything 검색 엔진 본체
├── scripts/                  # 앱 실행 및 빌드용 배치 파일
└── packaging/                # PyInstaller 실행 파일(exe) 빌드 설정
```

### 문서 갱신 방법 (RAG)

사내 규정이 바뀌어 PDF/문서를 새로 넣었다면 아래 두 가지 방법 중 하나로 재색인할 수 있습니다.

1. `data/documents` 폴더에 새 문서 업로드
2. Jarvis **홈 대시보드 우측 상단의 `🔄 RAG 재색인` 버튼** 클릭 (또는 터미널에서 `python src/rag/ingest.py` 실행)

---

## 📦 5. 최적화 및 배포 관리

### 실행 파일(.exe) 빌드

현재 작동이 확인된 소스코드와 최신 데이터를 모아 실행 파일을 생성합니다.

```powershell
# 빠른 로컬 재빌드 (ZIP 생략, 기존 dist\jarvis\data 일정·채팅·기억 자동 보존)
scripts\build_jarvis.bat

# 배포용 ZIP 패키지(jarvis_package.zip)까지 생성
scripts\build_jarvis.bat --zip
```

빌드가 완료되면 `dist\jarvis\jarvis.exe`가 생성되며, `--zip` 옵션을 줄 때만 루트 폴더에 `jarvis_package.zip`이 만들어집니다.

### 빌드 속도 및 용량 팁

- [jarvis.spec](packaging/jarvis.spec)에서 미사용 `transformers` 모델 아키텍처·Qt QML/Quick DLL·개발/테스트 패키지를 제외해 분석 및 번들 용량을 최적화했습니다.
- 앱 용량의 대부분(약 450MB)은 오프라인 텍스트 분석을 위한 모델 캐시(`data\model_cache`)입니다. 100% 로컬 구동을 위해 필요한 구성 요소입니다.
- `build` 폴더를 유지하면 재빌드 시간을 단축할 수 있습니다.
- 백신 프로그램이 `dist`나 `build` 폴더를 실시간 검사할 경우 빌드 속도가 느려질 수 있으니 예외 등록을 권장합니다.

---

## ❓ 6. 자주 묻는 질문 (FAQ)

**Q. 답변이 너무 느리거나 화면이 멈춰요.**

- 마크다운 변환과 타이핑 애니메이션은 백그라운드 비동기로 처리되어 UI 응답성을 유지합니다.
- Gemini API 일시 혼잡(`500/502/503/504`) 시 최대 2회 자동 재시도 후 로컬 Ollama로 자동 전환되며, 응답이 계속 느리다면 Ollama 실행 상태 및 시스템 리소스를 확인하거나 `data/logs/jarvis.log`에서 지연 원인을 바로 확인할 수 있습니다.

**Q. PC 파일 검색이 `인덱싱 중` 또는 `비활성`으로 뜹니다.**

- Jarvis는 사용자의 기존 `Everything.exe`와 충돌하지 않도록 `-instance Jarvis` 독립 인스턴스로 HTTP 서버(기본 포트 `8888`)를 실행해 UAC 권한 팝업 없이 사용자·드라이브 폴더를 자동 인덱싱합니다.
- 초기 색인이 잠시 걸릴 수 있으며, 완료되지 않으면 상단 배지를 클릭해 바로 재시도할 수 있습니다. 이미 실행 중인 개인 Everything에서 HTTP 서버(포트 `8888`)를 켜두어도 바로 연동됩니다.

**Q. 사내 문서를 물어봐도 엉뚱한 대답을 합니다.**

- 문서를 수정한 뒤 홈 대시보드의 **`🔄 RAG 재색인`** 버튼을 눌렀는지(또는 `ingest.py`를 실행했는지) 확인해 주세요. 최신 데이터가 벡터 DB에 반영되지 않았을 가능성이 큽니다.

**Q. 창 닫기(`X`)를 눌렀는데 트레이에 계속 남아 있습니다.**

- 등록된 일정 Windows 푸시 알림과 전역 단축키(`Ctrl+Shift+J`) 호출을 유지하기 위해 기본 닫기는 시스템 트레이 최소화로 동작합니다. 완전히 종료하려면 트레이 아이콘을 우클릭한 뒤 **`완전 종료`**를 선택해 주세요.

**Q. `🎤` 음성 입력이 동작하지 않거나 녹음 오류가 납니다.**

- Windows 개인정보 설정에서 앱의 마이크 접근 권한이 켜져 있는지 확인해 주세요. 음성 받아쓰기(STT)에는 `.env`의 `GEMINI_API_KEY`가 필요하며, 장치 샘플레이트는 자동으로 협상됩니다.

**Q. 왜 LangChain 같은 프레임워크를 쓰지 않았나요?**

- **빌드 경량화**: 무거운 프레임워크 의존성을 배제해 PyInstaller 실행 파일 용량과 빌드 시간을 최소화했습니다.
- **에이전트 루프 직접 제어**: 22종 도구의 Gemini·Ollama Native Tool Calling 루프를 직접 구현해 일시 장애(`5xx`) 재시도, 도구 중복 호출 차단, 텍스트 합성 폴백, 로컬 모델 자동 전환까지 세밀하게 제어할 수 있습니다.
- **투명한 디버깅 및 테스트**: 외부 추상화 계층 없이 요청·도구·응답 흐름이 코드에 그대로 드러나 단위·회귀 테스트(`tests/`)와 장애 추적이 용이합니다.

---

## 🤖 7. 개발 회고 (AI-Assisted Development)

Jarvis는 초기 아이디어를 빠르게 프로토타이핑하는 단계부터 실제 일상 업무에 투입하며 겪은 예외 상황 디버깅, 모듈 분리 리팩토링, 헤드리스 UI·단위 회귀 테스트 구축까지 AI 에이전트와 협업해 발전시켜 온 프로젝트입니다.

- **빠른 구현보다 중요한 것은 검증과 구조화**: AI는 기능을 순식간에 만들어 주지만, 실사용 환경에서 마주치는 엣지 케이스(외부 API 지연·오류, 다중 턴 문맥 충돌, 레거시 누적)를 잡아내고 테스트와 모듈 경계를 정리하는 일은 결국 사람의 기준과 판단에서 출발합니다.
- **무료 환경의 현실적 최적점과 확장성**: 원래는 요청 난이도에 따라 모델을 자동 배분하는 오케스트레이터 구조까지 고민했지만, 무료 API의 호출 한도(RPM/RPD)와 로컬 PC 자원을 고려하면 호출을 여러 번 쪼개는 것보다 경량 기본 모델 + 필요 시 수동 전환 + 장애 시 로컬 폴백 구조가 가장 실용적인 최적점이었습니다. 대신 설정(`.env`)·프롬프트(`core/prompts.py`)·에이전트 엔진(`gemini_agent.py`, `ollama_agent.py`)·도구(`agent_tools.py`)를 깔끔히 분리해 두어, 향후 유료 API나 고성능 환경으로 넘어갈 때 자동 오케스트레이터 계층을 바로 얹을 수 있는 기반을 갖춰 두었습니다.

> **"AI는 가속 페달일 뿐, 핸들은 여전히 사람이 잡아야 합니다."**
