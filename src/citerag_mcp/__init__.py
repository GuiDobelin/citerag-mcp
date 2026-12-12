"""MCP server that lets Claude, Cursor and other MCP clients search and ask your citerag documents,
with citations."""

__version__ = "0.1.0"

from citerag_mcp.client import (  # noqa: E402
    Answer,
    Citation,
    CiteragClient,
    CiteragError,
    DocumentInfo,
    Settings,
    format_answer,
)
from citerag_mcp.server import build_server  # noqa: E402

__all__ = [
    "Answer",
    "Citation",
    "CiteragClient",
    "CiteragError",
    "DocumentInfo",
    "Settings",
    "__version__",
    "build_server",
    "format_answer",
]
