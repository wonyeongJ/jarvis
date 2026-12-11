"""Image attachment management, chip preview bar, and chat attachment persistence."""

from __future__ import annotations

import base64
import os
from pathlib import Path
import uuid

from PyQt5.QtCore import QObject, Qt
from PyQt5.QtWidgets import QFileDialog, QMessageBox, QPushButton

from core.paths import writable_path
from services.file_action_service import IMAGE_EXTENSION_MIME_MAP, MAX_ATTACHMENT_IMAGE_BYTES
from ui.styles import ICON_TOOL_ACTIVE_STYLE, ICON_TOOL_BUTTON_STYLE


class AttachmentController(QObject):
    """Manage pending multimodal images, preview chips, and on-disk chat attachment persistence."""

    MAX_IMAGES = 4

    def __init__(self, parent, *, bar_widget, bar_layout):
        super().__init__(parent)
        self.parent_window = parent
        self.bar_widget = bar_widget
        self.bar_layout = bar_layout
        self.pending_images: list[dict] = []

    def add_image(self, raw_bytes: bytes, mime_type: str = "image/png") -> bool:
        if not raw_bytes:
            return False
        if len(self.pending_images) >= self.MAX_IMAGES:
            QMessageBox.information(
                self.parent_window,
                "알림",
                f"한 번에 최대 {self.MAX_IMAGES}장까지 이미지를 첨부할 수 있습니다.",
            )
            return False
        self.pending_images.append({"bytes": raw_bytes, "mime_type": mime_type or "image/png"})
        self.refresh_bar()
        return True

    def pick_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self.parent_window,
            "이미지 첨부",
            "",
            "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif)",
        )
        for path in paths:
            if len(self.pending_images) >= self.MAX_IMAGES:
                break
            try:
                if os.path.getsize(path) > MAX_ATTACHMENT_IMAGE_BYTES:
                    continue
                with open(path, "rb") as fp:
                    raw = fp.read()
                ext = os.path.splitext(path)[1].lower()
                self.add_image(raw, IMAGE_EXTENSION_MIME_MAP.get(ext, "image/png"))
            except OSError:
                pass

    def remove_at(self, index: int) -> None:
        if 0 <= index < len(self.pending_images):
            self.pending_images.pop(index)
            self.refresh_bar()

    def clear(self) -> None:
        self.pending_images.clear()
        self.refresh_bar()

    def pop_all(self) -> list[dict]:
        items = list(self.pending_images)
        self.clear()
        return items

    def refresh_bar(self) -> None:
        while self.bar_layout.count():
            item = self.bar_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not self.pending_images:
            self.bar_widget.hide()
            return

        for idx, _img in enumerate(self.pending_images):
            chip = QPushButton(f"🖼️ 이미지 {idx + 1} ✕")
            chip.setCursor(Qt.PointingHandCursor)
            chip.setStyleSheet(ICON_TOOL_ACTIVE_STYLE)
            chip.setToolTip("클릭하여 첨부를 제거합니다.")
            chip.clicked.connect(lambda _checked=False, i=idx: self.remove_at(i))
            self.bar_layout.addWidget(chip)

        self.bar_layout.addStretch()
        clear_btn = QPushButton("전체 비우기")
        clear_btn.setCursor(Qt.PointingHandCursor)
        clear_btn.setStyleSheet(ICON_TOOL_BUTTON_STYLE)
        clear_btn.clicked.connect(self.clear)
        self.bar_layout.addWidget(clear_btn)
        self.bar_widget.show()

    @staticmethod
    def persist_images(chat_id: str, images: list[dict]) -> list[dict]:
        """Save attached image bytes under writable chats/attachments and return lightweight refs."""
        if not images:
            return []
        ext_by_mime = {mime: ext for ext, mime in IMAGE_EXTENSION_MIME_MAP.items()}
        ext_by_mime["image/jpeg"] = ".jpg"

        attach_dir = Path(writable_path("chats")) / "attachments" / (chat_id or "misc")
        attach_dir.mkdir(parents=True, exist_ok=True)
        refs: list[dict] = []
        for idx, img in enumerate(images):
            raw_bytes = img.get("bytes")
            if not raw_bytes and img.get("data"):
                raw_bytes = base64.b64decode(img["data"])
            if not raw_bytes:
                continue
            mime = str(img.get("mime_type") or "image/png")
            ext = ext_by_mime.get(mime, ".png")
            file_path = attach_dir / f"{uuid.uuid4().hex[:8]}_{idx}{ext}"
            file_path.write_bytes(raw_bytes)
            refs.append({"path": str(file_path), "mime_type": mime})
        return refs

    @staticmethod
    def load_persisted_images(image_refs: list[dict]) -> list[dict]:
        """Load persisted image bytes from disk for chat history replay."""
        loaded: list[dict] = []
        for ref in image_refs or []:
            if not isinstance(ref, dict):
                continue
            if ref.get("bytes") or ref.get("data"):
                loaded.append(ref)
                continue
            path_str = ref.get("path")
            if not path_str or not os.path.isfile(path_str):
                continue
            try:
                loaded.append({
                    "bytes": Path(path_str).read_bytes(),
                    "mime_type": ref.get("mime_type", "image/png"),
                })
            except OSError:
                continue
        return loaded
