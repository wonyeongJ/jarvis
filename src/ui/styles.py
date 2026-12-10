"""Jarvis 데스크톱 UI 에서 사용하는 스타일 상수 모음입니다.

시각 요소를 한곳에서 관리해 창 로직이나 위젯 로직을 수정하지 않고도
UI 톤을 조정할 수 있게 합니다.
"""

APP_TOOLTIP_STYLE = """
    QToolTip {
        background: #1D1C1A;
        color: #F5F5F4;
        border: 1px solid #3A3632;
        border-radius: 6px;
        padding: 5px 8px;
        font-size: 12px;
    }
"""

SIDEBAR_PANEL_STYLE = "background: #1A1918;"
CHAT_PANEL_STYLE = "background: #141413;"
TRANSPARENT_BACKGROUND_STYLE = "background: transparent;"
VERTICAL_DIVIDER_STYLE = "background: #2C2A28; border: none; max-width: 1px;"
HEADER_STYLE = "background: #141413; border-bottom: 1px solid #262421;"
INPUT_PANEL_STYLE = "background: #141413; border-top: 1px solid #262421;"
MESSAGE_CONTAINER_STYLE = "background: #141413;"
HORIZONTAL_SEPARATOR_STYLE = "color: #2C2A28; margin: 6px 0;"

PRIMARY_BUTTON_STYLE = """
    QPushButton { background: #F59E0B; color: #141413; border: none; border-radius: 10px; padding: 9px; font-size: 13px; font-weight: bold; }
    QPushButton:hover { background: #FBBF24; }
    QPushButton:pressed { background: #D97706; }
"""

DANGER_OUTLINE_BUTTON_STYLE = """
    QPushButton { background: transparent; color: #F87171; border: 1px solid #4C2323; border-radius: 8px; padding: 8px; font-size: 12px; }
    QPushButton:hover { background: #DC2626; color: white; border-color: #DC2626; }
"""

CHAT_LIST_STYLE = """
    QListWidget { background: transparent; color: #A8A29E; border: none; font-size: 13px; outline: none; }
    QListWidget::item { padding: 7px 10px; border-radius: 8px; margin: 1px 0; }
    QListWidget::item:hover { background: #24221F; color: #F5F5F4; }
    QListWidget::item:selected { background: #262421; color: #FEF3C7; border-left: 2px solid #F59E0B; }
"""

CHAT_SCROLL_AREA_STYLE = """
    QScrollArea { background: #141413; border: none; }
    QScrollBar:vertical { background: #1A1918; width: 6px; border-radius: 3px; }
    QScrollBar::handle:vertical { background: #3A3632; border-radius: 3px; min-height: 30px; }
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
"""

TITLE_LABEL_STYLE = "color: #F5F5F4; font-size: 15px; font-weight: bold;"
SECTION_LABEL_STYLE = "color: #78716C; font-size: 11px; font-weight: bold; padding: 2px 4px; letter-spacing: 1px;"
STATUS_BADGE_IDLE_STYLE = "QLabel, QPushButton { color: #A8A29E; background: #22201E; border: 1px solid #302D2A; font-size: 11px; padding: 4px 10px; border-radius: 10px; }"
STATUS_BADGE_READY_STYLE = "QLabel, QPushButton { color: #34D399; background: #142820; border: 1px solid #1E4635; font-size: 11px; padding: 4px 10px; border-radius: 10px; }"
MODE_BADGE_STYLE = """
    QLabel { background: #ED4245; color: white; font-size: 11px;
             padding: 3px 10px; border-radius: 10px; font-weight: bold; }
"""

TEXT_EDIT_STYLE = """
    QTextEdit {
        background: #1D1C1A;
        color: #F5F5F4;
        border: 1px solid #3A3632;
        border-radius: 12px;
        padding: 10px 16px;
        font-size: 14px;
        font-family: 'Segoe UI';
    }
    QTextEdit:focus { background: #23211E; border-color: #F59E0B; }
    QScrollBar:vertical { width: 4px; background: transparent; }
    QScrollBar::handle:vertical { background: #555; border-radius: 2px; }
"""

PASTED_BADGE_STYLE = """
    QLabel {
        background: #F59E0B;
        color: #141413;
        font-size: 11px;
        font-weight: bold;
        border-radius: 6px;
        padding: 2px 8px;
        font-family: 'Segoe UI';
    }
"""

REGEX_PANEL_TITLE_STYLE = "color: #FBBF24; font-size: 12px; font-weight: bold;"
REGEX_PANEL_LABEL_STYLE = "color: #E7E5E4; font-size: 12px;"
REGEX_RESULT_IDLE_STYLE = "color: #78716C; font-size: 12px; padding: 2px 4px;"
REGEX_RESULT_SUCCESS_STYLE = "color: #34D399; font-size: 12px; padding: 2px 4px;"
REGEX_RESULT_FAILURE_STYLE = "color: #F87171; font-size: 12px; padding: 2px 4px;"
REGEX_RESULT_WARNING_STYLE = "color: #FBBF24; font-size: 12px; padding: 2px 4px;"
REGEX_PATTERN_INPUT_STYLE = """
    QLineEdit { background: #1D1C1A; color: #FBBF24; border: 1px solid #3A3632;
                border-radius: 6px; padding: 5px 10px; font-family: Consolas; font-size: 13px; }
"""
REGEX_TEST_INPUT_STYLE = """
    QLineEdit { background: #1D1C1A; color: #F5F5F4; border: 1px solid #3A3632;
                border-radius: 6px; padding: 5px 10px; font-size: 13px; }
"""

FILE_RESULTS_HEADER_STYLE = "color: #34D399; font-size: 12px; font-weight: bold; padding: 2px 4px;"
FILE_RESULTS_LIST_STYLE = """
    QListWidget {
        background: #1D1C1A;
        color: #F5F5F4;
        border-radius: 12px;
        border: 1px solid #2E2B28;
        outline: none;
    }
    QListWidget::item { border: none; }
"""

CONTEXT_MENU_STYLE = """
    QMenu {
        background: #1D1C1A;
        color: #F5F5F4;
        border: 1px solid #3A3632;
        border-radius: 8px;
        padding: 4px;
        font-size: 13px;
    }
    QMenu::item {
        padding: 7px 20px;
        border-radius: 4px;
    }
    QMenu::item:selected { background: #D97706; color: white; }
    QMenu::separator { height: 1px; background: #2E2B28; margin: 3px 8px; }
"""

TIMESTAMP_LEFT_STYLE = "color: #72767D; font-size: 10px; padding-left: 4px;"
TIMESTAMP_RIGHT_STYLE = "color: #72767D; font-size: 10px; padding-right: 4px;"

USER_MESSAGE_STYLE = """
    QLabel {
        background: #D97706;
        color: #FFFFFF;
        padding: 10px 16px;
        border-radius: 18px;
        border-bottom-right-radius: 4px;
        font-size: 14px;
    }
"""

ASSISTANT_MESSAGE_STYLE = """
    QTextBrowser {
        background: #1D1C1A;
        color: #F5F5F4;
        border-radius: 18px;
        border-bottom-left-radius: 4px;
        padding: 10px 16px;
        border: 1px solid #2E2B28;
        font-size: 14px;
    }
    QScrollBar { width: 0px; height: 0px; }
"""

HOME_BUTTON_STYLE = """
    QPushButton {
        background: #24221F;
        color: #D6D3D1;
        border: 1px solid #3A3632;
        border-radius: 10px;
        padding: 9px 14px;
        font-size: 12px;
        font-weight: bold;
    }
    QPushButton:hover { background: #2E2B28; color: #FEF3C7; border-color: #F59E0B; }
"""

RAG_REINDEX_BUTTON_STYLE = """
    QPushButton {
        background: #1D1C1A;
        color: #D6D3D1;
        border: 1px solid #383430;
        border-radius: 8px;
        padding: 6px 12px;
        font-size: 12px;
        font-weight: bold;
    }
    QPushButton:hover { background: #262421; border-color: #34D399; color: #6EE7B7; }
    QPushButton:disabled { color: #78716C; border-color: #2A2724; }
"""

BENTO_CARD_STYLE = """
    QFrame#BentoCard {
        background: #1D1C1A;
        border: 1px solid #2E2B28;
        border-radius: 14px;
    }
    QFrame#BentoCard:hover {
        background: #24221F;
        border: 1px solid #F59E0B;
    }
"""

CHAT_SEARCH_INPUT_STYLE = """
    QLineEdit {
        background: #141413;
        color: #E7E5E4;
        border: 1px solid #2C2A28;
        border-radius: 8px;
        padding: 6px 10px;
        font-size: 12px;
    }
    QLineEdit:focus { border-color: #F59E0B; }
"""

STOP_BUTTON_STYLE = """
    QPushButton {
        background: #3B1D1D;
        color: #FCA5A5;
        border: 1px solid #7F1D1D;
        border-radius: 10px;
        padding: 9px 14px;
        font-size: 12px;
        font-weight: bold;
    }
    QPushButton:hover { background: #DC2626; color: white; border-color: #DC2626; }
"""
