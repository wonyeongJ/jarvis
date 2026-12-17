"""UI layout builders for JarvisMainWindow."""

from __future__ import annotations

import os

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.attachment_controller import AttachmentController
from core.paths import resource_path
from repositories.chat_repository import DEFAULT_CHAT_TITLE
from ui.chat_widgets import AutoExpandingTextEdit
from ui.hud_widgets import (
    BlueprintGridWidget,
    HomeDashboardWidget,
    JarvisCoreVisualizer,
)
from ui.styles import (
    CHAT_LIST_STYLE,
    CHAT_PANEL_STYLE,
    CHAT_SCROLL_AREA_STYLE,
    CHAT_SEARCH_INPUT_STYLE,
    DANGER_OUTLINE_BUTTON_STYLE,
    HEADER_STYLE,
    HOME_BUTTON_STYLE,
    HORIZONTAL_SEPARATOR_STYLE,
    ICON_TOOL_BUTTON_STYLE,
    INPUT_PANEL_STYLE,
    MESSAGE_CONTAINER_STYLE,
    MODEL_SELECTOR_STYLE,
    PRIMARY_BUTTON_STYLE,
    SECTION_LABEL_STYLE,
    SIDEBAR_PANEL_STYLE,
    STATUS_BADGE_IDLE_STYLE,
    STOP_BUTTON_STYLE,
    TITLE_LABEL_STYLE,
    TRANSPARENT_BACKGROUND_STYLE,
    VERTICAL_DIVIDER_STYLE,
)


def build_main_window_ui(window) -> None:
    """Assemble the two-column sidebar and chat workspace layout on ``window``."""
    root_widget = QWidget()
    window.setCentralWidget(root_widget)

    root_layout = QHBoxLayout(root_widget)
    root_layout.setSpacing(0)
    root_layout.setContentsMargins(0, 0, 0, 0)
    root_layout.addWidget(_build_sidebar_panel(window))

    divider = QFrame()
    divider.setFrameShape(QFrame.VLine)
    divider.setStyleSheet(VERTICAL_DIVIDER_STYLE)
    root_layout.addWidget(divider)
    root_layout.addWidget(_build_chat_panel(window))


def _build_sidebar_panel(window) -> QWidget:
    sidebar_widget = QWidget()
    sidebar_widget.setFixedWidth(240)
    sidebar_widget.setStyleSheet(SIDEBAR_PANEL_STYLE)

    sidebar_layout = QVBoxLayout(sidebar_widget)
    sidebar_layout.setContentsMargins(10, 16, 10, 12)
    sidebar_layout.setSpacing(4)
    sidebar_layout.addWidget(_build_sidebar_title())

    new_chat_button = QPushButton("+ 새 채팅")
    new_chat_button.setCursor(Qt.PointingHandCursor)
    new_chat_button.setStyleSheet(PRIMARY_BUTTON_STYLE)
    new_chat_button.clicked.connect(window.start_new_chat)
    sidebar_layout.addWidget(new_chat_button)

    separator = QFrame()
    separator.setFrameShape(QFrame.HLine)
    separator.setStyleSheet(HORIZONTAL_SEPARATOR_STYLE)
    sidebar_layout.addWidget(separator)

    list_label = QLabel("채팅 목록")
    list_label.setStyleSheet(SECTION_LABEL_STYLE)
    sidebar_layout.addWidget(list_label)

    window.chat_search_input = QLineEdit()
    window.chat_search_input.setPlaceholderText("🔍 대화 검색...")
    window.chat_search_input.setClearButtonEnabled(True)
    window.chat_search_input.setStyleSheet(CHAT_SEARCH_INPUT_STYLE)
    window.chat_search_input.textChanged.connect(window._filter_chat_list)
    sidebar_layout.addWidget(window.chat_search_input)

    window.chat_list = QListWidget()
    window.chat_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    window.chat_list.setMouseTracking(True)
    window.chat_list.setTextElideMode(Qt.ElideRight)
    window.chat_list.setWordWrap(False)
    window.chat_list.setUniformItemSizes(True)
    window.chat_list.setStyleSheet(CHAT_LIST_STYLE)
    window.chat_list.itemClicked.connect(window.load_selected_chat)
    window.chat_list.mouseMoveEvent = window._show_chat_list_tooltip
    sidebar_layout.addWidget(window.chat_list, 1)

    window.core_visualizer = JarvisCoreVisualizer()
    sidebar_layout.addWidget(window.core_visualizer, 0)

    delete_chat_button = QPushButton("선택 채팅 삭제")
    delete_chat_button.setCursor(Qt.PointingHandCursor)
    delete_chat_button.setStyleSheet(DANGER_OUTLINE_BUTTON_STYLE)
    delete_chat_button.clicked.connect(window.delete_selected_chat)
    sidebar_layout.addWidget(delete_chat_button)
    return sidebar_widget


def _build_sidebar_title() -> QWidget:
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


def _build_chat_panel(window) -> QWidget:
    chat_panel = QWidget()
    chat_panel.setStyleSheet(CHAT_PANEL_STYLE)

    chat_panel_layout = QVBoxLayout(chat_panel)
    chat_panel_layout.setContentsMargins(0, 0, 0, 0)
    chat_panel_layout.setSpacing(0)
    chat_panel_layout.addWidget(_build_chat_header(window))

    window.content_stack = QStackedWidget()
    window.home_dashboard = HomeDashboardWidget()
    window.home_dashboard.card_selected.connect(window._apply_dashboard_template)
    window.home_dashboard.reindex_requested.connect(window._start_rag_reindex)
    window.home_dashboard.briefing_requested.connect(window._run_morning_briefing)
    window.content_stack.addWidget(window.home_dashboard)
    window.content_stack.addWidget(_build_message_scroll_area(window))

    chat_panel_layout.addWidget(window.content_stack, 1)
    chat_panel_layout.addWidget(_build_input_panel(window), 0)
    return chat_panel


def _build_chat_header(window) -> QWidget:
    header = QWidget()
    header.setFixedHeight(52)
    header.setStyleSheet(HEADER_STYLE)

    header_layout = QHBoxLayout(header)
    header_layout.setContentsMargins(20, 0, 20, 0)

    window.chat_title_label = QLabel(DEFAULT_CHAT_TITLE)
    window.chat_title_label.setWordWrap(False)
    window.chat_title_label.setMaximumWidth(500)
    window.chat_title_label.setStyleSheet(TITLE_LABEL_STYLE)
    header_layout.addWidget(window.chat_title_label)
    header_layout.addStretch()

    window.everything_badge = QPushButton("⏳ PC 검색 준비 중")
    window.everything_badge.setStyleSheet(STATUS_BADGE_IDLE_STYLE)
    window.everything_badge.setFlat(True)
    window.everything_badge.clicked.connect(window._retry_everything_setup)
    header_layout.addWidget(window.everything_badge)

    window.model_selector = QComboBox()
    window.model_selector.setStyleSheet(MODEL_SELECTOR_STYLE)
    window._populate_model_selector()
    window.model_selector.currentIndexChanged.connect(window.handle_model_changed)
    header_layout.addWidget(window.model_selector)
    return header


def _build_message_scroll_area(window) -> QScrollArea:
    window.scroll = QScrollArea()
    window.scroll.setWidgetResizable(True)
    window.scroll.setStyleSheet(CHAT_SCROLL_AREA_STYLE)

    window.message_container = BlueprintGridWidget()
    window.message_container.setStyleSheet(MESSAGE_CONTAINER_STYLE)
    window.chat_layout = QVBoxLayout(window.message_container)
    window.chat_layout.setContentsMargins(16, 16, 16, 16)
    window.chat_layout.setSpacing(8)
    window.chat_layout.addStretch()
    window.scroll.setWidget(window.message_container)
    return window.scroll


def _build_input_panel(window) -> QWidget:
    window.input_area = QWidget()
    window.input_area.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    window.input_area.setStyleSheet(INPUT_PANEL_STYLE)

    outer_input_layout = QVBoxLayout(window.input_area)
    outer_input_layout.setContentsMargins(16, 10, 16, 12)
    outer_input_layout.setSpacing(6)

    window.attachment_bar = QWidget()
    window.attachment_bar_layout = QHBoxLayout(window.attachment_bar)
    window.attachment_bar_layout.setContentsMargins(0, 0, 0, 0)
    window.attachment_bar_layout.setSpacing(8)
    window.attachment_bar.hide()
    outer_input_layout.addWidget(window.attachment_bar)

    window.attachment_controller = AttachmentController(
        window,
        bar_widget=window.attachment_bar,
        bar_layout=window.attachment_bar_layout,
    )

    input_layout = QHBoxLayout()
    input_layout.setContentsMargins(0, 0, 0, 0)
    input_layout.setSpacing(8)

    window.image_button = QPushButton("🖼️")
    window.image_button.setCursor(Qt.PointingHandCursor)
    window.image_button.setStyleSheet(ICON_TOOL_BUTTON_STYLE)
    window.image_button.setToolTip("이미지 첨부 (또는 Ctrl+V 스크린샷 붙여넣기)")
    window.image_button.clicked.connect(window.attachment_controller.pick_files)
    input_layout.addWidget(window.image_button, 0)

    window.mic_button = QPushButton("🎤")
    window.mic_button.setCursor(Qt.PointingHandCursor)
    window.mic_button.setStyleSheet(ICON_TOOL_BUTTON_STYLE)
    window.mic_button.setToolTip("음성 입력 시작 / 중지 (Gemini STT)")
    window.mic_button.clicked.connect(lambda: window.voice_controller.toggle_recording())
    input_layout.addWidget(window.mic_button, 0)

    window.tts_button = QPushButton("🔇")
    window.tts_button.setCursor(Qt.PointingHandCursor)
    window.tts_button.setStyleSheet(ICON_TOOL_BUTTON_STYLE)
    window.tts_button.setToolTip("Jarvis 음성 답변 읽기 (TTS) 켜기/끄기")
    window.tts_button.clicked.connect(lambda: window.voice_controller.toggle_tts_mode())
    input_layout.addWidget(window.tts_button, 0)

    window.input = AutoExpandingTextEdit()
    window.input.submit.connect(window.handle_send_message)
    window.input.image_pasted.connect(window._add_pending_image)
    input_layout.addWidget(window.input, 1)

    window.stop_button = QPushButton("⏹ 중지")
    window.stop_button.setCursor(Qt.PointingHandCursor)
    window.stop_button.setStyleSheet(STOP_BUTTON_STYLE)
    window.stop_button.setToolTip("현재 응답 생성을 중지합니다.")
    window.stop_button.clicked.connect(window._stop_current_response)
    window.stop_button.hide()
    input_layout.addWidget(window.stop_button, 0)

    window.home_button = QPushButton("📊 대시보드")
    window.home_button.setCursor(Qt.PointingHandCursor)
    window.home_button.setStyleSheet(HOME_BUTTON_STYLE)
    window.home_button.setToolTip("대시보드로 돌아갑니다.")
    window.home_button.clicked.connect(window.start_new_chat)
    input_layout.addWidget(window.home_button, 0)

    outer_input_layout.addLayout(input_layout)
    return window.input_area
