import asyncio
import json

import httpx
from mcp import Client

from citerag_mcp.client import CiteragClient, Settings
from citerag_mcp.server import INSTRUCTIONS, build_server

ANSWER = {
    "answer": "Refunds are possible within 30 days. [1]",
    "citations": [
        {
            "chunk_id": "r1:0",
            "doc_id": "r1",
            "source": "refund-policy.md",
            "page": None,
            "quote": "Customers may request a refund within 30 days of purchase.",
        }
    ],
    "model": "claude-opus-5-5",
}
DOCS = [{"doc_id": "r1", "source": "refund-policy.md", "chunks": 2}]


class FakeCiterag:
    """Records requests and answers like the citerag API."""

    def __init__(self, status: int = 200, body=None) -> None:
        self.requests: list[httpx.Request] = []
        self.status = status
        self.body = body

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status != 200:
            return httpx.Response(self.status, json=self.body)
        path = request.url.path
        if request.method == "POST" and path == "/query":
            return httpx.Response(200, json=ANSWER)
        if request.method == "GET" and path == "/documents":
            return httpx.Response(200, json=DOCS)
        if request.method == "POST" and path == "/documents/url":
            url = json.loads(request.content)["url"]
            return httpx.Response(201, json={"doc_id": "u1", "source": url, "chunks": 5})
        if request.method == "DELETE" and path.startswith("/documents/"):
            return httpx.Response(204)
        return httpx.Response(404, json={"detail": "Not Found"})


def make_server(fake=None, **options):
    fake = fake or FakeCiterag()
    client = CiteragClient(Settings(), transport=httpx.MockTransport(fake))
    return build_server(client, **options), fake


def run(server, action):
    async def go():
        async with Client(server) as client:
            return await action(client)

    return asyncio.run(go())


def tool_names(server) -> set[str]:
    async def action(client):
        return {tool.name for tool in (await client.list_tools()).tools}

    return run(server, action)


def call(server, name, arguments=None):
    async def action(client):
        return await client.call_tool(name, arguments or {})

    return run(server, action)


def text(result) -> str:
    return "\n".join(block.text for block in result.content)


def test_default_tools():
    server, _ = make_server()
    assert tool_names(server) == {"ask_documents", "list_documents", "ingest_url"}


def test_read_only_and_delete_options():
    assert tool_names(make_server(allow_ingest=False)[0]) == {"ask_documents", "list_documents"}
    assert "delete_document" in tool_names(make_server(allow_delete=True)[0])


def test_tool_annotations_mark_reads_and_deletes():
    server, _ = make_server(allow_delete=True)

    async def action(client):
        return {tool.name: tool.annotations for tool in (await client.list_tools()).tools}

    annotations = run(server, action)
    assert annotations["ask_documents"].read_only_hint is True
    assert annotations["list_documents"].read_only_hint is True
    assert annotations["ingest_url"].read_only_hint is False
    assert annotations["ingest_url"].destructive_hint is False
    assert annotations["delete_document"].destructive_hint is True


def test_instructions_are_sent_to_the_client():
    server, _ = make_server()

    async def action(client):
        return client.instructions

    assert run(server, action) == INSTRUCTIONS


def test_ask_documents_returns_the_cited_answer():
    server, fake = make_server()
    result = call(server, "ask_documents", {"question": "Refunds?", "top_k": 3, "doc_ids": ["r1"]})
    assert not result.is_error
    assert text(result) == (
        "Refunds are possible within 30 days. [1]\n\nSources:\n"
        '  [1] refund-policy.md (doc_id r1): "Customers may request a refund within 30 days '
        'of purchase."'
    )
    assert json.loads(fake.requests[0].content) == {
        "question": "Refunds?",
        "top_k": 3,
        "doc_ids": ["r1"],
    }


def test_ask_documents_validates_arguments_before_calling_citerag():
    server, fake = make_server()
    for arguments in (
        {"question": ""},
        {"question": "q", "top_k": 0},
        {"question": "q", "mode": "x"},
    ):
        assert call(server, "ask_documents", arguments).is_error
    assert fake.requests == []


def test_list_documents_is_structured():
    server, _ = make_server()
    result = call(server, "list_documents")
    assert not result.is_error
    assert result.structured_content == {"result": DOCS}


def test_ingest_url():
    server, fake = make_server()
    result = call(server, "ingest_url", {"url": "https://example.com/guide"})
    assert result.structured_content == {
        "doc_id": "u1",
        "source": "https://example.com/guide",
        "chunks": 5,
    }
    assert json.loads(fake.requests[0].content) == {
        "url": "https://example.com/guide",
        "wait": True,
    }


def test_delete_document():
    server, fake = make_server(allow_delete=True)
    result = call(server, "delete_document", {"doc_id": "r1"})
    assert text(result) == "Deleted document r1."
    assert fake.requests[0].method == "DELETE"


def test_citerag_errors_become_tool_errors_without_the_key():
    fake = FakeCiterag(401, {"detail": "Invalid API key"})
    client = CiteragClient(Settings(api_key="secret-key"), transport=httpx.MockTransport(fake))
    server = build_server(client)
    for name, arguments in [
        ("ask_documents", {"question": "q"}),
        ("list_documents", {}),
        ("ingest_url", {"url": "https://x.io"}),
    ]:
        result = call(server, name, arguments)
        assert result.is_error
        assert "CITERAG_API_KEY" in text(result)
        assert "secret-key" not in text(result)


def test_delete_error_is_a_tool_error():
    fake = FakeCiterag(404, {"detail": "Document not found."})
    server, _ = make_server(fake, allow_delete=True)
    result = call(server, "delete_document", {"doc_id": "nope"})
    assert result.is_error
    assert "No document with that id" in text(result)
