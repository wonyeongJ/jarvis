"""Jarvis 데스크톱 UI 에서 재사용하는 위젯 모음입니다.

이 모듈은 마크다운 렌더러, 자동 높이 입력창, 정규식 테스트 패널,
로컬 파일 검색 결과 위젯, 채팅 말풍선을 제공합니다.
"""

import base64
import datetime
import math
import os
import re

import markdown2
from pygments.formatters import HtmlFormatter
from PyQt5.QtCore import (
    QBuffer,
    QIODevice,
    QObject,
    QPointF,
    QRect,
    QRectF,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    QUrlQuery,
    pyqtSignal,
)
from PyQt5.QtGui import QColor, QCursor, QFont, QFontMetrics, QImage, QPainter, QPen, QPixmap, QPolygonF, QRadialGradient
from PyQt5.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStyledItemDelegate,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QStyle,
    QToolTip,
)

from services.file_action_service import (
    copy_path_to_desktop,
    move_path_to_recycle_bin,
    open_parent_folder,
    open_path,
)
from ui.styles import (
    ASSISTANT_MESSAGE_STYLE,
    BENTO_CARD_STYLE,
    BRIEFING_BUTTON_STYLE,
    CONTEXT_MENU_STYLE,
    FILE_RESULTS_HEADER_STYLE,
    FILE_RESULTS_LIST_STYLE,
    PASTED_BADGE_STYLE,
    RAG_REINDEX_BUTTON_STYLE,
    REGEX_PANEL_LABEL_STYLE,
    REGEX_PANEL_TITLE_STYLE,
    REGEX_PATTERN_INPUT_STYLE,
    REGEX_RESULT_FAILURE_STYLE,
    REGEX_RESULT_IDLE_STYLE,
    REGEX_RESULT_SUCCESS_STYLE,
    REGEX_RESULT_WARNING_STYLE,
    REGEX_TEST_INPUT_STYLE,
    TEXT_EDIT_STYLE,
    TIMESTAMP_LEFT_STYLE,
    TIMESTAMP_RIGHT_STYLE,
    USER_MESSAGE_STYLE,
)


class MarkdownRenderer:
    """어시스턴트 응답용 마크다운을 HTML 로 렌더링합니다."""

    formatter = HtmlFormatter(style="monokai")

    @staticmethod
    def render(text):
        """마크다운 텍스트를 코드 복사 링크가 포함된 HTML 로 변환합니다."""
        import re as common_re
        # 아직 마크다운 링크 형태가 아닌 순수 http URL을 마크다운 문법으로 감싸 클릭 가능하게 만듭니다.
        text = common_re.sub(r'(?<!\]\()(https?://[^\s\)]+)', r'[\1](\1)', text)
        html = markdown2.markdown(text, extras=["fenced-code-blocks", "target-blank-links", "tables", "strike"])
        style = MarkdownRenderer.formatter.get_style_defs(".codehilite")
        full_style = f"""
        <style>
        {style}
        body {{ font-family: 'Segoe UI', sans-serif; font-size: 14px; line-height: 1.6; color: #E0F2FE; }}
        p {{ margin: 4px 0; }}
        blockquote {{ border-left: 3px solid #38BDF8; margin: 6px 0; padding: 4px 12px; color: #BAE6FD; background: #071020; border-radius: 4px; }}
        table {{ border-collapse: collapse; margin: 8px 0; width: 100%; font-size: 13px; }}
        th, td {{ border: 1px solid #1E4976; padding: 6px 10px; text-align: left; }}
        th {{ background: #0E2442; color: #38BDF8; font-weight: bold; }}
        tr:nth-child(even) td {{ background: #081529; }}
        .code-wrapper {{ margin: 6px 0; }}
        .copy-link {{ float: right; font-size: 11px; color: #7DD3FC;
                      text-decoration: none; padding: 2px 8px;
                      background: #0E2442; border: 1px solid #1E4976; border-radius: 5px; }}
        .copy-link:hover {{ color: #040B16; background: #38BDF8; border-color: #38BDF8; }}
        .codehilite {{ border-radius: 8px; padding: 10px; overflow-x: auto;
                       margin: 0; clear: both; border: 1px solid #16325C; }}
        .codehilite pre {{ margin: 0; }}
        code {{ font-family: 'Consolas', monospace; font-size: 13px; }}
        </style>
        """
        import re as html_re
        from html.parser import HTMLParser
        from urllib.parse import quote

        class _TextExtractor(HTMLParser):
            """렌더링된 HTML 조각에서 순수 텍스트만 추출합니다."""

            def __init__(self):
                """텍스트 수집 버퍼를 초기화합니다."""
                super().__init__()
                self.parts = []

            def handle_data(self, data):
                """HTML 의 텍스트 노드를 수집합니다."""
                self.parts.append(data)

            def get_text(self):
                """수집한 텍스트를 하나로 합쳐 반환합니다."""
                return "".join(self.parts)

        def wrap_code(match):
            """코드 블록 위에 복사 링크를 붙여 감쌉니다."""
            raw_html = match.group(0)
            extractor = _TextExtractor()
            extractor.feed(raw_html)
            code_text = extractor.get_text().strip()
            encoded = quote(code_text, safe="")
            button = f'<a class="copy-link" href="copy://code?text={encoded}">복사</a>'
            return f'<div class="code-wrapper">{button}{raw_html}</div>'

        html = html_re.sub(r'<div class="codehilite">.*?</div>', wrap_code, html, flags=html_re.DOTALL)
        return f"{full_style}{html}"


class MarkdownRenderSignals(QObject):
    """QRunnable에서 결과를 전달받기 위한 시그널 전용 컨테이너입니다."""
    finished = pyqtSignal(str)


class MarkdownRenderWorker(QRunnable):
    """마크다운 렌더링을 백그라운드 스레드풀에서 수행하는 워커입니다."""

    def __init__(self, text):
        super().__init__()
        self.text = text
        self.signals = MarkdownRenderSignals()

    def run(self):
        """실제 렌더링을 실행하고 결과를 시그널로 보냅니다."""
        try:
            rendered_html = MarkdownRenderer.render(self.text)
            self.signals.finished.emit(rendered_html)
        except Exception:
            # 실패 시 일반 텍스트라도 반환
            self.signals.finished.emit(self.text)


class AutoExpandingTextEdit(QTextEdit):
    """입력 내용에 따라 높이가 늘어나고 코드·이미지 붙여넣기를 지원하는 입력창입니다."""

    submit = pyqtSignal()
    image_pasted = pyqtSignal(bytes, str)

    MIN_H = 46
    MAX_H = 200

    _CODE_PATTERNS = [
        r"^\s*(public|private|protected|class|import|package)\s",
        r"^\s*(def |function |var |let |const |<\?php)",
        r"at\s+[\w\.\$]+\([\w\.]+:\d+\)",
        r"ORA-\d{4,5}",
        r"Exception in thread",
        r"^\s*(SELECT|INSERT|UPDATE|DELETE|CREATE|ALTER)\s",
        r"[{};]\s*$",
    ]
    _CODE_RE = [re.compile(pattern, re.MULTILINE | re.IGNORECASE) for pattern in _CODE_PATTERNS]

    def __init__(self):
        """입력창 UI 와 자동 높이 조절 동작을 초기화합니다."""
        super().__init__()
        self.setPlaceholderText("메시지를 입력하세요. Enter 전송 / Shift+Enter 줄바꿈")
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMinimumHeight(self.MIN_H)
        self.setMaximumHeight(self.MIN_H)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.document().contentsChanged.connect(self._adjust_height)
        self.setStyleSheet(TEXT_EDIT_STYLE)

        self._badge = QLabel("붙여넣음", self)
        self._badge.setStyleSheet(PASTED_BADGE_STYLE)
        self._badge.hide()
        self._badge_timer = QTimer(self)
        self._badge_timer.setSingleShot(True)
        self._badge_timer.timeout.connect(self._badge.hide)

    def _detect_lang(self, text):
        """붙여넣은 코드의 언어를 간단히 추정합니다."""
        text_lower = text.lower()
        if any(keyword in text_lower for keyword in ["select ", "insert ", "update ", "delete ", "from ", "where ", "ora-"]):
            return "sql"
        if any(keyword in text_lower for keyword in ["public class", "import java", "spring", "servlet", "@controller", "exception in thread", "at org.", "at com."]):
            return "java"
        if any(keyword in text_lower for keyword in ["function(", "$(", "jquery", "var ", "const ", "let ", "console.log"]):
            return "javascript"
        if any(keyword in text_lower for keyword in ["<html", "<div", "<jsp:", "<%", "%>"]):
            return "html"
        if any(keyword in text_lower for keyword in ["def ", "import ", "class ", "print(", "python"]):
            return "python"
        return "java"

    def _is_code(self, text):
        """붙여넣은 내용이 코드나 스택트레이스인지 판단합니다."""
        if text.count("\n") < 2:
            return False
        return any(pattern.search(text) for pattern in self._CODE_RE)

    def _show_badge(self):
        """입력창 오른쪽 아래에 붙여넣기 배지를 잠깐 보여줍니다."""
        self._badge.adjustSize()
        x_pos = self.width() - self._badge.width() - 10
        y_pos = self.height() - self._badge.height() - 8
        self._badge.move(x_pos, y_pos)
        self._badge.raise_()
        self._badge.show()
        self._badge_timer.start(2000)

    def resizeEvent(self, event):
        """리사이즈될 때 배지 위치를 다시 맞춥니다."""
        super().resizeEvent(event)
        if self._badge.isVisible():
            x_pos = self.width() - self._badge.width() - 10
            y_pos = self.height() - self._badge.height() - 8
            self._badge.move(x_pos, y_pos)

    def insertFromMimeData(self, source):
        """이미지 또는 코드 붙여넣기를 감지해 적절한 형태로 입력창에 반영합니다."""
        if source.hasImage():
            qimg = QImage(source.imageData())
            if not qimg.isNull():
                buf = QBuffer()
                buf.open(QIODevice.WriteOnly)
                qimg.save(buf, "PNG")
                raw = bytes(buf.data())
                buf.close()
                if raw:
                    self.image_pasted.emit(raw, "image/png")
                    return

        if source.hasUrls():
            ext_mime = {
                ".png": "image/png",
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".webp": "image/webp",
                ".bmp": "image/bmp",
                ".gif": "image/gif",
            }
            emitted_any = False
            for qurl in source.urls():
                if not qurl.isLocalFile():
                    continue
                local_path = qurl.toLocalFile()
                ext = os.path.splitext(local_path)[1].lower()
                if ext in ext_mime and os.path.isfile(local_path) and os.path.getsize(local_path) <= 10 * 1024 * 1024:
                    try:
                        with open(local_path, "rb") as fp:
                            self.image_pasted.emit(fp.read(), ext_mime[ext])
                            emitted_any = True
                    except OSError:
                        pass
            if emitted_any:
                return

        if source.hasText():
            pasted = source.text()
            if self._is_code(pasted):
                lang = self._detect_lang(pasted)
                current = self.toPlainText().strip()
                if not current:
                    self.setPlainText(f"```{lang}\n{pasted.strip()}\n```")
                else:
                    cursor = self.textCursor()
                    cursor.movePosition(cursor.End)
                    cursor.insertText(f"\n```{lang}\n{pasted.strip()}\n```")
                self._show_badge()
                return
        super().insertFromMimeData(source)

    def _adjust_height(self):
        """문서 높이에 맞춰 입력창 높이를 제한 범위 안에서 조정합니다."""
        document_height = int(self.document().size().height()) + 20
        new_height = max(self.MIN_H, min(document_height, self.MAX_H))
        self.setMinimumHeight(new_height)
        self.setMaximumHeight(new_height)

    def keyPressEvent(self, event):
        """Enter 는 전송, Shift+Enter 는 줄바꿈으로 처리합니다."""
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if event.modifiers() & Qt.ShiftModifier:
                super().keyPressEvent(event)
            else:
                self.submit.emit()
        else:
            super().keyPressEvent(event)

    def text(self):
        """현재 입력된 순수 텍스트를 반환합니다."""
        return self.toPlainText()

    def clear(self):
        """입력창을 비우고 최소 높이로 되돌립니다."""
        super().clear()
        self.setMinimumHeight(self.MIN_H)
        self.setMaximumHeight(self.MIN_H)


class AutoTextBrowser(QTextBrowser):
    """어시스턴트 응답 길이에 맞춰 높이를 자동 조절하는 읽기 전용 브라우저입니다."""

    def __init__(self):
        """브라우저와 복사 링크 처리 동작을 초기화합니다."""
        super().__init__()
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.document().contentsChanged.connect(self._update_height)
        self.anchorClicked.connect(self._handle_anchor)
        self.setOpenLinks(False)

    def _handle_anchor(self, url):
        """copy:// 링크는 클립보드에 복사하고, http/https 일반 링크는 외부 웹 브라우저로 엽니다."""
        if url.scheme() == "copy":
            from urllib.parse import unquote

            query = QUrlQuery(url)
            if query.hasQueryItem("text"):
                code_text = unquote(query.queryItemValue("text"))
            else:
                raw = url.toString()
                code_text = unquote(raw[len("copy://"):]) if raw.startswith("copy://") else unquote(url.path().lstrip("/"))
            QApplication.clipboard().setText(code_text)
            QToolTip.showText(QCursor.pos(), "코드가 복사되었습니다.", self)
        elif url.scheme() in ("http", "https"):
            from PyQt5.QtGui import QDesktopServices
            QDesktopServices.openUrl(url)

    def _update_height(self):
        """렌더링된 문서 높이에 맞게 위젯 높이를 갱신합니다."""
        self.setFixedHeight(self._calc_height())

    def _calc_height(self):
        """현재 문서 높이를 계산하고 긴 답변이 잘리지 않도록 여유 있게 허용합니다."""
        self.document().setTextWidth(self.viewport().width() or 640)
        height = int(self.document().size().height()) + 28
        return max(44, min(height, 12000))

    def resizeEvent(self, event):
        """가로폭이 바뀌면 높이도 다시 계산합니다."""
        super().resizeEvent(event)
        self._update_height()


class RegexTestPanel(QWidget):
    """생성된 정규식을 바로 시험해볼 수 있는 보조 패널입니다."""

    def __init__(self, pattern=""):
        """패턴 입력창과 테스트 입력창을 포함한 패널을 만듭니다."""
        super().__init__()
        self.setMaximumWidth(700)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 6, 10, 6)
        outer.setSpacing(6)

        header = QLabel("정규식 테스트")
        header.setStyleSheet(REGEX_PANEL_TITLE_STYLE)
        outer.addWidget(header)

        pattern_row = QHBoxLayout()
        pattern_label = QLabel("패턴")
        pattern_label.setStyleSheet(REGEX_PANEL_LABEL_STYLE)
        pattern_label.setFixedWidth(50)
        self.pattern_input = QLineEdit(pattern)
        self.pattern_input.setPlaceholderText("정규식 패턴을 입력하세요...")
        self.pattern_input.setStyleSheet(REGEX_PATTERN_INPUT_STYLE)
        self.pattern_input.textChanged.connect(self._test)
        pattern_row.addWidget(pattern_label)
        pattern_row.addWidget(self.pattern_input)
        outer.addLayout(pattern_row)

        sample_row = QHBoxLayout()
        sample_label = QLabel("샘플")
        sample_label.setStyleSheet(REGEX_PANEL_LABEL_STYLE)
        sample_label.setFixedWidth(50)
        self.test_input = QLineEdit()
        self.test_input.setPlaceholderText("테스트할 문자열을 입력하세요...")
        self.test_input.setStyleSheet(REGEX_TEST_INPUT_STYLE)
        self.test_input.textChanged.connect(self._test)
        sample_row.addWidget(sample_label)
        sample_row.addWidget(self.test_input)
        outer.addLayout(sample_row)

        self.result_label = QLabel("결과: 패턴과 샘플 문자열을 입력하세요.")
        self.result_label.setStyleSheet(REGEX_RESULT_IDLE_STYLE)
        self.result_label.setWordWrap(True)
        outer.addWidget(self.result_label)

        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)

    def _test(self):
        """현재 패턴으로 샘플 문자열을 검사합니다."""
        pattern = self.pattern_input.text().strip()
        test_str = self.test_input.text()
        if not pattern or not test_str:
            self.result_label.setText("결과: 패턴과 샘플 문자열을 입력하세요.")
            self.result_label.setStyleSheet(REGEX_RESULT_IDLE_STYLE)
            return

        try:
            matches = list(re.finditer(pattern, test_str))
            if matches:
                groups_info = ""
                for index, match in enumerate(matches[:5], 1):
                    groups = match.groups()
                    groups_info += f"  매칭 {index}: '{match.group()}'"
                    if groups:
                        groups_info += f"  그룹: {groups}"
                    groups_info += "\n"
                self.result_label.setText(f"총 {len(matches)}건 매칭\n{groups_info}")
                self.result_label.setStyleSheet(REGEX_RESULT_SUCCESS_STYLE)
            else:
                self.result_label.setText("매칭 결과가 없습니다.")
                self.result_label.setStyleSheet(REGEX_RESULT_FAILURE_STYLE)
        except re.error as error:
            self.result_label.setText(f"정규식 오류: {error}")
            self.result_label.setStyleSheet(REGEX_RESULT_WARNING_STYLE)

    def set_pattern(self, pattern):
        """패널의 현재 정규식 패턴을 교체합니다."""
        self.pattern_input.setText(pattern)


class FileSearchResultItemDelegate(QStyledItemDelegate):
    """로컬 파일 검색 결과를 2줄 레이아웃으로 그려주는 delegate 입니다."""

    ROW_HEIGHT = 58

    def paint(self, painter, option, index):
        """아이콘, 파일명, 경로를 포함한 검색 결과 행을 그립니다."""
        painter.save()
        if option.state & QStyle.State_Selected:
            painter.fillRect(option.rect, QColor("#0284C7"))
        elif option.state & QStyle.State_MouseOver:
            painter.fillRect(option.rect, QColor("#102847"))
        else:
            painter.fillRect(option.rect, QColor("#0A182E"))

        painter.setPen(QColor("#1E4976"))
        painter.drawLine(option.rect.left(), option.rect.bottom(), option.rect.right(), option.rect.bottom())

        full_path = index.data(Qt.UserRole)
        number = index.data(Qt.UserRole + 1)
        icon = index.data(Qt.UserRole + 2)
        name = index.data(Qt.UserRole + 3)

        x_pos = option.rect.left() + 12
        y_pos = option.rect.top()
        width = option.rect.width() - 24

        is_selected = bool(option.state & QStyle.State_Selected)
        name_color = QColor("#FFFFFF") if is_selected else QColor("#E0F2FE")
        path_color = QColor("#F0F9FF") if is_selected else QColor("#7DD3FC")

        painter.setPen(QColor("#5B8AB8") if not is_selected else QColor("#F0F9FF"))
        painter.setFont(QFont("Segoe UI", 10))
        painter.drawText(QRect(x_pos, y_pos, 28, self.ROW_HEIGHT), Qt.AlignVCenter | Qt.AlignRight, f"{number}.")

        painter.setFont(QFont("Segoe UI Emoji", 14))
        painter.setPen(name_color)
        painter.drawText(QRect(x_pos + 32, y_pos, 24, self.ROW_HEIGHT), Qt.AlignVCenter | Qt.AlignHCenter, icon)

        text_x = x_pos + 64
        text_width = width - 64

        painter.setFont(QFont("Segoe UI", 11, QFont.Bold))
        painter.setPen(name_color)
        name_rect = QRect(text_x, y_pos + 6, text_width, 22)
        painter.drawText(name_rect, Qt.AlignLeft | Qt.AlignVCenter, painter.fontMetrics().elidedText(name, Qt.ElideMiddle, text_width))

        painter.setFont(QFont("Segoe UI", 9))
        painter.setPen(path_color)
        path_rect = QRect(text_x, y_pos + 30, text_width, 18)
        painter.drawText(path_rect, Qt.AlignLeft | Qt.AlignVCenter, painter.fontMetrics().elidedText(full_path, Qt.ElideMiddle, text_width))
        painter.restore()

    def sizeHint(self, option, index):
        """각 검색 결과 행의 고정 높이를 반환합니다."""
        return QSize(0, self.ROW_HEIGHT)


class FileSearchResultsBubble(QWidget):
    """로컬 파일 검색 결과를 리스트 형태로 보여주는 말풍선 위젯입니다."""

    def __init__(self, items):
        """검색 결과 헤더, 리스트, 시각 정보를 렌더링합니다."""
        super().__init__()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 4, 10, 4)
        outer.setSpacing(4)

        header = QLabel(f"PC 파일 검색 결과 ({len(items)}개)  더블클릭: 열기 / 우클릭: 메뉴")
        header.setStyleSheet(FILE_RESULTS_HEADER_STYLE)
        outer.addWidget(header)

        self.list_widget = QListWidget()
        self.list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list_widget.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list_widget.setMouseTracking(True)
        self.list_widget.setItemDelegate(FileSearchResultItemDelegate(self.list_widget))
        self.list_widget.setStyleSheet(FILE_RESULTS_LIST_STYLE)

        for index, (icon, name, _folder, full_path) in enumerate(items, 1):
            item = QListWidgetItem()
            item.setData(Qt.UserRole, full_path)
            item.setData(Qt.UserRole + 1, index)
            item.setData(Qt.UserRole + 2, icon)
            item.setData(Qt.UserRole + 3, name)
            self.list_widget.addItem(item)

        self.list_widget.setFixedHeight(min(len(items) * FileSearchResultItemDelegate.ROW_HEIGHT + 2, 420))
        self.list_widget.setMaximumWidth(700)
        self.list_widget.itemDoubleClicked.connect(self._open_item)
        self.list_widget.customContextMenuRequested.connect(self._show_context_menu)
        outer.addWidget(self.list_widget)

        time_label = QLabel(datetime.datetime.now().strftime("%H:%M"))
        time_label.setStyleSheet(TIMESTAMP_LEFT_STYLE)
        outer.addWidget(time_label)

        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)

    def _open_item(self, item):
        """더블클릭한 검색 결과 파일을 엽니다."""
        path = item.data(Qt.UserRole)
        try:
            open_path(path)
        except Exception as error:
            print("파일 열기에 실패했습니다:", error)

    def _show_context_menu(self, pos):
        """선택한 검색 결과 항목의 컨텍스트 메뉴를 엽니다."""
        item = self.list_widget.itemAt(pos)
        if not item:
            return
        path = item.data(Qt.UserRole)

        menu = QMenu(self)
        menu.setStyleSheet(CONTEXT_MENU_STYLE)

        action_open = menu.addAction("파일 열기")
        action_open_folder = menu.addAction("폴더 열기")
        action_copy_path = menu.addAction("경로 복사")
        menu.addSeparator()
        action_copy_desktop = menu.addAction("바탕화면에 복사")
        menu.addSeparator()
        action_delete = menu.addAction("삭제 (휴지통)")

        chosen_action = menu.exec_(self.list_widget.mapToGlobal(pos))

        if chosen_action == action_open:
            self._do_open(path)
        elif chosen_action == action_open_folder:
            self._do_open_folder(path)
        elif chosen_action == action_copy_path:
            QApplication.clipboard().setText(path)
        elif chosen_action == action_copy_desktop:
            self._do_copy_to_desktop(path)
        elif chosen_action == action_delete:
            self._do_delete(path)

    def _do_open(self, path):
        """선택한 파일 또는 폴더를 엽니다."""
        try:
            open_path(path)
        except Exception as error:
            QMessageBox.warning(self, "오류", str(error))

    def _do_open_folder(self, path):
        """선택한 경로의 상위 폴더를 엽니다."""
        try:
            open_parent_folder(path)
        except Exception as error:
            QMessageBox.warning(self, "오류", str(error))

    def _do_copy_to_desktop(self, path):
        """선택한 파일이나 폴더를 바탕화면으로 복사합니다."""
        try:
            destination = copy_path_to_desktop(path)
            QMessageBox.information(self, "복사 완료", f"바탕화면에 복사했습니다.\n{destination}")
        except Exception as error:
            QMessageBox.warning(self, "복사 실패", str(error))

    def _do_delete(self, path):
        """확인 후 선택한 항목을 휴지통으로 보냅니다."""
        name = os.path.basename(path)
        reply = QMessageBox.question(
            self,
            "삭제 확인",
            f"'{name}' 파일을 휴지통으로 이동하시겠습니까?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        try:
            move_path_to_recycle_bin(path)
            QMessageBox.information(self, "삭제 완료", f"휴지통으로 이동했습니다.\n{path}")
        except Exception as error:
            QMessageBox.warning(self, "삭제 실패", str(error))


class ChatMessageBubble(QWidget):
    """사용자 또는 어시스턴트 메시지를 보여주는 단일 말풍선입니다."""

    def __init__(self, text, is_user, images=None):
        """좌우 정렬 방식에 맞는 채팅 말풍선(선택적 첨부 이미지 포함)을 생성합니다."""
        super().__init__()
        self.is_user = is_user
        self.text = text
        self._is_rendering = False
        self._pending_text = None
        
        time_str = datetime.datetime.now().strftime("%H:%M")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 4, 10, 4)
        outer.setSpacing(4)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        if is_user:
            if images:
                img_row = QHBoxLayout()
                img_row.setContentsMargins(0, 0, 0, 0)
                img_row.setSpacing(6)
                img_row.addStretch()
                for img in images:
                    raw_bytes = img.get("bytes") if isinstance(img, dict) else img
                    if not raw_bytes and isinstance(img, dict) and img.get("data"):
                        raw_bytes = base64.b64decode(img["data"])
                    if not raw_bytes:
                        continue
                    pix = QPixmap()
                    if pix.loadFromData(raw_bytes):
                        scaled = pix.scaled(240, 170, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                        thumb = QLabel()
                        thumb.setPixmap(scaled)
                        thumb.setStyleSheet(
                            "background: #071020; border: 1px solid #38BDF8; "
                            "border-radius: 10px; padding: 4px;"
                        )
                        img_row.addWidget(thumb)
                outer.addLayout(img_row)

            display_text = text.strip() if text and text.strip() else "(이미지 첨부)"
            label = QLabel(display_text)
            label_font = QFont("Segoe UI")
            label_font.setPixelSize(14)
            label.setFont(label_font)
            label.setWordWrap(True)
            fm = QFontMetrics(label_font)
            natural_rect = fm.boundingRect(
                QRect(0, 0, 560, 10000),
                Qt.TextWordWrap | Qt.TextWrapAnywhere,
                display_text,
            )
            bubble_w = max(84, min(natural_rect.width() + 44, 620))
            wrapped_rect = fm.boundingRect(
                QRect(0, 0, max(40, bubble_w - 36), 10000),
                Qt.TextWordWrap | Qt.TextWrapAnywhere,
                display_text,
            )
            bubble_h = max(42, wrapped_rect.height() + 26)
            label.setFixedWidth(bubble_w)
            label.setMinimumHeight(bubble_h)
            label.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.MinimumExpanding)
            label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            label.setStyleSheet(USER_MESSAGE_STYLE)
            row.addStretch()
            row.addWidget(label)
            outer.addLayout(row)

            time_label = QLabel(time_str)
            time_label.setStyleSheet(TIMESTAMP_RIGHT_STYLE)
            time_label.setAlignment(Qt.AlignRight)
            outer.addWidget(time_label)
        else:
            self.browser = AutoTextBrowser()
            # 초기 렌더링은 동기로 진행하거나 빈 상태로 시작
            self.browser.setHtml(MarkdownRenderer.render(text))
            self.browser.setMaximumWidth(680)
            self.browser.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            self.browser.setOpenExternalLinks(True)
            self.browser.setStyleSheet(ASSISTANT_MESSAGE_STYLE)
            row.addWidget(self.browser)
            row.addStretch()
            outer.addLayout(row)

            self.time_label = QLabel(time_str)
            self.time_label.setStyleSheet(TIMESTAMP_LEFT_STYLE)
            self.time_label.setAlignment(Qt.AlignLeft)
            outer.addWidget(self.time_label)

        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)

    def set_model_label(self, label_text):
        """어시스턴트 말풍선의 타임스탬프 앞에 모델 식별자를 추가합니다."""
        if hasattr(self, "time_label"):
            current_time = datetime.datetime.now().strftime("%H:%M")
            self.time_label.setText(f"{label_text} • {current_time}")

    def update_text(self, text):
        """스트리밍 중인 어시스턴트 말풍선 내용을 비동기로 갱신합니다."""
        if not hasattr(self, "browser"):
            return

        if self._is_rendering:
            # 이미 렌더링 중이면 대기열에 저장
            self._pending_text = text
            return

        self._start_async_render(text)

    def _start_async_render(self, text):
        """글로벌 스레드풀을 통해 비동기 렌더링 작업을 예약합니다."""
        self._is_rendering = True
        self.text = text

        worker = MarkdownRenderWorker(text)
        worker.signals.finished.connect(self._on_render_finished)
        QThreadPool.globalInstance().start(worker)

    def _on_render_finished(self, rendered_html):
        """렌더링이 완료되면 UI를 갱신하고 대기 중인 작업이 있는지 확인합니다."""
        if hasattr(self, "browser"):
            self.browser.setHtml(rendered_html)
        
        self._is_rendering = False
        
        # 대기 중인 텍스트가 있으면 다시 렌더링 시작
        if self._pending_text is not None:
            next_text = self._pending_text
            self._pending_text = None
            self._start_async_render(next_text)


class ArcReactorWidget(QWidget):
    """스타크 아크 리액터 HUD 코어를 QPainter로 그리는 커스텀 위젯입니다."""

    def __init__(self, size: int = 76, animate: bool = True, parent=None):
        """코어 크기와 회전 애니메이션 여부를 초기화합니다."""
        super().__init__(parent)
        self._size = size
        self._animate = animate
        self._angle = 0.0
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WA_TranslucentBackground)

        self._timer = QTimer(self)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self._advance_angle)

    def _advance_angle(self):
        """회전 각도를 부드럽게 진행하고 다시 그립니다."""
        self._angle = (self._angle + 1.2) % 360.0
        self.update()

    def showEvent(self, event):
        """화면에 보일 때만 애니메이션 타이머를 시작합니다."""
        super().showEvent(event)
        if self._animate and not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event):
        """숨겨질 때 애니메이션 타이머를 중지해 CPU 점유를 0으로 유지합니다."""
        self._timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        """동심원 아크 링과 코어 삼각형을 안티앨리어싱으로 그립니다."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        radius = min(cx, cy) - 3.0
        if radius <= 4.0:
            return

        cyan = QColor("#38BDF8")
        amber = QColor("#F59E0B")
        glow = QColor("#E0F2FE")

        # 바깥쪽 회전 대시 링
        painter.save()
        painter.translate(cx, cy)
        painter.rotate(self._angle)
        outer_pen = QPen(cyan, max(1.4, radius * 0.06))
        outer_pen.setDashPattern([4, 3])
        painter.setPen(outer_pen)
        painter.drawEllipse(QRectF(-radius, -radius, radius * 2, radius * 2))
        painter.restore()

        # 중간 역회전 앰버 세그먼트 링
        r_mid = radius * 0.74
        painter.save()
        painter.translate(cx, cy)
        painter.rotate(-self._angle * 0.7)
        mid_pen = QPen(amber, max(1.2, radius * 0.05))
        mid_pen.setDashPattern([6, 4])
        painter.setPen(mid_pen)
        painter.drawEllipse(QRectF(-r_mid, -r_mid, r_mid * 2, r_mid * 2))
        painter.restore()

        # 안쪽 실선 링
        r_in = radius * 0.50
        painter.setPen(QPen(cyan, max(1.5, radius * 0.065)))
        painter.drawEllipse(QRectF(cx - r_in, cy - r_in, r_in * 2, r_in * 2))

        # 스타크 삼각형 코어
        r_tri = radius * 0.36
        triangle = QPolygonF([
            QPointF(cx, cy - r_tri),
            QPointF(cx + r_tri * 0.866, cy + r_tri * 0.5),
            QPointF(cx - r_tri * 0.866, cy + r_tri * 0.5),
        ])
        painter.setPen(QPen(cyan, max(1.2, radius * 0.05)))
        painter.drawPolygon(triangle)

        # 중앙 발광 코어 점
        r_dot = max(2.2, radius * 0.13)
        painter.setPen(Qt.NoPen)
        painter.setBrush(cyan)
        painter.drawEllipse(QRectF(cx - r_dot, cy - r_dot, r_dot * 2, r_dot * 2))
        r_core = r_dot * 0.5
        painter.setBrush(glow)
        painter.drawEllipse(QRectF(cx - r_core, cy - r_core, r_core * 2, r_core * 2))


class JarvisCoreVisualizer(QFrame):
    """사이드바 좌측 하단에 배치되는 반응형 Jarvis 홀로그램 코어 비주얼라이저입니다."""

    _DEFAULT_STATUS = {
        "standby": "CORE // STANDBY",
        "scanning": "SCANNING // ACTIVE",
        "responding": "SPEAKING // ACTIVE",
        "complete": "CORE // SYNCED",
    }

    def __init__(self, parent=None):
        """애니메이션 상태, 타이머, 카드 스타일을 초기화합니다."""
        super().__init__(parent)
        self.setObjectName("JarvisCoreCard")
        self.setFixedHeight(148)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Jarvis 코어 상태 모니터 (클릭 시 펄스 테스트)")
        self.setStyleSheet(
            "QFrame#JarvisCoreCard { background: #061122; border: 1px solid #1E4976; border-radius: 12px; }"
            "QFrame#JarvisCoreCard:hover { border: 1px solid #38BDF8; }"
        )

        self._state = "standby"
        self._status_text = self._DEFAULT_STATUS["standby"]
        self._angle = 0.0
        self._phase = 0.0
        self._speed = 0.9
        self._energy = 0.15
        self._scan_wave = 0.0
        self._flash = 0.0

        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

        self._burst_timer = QTimer(self)
        self._burst_timer.setSingleShot(True)
        self._burst_timer.timeout.connect(self._on_burst_timeout)
        self._burst_phase = "idle"

    def set_state(self, state: str, status_text: str | None = None):
        """비주얼라이저 동작 상태와 하단 HUD 상태 문자열을 갱신합니다."""
        if state not in self._DEFAULT_STATUS:
            state = "standby"
        if state in ("scanning", "responding"):
            self._burst_timer.stop()
            self._burst_phase = "idle"
        self._state = state
        self._status_text = status_text or self._DEFAULT_STATUS[state]
        if state == "scanning":
            self._energy = max(self._energy, 0.72)
        elif state == "responding":
            self._energy = max(self._energy, 1.0)
        self.update()

    def pulse_activity(self, intensity: float = 1.0):
        """토큰 수신/도구 호출 시 방사형 음파와 발광 에너지를 즉각 증폭합니다."""
        self._energy = min(1.35, max(self._energy, float(intensity)))
        self.update()

    def trigger_response_burst(self):
        """단발성 완성 응답 시에도 약 0.95초간 음파 파동 후 완료 플래시로 전환합니다."""
        self.set_state("responding", "SPEAKING // ACTIVE")
        self.pulse_activity(1.25)
        self._burst_phase = "complete_next"
        self._burst_timer.start(950)

    def trigger_complete_flash(self):
        """응답 완료 시 시안/에메랄드 플래시를 발광한 뒤 대기 상태로 복귀합니다."""
        self._state = "complete"
        self._status_text = self._DEFAULT_STATUS["complete"]
        self._flash = 1.0
        self._burst_phase = "standby_next"
        self._burst_timer.start(800)
        self.update()

    def _on_burst_timeout(self):
        """원샷 버스트 타이머 만료 시 다음 상태로 부드럽게 넘깁니다."""
        if self._burst_phase == "complete_next":
            self.trigger_complete_flash()
        elif self._burst_phase == "standby_next":
            self._burst_phase = "idle"
            self.set_state("standby")

    def stop_animation(self):
        """창 종료 시 모든 애니메이션 타이머를 정리합니다."""
        self._timer.stop()
        self._burst_timer.stop()

    def showEvent(self, event):
        """위젯이 보일 때만 30fps 애니메이션 타이머를 가동합니다."""
        super().showEvent(event)
        if not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event):
        """위젯이 숨겨질 때 애니메이션 타이머를 멈춥니다."""
        self._timer.stop()
        super().hideEvent(event)

    def mousePressEvent(self, event):
        """클릭 시 코어 펄스 반응을 보여줍니다."""
        if event.button() == Qt.LeftButton:
            self._flash = max(self._flash, 0.65)
            self.pulse_activity(1.15)
        super().mousePressEvent(event)

    def _tick(self):
        """프레임마다 회전 각도·음파 위상·에너지 감쇠를 부드럽게 보간합니다."""
        target_speed_map = {
            "standby": 0.9,
            "scanning": 4.2,
            "responding": 3.0,
            "complete": 2.0,
        }
        target_energy_map = {
            "standby": 0.16,
            "scanning": 0.72,
            "responding": 0.95,
            "complete": 0.55,
        }
        target_speed = target_speed_map.get(self._state, 0.9)
        target_energy = target_energy_map.get(self._state, 0.16)

        self._speed += (target_speed - self._speed) * 0.14
        self._energy += (target_energy - self._energy) * 0.10
        self._angle = (self._angle + self._speed) % 360.0
        self._phase += 0.14 if self._state in ("scanning", "responding") else 0.06

        if self._state == "scanning":
            self._scan_wave = (self._scan_wave + 0.025) % 1.0
        else:
            self._scan_wave = 0.0

        if self._flash > 0.0:
            self._flash = max(0.0, self._flash - 0.045)

        self.update()

    @staticmethod
    def _clamp_alpha(value: float) -> int:
        return max(0, min(255, int(value)))

    def paintEvent(self, event):
        """홀로그램 코너 브래킷, 글로우, 음파 스펙트럼, 아크 리액터, 반짝임, 상태바를 그립니다."""
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        w = float(self.width())
        h = float(self.height())
        cx = w / 2.0
        cy = h * 0.43
        base_r = min(w * 0.30, h * 0.27)
        if base_r <= 8.0:
            return

        is_active = self._state in ("scanning", "responding") or self._flash > 0.05
        cyan = QColor("#38BDF8")
        amber = QColor("#F59E0B")
        emerald = QColor("#34D399")
        glow_white = QColor("#E0F2FE")

        # 1. 4모서리 HUD 브래킷
        bracket_color = QColor(56, 189, 248, 210 if is_active else 95)
        painter.setPen(QPen(bracket_color, 1.4))
        m = 7.0
        b = 10.0
        corners = [
            (m, m, m + b, m, m, m + b),
            (w - m, m, w - m - b, m, w - m, m + b),
            (m, h - m, m + b, h - m, m, h - m - b),
            (w - m, h - m, w - m - b, h - m, w - m, h - m - b),
        ]
        for x0, y0, x1, y1, x2, y2 in corners:
            painter.drawLine(QPointF(x0, y0), QPointF(x1, y1))
            painter.drawLine(QPointF(x0, y0), QPointF(x2, y2))

        # 2. 중앙 방사형 홀로그램 글로우
        pulse_glow = 0.5 + 0.5 * math.sin(self._phase * 1.4)
        glow_alpha = self._clamp_alpha(40 + self._energy * 75 + self._flash * 95 + pulse_glow * 18)
        grad = QRadialGradient(QPointF(cx, cy), base_r * 1.75)
        if self._state == "complete" and self._flash > 0.2:
            grad.setColorAt(0.0, QColor(52, 211, 153, glow_alpha))
        elif self._state == "scanning":
            grad.setColorAt(0.0, QColor(245, 158, 11, self._clamp_alpha(glow_alpha * 0.65)))
            grad.setColorAt(0.45, QColor(56, 189, 248, self._clamp_alpha(glow_alpha * 0.55)))
        else:
            grad.setColorAt(0.0, QColor(56, 189, 248, glow_alpha))
        grad.setColorAt(1.0, QColor(4, 11, 22, 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(grad)
        painter.drawEllipse(QRectF(cx - base_r * 1.75, cy - base_r * 1.75, base_r * 3.5, base_r * 3.5))

        # 3. 스캔 레이더 / 완료 플래시 파동 링
        if self._state == "scanning":
            wave_r = base_r * (0.9 + self._scan_wave * 0.85)
            wave_alpha = self._clamp_alpha((1.0 - self._scan_wave) * 180)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(56, 189, 248, wave_alpha), 1.4))
            painter.drawEllipse(QRectF(cx - wave_r, cy - wave_r, wave_r * 2, wave_r * 2))

        if self._flash > 0.02:
            flash_r = base_r * (0.95 + (1.0 - self._flash) * 0.8)
            flash_alpha = self._clamp_alpha(self._flash * 210)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(52, 211, 153, flash_alpha), 1.8))
            painter.drawEllipse(QRectF(cx - flash_r, cy - flash_r, flash_r * 2, flash_r * 2))

        # 4. 28개 방사형 홀로그램 스펙트럼 바 (답변·스캔 시 리듬감 있게 출렁임)
        num_bars = 28
        r_spec = base_r + 3.5
        for i in range(num_bars):
            theta = (2.0 * math.pi * i) / num_bars
            if self._state == "responding":
                wave = 0.5 + 0.35 * math.sin(i * 0.65 + self._phase * 2.5) + 0.25 * math.cos(i * 1.15 - self._phase * 2.1)
                bar_len = 3.0 + max(0.0, wave) * (13.0 * min(1.3, self._energy))
                bar_color = QColor("#FBBF24") if i % 7 == 0 and wave > 0.72 else QColor(56, 189, 248, self._clamp_alpha(150 + wave * 95))
            elif self._state == "scanning":
                sweep_diff = math.cos(theta - math.radians(self._angle * 2.2))
                bar_len = 3.0 + max(0.0, sweep_diff) ** 2 * 10.5
                bar_color = QColor(245, 158, 11, self._clamp_alpha(110 + max(0.0, sweep_diff) * 140)) if sweep_diff > 0.45 else QColor(56, 189, 248, 120)
            else:
                breath = 0.5 + 0.5 * math.sin(i * 0.45 + self._phase)
                bar_len = 2.0 + breath * 3.0
                bar_color = QColor(56, 189, 248, self._clamp_alpha(80 + breath * 65))

            cos_t = math.cos(theta)
            sin_t = math.sin(theta)
            p1 = QPointF(cx + r_spec * cos_t, cy + r_spec * sin_t)
            p2 = QPointF(cx + (r_spec + bar_len) * cos_t, cy + (r_spec + bar_len) * sin_t)
            painter.setPen(QPen(bar_color, 1.8 if self._state == "responding" else 1.4, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(p1, p2)

        # 5. 아크 리액터 동심원 링 & 스타크 삼각형 코어
        painter.setBrush(Qt.NoBrush)
        painter.save()
        painter.translate(cx, cy)
        painter.rotate(self._angle)
        outer_pen = QPen(cyan, 2.0)
        outer_pen.setDashPattern([5, 3])
        painter.setPen(outer_pen)
        painter.drawEllipse(QRectF(-base_r, -base_r, base_r * 2, base_r * 2))
        painter.restore()

        r_mid = base_r * 0.73
        painter.save()
        painter.translate(cx, cy)
        painter.rotate(-self._angle * 0.75)
        mid_pen = QPen(amber, 1.6)
        mid_pen.setDashPattern([6, 4])
        painter.setPen(mid_pen)
        painter.drawEllipse(QRectF(-r_mid, -r_mid, r_mid * 2, r_mid * 2))
        painter.restore()

        r_in = base_r * 0.49
        painter.setPen(QPen(cyan, 1.8))
        painter.drawEllipse(QRectF(cx - r_in, cy - r_in, r_in * 2, r_in * 2))

        r_tri = base_r * 0.35
        triangle = QPolygonF([
            QPointF(cx, cy - r_tri),
            QPointF(cx + r_tri * 0.866, cy + r_tri * 0.5),
            QPointF(cx - r_tri * 0.866, cy + r_tri * 0.5),
        ])
        painter.setPen(QPen(cyan, 1.5))
        painter.drawPolygon(triangle)

        r_dot = base_r * (0.14 + 0.03 * math.sin(self._phase * 2.2))
        painter.setPen(Qt.NoPen)
        painter.setBrush(emerald if self._state == "complete" and self._flash > 0.3 else cyan)
        painter.drawEllipse(QRectF(cx - r_dot, cy - r_dot, r_dot * 2, r_dot * 2))
        painter.setBrush(glow_white)
        painter.drawEllipse(QRectF(cx - r_dot * 0.48, cy - r_dot * 0.48, r_dot * 0.96, r_dot * 0.96))

        # 6. 궤도를 도는 반짝임 에너지 입자 6개
        sparkle_r = base_r * 1.18
        for k in range(6):
            ang = math.radians(self._angle * (1.1 if k % 2 == 0 else -0.8) + k * 60.0)
            twinkle = 0.5 + 0.5 * math.sin(self._phase * (2.2 + k * 0.35) + k * 1.3)
            alpha = self._clamp_alpha((70 + self._energy * 165) * twinkle)
            sx = cx + sparkle_r * math.cos(ang)
            sy = cy + sparkle_r * math.sin(ang)
            sr = 1.4 + twinkle * (1.8 if is_active else 0.9)
            painter.setBrush(QColor(224, 242, 254, alpha) if k % 2 == 0 else QColor(251, 191, 36, alpha))
            painter.drawEllipse(QRectF(sx - sr, sy - sr, sr * 2, sr * 2))

        # 7. 하단 HUD 상태 텍스트 + 라이브 인디케이터 점
        status_y = h - 18.0
        dot_color = (
            amber if self._state == "scanning"
            else cyan if self._state == "responding"
            else emerald
        )
        dot_alpha = self._clamp_alpha(150 + 105 * math.sin(self._phase * 2.6))
        dot_c = QColor(dot_color)
        dot_c.setAlpha(dot_alpha)

        painter.setFont(QFont("Consolas", 9, QFont.Bold))
        fm = painter.fontMetrics()
        text_w = fm.horizontalAdvance(self._status_text)
        total_w = text_w + 12.0
        start_x = (w - total_w) / 2.0

        painter.setBrush(dot_c)
        painter.drawEllipse(QRectF(start_x, status_y - 3.5, 6.0, 6.0))

        painter.setPen(QColor("#BAE6FD") if not is_active else QColor("#F0F9FF"))
        painter.drawText(QRectF(start_x + 11.0, status_y - 10.0, text_w + 8.0, 18.0), Qt.AlignVCenter | Qt.AlignLeft, self._status_text)


class BlueprintGridWidget(QWidget):
    """깊은 사파이어 배경 위에 미세한 블루프린트 격자를 그리는 컨테이너입니다."""

    def paintEvent(self, event):
        """배경색과 24px 간격의 은은한 시안 격자를 그립니다."""
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#040B16"))

        grid_pen = QPen(QColor(56, 189, 248, 14), 1)
        painter.setPen(grid_pen)
        step = 24
        w = self.width()
        h = self.height()
        for x in range(0, w, step):
            painter.drawLine(x, 0, x, h)
        for y in range(0, h, step):
            painter.drawLine(0, y, w, y)


class BentoActionCard(QFrame):
    """홈 대시보드에서 클릭 가능한 HUD 기능 카드입니다."""

    clicked = pyqtSignal(str)

    def __init__(self, title, badge_text, badge_bg, badge_fg, title_color, description, example_text, prompt_template, parent=None):
        """카드 UI 와 클릭 시 전달할 프롬프트 템플릿을 초기화합니다."""
        super().__init__(parent)
        self.prompt_template = prompt_template
        self.setObjectName("BentoCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet(BENTO_CARD_STYLE)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 15, 18, 15)
        layout.setSpacing(7)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        title_label = QLabel(title)
        title_label.setStyleSheet(f"color: {title_color}; font-size: 13px; font-weight: bold; background: transparent;")
        top_row.addWidget(title_label)
        top_row.addStretch()

        badge_label = QLabel(badge_text)
        badge_label.setStyleSheet(
            f"background: {badge_bg}; color: {badge_fg}; font-size: 10px; font-weight: bold; "
            "padding: 2px 8px; border-radius: 6px;"
        )
        top_row.addWidget(badge_label)
        layout.addLayout(top_row)

        desc_label = QLabel(description)
        desc_label.setWordWrap(True)
        desc_label.setStyleSheet("color: #BAE6FD; font-size: 12px; background: transparent;")
        layout.addWidget(desc_label)

        example_label = QLabel(example_text)
        example_label.setStyleSheet("color: #5B8AB8; font-size: 11px; background: transparent;")
        layout.addWidget(example_label)

    def mousePressEvent(self, event):
        """좌클릭 시 프롬프트 템플릿 시그널을 발생시킵니다."""
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.prompt_template)
        super().mousePressEvent(event)


class HomeDashboardWidget(BlueprintGridWidget):
    """새 채팅 시작 시 표시되는 Hologram Blueprint HUD 대시보드입니다."""

    card_selected = pyqtSignal(str)
    reindex_requested = pyqtSignal()
    briefing_requested = pyqtSignal()

    def __init__(self, parent=None):
        """아크 리액터 히어로, 텔레메트리 스트립, 브리핑/재색인 버튼, 4대 HUD 카드를 배치합니다."""
        super().__init__(parent)

        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(36, 28, 36, 24)
        outer_layout.setSpacing(18)
        outer_layout.addStretch(1)

        # 상단 우측 오늘의 브리핑 + RAG 재색인 바
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)
        top_bar.addStretch()
        self.reindex_status_label = QLabel("")
        self.reindex_status_label.setStyleSheet("color: #7DD3FC; font-size: 11px; background: transparent;")
        top_bar.addWidget(self.reindex_status_label)

        self.briefing_button = QPushButton("☀️ 오늘의 브리핑")
        self.briefing_button.setCursor(Qt.PointingHandCursor)
        self.briefing_button.setStyleSheet(BRIEFING_BUTTON_STYLE)
        self.briefing_button.clicked.connect(self.briefing_requested.emit)
        top_bar.addWidget(self.briefing_button)

        self.reindex_button = QPushButton("🔄 RAG 재색인")
        self.reindex_button.setCursor(Qt.PointingHandCursor)
        self.reindex_button.setStyleSheet(RAG_REINDEX_BUTTON_STYLE)
        self.reindex_button.clicked.connect(self.reindex_requested.emit)
        top_bar.addWidget(self.reindex_button)
        outer_layout.addLayout(top_bar)

        # 중앙 타이포그래피 HUD 히어로 (코어 애니메이션은 좌측 하단 단독 표시)
        hero_col = QVBoxLayout()
        hero_col.setAlignment(Qt.AlignCenter)
        hero_col.setSpacing(6)

        greeting_title = QLabel("안녕하십니까, 마스터.")
        greeting_title.setAlignment(Qt.AlignCenter)
        greeting_title.setStyleSheet("color: #F0F9FF; font-size: 21px; font-weight: bold; background: transparent;")
        hero_col.addWidget(greeting_title)

        self.telemetry_label = QLabel("ALL LOCAL & CLOUD MODULES SYNCHRONIZED · 예정 일정 0건")
        self.telemetry_label.setAlignment(Qt.AlignCenter)
        self.telemetry_label.setStyleSheet(
            "color: #7DD3FC; font-family: Consolas, 'Segoe UI'; font-size: 11px; background: transparent;"
        )
        hero_col.addWidget(self.telemetry_label)
        outer_layout.addLayout(hero_col)

        cards_grid = QGridLayout()
        cards_grid.setSpacing(14)

        card_specs = [
            (
                "[01] 🔎 PC 파일 검색 · 읽기",
                "Everything",
                "#0C2338",
                "#38BDF8",
                "#38BDF8",
                "PC 파일을 찾아 바로 열거나 PDF·DOCX·코드 내용까지 읽어 요약합니다.",
                '예: "내 PC에서 회의록 찾아서 요약해줘"',
                "내 PC에서 ",
            ),
            (
                "[02] 📅 일정 등록 · Windows 푸시",
                "트레이 알림",
                "#2A200C",
                "#FBBF24",
                "#FBBF24",
                "자연어로 일정을 등록하면 지정된 날짜·시각에 Windows 푸시 알림을 띄웁니다.",
                '예: "내일 오후 3시에 주간 보고서 작성 알림 등록해줘"',
                "내일 오후 ",
            ),
            (
                "[03] 📚 사내 문서 RAG",
                "로컬 벡터DB",
                "#082722",
                "#34D399",
                "#34D399",
                "DOCX 표 데이터와 PDF·Markdown 규정을 근거로 정확하게 답변합니다.",
                '예: "연차 규정 알려줘"',
                "사내 규정에서 ",
            ),
            (
                "[04] 📈 주가 · 날씨 · Java/SQL",
                "실시간·개발",
                "#25142B",
                "#F472B6",
                "#F472B6",
                "종목 기술적 지표(RSI/MACD/MA), 실시간 날씨·예보, Java·Oracle SQL·정규식을 지원합니다.",
                '예: "삼성중공업 주식 분석해줘"',
                "",
            ),
        ]

        for idx, spec in enumerate(card_specs):
            card = BentoActionCard(*spec)
            card.clicked.connect(self.card_selected.emit)
            cards_grid.addWidget(card, idx // 2, idx % 2)

        outer_layout.addLayout(cards_grid)
        outer_layout.addStretch(2)

    def refresh_telemetry(self, schedule_count: int):
        """예정된 일정 건수를 대시보드 텔레메트리 문구에 반영합니다."""
        self.telemetry_label.setText(
            f"ALL LOCAL & CLOUD MODULES SYNCHRONIZED · 예정 일정 {schedule_count}건"
        )

    def set_reindexing(self, busy: bool, status_text: str = ""):
        """RAG 재색인 버튼 상태와 안내 문구를 갱신합니다."""
        self.reindex_button.setEnabled(not busy)
        self.reindex_button.setText("⏳ 색인 중..." if busy else "🔄 RAG 재색인")
        self.reindex_status_label.setText(status_text)
