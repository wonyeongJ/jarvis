"""Voice STT recording, transcription worker, and Windows SAPI TTS controller."""

from __future__ import annotations

from PyQt5.QtCore import QObject, QThread, pyqtSignal
from PyQt5.QtWidgets import QMessageBox

from core.settings import get_gemini_api_key, get_gemini_model_name
from services.voice_service import (
    VoiceAudioRecorder,
    speak_text_async,
    stop_speaking,
    transcribe_audio_with_gemini,
)
from ui.styles import ICON_TOOL_ACTIVE_STYLE, ICON_TOOL_BUTTON_STYLE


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


class VoiceController(QObject):
    """Coordinate microphone recording, Gemini transcription, and Windows TTS playback."""

    tts_finished = pyqtSignal()

    def __init__(
        self,
        parent,
        *,
        mic_button,
        tts_button,
        core_visualizer,
        on_transcribed_text,
        is_response_running,
    ):
        super().__init__(parent)
        self.parent_window = parent
        self.mic_button = mic_button
        self.tts_button = tts_button
        self.core_visualizer = core_visualizer
        self._on_transcribed_text = on_transcribed_text
        self._is_response_running = is_response_running

        self.recorder = VoiceAudioRecorder(self)
        self.recorder.recording_error.connect(self._handle_recorder_error)
        self.transcribe_worker: VoiceTranscribeWorker | None = None
        self.tts_enabled = False
        self.tts_speaking = False

        self.tts_finished.connect(self._on_tts_finished)

    def _handle_recorder_error(self, message: str) -> None:
        self.mic_button.setText("🎤")
        self.mic_button.setEnabled(True)
        self.mic_button.setStyleSheet(ICON_TOOL_BUTTON_STYLE)
        if not self._is_response_running():
            self.core_visualizer.set_state("standby")
        QMessageBox.warning(self.parent_window, "마이크 오류", message or "음성 녹음 장치에 접근할 수 없습니다.")

    def toggle_recording(self) -> None:
        if self.recorder.is_recording():
            wav_bytes = self.recorder.stop()
            self.mic_button.setText("⏳")
            self.mic_button.setEnabled(False)
            self.mic_button.setStyleSheet(ICON_TOOL_BUTTON_STYLE)
            self.core_visualizer.set_state("scanning", "VOICE // TRANSCRIBING")

            api_key = get_gemini_api_key()
            if not wav_bytes:
                self._handle_transcribed("", "녹음된 음성이 없습니다. 마이크 연결을 확인해 주세요.")
                return
            if not api_key:
                self._handle_transcribed("", "음성 인식(STT)을 위해 .env에 GEMINI_API_KEY가 필요합니다.")
                return

            self.transcribe_worker = VoiceTranscribeWorker(wav_bytes, api_key, get_gemini_model_name())
            self.transcribe_worker.transcribed.connect(self._handle_transcribed)
            self.transcribe_worker.start()
        else:
            if self.recorder.start():
                self.mic_button.setText("🔴")
                self.mic_button.setStyleSheet(ICON_TOOL_ACTIVE_STYLE)
                self.core_visualizer.set_state("scanning", "VOICE // LISTENING")

    def _handle_transcribed(self, text: str, error: str) -> None:
        self.mic_button.setText("🎤")
        self.mic_button.setEnabled(True)
        self.mic_button.setStyleSheet(ICON_TOOL_BUTTON_STYLE)
        if not self._is_response_running():
            self.core_visualizer.set_state("standby")
        if error:
            QMessageBox.warning(self.parent_window, "음성 입력 오류", error)
            return
        if text:
            self._on_transcribed_text(text)

    def toggle_tts_mode(self) -> None:
        self.tts_enabled = not self.tts_enabled
        if self.tts_enabled:
            self.tts_button.setText("🔊")
            self.tts_button.setStyleSheet(ICON_TOOL_ACTIVE_STYLE)
        else:
            self.tts_button.setText("🔇")
            self.tts_button.setStyleSheet(ICON_TOOL_BUTTON_STYLE)
            self.stop_tts()

    def speak_if_enabled(self, text: str) -> None:
        if self.tts_enabled and text:
            self.tts_speaking = True
            self.core_visualizer.set_state("responding", "VOICE // SPEAKING")
            speak_text_async(text, on_done=self.tts_finished.emit)

    def stop_tts(self) -> None:
        stop_speaking()
        if self.tts_speaking:
            self.tts_speaking = False
            if not self._is_response_running():
                self.core_visualizer.set_state("standby")

    def _on_tts_finished(self) -> None:
        self.tts_speaking = False
        if not self._is_response_running():
            self.core_visualizer.set_state("standby")

    def cleanup(self) -> None:
        if self.recorder.is_recording():
            self.recorder.stop()
        stop_speaking()
        self.tts_speaking = False
        if self.transcribe_worker and self.transcribe_worker.isRunning():
            self.transcribe_worker.quit()
            self.transcribe_worker.wait(1000)
