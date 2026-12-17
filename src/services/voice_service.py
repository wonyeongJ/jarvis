import base64
import io
import re
import subprocess
import threading
import wave
from typing import Callable, Optional

import requests
from PyQt5.QtCore import QBuffer, QIODevice, QObject, pyqtSignal
from PyQt5.QtMultimedia import QAudioDeviceInfo, QAudioFormat, QAudioInput

_TTS_LOCK = threading.Lock()
_ACTIVE_TTS_PROC: Optional[subprocess.Popen] = None


def clean_text_for_speech(text: str, max_chars: int = 450) -> str:
    """Strip markdown, URLs, and code blocks into concise spoken text."""
    cleaned = text or ""
    cleaned = re.sub(r"```[\s\S]*?```", " 코드 블록은 화면을 참고해 주세요. ", cleaned)
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    cleaned = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", cleaned)
    cleaned = re.sub(r"https?://\S+", "", cleaned)
    cleaned = re.sub(r"[#>*_~|]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rsplit(" ", 1)[0] + " 이하 내용은 화면을 확인해 주세요."
    return cleaned


def stop_speaking() -> None:
    """Stop any currently running Windows SAPI speech synthesis process."""
    global _ACTIVE_TTS_PROC
    with _TTS_LOCK:
        proc = _ACTIVE_TTS_PROC
        _ACTIVE_TTS_PROC = None
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:
            pass


def speak_text_async(text: str, on_done: Optional[Callable[[], None]] = None) -> bool:
    """Speak cleaned text using Windows System.Speech asynchronously via stdin."""
    spoken = clean_text_for_speech(text)
    if not spoken:
        if on_done:
            on_done()
        return False

    stop_speaking()

    ps_script = (
        "[Console]::InputEncoding = [System.Text.Encoding]::UTF8; "
        "$text = [Console]::In.ReadToEnd(); "
        "Add-Type -AssemblyName System.Speech; "
        "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$synth.Rate = 1; "
        "$synth.Speak($text)"
    )

    def _worker():
        global _ACTIVE_TTS_PROC
        proc = None
        try:
            proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-Command", ps_script],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            with _TTS_LOCK:
                _ACTIVE_TTS_PROC = proc
            proc.communicate(input=spoken.encode("utf-8"), timeout=45)
        except Exception:
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
        finally:
            with _TTS_LOCK:
                if _ACTIVE_TTS_PROC is proc:
                    _ACTIVE_TTS_PROC = None
            if on_done:
                try:
                    on_done()
                except Exception:
                    pass

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()
    return True


def build_wav_bytes(
    pcm_data: bytes,
    sample_rate: int = 16000,
    channels: int = 1,
    sample_width: int = 2,
) -> bytes:
    """Wrap raw PCM bytes into a standard WAV byte buffer."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_data)
    return buf.getvalue()


def transcribe_audio_with_gemini(
    wav_bytes: bytes,
    api_key: str,
    model_name: str = "gemini-3.5-flash-lite",
    timeout: int = 30,
) -> str:
    """Transcribe recorded WAV audio into clean Korean/English text via Gemini API."""
    if not wav_bytes:
        raise ValueError("녹음된 오디오 데이터가 비어 있습니다.")
    if not api_key:
        raise ValueError("음성 인식(STT)을 사용하려면 GEMINI_API_KEY가 필요합니다.")

    endpoint = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model_name}:generateContent?key={api_key}"
    )
    payload = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {
                        "text": (
                            "이 음성을 한국어 또는 영어 원문 그대로 정확하게 받아적으세요. "
                            "설명, 따옴표, 부연 없이 받아쓴 문장만 출력하세요."
                        )
                    },
                    {
                        "inlineData": {
                            "mimeType": "audio/wav",
                            "data": base64.b64encode(wav_bytes).decode("ascii"),
                        }
                    },
                ],
            }
        ],
        "generationConfig": {"temperature": 0.0, "maxOutputTokens": 256},
    }
    resp = requests.post(endpoint, json=payload, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    candidates = data.get("candidates") or []
    if not candidates:
        return ""
    parts = (candidates[0].get("content") or {}).get("parts") or []
    texts = [p.get("text", "") for p in parts if not p.get("thought") and p.get("text")]
    return " ".join(texts).strip()


class VoiceAudioRecorder(QObject):
    """Lightweight Qt microphone recorder producing 16kHz 16-bit mono WAV bytes."""

    recording_error = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._audio_input: Optional[QAudioInput] = None
        self._buffer: Optional[QBuffer] = None
        self._active_format: Optional[QAudioFormat] = None
        self._recording = False

    def is_recording(self) -> bool:
        return self._recording

    def start(self) -> bool:
        if self._recording:
            return True

        device = QAudioDeviceInfo.defaultInputDevice()
        if device.isNull():
            self.recording_error.emit("사용 가능한 마이크 입력 장치를 찾을 수 없습니다.")
            return False

        fmt = QAudioFormat()
        fmt.setSampleRate(16000)
        fmt.setChannelCount(1)
        fmt.setSampleSize(16)
        fmt.setCodec("audio/pcm")
        fmt.setByteOrder(QAudioFormat.LittleEndian)
        fmt.setSampleType(QAudioFormat.SignedInt)
        if not device.isFormatSupported(fmt):
            fmt = device.nearestFormat(fmt)

        try:
            self._active_format = fmt
            self._buffer = QBuffer(self)
            self._buffer.open(QIODevice.ReadWrite)
            self._audio_input = QAudioInput(device, fmt, self)
            self._audio_input.start(self._buffer)
            self._recording = True
            return True
        except Exception as exc:
            self._recording = False
            self._active_format = None
            self.recording_error.emit(str(exc))
            return False

    def stop(self) -> bytes:
        if not self._recording:
            return b""
        self._recording = False
        pcm = b""
        fmt = self._active_format
        self._active_format = None
        try:
            if self._audio_input is not None:
                self._audio_input.stop()
                self._audio_input.deleteLater()
                self._audio_input = None
            if self._buffer is not None:
                pcm = bytes(self._buffer.data())
                self._buffer.close()
                self._buffer.deleteLater()
                self._buffer = None
        except Exception as exc:
            self.recording_error.emit(str(exc))
            return b""

        if not pcm:
            return b""
        sample_rate = fmt.sampleRate() if fmt and fmt.sampleRate() > 0 else 16000
        channels = fmt.channelCount() if fmt and fmt.channelCount() > 0 else 1
        sample_width = max(1, (fmt.sampleSize() // 8)) if fmt and fmt.sampleSize() > 0 else 2
        return build_wav_bytes(pcm, sample_rate=sample_rate, channels=channels, sample_width=sample_width)
