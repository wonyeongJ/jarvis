"""Filesystem actions triggered from the chat UI.

These helpers wrap platform-specific file operations so widgets and the main
window can reuse the same behavior.
"""

import os
import re
import shutil
import subprocess
import webbrowser
from pathlib import Path

MAX_READABLE_FILE_BYTES = 20 * 1024 * 1024
DOCUMENT_EXTENSIONS = {".pdf", ".docx", ".pptx"}
MAX_ATTACHMENT_IMAGE_BYTES = 10 * 1024 * 1024
IMAGE_EXTENSION_MIME_MAP = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".gif": "image/gif",
}
TEXT_EXTENSIONS = {
    ".txt", ".md", ".py", ".java", ".js", ".ts", ".jsx", ".tsx",
    ".html", ".htm", ".css", ".sql", ".xml", ".json", ".yml", ".yaml",
    ".csv", ".log", ".ini", ".bat", ".sh", ".properties", ".jsp", ".gradle",
}


def read_local_file_text(file_path: str, max_chars: int = 6000) -> tuple[str | None, str | None]:
    """로컬 텍스트 또는 문서 파일(PDF/DOCX/PPTX)의 내용을 안전하게 읽어 반환합니다."""
    if not file_path or not os.path.isfile(file_path):
        return None, f"파일을 찾을 수 없습니다: {file_path}"

    try:
        file_size = os.path.getsize(file_path)
    except OSError as error:
        return None, f"파일 정보를 확인할 수 없습니다: {error}"

    if file_size > MAX_READABLE_FILE_BYTES:
        return None, f"파일 크기가 너무 큽니다 ({file_size // (1024 * 1024)}MB > 20MB 제한)."

    ext = Path(file_path).suffix.lower()
    if ext in DOCUMENT_EXTENSIONS:
        try:
            from core.rag_ingestion import read_document_text

            text = read_document_text(Path(file_path))
        except Exception as error:
            return None, f"문서 파일 읽기에 실패했습니다: {error}"
    elif ext in TEXT_EXTENSIONS or ext == "":
        text = None
        for encoding in ("utf-8", "cp949", "utf-16"):
            try:
                with open(file_path, "r", encoding=encoding) as f:
                    text = f.read()
                break
            except UnicodeDecodeError:
                continue
            except Exception as error:
                return None, f"파일 읽기에 실패했습니다: {error}"
        if text is None:
            with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                text = f.read()
    else:
        return None, f"지원하지 않는 파일 형식입니다 ({ext}). 텍스트·코드·PDF·DOCX·PPTX 파일만 읽을 수 있습니다."

    text = (text or "").strip()
    if not text:
        return "", None
    if len(text) > max_chars:
        text = text[:max_chars].rstrip() + "\n...(내용이 길어 앞부분만 표시했습니다)"
    return text, None


def open_path(path):
    """Open a file or folder with the operating system default handler."""
    if os.path.isdir(path):
        subprocess.Popen(["explorer", path])
    else:
        os.startfile(path)


def open_parent_folder(path):
    """Open the containing folder for a file path or the folder itself."""
    target = path if os.path.isdir(path) else os.path.dirname(path)
    subprocess.Popen(["explorer", target])
    return target


def copy_path_to_desktop(path):
    """Copy a file or folder to the current user's desktop."""
    desktop_dir = os.path.join(os.path.expanduser("~"), "Desktop")
    name = os.path.basename(path)
    base, ext = os.path.splitext(name)
    destination = os.path.join(desktop_dir, name)
    counter = 1

    while os.path.exists(destination):
        destination = os.path.join(desktop_dir, f"{base} ({counter}){ext}")
        counter += 1

    if os.path.isdir(path):
        shutil.copytree(path, destination)
    else:
        shutil.copy2(path, destination)

    return destination


def move_path_to_recycle_bin(path):
    """Move a file or folder to the recycle bin."""
    try:
        import send2trash  # type: ignore

        send2trash.send2trash(path)
    except ImportError:
        escaped_path = path.replace("'", "''")
        powershell_command = (
            "Add-Type -AssemblyName Microsoft.VisualBasic; "
            f"[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile('{escaped_path}',"
            "'OnlyErrorDialogs','SendToRecycleBin')"
        )
        subprocess.run(
            ["powershell", "-Command", powershell_command],
            creationflags=subprocess.CREATE_NO_WINDOW,
            check=True,
        )


SAFE_TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".py", ".sql", ".html", ".log"}
SAFE_APP_ALLOWLIST = {
    "notepad": "notepad.exe",
    "메모장": "notepad.exe",
    "calc": "calc.exe",
    "계산기": "calc.exe",
    "explorer": "explorer.exe",
    "탐색기": "explorer.exe",
    "mspaint": "mspaint.exe",
    "그림판": "mspaint.exe",
}


def save_text_to_user_file(filename: str, content: str, location: str = "desktop") -> str:
    """Save text content safely to the user's Desktop or Documents folder."""
    raw_name = os.path.basename((filename or "").strip())
    clean_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", raw_name).strip(" .")
    if not clean_name:
        clean_name = "jarvis_note.txt"

    stem, ext = os.path.splitext(clean_name)
    if ext.lower() not in SAFE_TEXT_EXTENSIONS:
        clean_name = f"{clean_name}.txt" if not ext else f"{stem}.txt"

    loc = (location or "desktop").strip().lower()
    folder_name = "Documents" if loc in {"documents", "doc", "문서"} else "Desktop"
    target_dir = Path.home() / folder_name
    target_dir.mkdir(parents=True, exist_ok=True)

    stem, ext = os.path.splitext(clean_name)
    candidate = target_dir / clean_name
    counter = 1
    while candidate.exists():
        candidate = target_dir / f"{stem} ({counter}){ext}"
        counter += 1

    candidate.write_text(content or "", encoding="utf-8")
    return str(candidate)


def open_url_or_safe_app(target: str) -> str:
    """Open an http(s) URL in the default browser or launch an allowlisted Windows utility."""
    raw = (target or "").strip()
    if not raw:
        raise ValueError("열 대상 URL 또는 앱 이름이 비어 있습니다.")

    lowered = raw.lower()
    if lowered.startswith(("http://", "https://")):
        opened = webbrowser.open(raw)
        if not opened:
            os.startfile(raw)  # type: ignore[attr-defined]
        return f"브라우저에서 URL을 열었습니다: {raw}"

    if lowered in SAFE_APP_ALLOWLIST:
        exe = SAFE_APP_ALLOWLIST[lowered]
        subprocess.Popen([exe], creationflags=subprocess.CREATE_NO_WINDOW)
        return f"응용 프로그램을 실행했습니다: {exe}"

    raise ValueError(
        "보안상 http(s) URL 또는 허용된 기본 앱(notepad, calc, explorer, mspaint)만 실행할 수 있습니다."
    )

