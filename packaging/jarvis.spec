# -*- mode: python ; coding: utf-8 -*-

import PyQt5
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

block_cipher = None
PROJECT_ROOT = Path(SPECPATH).resolve().parent
PYQT5_PLUGINS_ROOT = Path(PyQt5.__file__).resolve().parent / "Qt5" / "plugins"

datas = [
    (str(PROJECT_ROOT / "assets" / "images"), "assets/images"),
    (str(PROJECT_ROOT / "assets" / "everything"), "assets/everything"),
    (str(PROJECT_ROOT / "data" / "documents"), "data/documents"),
    (str(PROJECT_ROOT / "data" / "vectordb"), "data/vectordb"),
    (str(PROJECT_ROOT / "data" / "model_cache"), "data/model_cache"),
]

for plugin_subdir in ("audio", "mediaservice"):
    plugin_path = PYQT5_PLUGINS_ROOT / plugin_subdir
    if plugin_path.is_dir():
        datas.append((str(plugin_path), f"PyQt5/Qt5/plugins/{plugin_subdir}"))

hiddenimports = [
    "sentence_transformers",
    "sentence_transformers.models",
    "sentence_transformers.backend",
    "chromadb",
    "chromadb.api",
    "chromadb.api.models",
    "chromadb.db",
    "chromadb.db.impl",
    "chromadb.segment",
    "chromadb.segment.impl",
    "markdown2",
    "pygments",
    "pygments.formatters",
    "pygments.lexers",
    "ddgs",
    "ddgs.engines",
    "primp",
    "requests",
    "yfinance",
    "pandas",
    "email",
    "email.mime",
    "email.mime.text",
    "email.mime.multipart",
    "onnxruntime",
    "torch",
    "torch.nn",
    "torch.nn.functional",
    "transformers",
    "transformers.models.auto",
    "transformers.models.bert",
    "transformers.models.encoder_decoder",
    "transformers.models.mt5",
    "transformers.models.t5",
    "sympy",
    "mpmath",
    "docx",
    "pptx",
    "pdfplumber",
    "chromadb.segment.impl.manager",
    "PyQt5.QtMultimedia",
    "PIL",
    "PIL.Image",
    "core.app_logger",
    "core.json_store",
    "core.prompts",
    "services.memory_service",
    "services.location_service",
    "services.schedule_service",
    "services.voice_service",
    "services.watchlist_service",
    "services.weather_formatter",
    "app.agent_tools",
    "app.attachment_controller",
    "app.gemini_agent",
    "app.ollama_agent",
    "app.tray_hotkey_controller",
    "app.voice_controller",
    "ui.main_window_builder",
    "ui.markdown_renderer",
    "ui.chat_widgets",
    "ui.hud_widgets",
] + collect_submodules("ddgs.engines")


a = Analysis(
    [str(PROJECT_ROOT / "scripts" / "jarvis.py")],
    pathex=[str(PROJECT_ROOT / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[str(PROJECT_ROOT / "packaging" / "hook_torch.py")],
    excludes=[
        "matplotlib",
        "tkinter",
        "torchvision",
        "torchaudio",
        "PyQt6",
        "PySide6",
        "shiboken6",
        "PyQt5.QtQml",
        "PyQt5.QtQuick",
        "PyQt5.QtWebEngine",
        "PyQt5.QtWebEngineWidgets",
        "PyQt5.QtSql",
        "PyQt5.QtTest",
        "PyQt5.QtDesigner",
        "PyQt5.QtHelp",
        "PyQt5.QtOpenGL",
        "PyQt5.Qt3DCore",
        "PyQt5.Qt3DRender",
        "PyQt5.QtBluetooth",
        "PyQt5.QtNfc",
        "PyQt5.QtPositioning",
        "PyQt5.QtLocation",
        "PyQt5.QtSensors",
        "PyQt5.QtWebSockets",
        "kubernetes",
        "uvicorn",
        "watchfiles",
        "onnx",
        "onnx.reference",
        "onnx.reference.ops",
        "optimum",
        "optimum_onnx",
        "IPython",
        "jupyter",
        "notebook",
        "pytest",
        "docutils",
        "babel",
        "torch.onnx",
        "torch.tensorboard",
        "scipy.tests",
        "numpy.tests",
        "pandas.tests",
        "sklearn.tests",
        "sympy.tests",
        "sklearn.datasets",
        "scipy.stats.tests",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

_KEEP_TRANSFORMERS_MODELS = {"auto", "bert", "encoder_decoder", "mt5", "t5", "xlm_roberta"}


def _keep_transformers_entry(entry_name: str) -> bool:
    norm = entry_name.replace("\\", "/")
    if "transformers/models/" in norm:
        sub = norm.split("transformers/models/", 1)[1]
        if "/" in sub:
            model_pkg = sub.split("/", 1)[0]
            return model_pkg in _KEEP_TRANSFORMERS_MODELS
    if norm.startswith("transformers.models."):
        parts = norm.split(".")
        if len(parts) >= 3:
            return parts[2] in _KEEP_TRANSFORMERS_MODELS
    return True


_UNUSED_QT_BINARIES = {
    "opengl32sw.dll",
    "d3dcompiler_47.dll",
    "libglesv2.dll",
    "libegl.dll",
    "qt5quick.dll",
    "qt5qml.dll",
    "qt5qmlmodels.dll",
    "qt5qmlworkerscript.dll",
    "qt5dbus.dll",
    "qt5sql.dll",
    "qt5designer.dll",
    "qt5webenginecore.dll",
    "qt5webenginewidgets.dll",
}

a.pure = [item for item in a.pure if _keep_transformers_entry(item[0])]
a.datas = [item for item in a.datas if _keep_transformers_entry(item[0])]
a.binaries = [
    item
    for item in a.binaries
    if Path(item[0]).name.lower() not in _UNUSED_QT_BINARIES
]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="jarvis",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(PROJECT_ROOT / "assets" / "images" / "pngegg.png"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="jarvis",
)


