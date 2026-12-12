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


def __getattr__(name: str):
    # Imported lazily so that using only the HTTP client does not load the MCP SDK.
    if name == "build_server":
        from citerag_mcp.server import build_server

        return build_server
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
