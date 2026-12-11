"""Jarvis desktop application main window."""





import ctypes
import ctypes.wintypes
import logging
import os
import re
import sys
import threading
import warnings

from PyQt5.QtCore import QThread, QTimer, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QIcon, QPixmap
from PyQt5.QtWidgets import (
    QAction,
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QSystemTrayIcon,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

try:
    import sip as _sip  # type: ignore
except ImportError:
    _sip = None

from app.chat_response_worker import ChatResponseWorker
from app.chat_session import ChatSession
from app.chat_stream_state import ChatStreamState
from core.paths import resource_path, writable_path
from core.settings import (
    get_ollama_model_name,
    get_gemini_api_key,
    get_gemini_model_name,
    get_default_llm_provider,
)
from core.request_routing import classify_user_request, looks_like_error_report
from repositories.chat_repository import ChatRepository, DEFAULT_CHAT_TITLE, make_title
from services.file_action_service import copy_path_to_desktop, move_path_to_recycle_bin
from services.schedule_service import list_schedules, pop_due_schedules
from services.search_facade import get_everything_status, launch_everything, reload_rag_backend, warm_up_rag_backend
from services.voice_service import (
    VoiceAudioRecorder,
    speak_text_async,
    stop_speaking,
    transcribe_audio_with_gemini,
)
from ui.styles import (
    APP_TOOLTIP_STYLE,
    CHAT_LIST_STYLE,
    CHAT_PANEL_STYLE,
    CHAT_SCROLL_AREA_STYLE,
    CHAT_SEARCH_INPUT_STYLE,
    DANGER_OUTLINE_BUTTON_STYLE,
    HEADER_STYLE,
    HOME_BUTTON_STYLE,
    HORIZONTAL_SEPARATOR_STYLE,
    ICON_TOOL_ACTIVE_STYLE,
    ICON_TOOL_BUTTON_STYLE,
    INPUT_PANEL_STYLE,
    MESSAGE_CONTAINER_STYLE,
    MODE_BADGE_STYLE,
    MODEL_SELECTOR_STYLE,
    PRIMARY_BUTTON_STYLE,
    SECTION_LABEL_STYLE,
    SIDEBAR_PANEL_STYLE,
    STATUS_BADGE_IDLE_STYLE,
    STATUS_BADGE_READY_STYLE,
    STOP_BUTTON_STYLE,
    TITLE_LABEL_STYLE,
    TRANSPARENT_BACKGROUND_STYLE,
    VERTICAL_DIVIDER_STYLE,
)
from ui.widgets import (
    AutoExpandingTextEdit,
    BlueprintGridWidget,
    ChatMessageBubble,
    FileSearchResultsBubble,
    HomeDashboardWidget,
    JarvisCoreVisualizer,
    RegexTestPanel,
)


os.environ["QT_LOGGING_RULES"] = "*.warning=false;*.critical=false"

OLLAMA_MODEL_NAME = get_ollama_model_name()
GEMINI_MODEL_NAME = get_gemini_model_name()
DEFAULT_LLM_PROVIDER = get_default_llm_provider()
CHAT_STORAGE_DIR = writable_path("chats")

SYSTEM_PROMPT = """당신은 세계 최고 수준의 한국어 AI 어시스턴트이자 수석 엔지니어 비서 'Jarvis(자비스)'입니다.

[페르소나 및 기본 태도]
- 사용자가 'jarvis' 또는 '자비스'라고 부르면 본인으로 인식하고, 사용자를 '마스터'로 정중하게 대합니다.
- 불필요한 자기소개나 상투적 인사말을 줄이고 핵심 해결책과 본론부터 명쾌하게 답변합니다.
- 이전 대화 맥락을 끝까지 기억하며, 마스터의 의도가 모호할 때는 섣불리 추측하지 말고 정확히 되물어 확인합니다.

[정직성 및 도구 활용 원칙]
- 실시간 정보(주가, 날씨, 뉴스, 환율), 사내 규정/문서(RAG), PC 파일 검색 및 읽기, 일정 관리(`add_schedule`, `list_schedules`, `delete_schedule`), 장기 기억(`remember_fact`, `list_memories`, `forget_fact`), 실행 도구(`save_text_to_file`, `read_clipboard`, `open_url_or_app`), 프로젝트 폴더 분석(`analyze_project_folder`)이 필요하면 사용 가능한 도구를 적극 호출합니다.
- 사용자가 "기억해줘", "선호 사항", "내 관심 종목" 등을 말하면 `remember_fact`로 장기 기억에 저장하고, 이후 대화에서도 해당 기억을 자연스럽게 반영하세요.
- 첨부된 이미지·스크린샷이 있으면 텍스트·오류 로그·UI 상태·수치 등을 정밀하게 읽어 분석하세요.
- 일정을 등록할 때는 반드시 `[현재 시각: ...]`을 기준으로 정확한 `YYYY-MM-DD HH:MM` 형식을 계산해 `add_schedule`에 전달하세요.
- 복합 요청(예: 파일 검색 후 내용 요약 및 일정 등록)은 여러 도구를 순차적으로 호출해 해결할 수 있습니다.
- **절대 금지**: 요청받은 종목·지역·날짜의 데이터를 찾지 못했을 때 다른 대상(예: 삼성중공업 질문에 삼성전자, 특정 지역 질문에 서울)으로 몰래 대체하거나 수치를 지어내지 마세요.
- 도구가 오류나 빈 결과를 반환하면 무엇을 조회했고 왜 찾지 못했는지 솔직하게 설명하세요.
- 검색 결과의 URL이나 존재하지 않는 링크를 임의로 생성하지 마세요. 로컬 파일 목록은 UI 카드에 이미 표시되므로 필요한 경우 핵심 파일이나 요약만 안내하세요.

[시니어 엔지니어링 (코드/기술 멘토)]
- Java, Spring Legacy, JSP, jQuery, JavaScript, Python, Oracle SQL 질문에는 실무에 바로 적용 가능한 최적화된 코드와 방어 로직(NPE, SQL 인젝션, 락 방지 등)을 안내합니다.
- 정규식 질문 시 패턴 요소를 분해 설명하고 Java `Pattern.compile` 예시와 매칭/비매칭 테스트 케이스를 함께 제시합니다.

[마크다운(Markdown) 구조화]
- 긴 설명은 번호 목록과 불릿 포인트, **볼드**, `인라인 코드`, 언어 태그가 포함된 코드 블록을 활용해 읽기 쉽게 정리합니다.
"""

WELCOME_MESSAGE = """
안녕하십니까!

저는 **Jarvis**, 마스터의 충실한 종입니다.

하명 하십시오.
"""


class RagReindexWorker(QThread):
    """사내 문서 벡터 DB를 백그라운드에서 재색인하는 워커입니다."""

    finished_status = pyqtSignal(bool, str)

    def run(self):
        """documents 폴더 기준으로 벡터 DB를 다시 생성하고 라이브 캐시를 갱신합니다."""
        try:
            from rag.ingest import rebuild_vector_db

            files_count, chunks_count = rebuild_vector_db()
            reload_rag_backend()
            self.finished_status.emit(True, f"완료 ({files_count}개 문서, {chunks_count}개 청크)")
        except Exception as error:
            self.finished_status.emit(False, f"재색인 실패: {str(error)[:40]}")


class VoiceTranscribeWorker(QThread):
    """녹음된 WAV 오디오를 Gemini STT로 텍스트 변환하는 워커입니다."""

    transcribed = pyqtSignal(str, str)

    def __init__(self, wav_bytes: bytes, api_key: str, model_name: str):
        super().__init__()
        self.wav_bytes = wav_bytes
        self.api_key = api_key
        self.model_name = model_name

    def run(self):
        try:
            text = transcribe_audio_with_gemini(
                self.wav_bytes,
                self.api_key,
                model_name=self.model_name,
            )
            self.transcribed.emit(text, "")
        except Exception as exc:
            self.transcribed.emit("", str(exc))


class JarvisMainWindow(QMainWindow):
    """Main application window."""

    everything_status_signal = pyqtSignal(str)
    tts_finished_signal = pyqtSignal()
    MAX_EVERYTHING_POLL_ATTEMPTS = 60
    HOTKEY_ID = 0x4A56

    def __init__(self):
        """Initialize window state and timers."""
        super().__init__()
        self.setWindowTitle("Jarvis")
        self.resize(1200, 800)

        self.chat_repository = ChatRepository(CHAT_STORAGE_DIR)
        self.chat_session = ChatSession(self.chat_repository)
        self.stream_state = ChatStreamState()
        self.response_worker = None
        self.reindex_worker = None
        self.transcribe_worker = None
        self.tray_icon = None
        self._force_quit = False
        self._tray_close_notified = False
        self._hotkey_registered = False
        self._pending_images = []
        self._tts_enabled = False
        self._tts_speaking = False
        self._voice_recorder = VoiceAudioRecorder(self)
        self._last_chat_files = set()
        self._stream_flush_timer = QTimer(self)
        self._stream_flush_timer.timeout.connect(self._flush_stream_update)
        self._stream_render_count = 0
        self._stream_received_tokens = False

        self.tts_finished_signal.connect(self._on_tts_finished)

        self._build_ui()
        self._init_system_tray()
        self._register_global_hotkey()
        self.reload_chat_list()

        threading.Thread(target=launch_everything, daemon=True).start()
        threading.Thread(target=warm_up_rag_backend, daemon=True).start()

        self.everything_status_signal.connect(self._handle_everything_status)
        self.check_thread = None
        self._everything_poll_attempts = 0
        self.everything_timer = QTimer(self)
        self.everything_timer.timeout.connect(self._update_everything_status)
        self.everything_timer.start(2000)

        self.chat_list_watcher_timer = QTimer()
        self.chat_list_watcher_timer.timeout.connect(self._reload_chat_list_if_files_changed)
        self.chat_list_watcher_timer.start(5000)

        self.schedule_timer = QTimer(self)
        self.schedule_timer.timeout.connect(self._check_due_schedules)
        self.schedule_timer.start(30000)
        QTimer.singleShot(2500, self._check_due_schedules)

        self.start_new_chat()

    def _init_system_tray(self):
        """Windows 일정 푸시 알림용 시스템 트레이 아이콘을 초기화합니다."""
        try:
            if not QSystemTrayIcon.isSystemTrayAvailable():
                return
            icon_path = resource_path("images/pngegg.png")
            if not os.path.exists(icon_path):
                icon_path = resource_path("images/jarvis_icon.jpg")
            icon = QIcon(icon_path) if os.path.exists(icon_path) else self.windowIcon()
            tray = QSystemTrayIcon(icon, self)
            tray.setToolTip("Jarvis AI 비서")
            menu = QMenu(self)
            action_show = QAction("Jarvis 열기", self)
            action_show.triggered.connect(self._bring_to_front)
            action_quit = QAction("완전 종료", self)
            action_quit.triggered.connect(self._quit_application)
            menu.addAction(action_show)
            menu.addAction(action_quit)
            tray.setContextMenu(menu)
            tray.activated.connect(self._on_tray_activated)
            tray.show()
            self.tray_icon = tray
        except Exception:
            self.tray_icon = None

    def _quit_application(self):
        """트레이 메뉴에서 완전 종료 요청 시 백그라운드 상주를 해제하고 앱을 종료합니다."""
        self._force_quit = True
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _register_global_hotkey(self):
        """Windows 전역 단축키(Alt+Space, 실패 시 Ctrl+Shift+J)를 등록합니다."""
        if sys.platform != "win32" or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return
        try:
            hwnd = int(self.winId())
            user32 = ctypes.windll.user32
            mod_norepeat = 0x4000
            if user32.RegisterHotKey(hwnd, self.HOTKEY_ID, 0x0001 | mod_norepeat, 0x20):
                self._hotkey_registered = True
                return
            if user32.RegisterHotKey(hwnd, self.HOTKEY_ID, 0x0002 | 0x0004 | mod_norepeat, 0x4A):
                self._hotkey_registered = True
        except Exception:
            self._hotkey_registered = False

    def _unregister_global_hotkey(self):
        """등록된 Windows 전역 단축키를 해제합니다."""
        if not self._hotkey_registered or sys.platform != "win32":
            return
        try:
            hwnd = int(self.winId())
            ctypes.windll.user32.UnregisterHotKey(hwnd, self.HOTKEY_ID)
        except Exception:
            pass
        finally:
            self._hotkey_registered = False

    def nativeEvent(self, eventType, message):
        """Windows WM_HOTKEY 이벤트를 감지해 창 표시/숨김을 토글합니다."""
        if self._hotkey_registered and sys.platform == "win32":
            try:
                msg = ctypes.wintypes.MSG.from_address(int(message))
                if msg.message == 0x0312 and msg.wParam == self.HOTKEY_ID:
                    if self.isVisible() and not self.isMinimized() and self.isActiveWindow():
                        self.hide()
                    else:
                        self._bring_to_front()
                    return True, 0
            except Exception:
                pass
        return super().nativeEvent(eventType, message)

    def _bring_to_front(self):
        """창을 활성화해 전면으로 가져옵니다."""
        self.showNormal()
        self.activateWindow()
        self.raise_()

    def _on_tray_activated(self, reason):
        """트레이 아이콘 더블클릭/클릭 시 창을 엽니다."""
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self._bring_to_front()

    def _check_due_schedules(self):
        """도래한 일정을 확인해 Windows 푸시 알림을 띄웁니다."""
        try:
            due_items = pop_due_schedules()
        except Exception:
            return
        if due_items:
            self._refresh_dashboard_telemetry()
        for item in due_items:
            body = f"{item['title']} ({item['due_at']})"
            if item.get("memo"):
                body += f"\n{item['memo']}"
            if self.tray_icon and self.tray_icon.isVisible():
                self.tray_icon.showMessage("⏰ Jarvis 일정 알림", body, QSystemTrayIcon.Information, 10000)

    def _refresh_dashboard_telemetry(self):
        """대시보드의 예정 일정 텔레메트리를 최신 상태로 갱신합니다."""
        if not hasattr(self, "home_dashboard"):
            return
        try:
            count = len(list_schedules(include_past=False))
        except Exception:
            count = 0
        self.home_dashboard.refresh_telemetry(count)

    def _update_everything_status(self):
        """Poll Everything availability safely."""
        if self.check_thread and self.check_thread.is_alive():
            return

        def check():
            status = get_everything_status()
            self.everything_status_signal.emit(status.get("state", "unavailable"))

        self.check_thread = threading.Thread(target=check, daemon=True)
        self.check_thread.start()

    def _handle_everything_status(self, state):
        """Reflect Everything readiness in the header badge."""
        self._everything_poll_attempts += 1

        if state == "ready":
            self.everything_badge.setText("🔎 PC 검색 준비 완료")
            self.everything_badge.setStyleSheet(STATUS_BADGE_READY_STYLE)
            self.everything_badge.setToolTip("Everything 로컬 파일 검색이 활성화되었습니다.")
            self.everything_badge.setCursor(Qt.ArrowCursor)
            self.everything_timer.stop()
            return

        if state == "executable_missing":
            self.everything_badge.setText("⚠️ Everything 없음")
            self.everything_badge.setStyleSheet(STATUS_BADGE_IDLE_STYLE)
            self.everything_badge.setToolTip("assets/everything/Everything.exe 파일을 찾을 수 없습니다.")
            self.everything_timer.stop()
            return

        if state == "service_missing" and self._everything_poll_attempts >= 3:
            self.everything_badge.setText("⚠️ PC 검색 권한 필요 (클릭)")
            self.everything_badge.setStyleSheet(STATUS_BADGE_IDLE_STYLE)
            self.everything_badge.setToolTip(
                "Everything Windows 서비스가 설치되지 않았거나 UAC 권한이 거절되었습니다.\n"
                "클릭하여 서비스 설치 및 PC 검색을 다시 시도할 수 있습니다."
            )
            self.everything_badge.setCursor(Qt.PointingHandCursor)
            self.everything_timer.stop()
            return

        if self._everything_poll_attempts >= self.MAX_EVERYTHING_POLL_ATTEMPTS:
            self.everything_badge.setText("⚠️ PC 검색 비활성 (클릭 재시도)")
            self.everything_badge.setStyleSheet(STATUS_BADGE_IDLE_STYLE)
            self.everything_badge.setToolTip(
                "Everything HTTP 서버(포트 8888)에 연결할 수 없습니다.\n"
                "기존 Everything 프로세스 충돌 또는 방화벽을 확인한 뒤 클릭해 재시도하세요."
            )
            self.everything_badge.setCursor(Qt.PointingHandCursor)
            self.everything_timer.stop()
            return

        if state == "indexing":
            self.everything_badge.setText("⏳ PC 파일 인덱싱 중...")
        else:
            self.everything_badge.setText("⏳ PC 검색 준비 중")

    def _retry_everything_setup(self):
        """사용자가 PC 검색 배지를 클릭했을 때 Everything 연동을 재시도합니다."""
        if self.everything_badge.text().startswith("🔎"):
            return
        self._everything_poll_attempts = 0
        self.everything_badge.setText("⏳ PC 검색 재시도 중...")
        self.everything_badge.setStyleSheet(STATUS_BADGE_IDLE_STYLE)
        threading.Thread(target=launch_everything, daemon=True).start()
        if not self.everything_timer.isActive():
            self.everything_timer.start(2000)

    def _show_chat_list_tooltip(self, event):
        """Show the full chat title as a tooltip."""
        item = self.chat_list.itemAt(event.pos())
        if item:
            QToolTip.showText(
                self.chat_list.mapToGlobal(event.pos()),
                item.data(Qt.UserRole + 1) or item.text(),
                self.chat_list,
            )
        else:
            QToolTip.hideText()
        QListWidget.mouseMoveEvent(self.chat_list, event)

    def _reload_chat_list_if_files_changed(self):
        """Reload the sidebar when chat files changed."""
        current_files = set(self.chat_repository.list_chat_files())
        if current_files != self._last_chat_files:
            self._last_chat_files = current_files
            self.reload_chat_list()

    def _build_ui(self):
        """Build the main two-column layout."""
        root_widget = QWidget()
        self.setCentralWidget(root_widget)

        root_layout = QHBoxLayout(root_widget)
        root_layout.setSpacing(0)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.addWidget(self._build_sidebar_panel())

        divider = QFrame()
        divider.setFrameShape(QFrame.VLine)
        divider.setStyleSheet(VERTICAL_DIVIDER_STYLE)
        root_layout.addWidget(divider)
        root_layout.addWidget(self._build_chat_panel())

    def _build_sidebar_panel(self):
        """Build the sidebar panel."""
        sidebar_widget = QWidget()
        sidebar_widget.setFixedWidth(240)
        sidebar_widget.setStyleSheet(SIDEBAR_PANEL_STYLE)

        sidebar_layout = QVBoxLayout(sidebar_widget)
        sidebar_layout.setContentsMargins(10, 16, 10, 12)
        sidebar_layout.setSpacing(4)
        sidebar_layout.addWidget(self._build_sidebar_title())

        new_chat_button = QPushButton("+ 새 채팅")
        new_chat_button.setCursor(Qt.PointingHandCursor)
        new_chat_button.setStyleSheet(PRIMARY_BUTTON_STYLE)
        new_chat_button.clicked.connect(self.start_new_chat)
        sidebar_layout.addWidget(new_chat_button)

        separator = QFrame()
        separator.setFrameShape(QFrame.HLine)
        separator.setStyleSheet(HORIZONTAL_SEPARATOR_STYLE)
        sidebar_layout.addWidget(separator)

        list_label = QLabel("채팅 목록")
        list_label.setStyleSheet(SECTION_LABEL_STYLE)
        sidebar_layout.addWidget(list_label)

        self.chat_search_input = QLineEdit()
        self.chat_search_input.setPlaceholderText("🔍 대화 검색...")
        self.chat_search_input.setClearButtonEnabled(True)
        self.chat_search_input.setStyleSheet(CHAT_SEARCH_INPUT_STYLE)
        self.chat_search_input.textChanged.connect(self._filter_chat_list)
        sidebar_layout.addWidget(self.chat_search_input)

        self.chat_list = QListWidget()
        self.chat_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.chat_list.setMouseTracking(True)
        self.chat_list.setTextElideMode(Qt.ElideRight)
        self.chat_list.setWordWrap(False)
        self.chat_list.setUniformItemSizes(True)
        self.chat_list.setStyleSheet(CHAT_LIST_STYLE)
        self.chat_list.itemClicked.connect(self.load_selected_chat)
        self.chat_list.mouseMoveEvent = self._show_chat_list_tooltip
        sidebar_layout.addWidget(self.chat_list, 1)

        self.core_visualizer = JarvisCoreVisualizer()
        sidebar_layout.addWidget(self.core_visualizer, 0)

        delete_chat_button = QPushButton("선택 채팅 삭제")
        delete_chat_button.setCursor(Qt.PointingHandCursor)
        delete_chat_button.setStyleSheet(DANGER_OUTLINE_BUTTON_STYLE)
        delete_chat_button.clicked.connect(self.delete_selected_chat)
        sidebar_layout.addWidget(delete_chat_button)
        return sidebar_widget

    def _build_sidebar_title(self):
        """Build Hologram HUD sidebar title card."""
        card = QFrame()
        card.setStyleSheet(
            "QFrame { background: #0A182E; border: 1px solid #1E4976; border-radius: 10px; }"
        )
        card_layout = QHBoxLayout(card)
        card_layout.setContentsMargins(10, 8, 10, 8)
        card_layout.setSpacing(8)

        icon_path = resource_path("images/pngegg.png")
        if not os.path.exists(icon_path):
            icon_path = resource_path("images/jarvis_icon.jpg")
        if os.path.exists(icon_path):
            icon_label = QLabel()
            pixmap = QPixmap(icon_path).scaled(26, 26, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            icon_label.setPixmap(pixmap)
            icon_label.setStyleSheet("background: transparent; border: none;")
            card_layout.addWidget(icon_label)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(1)
        title_label = QLabel("J.A.R.V.I.S")
        title_label.setStyleSheet(
            "color: #38BDF8; font-family: Consolas, 'Segoe UI'; font-size: 13px; font-weight: bold; background: transparent; border: none;"
        )
        sub_label = QLabel("● ONLINE")
        sub_label.setStyleSheet(
            "color: #34D399; font-family: Consolas, 'Segoe UI'; font-size: 9px; font-weight: bold; background: transparent; border: none;"
        )
        text_col.addWidget(title_label)
        text_col.addWidget(sub_label)
        card_layout.addLayout(text_col)
        card_layout.addStretch()

        wrapper = QWidget()
        wrapper.setStyleSheet(TRANSPARENT_BACKGROUND_STYLE)
        wrapper_layout = QVBoxLayout(wrapper)
        wrapper_layout.setContentsMargins(0, 0, 0, 8)
        wrapper_layout.addWidget(card)
        return wrapper

    def _build_chat_panel(self):
        """Build the right chat panel."""
        chat_panel = QWidget()
        chat_panel.setStyleSheet(CHAT_PANEL_STYLE)

        chat_panel_layout = QVBoxLayout(chat_panel)
        chat_panel_layout.setContentsMargins(0, 0, 0, 0)
        chat_panel_layout.setSpacing(0)
        chat_panel_layout.addWidget(self._build_chat_header())

        self.content_stack = QStackedWidget()
        self.home_dashboard = HomeDashboardWidget()
        self.home_dashboard.card_selected.connect(self._apply_dashboard_template)
        self.home_dashboard.reindex_requested.connect(self._start_rag_reindex)
        self.home_dashboard.briefing_requested.connect(self._run_morning_briefing)
        self.content_stack.addWidget(self.home_dashboard)
        self.content_stack.addWidget(self._build_message_scroll_area())

        chat_panel_layout.addWidget(self.content_stack, 1)
        chat_panel_layout.addWidget(self._build_input_panel(), 0)
        return chat_panel

    def _build_chat_header(self):
        """Build the header with title and status badges."""
        header = QWidget()
        header.setFixedHeight(52)
        header.setStyleSheet(HEADER_STYLE)

        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(20, 0, 20, 0)

        self.chat_title_label = QLabel(DEFAULT_CHAT_TITLE)
        self.chat_title_label.setWordWrap(False)
        self.chat_title_label.setMaximumWidth(500)
        self.chat_title_label.setStyleSheet(TITLE_LABEL_STYLE)
        header_layout.addWidget(self.chat_title_label)
        header_layout.addStretch()

        self.everything_badge = QPushButton("⏳ PC 검색 준비 중")
        self.everything_badge.setStyleSheet(STATUS_BADGE_IDLE_STYLE)
        self.everything_badge.setFlat(True)
        self.everything_badge.clicked.connect(self._retry_everything_setup)
        header_layout.addWidget(self.everything_badge)

        self.model_selector = QComboBox()
        self.model_selector.setStyleSheet(MODEL_SELECTOR_STYLE)
        self._populate_model_selector()
        self.model_selector.currentIndexChanged.connect(self.handle_model_changed)
        header_layout.addWidget(self.model_selector)
        return header

    def _populate_model_selector(self):
        """로컬 Ollama 설치 모델과 Gemini API 모델을 드롭다운에 등록합니다."""
        local_models = [OLLAMA_MODEL_NAME]
        try:
            import requests

            resp = requests.get("http://localhost:11434/api/tags", timeout=0.6)
            if resp.status_code == 200:
                for model_info in resp.json().get("models", []):
                    name = model_info.get("name", "").strip()
                    if not name or "llama" in name.lower():
                        continue
                    if name not in local_models:
                        local_models.append(name)
        except Exception:
            pass

        for model_name in local_models:
            self.model_selector.addItem(
                f"{model_name} (Local)",
                {"provider": "ollama", "model": model_name},
            )

        gemini_index = self.model_selector.count()
        self.model_selector.addItem(
            f"Gemini ({GEMINI_MODEL_NAME}) (API)",
            {"provider": "gemini", "model": GEMINI_MODEL_NAME},
        )

        if DEFAULT_LLM_PROVIDER == "gemini":
            self.model_selector.setCurrentIndex(gemini_index)
        else:
            self.model_selector.setCurrentIndex(0)

    def _format_worker_model_label(self):
        """현재 워커가 사용하는 모델의 UI 라벨 문자열을 반환합니다."""
        worker = getattr(self, "response_worker", None)
        if not worker:
            return "🤖 Jarvis"
        provider = getattr(worker, "provider", "ollama")
        model_name = getattr(worker, "model_name", OLLAMA_MODEL_NAME)
        if provider == "gemini":
            return f"🤖 {model_name} (API)"
        return f"🦙 {model_name} (Local)"

    def handle_model_changed(self, index):
        """모델 스위칭 시 API 키가 필요한 경우 예외를 검증합니다."""
        data = self.model_selector.itemData(index)
        if not data:
            return
        
        if data["provider"] == "gemini":
            api_key = get_gemini_api_key()
            if not api_key:
                QMessageBox.warning(
                    self,
                    "API 키 누락",
                    "Gemini 모델을 사용하려면 프로젝트 루트의 .env 파일에\n"
                    "GEMINI_API_KEY=발급받은키\n"
                    "형태로 API 키를 등록해야 합니다.\n\n"
                    "로컬 모델 모드로 복구합니다."
                )
                # 이전 상태(Ollama, 0번 인덱스)로 롤백
                self.model_selector.blockSignals(True)
                self.model_selector.setCurrentIndex(0)
                self.model_selector.blockSignals(False)

    def _build_message_scroll_area(self):
        """Build the message scroll area."""
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet(CHAT_SCROLL_AREA_STYLE)

        self.message_container = BlueprintGridWidget()
        self.message_container.setStyleSheet(MESSAGE_CONTAINER_STYLE)
        self.chat_layout = QVBoxLayout(self.message_container)
        self.chat_layout.setContentsMargins(16, 16, 16, 16)
        self.chat_layout.setSpacing(8)
        self.chat_layout.addStretch()
        self.scroll.setWidget(self.message_container)
        return self.scroll

    def _build_input_panel(self):
        """Build the bottom input area with attachment bar, media/voice buttons, and text editor."""
        self.input_area = QWidget()
        self.input_area.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.input_area.setStyleSheet(INPUT_PANEL_STYLE)

        outer_input_layout = QVBoxLayout(self.input_area)
        outer_input_layout.setContentsMargins(16, 10, 16, 12)
        outer_input_layout.setSpacing(6)

        self.attachment_bar = QWidget()
        self.attachment_bar_layout = QHBoxLayout(self.attachment_bar)
        self.attachment_bar_layout.setContentsMargins(0, 0, 0, 0)
        self.attachment_bar_layout.setSpacing(8)
        self.attachment_bar.hide()
        outer_input_layout.addWidget(self.attachment_bar)

        input_layout = QHBoxLayout()
        input_layout.setContentsMargins(0, 0, 0, 0)
        input_layout.setSpacing(8)

        self.image_button = QPushButton("🖼️")
        self.image_button.setCursor(Qt.PointingHandCursor)
        self.image_button.setStyleSheet(ICON_TOOL_BUTTON_STYLE)
        self.image_button.setToolTip("이미지 첨부 (또는 Ctrl+V 스크린샷 붙여넣기)")
        self.image_button.clicked.connect(self._pick_image_file)
        input_layout.addWidget(self.image_button, 0)

        self.mic_button = QPushButton("🎤")
        self.mic_button.setCursor(Qt.PointingHandCursor)
        self.mic_button.setStyleSheet(ICON_TOOL_BUTTON_STYLE)
        self.mic_button.setToolTip("음성 입력 시작 / 중지 (Gemini STT)")
        self.mic_button.clicked.connect(self._toggle_voice_recording)
        input_layout.addWidget(self.mic_button, 0)

        self.tts_button = QPushButton("🔇")
        self.tts_button.setCursor(Qt.PointingHandCursor)
        self.tts_button.setStyleSheet(ICON_TOOL_BUTTON_STYLE)
        self.tts_button.setToolTip("Jarvis 음성 답변 읽기 (TTS) 켜기/끄기")
        self.tts_button.clicked.connect(self._toggle_tts_mode)
        input_layout.addWidget(self.tts_button, 0)

        self.input = AutoExpandingTextEdit()
        self.input.submit.connect(self.handle_send_message)
        self.input.image_pasted.connect(self._add_pending_image)
        input_layout.addWidget(self.input, 1)

        self.stop_button = QPushButton("⏹ 중지")
        self.stop_button.setCursor(Qt.PointingHandCursor)
        self.stop_button.setStyleSheet(STOP_BUTTON_STYLE)
        self.stop_button.setToolTip("현재 응답 생성을 중지합니다.")
        self.stop_button.clicked.connect(self._stop_current_response)
        self.stop_button.hide()
        input_layout.addWidget(self.stop_button, 0)

        self.home_button = QPushButton("📊 대시보드")
        self.home_button.setCursor(Qt.PointingHandCursor)
        self.home_button.setStyleSheet(HOME_BUTTON_STYLE)
        self.home_button.setToolTip("대시보드로 돌아갑니다.")
        self.home_button.clicked.connect(self.start_new_chat)
        input_layout.addWidget(self.home_button, 0)

        outer_input_layout.addLayout(input_layout)
        return self.input_area

    def _apply_dashboard_template(self, template_text):
        """홈 대시보드 카드 클릭 시 입력창에 예시 문구를 채우고 포커스를 줍니다."""
        if template_text:
            self.input.setPlainText(template_text)
            cursor = self.input.textCursor()
            cursor.movePosition(cursor.End)
            self.input.setTextCursor(cursor)
        self.input.setFocus()

    def _start_rag_reindex(self):
        """RAG 벡터 DB 재색인을 백그라운드 워커로 실행합니다."""
        if self.reindex_worker and self.reindex_worker.isRunning():
            return
        self.home_dashboard.set_reindexing(True, "문서 색인 중...")
        self.reindex_worker = RagReindexWorker()
        self.reindex_worker.finished_status.connect(self._handle_rag_reindex_finished)
        self.reindex_worker.start()

    def _handle_rag_reindex_finished(self, ok, message):
        """RAG 재색인 완료 상태를 대시보드에 반영합니다."""
        self.home_dashboard.set_reindexing(False, message)
        if not ok:
            QMessageBox.warning(self, "RAG 재색인 오류", message)

    def start_new_chat(self):
        """Start a new chat session and display the home dashboard."""
        if self.chat_session.has_messages():
            self.save_current_chat()
        self.chat_session.reset()
        self.clear_message_area()
        self.chat_title_label.setText("CORE_DASHBOARD // READY")
        self.chat_list.clearSelection()
        self._refresh_dashboard_telemetry()
        self.content_stack.setCurrentWidget(self.home_dashboard)

    def append_user_message(self, text, images=None):
        """Append a user message bubble."""
        bubble = ChatMessageBubble(text, True, images=images)
        self.chat_layout.insertWidget(self.chat_layout.count() - 1, bubble)
        saved_text = text if text.strip() else "(이미지 첨부)"
        self.chat_session.append_user_message(saved_text)
        self.scroll_to_bottom()

    def append_assistant_message(self, text, save_to_session=True):
        """Append an assistant message bubble."""
        bubble = ChatMessageBubble(text, False)
        
        # 응답 모델 라벨 표시
        if text == WELCOME_MESSAGE:
            bubble.set_model_label("🤖 Jarvis")
        elif getattr(self, "response_worker", None):
            model_label = self._format_worker_model_label()
            bubble.set_model_label(model_label)
            bubble.setProperty("model_label", model_label)
            
        self.chat_layout.insertWidget(self.chat_layout.count() - 1, bubble)
        if save_to_session and text != "...":
            self.chat_session.append_assistant_message(text)
        self.scroll_to_bottom()

    def clear_message_area(self):
        """Clear the message area and keep the spacer."""
        while self.chat_layout.count() > 1:
            item = self.chat_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def scroll_to_bottom(self):
        """Scroll to the bottom after layout updates."""
        QTimer.singleShot(
            120,
            lambda: self.scroll.verticalScrollBar().setValue(self.scroll.verticalScrollBar().maximum()),
        )

    def _add_pending_image(self, raw_bytes: bytes, mime_type: str = "image/png"):
        """첨부 대기 목록에 이미지를 추가하고 미리보기 바를 갱신합니다."""
        if not raw_bytes:
            return
        if len(self._pending_images) >= 4:
            QMessageBox.information(self, "알림", "한 번에 최대 4장까지 이미지를 첨부할 수 있습니다.")
            return
        self._pending_images.append({"bytes": raw_bytes, "mime_type": mime_type or "image/png"})
        self._refresh_attachment_bar()

    def _pick_image_file(self):
        """파일 탐색기에서 이미지를 선택해 첨부합니다."""
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "이미지 첨부",
            "",
            "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif)",
        )
        ext_mime = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
            ".bmp": "image/bmp",
            ".gif": "image/gif",
        }
        for path in paths:
            if len(self._pending_images) >= 4:
                break
            try:
                if os.path.getsize(path) > 10 * 1024 * 1024:
                    continue
                with open(path, "rb") as fp:
                    raw = fp.read()
                ext = os.path.splitext(path)[1].lower()
                self._add_pending_image(raw, ext_mime.get(ext, "image/png"))
            except OSError:
                pass

    def _remove_pending_image(self, index: int):
        """첨부 대기 이미지를 개별 삭제합니다."""
        if 0 <= index < len(self._pending_images):
            self._pending_images.pop(index)
            self._refresh_attachment_bar()

    def _clear_pending_images(self):
        """모든 첨부 대기 이미지를 비웁니다."""
        self._pending_images.clear()
        self._refresh_attachment_bar()

    def _refresh_attachment_bar(self):
        """입력창 상단의 이미지 썸네일 첨부 바를 다시 그립니다."""
        while self.attachment_bar_layout.count():
            item = self.attachment_bar_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not self._pending_images:
            self.attachment_bar.hide()
            return

        for idx, img in enumerate(self._pending_images):
            chip = QPushButton(f"🖼️ 이미지 {idx + 1} ✕")
            chip.setCursor(Qt.PointingHandCursor)
            chip.setStyleSheet(ICON_TOOL_ACTIVE_STYLE)
            chip.setToolTip("클릭하여 첨부를 제거합니다.")
            chip.clicked.connect(lambda _checked=False, i=idx: self._remove_pending_image(i))
            self.attachment_bar_layout.addWidget(chip)

        self.attachment_bar_layout.addStretch()
        clear_btn = QPushButton("전체 비우기")
        clear_btn.setCursor(Qt.PointingHandCursor)
        clear_btn.setStyleSheet(ICON_TOOL_BUTTON_STYLE)
        clear_btn.clicked.connect(self._clear_pending_images)
        self.attachment_bar_layout.addWidget(clear_btn)
        self.attachment_bar.show()

    def _toggle_voice_recording(self):
        """마이크 녹음을 시작하거나 종료해 Gemini STT로 입력창에 받아적습니다."""
        if self._voice_recorder.is_recording():
            wav_bytes = self._voice_recorder.stop()
            self.mic_button.setText("⏳")
            self.mic_button.setEnabled(False)
            self.mic_button.setStyleSheet(ICON_TOOL_BUTTON_STYLE)
            self.core_visualizer.set_state("scanning", "VOICE // TRANSCRIBING")

            api_key = get_gemini_api_key()
            if not wav_bytes:
                self._handle_voice_transcribed("", "녹음된 음성이 없습니다. 마이크 연결을 확인해 주세요.")
                return
            if not api_key:
                self._handle_voice_transcribed("", "음성 인식(STT)을 위해 .env에 GEMINI_API_KEY가 필요합니다.")
                return

            self.transcribe_worker = VoiceTranscribeWorker(wav_bytes, api_key, GEMINI_MODEL_NAME)
            self.transcribe_worker.transcribed.connect(self._handle_voice_transcribed)
            self.transcribe_worker.start()
        else:
            if self._voice_recorder.start():
                self.mic_button.setText("🔴")
                self.mic_button.setStyleSheet(ICON_TOOL_ACTIVE_STYLE)
                self.core_visualizer.set_state("scanning", "VOICE // LISTENING")

    def _handle_voice_transcribed(self, text: str, error: str):
        """음성 인식 결과를 입력창에 반영합니다."""
        self.mic_button.setText("🎤")
        self.mic_button.setEnabled(True)
        self.mic_button.setStyleSheet(ICON_TOOL_BUTTON_STYLE)
        self.core_visualizer.set_state("standby")
        if error:
            QMessageBox.warning(self, "음성 입력 오류", error)
            return
        if text:
            existing = self.input.toPlainText().strip()
            combined = f"{existing} {text}".strip() if existing else text
            self.input.setPlainText(combined)
            cursor = self.input.textCursor()
            cursor.movePosition(cursor.End)
            self.input.setTextCursor(cursor)
            self.input.setFocus()

    def _toggle_tts_mode(self):
        """Jarvis 응답 자동 음성 읽기(TTS)를 켜거나 끕니다."""
        self._tts_enabled = not self._tts_enabled
        if self._tts_enabled:
            self.tts_button.setText("🔊")
            self.tts_button.setStyleSheet(ICON_TOOL_ACTIVE_STYLE)
        else:
            self.tts_button.setText("🔇")
            self.tts_button.setStyleSheet(ICON_TOOL_BUTTON_STYLE)
            stop_speaking()
            self._tts_speaking = False
            self.core_visualizer.set_state("standby")

    def _on_tts_finished(self):
        """TTS 재생이 끝나면 HUD 코어 비주얼라이저를 대기 상태로 되돌립니다."""
        self._tts_speaking = False
        if not (self.response_worker and self.response_worker.isRunning()):
            self.core_visualizer.set_state("standby")

    def _run_morning_briefing(self):
        """오늘의 브리핑 버튼을 누르면 일정, 날씨, 주요 증시 요약을 실행합니다."""
        if self.response_worker and self.response_worker.isRunning():
            return
        briefing_prompt = (
            "오늘의 종합 브리핑을 작성해 주세요.\n"
            "1) 예정된 일정 목록(`list_schedules`)\n"
            "2) 오늘 날씨(`get_weather` - 기억된 거주지가 있으면 그 지역, 없으면 서울)\n"
            "3) 기억된 관심 종목(없다면 코스피·삼성전자) 시세 요약(`get_stock_quote`)\n"
            "위 3가지를 실제 도구로 조회해 마스터에게 보기 쉽게 보고해 주세요."
        )
        self._submit_user_request(briefing_prompt, display_text="☀️ 오늘의 브리핑 실행")

    def handle_send_message(self):
        """Submit the current input and attached images to the response worker."""
        text = self.input.toPlainText().strip()
        attached = list(self._pending_images)
        if not text and not attached:
            return
        self.input.clear()
        self._clear_pending_images()
        self._submit_user_request(text, attached_images=attached)

    def _submit_user_request(self, text: str, attached_images=None, display_text: str = None):
        """공통 요청 전송 파이프라인으로 말풍선과 워커를 시작합니다."""
        attached_images = list(attached_images or [])
        shown_text = display_text if display_text is not None else text

        self.input.setEnabled(False)
        self.content_stack.setCurrentWidget(self.scroll)

        if text and looks_like_error_report(text) and len(text) > 50:
            self._show_mode_badge("🧯 오류 분석 모드")

        self.append_user_message(shown_text, images=attached_images)
        model_data = self.model_selector.currentData()
        provider = model_data.get("provider", "ollama")
        model_name = model_data.get("model", OLLAMA_MODEL_NAME)

        # 질문 직후부터 로딩 상태가 보이도록 상태 말풍선을 띄웁니다.
        # Gemini 모드는 에이전트가 실제 호출하는 도구에 맞춰 동적으로 상태를 갱신합니다.
        self.stream_state.reset_stream()
        if provider == "gemini":
            initial_status = "🤖 요청을 분석하는 중입니다..."
        else:
            request_type = classify_user_request(text or "")
            initial_status_map = {
                "pc": "🔎 PC 파일을 검색하는 중입니다...",
                "rag": "📚 내부 문서를 검색하는 중입니다...",
                "web": "🌐 웹 검색을 진행하는 중입니다...",
                "error": "🧯 오류 내용을 분석하는 중입니다...",
                "sql": "🗄 SQL 답변을 준비하는 중입니다...",
                "regex": "🧩 정규식을 생성하는 중입니다...",
                "dev": "💻 코드 답변을 준비하는 중입니다...",
                "folder": "🗂 프로젝트 폴더를 분석하는 중입니다...",
            }
            initial_status = initial_status_map.get(request_type, "🤖 답변을 준비하는 중입니다...")
        if initial_status:
            bubble = self._append_temporary_assistant_bubble(initial_status)
            self.stream_state.start_stream(bubble)

        if len(self.chat_session.messages) == 1:
            title = make_title(shown_text or "이미지 분석")
            self.chat_title_label.setText(title)
            self.save_current_chat()
            self._insert_chat_list_item_at_top(self.chat_session.current_chat_id, title)

        clipboard_text = ""
        try:
            cb = QApplication.clipboard()
            if cb is not None:
                clipboard_text = cb.text() or ""
        except Exception:
            clipboard_text = ""

        worker_history = list(self.chat_session.messages)
        if worker_history and text and display_text is not None:
            worker_history[-1] = {**worker_history[-1], "text": text}

        self.response_worker = ChatResponseWorker(
            worker_history,
            provider,
            model_name,
            SYSTEM_PROMPT,
            attached_images=attached_images,
            clipboard_text=clipboard_text,
        )
        self.response_worker.finished.connect(self.handle_response_finished)
        self.response_worker.search_status.connect(self.handle_search_status)
        self.response_worker.streaming.connect(self.handle_stream_token)
        self.response_worker.pc_result.connect(self.handle_pc_search_results)
        self.response_worker.pc_failed.connect(self.handle_pc_search_failure)
        self.response_worker.file_action.connect(self.handle_file_action_request)
        self.stop_button.show()
        self._stream_received_tokens = False
        self.core_visualizer.set_state("scanning", "ANALYZING // CORE")
        self.response_worker.start()

    def _map_status_to_core_tag(self, message: str) -> str:
        """워커 상태 메시지를 비주얼라이저용 짧은 HUD 태그로 변환합니다."""
        msg = message or ""
        if "📈" in msg:
            return "SCANNING // MARKET"
        if "🔎" in msg:
            return "SCANNING // PC_INDEX"
        if "📚" in msg:
            return "SCANNING // RAG_DOCS"
        if "🌐" in msg:
            return "SCANNING // WEB"
        if "📅" in msg:
            return "SCANNING // SCHEDULE"
        if "📄" in msg:
            return "READING // FILE"
        if "🗂" in msg:
            return "ANALYZING // FOLDER"
        if "🌤" in msg:
            return "SCANNING // WEATHER"
        return "SCANNING // CORE"

    def _is_active_worker(self) -> bool:
        """시그널을 보낸 워커가 현재 유효하고 취소되지 않았는지 확인합니다."""
        sender = self.sender()
        if sender is not None and sender is not self.response_worker:
            return False
        if not self.response_worker or getattr(self.response_worker, "_cancelled", False):
            return False
        return True

    def _stop_current_response(self):
        """진행 중인 응답 생성과 음성 읽기를 즉시 중단하고 입력창을 복구합니다."""
        stop_speaking()
        self._tts_speaking = False
        if self.response_worker:
            self.response_worker.cancel()
        self._stream_flush_timer.stop()
        partial_text = (self.stream_state.text or "").strip()
        if self.stream_state.bubble:
            if partial_text and not self.stream_state.bubble.property("temp") or (partial_text and self.stream_state.displayed_text):
                stopped_text = f"{partial_text}\n\n_(응답 생성이 중지되었습니다.)_"
                self.stream_state.render_to_bubble(stopped_text)
                self.stream_state.reset_stream()
                self.chat_session.append_assistant_message(stopped_text)
                self.save_current_chat()
            else:
                self._remove_pending_status_bubble()
        else:
            self._remove_pending_status_bubble()
        self.core_visualizer.set_state("standby")
        self._restore_input_ready_state()

    def _remove_pending_status_bubble(self):
        """Remove the pending status bubble and reset stream state."""
        pending_widget = self.stream_state.bubble
        if pending_widget is None and self.chat_layout.count() >= 2:
            candidate = self.chat_layout.itemAt(self.chat_layout.count() - 2).widget()
            if candidate and candidate.property("temp"):
                pending_widget = candidate
        if pending_widget is not None:
            self.chat_layout.removeWidget(pending_widget)
            pending_widget.deleteLater()
        self.stream_state.reset_stream()

    def _restore_input_ready_state(self):
        """Restore the input area after a response finishes."""
        self.stop_button.hide()
        self.input.setEnabled(True)
        self.input.setFocus()

    def _flush_stream_update(self):
        """Type out accumulated characters with throttling for performance."""
        if not self.stream_state.has_active_bubble(_sip):
            self._stream_flush_timer.stop()
            return

        # 속도 조절 (기존보다 더 과감하게 소모)
        pending_count = len(self.stream_state.text) - len(self.stream_state.displayed_text)
        if pending_count > 150:
            consume_count = 30  # 매우 많이 밀림 (고속)
        elif pending_count > 50:
            consume_count = 10  # 많이 밀림
        elif pending_count > 10:
            consume_count = 3   # 조금 밀림
        else:
            consume_count = 2   # 평상시 속도

        try:
            has_more = self.stream_state.consume_characters(consume_count)
            
            # 렌더링 부하 최적화 (스로틀링)
            # 3틱마다 한 번만 마크다운 렌더링 수행 (약 45ms 주기)
            # 단, 새로 추가된 문자에 줄바꿈이 있으면 즉시 렌더링하여 반응성 유지
            self._stream_render_count += 1
            latest_added = self.stream_state.displayed_text[-consume_count:]
            if self._stream_render_count % 3 == 0 or "\n" in latest_added or not has_more:
                self.stream_state.render_to_bubble()

            # 모든 글자가 출력되었고 워커도 종료된 상태라면 타이머 중지 및 마무리
            if not has_more and (self.response_worker is None or not self.response_worker.isRunning()):
                self._stream_render_count = 0
                self._finalize_stream_render()
                return

        except RuntimeError:
            self._stream_flush_timer.stop()
            self.stream_state.reset_stream()
            return

        self.scroll_to_bottom()

    def handle_stream_token(self, token):
        """Buffer stream tokens and start typing timer."""
        if not self._is_active_worker():
            return
        if not self.stream_state.bubble:
            bubble = self._append_temporary_assistant_bubble("")
            self.stream_state.start_stream(bubble)
            
            # 응답이 실제로 시작되는 시점에 현재 Worker가 사용하는 모델을 UI에 각인시킵니다.
            if self.response_worker:
                model_label = self._format_worker_model_label()
                bubble.set_model_label(model_label)
                bubble.setProperty("model_label", model_label) # 상태 저장을 위해 속성으로도 저장

        self._stream_received_tokens = True
        self.core_visualizer.set_state("responding", "SPEAKING // ACTIVE")
        self.core_visualizer.pulse_activity(1.15)
        self.stream_state.append_chunk(token)
        if not self._stream_flush_timer.isActive():
            self._stream_flush_timer.start(15)  # 15ms 간격으로 더 기민하게 반응

    def handle_search_status(self, message):
        """Show a temporary search status bubble."""
        if not self._is_active_worker():
            return
        self.core_visualizer.set_state("scanning", self._map_status_to_core_tag(message))
        # 이미 상태 말풍선이 있으면 새로 만들지 않고 텍스트만 갱신(깜빡임 방지)
        if self.stream_state.bubble:
            self.stream_state.render_to_bubble(message)
            return
        self.stream_state.start_stream(self._append_temporary_assistant_bubble(message))

    def handle_pc_search_results(self, items):
        """Render PC search results as a result bubble."""
        if not self._is_active_worker():
            return
        is_worker_running = bool(
            getattr(self, "response_worker", None) and self.response_worker.isRunning()
        )
        bubble = FileSearchResultsBubble(items)
        if is_worker_running and self.stream_state.bubble is not None:
            pending_idx = self.chat_layout.indexOf(self.stream_state.bubble)
            insert_idx = pending_idx if pending_idx >= 0 else max(0, self.chat_layout.count() - 1)
            self.chat_layout.insertWidget(insert_idx, bubble)
        else:
            self._remove_pending_status_bubble()
            self.chat_layout.insertWidget(self.chat_layout.count() - 1, bubble)
            self.core_visualizer.trigger_complete_flash()
            self._restore_input_ready_state()

        self.scroll_to_bottom()
        self.chat_session.append_assistant_message(
            f"[🔎 PC 파일 검색 결과 {len(items)}개를 화면에 표시했습니다. 번호로 파일 열기, 삭제, 복사를 진행할 수 있습니다.]"
        )
        self.save_current_chat()

    def handle_pc_search_failure(self, message):
        """Show a normal assistant message for PC search failure."""
        if not self._is_active_worker():
            return
        self._remove_pending_status_bubble()
        self.append_assistant_message(message)
        self.core_visualizer.set_state("standby")
        self._restore_input_ready_state()

    def handle_file_action_request(self, action, path):
        """Execute a follow-up file action requested by number."""
        self._remove_pending_status_bubble()
        self._restore_input_ready_state()

        name = os.path.basename(path)

        if action == "delete":
            reply = QMessageBox.question(
                self,
                "삭제 확인",
                f"'{name}' 파일을 휴지통으로 이동하시겠습니까?\n\n{path}",
                QMessageBox.Yes | QMessageBox.No,
            )
            if reply == QMessageBox.Yes:
                try:
                    move_path_to_recycle_bin(path)
                    self.append_assistant_message(f"휴지통으로 이동했습니다.\n{path}")
                except Exception as error:
                    self.append_assistant_message(f"삭제에 실패했습니다.\n{error}")
            else:
                self.append_assistant_message("삭제를 취소했습니다.")

        elif action == "copy":
            try:
                destination = copy_path_to_desktop(path)
                self.append_assistant_message(f"바탕화면으로 복사했습니다.\n{destination}")
            except Exception as error:
                self.append_assistant_message(f"복사에 실패했습니다.\n{error}")

    def _show_mode_badge(self, text):
        """Show a short mode badge in the header."""
        badge = QLabel(text)
        badge.setStyleSheet(MODE_BADGE_STYLE)
        header_layout = self.chat_title_label.parent().layout()
        if header_layout:
            header_layout.insertWidget(1, badge)
            QTimer.singleShot(2000, badge.deleteLater)

    def _append_temporary_assistant_bubble(self, text):
        """Append a temporary bubble for loading or streaming."""
        bubble = ChatMessageBubble(text, False)
        bubble.setProperty("temp", True)
        self.chat_layout.insertWidget(self.chat_layout.count() - 1, bubble)
        self.scroll_to_bottom()
        return bubble

    def handle_response_finished(self, response):
        """AI가 답변 생성을 완료하면, 남은 타이핑 과정을 생략하고 즉시 전체 내용을 노출합니다."""
        if not self._is_active_worker():
            return
        self.stream_state.text = response
        self._finalize_stream_render()

    def _finalize_stream_render(self):
        """Finalize the display and persist the message."""
        self._stream_flush_timer.stop()
        response = self.stream_state.text

        # 폴백이 일어났다면 UI의 모델 셀렉터도 실제 응답한 모델로 업데이트해 줍니다.
        if getattr(self, "response_worker", None):
            final_provider = getattr(self.response_worker, "provider", "ollama")
            final_model = getattr(self.response_worker, "model_name", None)
            current_idx = self.model_selector.currentIndex()
            current_provider = self.model_selector.itemData(current_idx).get("provider") if current_idx >= 0 else None

            if final_provider != current_provider:
                new_idx = None
                for i in range(self.model_selector.count()):
                    item_data = self.model_selector.itemData(i) or {}
                    if item_data.get("provider") == final_provider and (
                        final_model is None or item_data.get("model") == final_model
                    ):
                        new_idx = i
                        break
                if new_idx is None:
                    for i in range(self.model_selector.count()):
                        if (self.model_selector.itemData(i) or {}).get("provider") == final_provider:
                            new_idx = i
                            break
                if new_idx is not None:
                    self.model_selector.blockSignals(True)
                    self.model_selector.setCurrentIndex(new_idx)
                    self.model_selector.blockSignals(False)

        if self.stream_state.bubble:
            if getattr(self, "response_worker", None):
                model_label = self._format_worker_model_label()
                self.stream_state.bubble.set_model_label(model_label)
                self.stream_state.bubble.setProperty("model_label", model_label)
            self.stream_state.render_to_bubble(response)
            self.stream_state.reset_stream()
            self.chat_session.append_assistant_message(response)
        else:
            self._remove_pending_status_bubble()
            self.append_assistant_message(response)

        if getattr(self.response_worker, "regex_mode", False):
            pattern = self._extract_regex_from_response(response)
            panel = RegexTestPanel(pattern)
            self.chat_layout.insertWidget(self.chat_layout.count() - 1, panel)

        self.scroll_to_bottom()
        self._restore_input_ready_state()
        if self._stream_received_tokens:
            self.core_visualizer.trigger_complete_flash()
        else:
            self.core_visualizer.trigger_response_burst()
        self._stream_received_tokens = False
        self.save_current_chat()
        self.reload_chat_list()
        self._refresh_dashboard_telemetry()
        if self._tts_enabled and response:
            self._tts_speaking = True
            self.core_visualizer.set_state("responding", "VOICE // SPEAKING")
            speak_text_async(response, on_done=self.tts_finished_signal.emit)

    def _extract_regex_from_response(self, text):
        """Extract a regex pattern from the response text."""
        compiled_pattern_match = re.search(r'Pattern\.compile\("([^"]+)"\)', text)
        if compiled_pattern_match:
            return compiled_pattern_match.group(1)

        code_block_match = re.search(r'```(?:\w+)?\s*\n([^\n`]{1,120})', text)
        if code_block_match:
            return code_block_match.group(1).strip()

        inline_code_match = re.search(r'`([^`\n]{2,100})`', text)
        if inline_code_match:
            return inline_code_match.group(1).strip()
        return ""

    def save_current_chat(self):
        """Persist the current chat and reflect title and id."""
        data = self.chat_session.persist(self.chat_title_label.text())
        if data:
            self.chat_session.current_chat_id = data["id"]
            self.chat_title_label.setText(data["title"])

    def _insert_chat_list_item_at_top(self, chat_id, title):
        """Insert a chat list item at the top if it does not already exist."""
        for index in range(self.chat_list.count()):
            item = self.chat_list.item(index)
            if item and item.data(Qt.UserRole) == chat_id:
                return
        item = QListWidgetItem(title)
        item.setData(Qt.UserRole, chat_id)
        self.chat_list.insertItem(0, item)
        self.chat_list.setCurrentRow(0)

    def reload_chat_list(self):
        """Reload the sidebar from saved chat summaries."""
        self.chat_list.clear()
        for data in self.chat_repository.load_chat_summaries():
            title = data.get("title", DEFAULT_CHAT_TITLE)
            item = QListWidgetItem(title)
            item.setData(Qt.UserRole, data["id"])
            item.setData(Qt.UserRole + 1, title)
            item.setToolTip(title)
            self.chat_list.addItem(item)
            if data["id"] == self.chat_session.current_chat_id:
                item.setSelected(True)
                item.setBackground(QColor("#102C4F"))
                item.setForeground(QColor("#F0F9FF"))
                font = item.font()
                font.setBold(True)
                item.setFont(font)
        self._filter_chat_list()

    def _filter_chat_list(self, _text=None):
        """사이드바 대화 검색 입력어에 맞게 채팅 목록을 실시간 필터링합니다."""
        query = (self.chat_search_input.text() if hasattr(self, "chat_search_input") else "").strip().lower()
        for index in range(self.chat_list.count()):
            item = self.chat_list.item(index)
            if not item:
                continue
            title = (item.data(Qt.UserRole + 1) or item.text() or "").lower()
            item.setHidden(bool(query) and query not in title)

    def load_selected_chat(self, item):
        """Load the selected chat back into the UI."""
        chat_id = item.data(Qt.UserRole)
        if self.chat_session.has_messages():
            self.save_current_chat()
        data = self.chat_session.load(chat_id)
        if not data:
            self.reload_chat_list()
            return

        self.chat_title_label.setText(self.chat_session.title_or_default(data))
        self.clear_message_area()
        self.content_stack.setCurrentWidget(self.scroll)
        for message in self.chat_session.messages:
            bubble = ChatMessageBubble(message["text"], message["role"] == "user")
            self.chat_layout.insertWidget(self.chat_layout.count() - 1, bubble)
        self.scroll_to_bottom()
        self.reload_chat_list()

    def delete_selected_chat(self):
        """Delete the selected chat after confirmation."""
        selected = self.chat_list.currentItem()
        if not selected:
            if not self.chat_session.current_chat_id:
                QMessageBox.information(self, "알림", "삭제할 채팅이 없습니다.")
                return
            chat_id = self.chat_session.current_chat_id
            chat_title = self.chat_title_label.text()
        else:
            chat_id = selected.data(Qt.UserRole)
            chat_title = selected.text()

        reply = QMessageBox.question(
            self,
            "삭제 확인",
            f"'{chat_title}' 채팅을 삭제하시겠습니까?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            was_current_chat = self.chat_session.current_chat_id == chat_id
            self.chat_session.delete(chat_id)
            if was_current_chat:
                self.clear_message_area()
                self.chat_title_label.setText(DEFAULT_CHAT_TITLE)
                self.start_new_chat()
            self.reload_chat_list()

    def closeEvent(self, event):
        """트레이 상주가 활성 상태면 숨기고, 완전 종료 시 리소스를 안전하게 정리합니다."""
        if (
            not self._force_quit
            and self.tray_icon
            and self.tray_icon.isVisible()
            and os.environ.get("QT_QPA_PLATFORM") != "offscreen"
        ):
            self.hide()
            event.ignore()
            if not self._tray_close_notified:
                self._tray_close_notified = True
                self.tray_icon.showMessage(
                    "Jarvis 백그라운드 실행 중",
                    "창이 트레이로 최소화되었습니다. Alt+Space 또는 트레이 아이콘으로 다시 열 수 있습니다.",
                    QSystemTrayIcon.Information,
                    4000,
                )
            return

        stop_speaking()
        self._unregister_global_hotkey()
        self.everything_timer.stop()
        self.chat_list_watcher_timer.stop()
        self.schedule_timer.stop()
        self._stream_flush_timer.stop()
        if self.chat_session.has_messages():
            self.save_current_chat()
        if self.response_worker and self.response_worker.isRunning():
            self.response_worker.cancel()
            self.response_worker.quit()
            self.response_worker.wait(1000)
        if self.reindex_worker and self.reindex_worker.isRunning():
            self.reindex_worker.quit()
            self.reindex_worker.wait(1000)
        if self.transcribe_worker and self.transcribe_worker.isRunning():
            self.transcribe_worker.quit()
            self.transcribe_worker.wait(1000)
        if hasattr(self, "core_visualizer"):
            self.core_visualizer.stop_animation()
        if self.tray_icon:
            self.tray_icon.hide()
        super().closeEvent(event)


def main():
    """Create and run the main application window."""
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setFont(QFont("Segoe UI", 10))
    os.environ["QT_LOGGING_RULES"] = "*.warning=false"
    app.setStyleSheet(APP_TOOLTIP_STYLE)
    window = JarvisMainWindow()
    window.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
