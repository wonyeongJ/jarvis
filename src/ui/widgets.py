"""Compatibility barrel re-exporting Jarvis reusable UI widgets."""

from ui.chat_widgets import (
    AutoExpandingTextEdit,
    ChatMessageBubble,
    FileSearchResultItemDelegate,
    FileSearchResultsBubble,
    RegexTestPanel,
)
from ui.hud_widgets import (
    ArcReactorWidget,
    BentoActionCard,
    BlueprintGridWidget,
    HomeDashboardWidget,
    JarvisCoreVisualizer,
)
from ui.markdown_renderer import (
    AutoTextBrowser,
    MarkdownRenderer,
    MarkdownRenderSignals,
    MarkdownRenderWorker,
)

__all__ = [
    "ArcReactorWidget",
    "AutoExpandingTextEdit",
    "AutoTextBrowser",
    "BentoActionCard",
    "BlueprintGridWidget",
    "ChatMessageBubble",
    "FileSearchResultItemDelegate",
    "FileSearchResultsBubble",
    "HomeDashboardWidget",
    "JarvisCoreVisualizer",
    "MarkdownRenderSignals",
    "MarkdownRenderWorker",
    "MarkdownRenderer",
    "RegexTestPanel",
]
