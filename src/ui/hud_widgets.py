"""Hologram Blueprint HUD, Arc Reactor visualizer, and Home Dashboard widgets."""

from __future__ import annotations

import math

from PyQt5.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QPainter, QPen, QPolygonF, QRadialGradient
from PyQt5.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ui.styles import BENTO_CARD_STYLE, BRIEFING_BUTTON_STYLE, RAG_REINDEX_BUTTON_STYLE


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
        self._angle = (self._angle + 1.2) % 360.0
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if self._animate and not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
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

        painter.save()
        painter.translate(cx, cy)
        painter.rotate(self._angle)
        outer_pen = QPen(cyan, max(1.4, radius * 0.06))
        outer_pen.setDashPattern([4, 3])
        painter.setPen(outer_pen)
        painter.drawEllipse(QRectF(-radius, -radius, radius * 2, radius * 2))
        painter.restore()

        r_mid = radius * 0.74
        painter.save()
        painter.translate(cx, cy)
        painter.rotate(-self._angle * 0.7)
        mid_pen = QPen(amber, max(1.2, radius * 0.05))
        mid_pen.setDashPattern([6, 4])
        painter.setPen(mid_pen)
        painter.drawEllipse(QRectF(-r_mid, -r_mid, r_mid * 2, r_mid * 2))
        painter.restore()

        r_in = radius * 0.50
        painter.setPen(QPen(cyan, max(1.5, radius * 0.065)))
        painter.drawEllipse(QRectF(cx - r_in, cy - r_in, r_in * 2, r_in * 2))

        r_tri = radius * 0.36
        triangle = QPolygonF([
            QPointF(cx, cy - r_tri),
            QPointF(cx + r_tri * 0.866, cy + r_tri * 0.5),
            QPointF(cx - r_tri * 0.866, cy + r_tri * 0.5),
        ])
        painter.setPen(QPen(cyan, max(1.2, radius * 0.05)))
        painter.drawPolygon(triangle)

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
        if state in ("standby", "scanning", "responding"):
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
        self._energy = min(1.35, max(self._energy, float(intensity)))
        self.update()

    def trigger_response_burst(self):
        self.set_state("responding", "SPEAKING // ACTIVE")
        self.pulse_activity(1.25)
        self._burst_phase = "complete_next"
        self._burst_timer.start(950)

    def trigger_complete_flash(self):
        self._state = "complete"
        self._status_text = self._DEFAULT_STATUS["complete"]
        self._flash = 1.0
        self._burst_phase = "standby_next"
        self._burst_timer.start(800)
        self.update()

    def _on_burst_timeout(self):
        if self._burst_phase == "complete_next":
            self.trigger_complete_flash()
        elif self._burst_phase == "standby_next":
            self._burst_phase = "idle"
            self.set_state("standby")

    def stop_animation(self):
        self._timer.stop()
        self._burst_timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._flash = max(self._flash, 0.65)
            self.pulse_activity(1.15)
        super().mousePressEvent(event)

    def _tick(self):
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
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.prompt_template)
        super().mousePressEvent(event)


class HomeDashboardWidget(BlueprintGridWidget):
    """새 채팅 시작 시 표시되는 Hologram Blueprint HUD 대시보드입니다."""

    card_selected = pyqtSignal(str)
    reindex_requested = pyqtSignal()
    briefing_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)

        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(36, 28, 36, 24)
        outer_layout.setSpacing(18)
        outer_layout.addStretch(1)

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
