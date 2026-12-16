"""Jarvis 데스크톱 UI 에서 사용하는 스타일 상수 모음입니다.

Hologram Blueprint HUD 테마의 색상과 위젯 스타일을 한곳에서 관리합니다.
"""

APP_TOOLTIP_STYLE = """
    QToolTip {
        background: #071020;
        color: #E0F2FE;
        border: 1px solid #1E4976;
        border-radius: 6px;
        padding: 5px 8px;
        font-size: 12px;
    }
"""

SIDEBAR_PANEL_STYLE = "background: #071020;"
CHAT_PANEL_STYLE = "background: #040B16;"
TRANSPARENT_BACKGROUND_STYLE = "background: transparent;"
VERTICAL_DIVIDER_STYLE = "background: #16325C; border: none; max-width: 1px;"
HEADER_STYLE = "background: #071020; border-bottom: 1px solid #16325C;"
INPUT_PANEL_STYLE = "background: #071020; border-top: 1px solid #16325C;"
MESSAGE_CONTAINER_STYLE = "background: transparent;"
HORIZONTAL_SEPARATOR_STYLE = "color: #16325C; margin: 6px 0;"

PRIMARY_BUTTON_STYLE = """
    QPushButton { background: #0C2A45; color: #38BDF8; border: 1px solid #38BDF8; border-radius: 10px; padding: 9px; font-size: 13px; font-weight: bold; }
    QPushButton:hover { background: #0284C7; color: #FFFFFF; }
    QPushButton:pressed { background: #0369A1; color: #FFFFFF; }
"""

DANGER_OUTLINE_BUTTON_STYLE = """
    QPushButton { background: transparent; color: #FCA5A5; border: 1px solid #7F1D1D; border-radius: 8px; padding: 8px; font-size: 12px; }
    QPushButton:hover { background: #DC2626; color: white; border-color: #DC2626; }
"""

CHAT_LIST_STYLE = """
    QListWidget { background: transparent; color: #7DD3FC; border: none; font-size: 13px; outline: none; }
    QListWidget::item { padding: 7px 10px; border-radius: 8px; margin: 1px 0; }
    QListWidget::item:hover { background: #0D223D; color: #F0F9FF; }
    QListWidget::item:selected { background: #102C4F; color: #FFFFFF; border-left: 2px solid #38BDF8; }
"""

CHAT_SCROLL_AREA_STYLE = """
    QScrollArea { background: #040B16; border: none; }
    QScrollBar:vertical { background: #071020; width: 6px; border-radius: 3px; }
    QScrollBar::handle:vertical { background: #1E4976; border-radius: 3px; min-height: 30px; }
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
"""

TITLE_LABEL_STYLE = "color: #38BDF8; font-size: 14px; font-weight: bold;"
SECTION_LABEL_STYLE = "color: #38BDF8; font-size: 10px; font-weight: bold; padding: 2px 4px; letter-spacing: 1px;"
STATUS_BADGE_IDLE_STYLE = "QLabel, QPushButton { color: #7DD3FC; background: #0A182E; border: 1px solid #1E4976; font-size: 11px; padding: 4px 10px; border-radius: 8px; }"
STATUS_BADGE_READY_STYLE = "QLabel, QPushButton { color: #34D399; background: #082722; border: 1px solid #059669; font-size: 11px; padding: 4px 10px; border-radius: 8px; }"
MODE_BADGE_STYLE = """
    QLabel { background: #0C2A45; color: #38BDF8; border: 1px solid #38BDF8; font-size: 11px;
             padding: 3px 10px; border-radius: 10px; font-weight: bold; }
"""

MODEL_SELECTOR_STYLE = """
    QComboBox {
        background-color: #0A182E;
        color: #7DD3FC;
        border: 1px solid #1E4976;
        border-radius: 8px;
        padding: 4px 10px;
        font-size: 11px;
        font-weight: bold;
    }
    QComboBox::drop-down {
        border: none;
    }
    QComboBox QAbstractItemView {
        background-color: #071020;
        color: #E0F2FE;
        selection-background-color: #102C4F;
        border: 1px solid #1E4976;
    }
"""

TEXT_EDIT_STYLE = """
    QTextEdit {
        background: #0A182E;
        color: #E0F2FE;
        border: 1px solid #1E4976;
        border-radius: 12px;
        padding: 10px 16px;
        font-size: 14px;
        font-family: 'Segoe UI';
    }
    QTextEdit:focus { background: #0D1F3B; border-color: #38BDF8; }
    QScrollBar:vertical { width: 4px; background: transparent; }
    QScrollBar::handle:vertical { background: #1E4976; border-radius: 2px; }
"""

PASTED_BADGE_STYLE = """
    QLabel {
        background: #0284C7;
        color: #FFFFFF;
        font-size: 11px;
        font-weight: bold;
        border-radius: 6px;
        padding: 2px 8px;
        font-family: 'Segoe UI';
    }
"""

REGEX_PANEL_TITLE_STYLE = "color: #38BDF8; font-size: 12px; font-weight: bold;"
REGEX_PANEL_LABEL_STYLE = "color: #BAE6FD; font-size: 12px;"
REGEX_RESULT_IDLE_STYLE = "color: #5B8AB8; font-size: 12px; padding: 2px 4px;"
REGEX_RESULT_SUCCESS_STYLE = "color: #34D399; font-size: 12px; padding: 2px 4px;"
REGEX_RESULT_FAILURE_STYLE = "color: #FCA5A5; font-size: 12px; padding: 2px 4px;"
REGEX_RESULT_WARNING_STYLE = "color: #FBBF24; font-size: 12px; padding: 2px 4px;"
REGEX_PATTERN_INPUT_STYLE = """
    QLineEdit { background: #071020; color: #38BDF8; border: 1px solid #1E4976;
                border-radius: 6px; padding: 5px 10px; font-family: Consolas; font-size: 13px; }
"""
REGEX_TEST_INPUT_STYLE = """
    QLineEdit { background: #071020; color: #E0F2FE; border: 1px solid #1E4976;
                border-radius: 6px; padding: 5px 10px; font-size: 13px; }
"""

FILE_RESULTS_HEADER_STYLE = "color: #38BDF8; font-size: 12px; font-weight: bold; padding: 2px 4px;"
FILE_RESULTS_LIST_STYLE = """
    QListWidget {
        background: #0A182E;
        color: #E0F2FE;
        border-radius: 12px;
        border: 1px solid #1E4976;
        outline: none;
    }
    QListWidget::item { border: none; }
"""

CONTEXT_MENU_STYLE = """
    QMenu {
        background: #071020;
        color: #E0F2FE;
        border: 1px solid #1E4976;
        border-radius: 8px;
        padding: 4px;
        font-size: 13px;
    }
    QMenu::item {
        padding: 7px 20px;
        border-radius: 4px;
    }
    QMenu::item:selected { background: #0284C7; color: white; }
    QMenu::separator { height: 1px; background: #16325C; margin: 3px 8px; }
"""

TIMESTAMP_LEFT_STYLE = "color: #5B8AB8; font-size: 10px; padding-left: 4px;"
TIMESTAMP_RIGHT_STYLE = "color: #5B8AB8; font-size: 10px; padding-right: 4px;"

USER_MESSAGE_STYLE = """
    QLabel {
        background: #0B3B66;
        color: #F0F9FF;
        border: 1px solid #38BDF8;
        padding: 10px 16px;
        border-radius: 14px;
        border-bottom-right-radius: 4px;
        font-size: 14px;
    }
"""

ASSISTANT_MESSAGE_STYLE = """
    QTextBrowser {
        background: #0A182E;
        color: #E0F2FE;
        border-radius: 14px;
        border-bottom-left-radius: 4px;
        padding: 10px 16px;
        border: 1px solid #1E4976;
        font-size: 14px;
    }
    QScrollBar { width: 0px; height: 0px; }
"""

HOME_BUTTON_STYLE = """
    QPushButton {
        background: #0B223B;
        color: #38BDF8;
        border: 1px solid #38BDF8;
        border-radius: 10px;
        padding: 9px 14px;
        font-size: 12px;
        font-weight: bold;
    }
    QPushButton:hover { background: #0284C7; color: #FFFFFF; }
"""

RAG_REINDEX_BUTTON_STYLE = """
    QPushButton {
        background: #0A182E;
        color: #38BDF8;
        border: 1px solid #1E4976;
        border-radius: 8px;
        padding: 6px 12px;
        font-size: 12px;
        font-weight: bold;
    }
    QPushButton:hover { background: #102B4D; border-color: #38BDF8; color: #F0F9FF; }
    QPushButton:disabled { color: #5B8AB8; border-color: #16325C; }
"""

BENTO_CARD_STYLE = """
    QFrame#BentoCard {
        background: #0A182E;
        border: 1px solid #1E4976;
        border-radius: 12px;
    }
    QFrame#BentoCard:hover {
        background: #0F2342;
        border: 1px solid #38BDF8;
    }
"""

CHAT_SEARCH_INPUT_STYLE = """
    QLineEdit {
        background: #040B16;
        color: #E0F2FE;
        border: 1px solid #16325C;
        border-radius: 8px;
        padding: 6px 10px;
        font-size: 12px;
    }
    QLineEdit:focus { border-color: #38BDF8; }
"""

STOP_BUTTON_STYLE = """
    QPushButton {
        background: #2A1218;
        color: #FCA5A5;
        border: 1px solid #DC2626;
        border-radius: 10px;
        padding: 9px 14px;
        font-size: 12px;
        font-weight: bold;
    }
    QPushButton:hover { background: #DC2626; color: white; border-color: #DC2626; }
"""

ICON_TOOL_BUTTON_STYLE = """
    QPushButton {
        background: #071020;
        color: #7DD3FC;
        border: 1px solid #16325C;
        border-radius: 8px;
        padding: 6px 9px;
        font-size: 13px;
    }
    QPushButton:hover { background: #0A182E; border-color: #38BDF8; color: #E0F2FE; }
    QPushButton:disabled { color: #334155; border-color: #0F2342; }
"""

ICON_TOOL_ACTIVE_STYLE = """
    QPushButton {
        background: #1B2810;
        color: #FDE68A;
        border: 1px solid #F59E0B;
        border-radius: 8px;
        padding: 6px 9px;
        font-size: 13px;
        font-weight: bold;
    }
    QPushButton:hover { background: #2D3F14; border-color: #FBBF24; }
"""

BRIEFING_BUTTON_STYLE = """
    QPushButton {
        background: #0A1E36;
        color: #FDE68A;
        border: 1px solid #F59E0B;
        border-radius: 8px;
        padding: 6px 14px;
        font-size: 12px;
        font-weight: bold;
    }
    QPushButton:hover { background: #143254; border-color: #FBBF24; color: #FFFFFF; }
"""

USER_TOGGLE_BUTTON_STYLE = """
    QPushButton {
        background: transparent;
        color: #7DD3FC;
        border: none;
        padding: 2px 6px;
        font-size: 11px;
        font-weight: bold;
    }
    QPushButton:hover { color: #E0F2FE; text-decoration: underline; }
"""


