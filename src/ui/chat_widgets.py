"""Chat input editor, message bubbles, file result cards, and regex tester widgets."""

from __future__ import annotations

import base64
import datetime
import math
import os
import re

from PyQt5.QtCore import QBuffer, QIODevice, QRect, QSize, Qt, QThreadPool, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QImage, QPixmap, QTextDocument, QTextOption
from PyQt5.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from services.file_action_service import (
    IMAGE_EXTENSION_MIME_MAP,
    MAX_ATTACHMENT_IMAGE_BYTES,
    copy_path_to_desktop,
    move_path_to_recycle_bin,
    open_parent_folder,
    open_path,
)
from ui.markdown_renderer import AutoTextBrowser, MarkdownRenderer, MarkdownRenderWorker
from ui.styles import (
    ASSISTANT_MESSAGE_STYLE,
    CONTEXT_MENU_STYLE,
    FILE_RESULTS_HEADER_STYLE,
    FILE_RESULTS_LIST_STYLE,
    PASTED_BADGE_STYLE,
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
    USER_TOGGLE_BUTTON_STYLE,
)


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

    def _detect_lang(self, text: str) -> str:
        """붙여넣은 코드 조각의 언어를 간단히 추정합니다."""
        if re.search(r"^\s*(SELECT|INSERT|UPDATE|DELETE|CREATE|ALTER)\b", text, re.IGNORECASE | re.MULTILINE):
            return "sql"
        if re.search(r"at\s+[\w\.\$]+\(", text) or re.search(r"\b(public|private|class|System\.out)\b", text):
            return "java"
        if re.search(r"\bdef \w+\(|import \w+|from \w+ import\b", text):
            return "python"
        if re.search(r"\b(function|const|let|var)\b", text):
            return "javascript"
        return ""

    def _is_code(self, text: str) -> bool:
        """일반 문장보다 코드나 스택트레이스에 가까운지 판별합니다."""
        if len(text.splitlines()) < 3:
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
            emitted_any = False
            for qurl in source.urls():
                if not qurl.isLocalFile():
                    continue
                local_path = qurl.toLocalFile()
                ext = os.path.splitext(local_path)[1].lower()
                if (
                    ext in IMAGE_EXTENSION_MIME_MAP
                    and os.path.isfile(local_path)
                    and os.path.getsize(local_path) <= MAX_ATTACHMENT_IMAGE_BYTES
                ):
                    try:
                        with open(local_path, "rb") as fp:
                            self.image_pasted.emit(fp.read(), IMAGE_EXTENSION_MIME_MAP[ext])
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
        try:
            open_path(path)
        except Exception as error:
            QMessageBox.warning(self, "오류", str(error))

    def _do_open_folder(self, path):
        try:
            open_parent_folder(path)
        except Exception as error:
            QMessageBox.warning(self, "오류", str(error))

    def _do_copy_to_desktop(self, path):
        try:
            destination = copy_path_to_desktop(path)
            QMessageBox.information(self, "복사 완료", f"바탕화면에 복사했습니다.\n{destination}")
        except Exception as error:
            QMessageBox.warning(self, "복사 실패", str(error))

    def _do_delete(self, path):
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
            label.setAlignment(Qt.AlignTop | Qt.AlignLeft)

            doc = QTextDocument()
            doc.setDefaultFont(label_font)
            doc.setDocumentMargin(0)
            wrap_opt = QTextOption()
            wrap_opt.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
            doc.setDefaultTextOption(wrap_opt)
            doc.setPlainText(display_text)

            bubble_w = max(84, min(int(math.ceil(doc.idealWidth())) + 38, 620))
            doc.setTextWidth(max(40, bubble_w - 34))
            doc_height = doc.size().height()
            full_h = max(42, int(math.ceil(doc_height)) + 26)
            collapsed_limit = 188

            label.setFixedWidth(bubble_w)
            label.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            label.setStyleSheet(USER_MESSAGE_STYLE)
            self._user_label = label
            self.expand_button = None
            row.addStretch()
            row.addWidget(label)
            outer.addLayout(row)

            if full_h > collapsed_limit + 24:
                self._collapsed_height = collapsed_limit
                self._expanded_height = full_h
                self._expanded = False
                self._line_count = max(len(display_text.splitlines()), int(round(doc_height / 20.0)))
                label.setFixedHeight(self._collapsed_height)

                toggle_row = QHBoxLayout()
                toggle_row.setContentsMargins(0, 0, 4, 0)
                toggle_row.addStretch()
                self.expand_button = QPushButton(f"▼ 전체 보기 ({self._line_count}줄)")
                self.expand_button.setCursor(Qt.PointingHandCursor)
                self.expand_button.setStyleSheet(USER_TOGGLE_BUTTON_STYLE)
                self.expand_button.clicked.connect(self._toggle_user_expand)
                toggle_row.addWidget(self.expand_button)
                outer.addLayout(toggle_row)
            else:
                label.setFixedHeight(full_h)

            time_label = QLabel(time_str)
            time_label.setStyleSheet(TIMESTAMP_RIGHT_STYLE)
            time_label.setAlignment(Qt.AlignRight)
            outer.addWidget(time_label)
        else:
            self.expand_button = None
            self.browser = AutoTextBrowser()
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

    def _toggle_user_expand(self):
        """긴 사용자 질문 말풍선의 접기/전체 보기 상태를 전환합니다."""
        if not self.expand_button or not hasattr(self, "_user_label"):
            return
        self._expanded = not self._expanded
        target_h = self._expanded_height if self._expanded else self._collapsed_height
        self._user_label.setFixedHeight(target_h)
        self.expand_button.setText(
            "▲ 접기" if self._expanded else f"▼ 전체 보기 ({self._line_count}줄)"
        )
        self._user_label.updateGeometry()
        self.updateGeometry()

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
        if self._pending_text is not None:
            next_text = self._pending_text
            self._pending_text = None
            self._start_async_render(next_text)
