"""The MCP server: citerag's API exposed as tools an MCP client (Claude, Cursor, ...) can call."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from citerag_mcp import __version__
from citerag_mcp.client import (
    CiteragClient,
    CiteragError,
    CiteragTimeout,
    DocumentInfo,
    RetrievalMode,
    format_answer,
)

INSTRUCTIONS = """\
Answers questions from the user's own documents indexed in citerag, with citations.
Use ask_documents for questions about those documents and quote its sources when you answer:
each [n] marker in the answer matches a numbered source with the exact passage it relies on.
Call list_documents first when the user names a document, and pass its doc_id in doc_ids to
restrict the search. Do not present claims without a source as coming from the documents."""


class DocumentList(BaseModel):
    documents: list[DocumentInfo]
    total: int


@contextmanager
def _tool_errors() -> Iterator[None]:
    """Report citerag failures as MCP tool errors with the client's readable message."""
    try:
        yield
    except CiteragError as exc:
        raise ToolError(str(exc)) from None


def build_server(
    client: CiteragClient, *, allow_ingest: bool = True, allow_delete: bool = False
) -> MCPServer:
    """Create the MCP server around `client`.

    `allow_ingest` adds the `ingest_url` tool and `allow_delete` the `delete_document` tool;
    deleting is off by default because a model should not remove data unless the user opts in.
    """
    server = MCPServer(
        "citerag",
        title="citerag",
        instructions=INSTRUCTIONS,
        version=__version__,
        website_url="https://github.com/GuiDobelin/citerag-mcp",
        # The SDK defaults to INFO, which would log every HTTP request httpx makes.
        log_level="WARNING",
    )

    @server.tool(
        title="Ask the documents",
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
    )
    def ask_documents(
        question: Annotated[str, Field(min_length=1, max_length=4000)],
        top_k: Annotated[
            int | None, Field(ge=1, le=50, description="Passages to retrieve; server default.")
        ] = None,
        doc_ids: Annotated[
            list[str] | None,
            Field(description="Only search these documents (ids from list_documents)."),
        ] = None,
        mode: Annotated[
            RetrievalMode | None,
            Field(description="Retrieval mode; defaults to the server setting."),
        ] = None,
    ) -> str:
        """Answer a question from the indexed documents. The answer cites numbered sources [n],
        each with the document, page and the exact supporting quote."""
        with _tool_errors():
            answer = client.ask(question, top_k=top_k, doc_ids=doc_ids, mode=mode)
        return format_answer(answer)

    @server.tool(
        title="List documents",
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
    )
    def list_documents() -> DocumentList:
        """List the indexed documents with their doc_id, source (file name or URL) and number
        of chunks."""
        with _tool_errors():
            documents = client.list_documents()
        return DocumentList(documents=documents, total=len(documents))

    if allow_ingest:

        @server.tool(
            title="Index a web page",
            annotations=ToolAnnotations(
                read_only_hint=False,
                destructive_hint=False,
                idempotent_hint=False,
                open_world_hint=True,
            ),
        )
        def ingest_url(
            url: Annotated[str, Field(min_length=1, max_length=2048)],
        ) -> DocumentInfo:
            """Fetch an http(s) URL (web page, PDF, DOCX, text or Markdown) and add it to the
            indexed documents. Returns its doc_id. Only do this when the user asks."""
            try:
                return client.ingest_url(url)
            except CiteragTimeout as exc:
                raise ToolError(
                    f"{exc}. citerag may still finish indexing it: call list_documents before "
                    "trying again."
                ) from None
            except CiteragError as exc:
                raise ToolError(str(exc)) from None

    if allow_delete:

        @server.tool(
            title="Delete a document",
            annotations=ToolAnnotations(
                read_only_hint=False,
                destructive_hint=True,
                idempotent_hint=True,
                open_world_hint=False,
            ),
        )
        def delete_document(doc_id: Annotated[str, Field(min_length=1)]) -> str:
            """Permanently remove a document and its chunks from the index. Only do this when the
            user explicitly asks to delete that document."""
            with _tool_errors():
                client.delete_document(doc_id)
            return f"Deleted document {doc_id}."

    return server
