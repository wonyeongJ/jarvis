"""Markdown rendering and auto-sizing browser widgets for assistant messages."""

from __future__ import annotations

from html.parser import HTMLParser
import re
from urllib.parse import quote, unquote

import markdown2
from pygments.formatters import HtmlFormatter
from PyQt5.QtCore import QObject, QRunnable, Qt, QUrlQuery, pyqtSignal
from PyQt5.QtGui import QCursor, QDesktopServices
from PyQt5.QtWidgets import QApplication, QTextBrowser, QToolTip


class MarkdownRenderer:
    """어시스턴트 응답용 마크다운을 HTML 로 렌더링합니다."""

    formatter = HtmlFormatter(style="monokai")

    @staticmethod
    def render(text: str) -> str:
        """마크다운 텍스트를 코드 복사 링크가 포함된 HTML 로 변환합니다."""
        text = re.sub(r"(?<!\]\()(https?://[^\s\)]+)", r"[\1](\1)", text)
        html = markdown2.markdown(
            text,
            extras=[
                "fenced-code-blocks",
                "target-blank-links",
                "tables",
                "strike",
                "cuddled-lists",
                "break-on-newline",
            ],
        )
        style = MarkdownRenderer.formatter.get_style_defs(".codehilite")
        full_style = f"""
        <style>
        {style}
        body {{ font-family: 'Segoe UI', sans-serif; font-size: 14px; line-height: 1.6; color: #E0F2FE; }}
        p {{ margin: 4px 0; }}
        h1, h2, h3 {{ margin-top: 10px; margin-bottom: 4px; }}
        ul, ol {{ margin-top: 4px; margin-bottom: 6px; padding-left: 18px; }}
        li {{ margin-top: 2px; margin-bottom: 2px; }}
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

        class _TextExtractor(HTMLParser):
            """렌더링된 HTML 조각에서 순수 텍스트만 추출합니다."""

            def __init__(self):
                super().__init__()
                self.parts = []

            def handle_data(self, data):
                self.parts.append(data)

            def get_text(self):
                return "".join(self.parts)

        def wrap_code(match):
            raw_html = match.group(0)
            extractor = _TextExtractor()
            extractor.feed(raw_html)
            code_text = extractor.get_text().strip()
            encoded = quote(code_text, safe="")
            button = f'<a class="copy-link" href="copy://code?text={encoded}">복사</a>'
            return f'<div class="code-wrapper">{button}{raw_html}</div>'

        html = re.sub(
            r'<div class="codehilite">.*?</div>',
            wrap_code,
            html,
            flags=re.DOTALL,
        )
        return f"{full_style}{html}"


class MarkdownRenderSignals(QObject):
    """QRunnable에서 결과를 전달받기 위한 시그널 전용 컨테이너입니다."""

    finished = pyqtSignal(str)


class MarkdownRenderWorker(QRunnable):
    """마크다운 렌더링을 백그라운드 스레드풀에서 수행하는 워커입니다."""

    def __init__(self, text: str):
        super().__init__()
        self.text = text
        self.signals = MarkdownRenderSignals()

    def run(self):
        """실제 렌더링을 실행하고 결과를 시그널로 보냅니다."""
        try:
            rendered_html = MarkdownRenderer.render(self.text)
            self.signals.finished.emit(rendered_html)
        except Exception:
            self.signals.finished.emit(self.text)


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
            query = QUrlQuery(url)
            if query.hasQueryItem("text"):
                code_text = unquote(query.queryItemValue("text"))
            else:
                raw = url.toString()
                code_text = (
                    unquote(raw[len("copy://"):])
                    if raw.startswith("copy://")
                    else unquote(url.path().lstrip("/"))
                )
            QApplication.clipboard().setText(code_text)
            QToolTip.showText(QCursor.pos(), "코드가 복사되었습니다.", self)
        elif url.scheme() in ("http", "https"):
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
