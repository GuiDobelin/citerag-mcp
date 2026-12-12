import json

import httpx
import pytest

from citerag_mcp.client import (
    Answer,
    Citation,
    CiteragClient,
    CiteragError,
    DocumentInfo,
    Settings,
    format_answer,
)

ANSWER = {
    "answer": "Either party may terminate with 60 days' notice. [1]",
    "citations": [
        {
            "chunk_id": "abc:3",
            "doc_id": "abc",
            "source": "contract.pdf",
            "page": 7,
            "quote": "Either party may terminate\nthis Agreement upon sixty (60) days' notice.",
        }
    ],
    "model": "claude-opus-5-5",
}


def make_client(handler, **settings) -> CiteragClient:
    return CiteragClient(Settings(**settings), transport=httpx.MockTransport(handler))


def respond(status=200, body=None, headers=None):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=body, headers=headers)

    return handler


# Settings


def test_settings_from_env_defaults():
    settings = Settings.from_env({})
    assert settings == Settings(url="http://localhost:8000", api_key=None, timeout=120.0)


def test_settings_from_env_reads_and_strips_values():
    settings = Settings.from_env(
        {
            "CITERAG_URL": " https://rag.example.com ",
            "CITERAG_API_KEY": " k ",
            "CITERAG_TIMEOUT": "5",
        }
    )
    assert settings == Settings(url="https://rag.example.com", api_key="k", timeout=5.0)


@pytest.mark.parametrize("timeout", ["abc", "0", "-1", "inf", "nan"])
def test_settings_rejects_bad_timeouts(timeout):
    with pytest.raises(ValueError, match="CITERAG_TIMEOUT|timeout"):
        Settings.from_env({"CITERAG_TIMEOUT": timeout})


@pytest.mark.parametrize(
    "url", ["localhost:8000", "ftp://host", "http://", "not a url", "http://h/?a=1", "http://h/#x"]
)
def test_settings_rejects_bad_urls(url):
    with pytest.raises(ValueError, match="citerag URL"):
        Settings(url=url)


def test_settings_rejects_credentials_in_the_url():
    with pytest.raises(ValueError, match="CITERAG_API_KEY"):
        Settings(url="http://user:secret@localhost:8000")


@pytest.mark.parametrize(
    ("url", "key", "expected"),
    [
        ("http://rag.example.com", "k", True),
        ("https://rag.example.com", "k", False),
        ("http://rag.example.com", None, False),
        ("http://localhost:8000", "k", False),
        ("http://127.0.0.1:8000", "k", False),
        ("http://[::1]:8000", "k", False),
        ("http://citerag.localhost", "k", False),
    ],
)
def test_key_in_cleartext(url, key, expected):
    assert Settings(url=url, api_key=key).key_in_cleartext is expected


def test_client_warns_about_a_cleartext_key(caplog):
    make_client(respond(body=[]), url="http://rag.example.com", api_key="secret-key")
    assert "unencrypted" in caplog.text
    assert "secret-key" not in caplog.text


def test_settings_repr_hides_the_key():
    assert "secret" not in repr(Settings(api_key="secret"))


# Requests


def test_sends_the_api_key_as_bearer_token():
    seen = {}

    def handler(request):
        seen["auth"] = request.headers.get("Authorization")
        return httpx.Response(200, json=[])

    make_client(handler, api_key="k123").list_documents()
    assert seen["auth"] == "Bearer k123"


def test_sends_no_authorization_without_a_key():
    seen = {}

    def handler(request):
        seen["auth"] = request.headers.get("Authorization")
        return httpx.Response(200, json=[])

    make_client(handler).list_documents()
    assert seen["auth"] is None


@pytest.mark.parametrize("url", ["http://proxy/citerag", "http://proxy/citerag/"])
def test_keeps_a_path_prefix(url):
    seen = {}

    def handler(request):
        seen["path"] = request.url.path
        return httpx.Response(200, json=[])

    make_client(handler, url=url).list_documents()
    assert seen["path"] == "/citerag/documents"


def test_health():
    client = make_client(respond(body={"status": "ok", "version": "0.8.0"}))
    assert client.health() == {"status": "ok", "version": "0.8.0"}


def test_list_documents():
    client = make_client(respond(body=[{"doc_id": "a", "source": "a.md", "chunks": 3}]))
    assert client.list_documents() == [DocumentInfo(doc_id="a", source="a.md", chunks=3)]


def test_ask_sends_only_the_options_given():
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=ANSWER)

    client = make_client(handler)
    answer = client.ask("Notice period?")
    client.ask("Notice period?", top_k=3, doc_ids=["abc"], mode="keyword")
    assert answer.citations[0].page == 7
    assert bodies == [
        {"question": "Notice period?"},
        {"question": "Notice period?", "top_k": 3, "doc_ids": ["abc"], "mode": "keyword"},
    ]


def test_ingest_url_waits_for_the_result():
    seen = {}

    def handler(request):
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(201, json={"doc_id": "d1", "source": "https://x.io", "chunks": 4})

    info = make_client(handler).ingest_url("https://x.io")
    assert info.chunks == 4
    assert seen == {"path": "/documents/url", "body": {"url": "https://x.io", "wait": True}}


def test_delete_document_escapes_the_id():
    seen = {}

    def handler(request):
        seen["raw_path"] = request.url.raw_path
        return httpx.Response(204)

    assert make_client(handler).delete_document("a/../b c") is None
    assert seen["raw_path"] == b"/documents/a%2F%2E%2E%2Fb%20c"


@pytest.mark.parametrize("doc_id", [".", ".."])
def test_delete_document_does_not_resolve_dot_segments(doc_id):
    seen = {}

    def handler(request):
        seen["raw_path"] = request.url.raw_path
        return httpx.Response(204)

    make_client(handler, url="http://proxy/citerag").delete_document(doc_id)
    assert seen["raw_path"] == b"/citerag/documents/" + doc_id.replace(".", "%2E").encode()


def test_delete_document_rejects_an_empty_id():
    with pytest.raises(CiteragError, match="empty"):
        make_client(respond(204)).delete_document("  ")


# Errors


def test_unauthorized_explains_the_api_key():
    client = make_client(respond(401, {"detail": "Invalid API key"}), api_key="secret-key")
    with pytest.raises(CiteragError, match="CITERAG_API_KEY") as exc:
        client.list_documents()
    assert exc.value.status_code == 401
    assert "secret-key" not in str(exc.value)


def test_delete_of_an_unknown_document():
    with pytest.raises(CiteragError, match="No document with that id"):
        make_client(respond(404, {"detail": "Document not found."})).delete_document("nope")


def test_missing_route_is_not_reported_as_an_unknown_document():
    with pytest.raises(CiteragError, match=r"HTTP 404: Not Found$"):
        make_client(respond(404, {"detail": "Not Found"})).delete_document("abc")


def test_redirect_points_at_the_new_address():
    client = make_client(respond(301, headers={"Location": "https://rag.example.com/documents"}))
    with pytest.raises(CiteragError, match="redirecting to https://rag.example.com/documents"):
        client.list_documents()


def test_detail_is_included():
    client = make_client(respond(502, {"detail": "Generation failed:\n  overloaded"}))
    with pytest.raises(
        CiteragError, match=r"^citerag returned HTTP 502: Generation failed: overloaded$"
    ):
        client.ask("q")


def test_validation_errors_are_flattened():
    body = {"detail": [{"loc": ["body", "top_k"], "msg": "must be <= 50", "type": "x"}]}
    with pytest.raises(CiteragError, match=r"HTTP 422: top_k: must be <= 50$"):
        make_client(respond(422, body)).ask("q", top_k=99)


def test_retry_after_is_reported():
    client = make_client(respond(503, {"detail": "Queue full"}, {"Retry-After": "7"}))
    with pytest.raises(CiteragError, match=r"try again in 7 s"):
        client.ingest_url("https://x.io")


def test_error_without_a_json_body():
    def handler(request):
        return httpx.Response(500, text="<html>oops</html>")

    with pytest.raises(CiteragError, match=r"^citerag returned HTTP 500$"):
        make_client(handler).list_documents()


def test_connection_error_names_the_url_not_the_key():
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    client = make_client(handler, url="http://localhost:9", api_key="secret-key")
    with pytest.raises(CiteragError, match="Could not reach citerag at http://localhost:9") as exc:
        client.list_documents()
    assert "secret-key" not in str(exc.value)
    assert exc.value.__cause__ is None


def test_timeout_suggests_raising_the_limit():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(CiteragError, match="CITERAG_TIMEOUT"):
        make_client(handler, timeout=2).ask("q")


def test_non_json_success_response():
    def handler(request):
        return httpx.Response(200, text="<html>login page</html>")

    with pytest.raises(CiteragError, match="non-JSON"):
        make_client(handler).list_documents()


def test_unexpected_response_shape():
    with pytest.raises(CiteragError, match="does not understand"):
        make_client(respond(body={"answer": 1})).ask("q")


def test_unexpected_health_shape():
    with pytest.raises(CiteragError, match="/health"):
        make_client(respond(body=["ok"])).health()


def test_client_is_a_context_manager():
    with make_client(respond(body=[])) as client:
        assert client.list_documents() == []


# Formatting


def test_format_answer_numbers_the_sources():
    text = format_answer(Answer.model_validate(ANSWER))
    assert text == (
        "Either party may terminate with 60 days' notice. [1]\n"
        "\n"
        "Sources:\n"
        '  [1] contract.pdf, p. 7 (doc_id abc): "Either party may terminate this Agreement '
        "upon sixty (60) days' notice.\""
    )


def test_format_answer_without_page_or_citations():
    cited = Answer(
        answer="Yes. [1]",
        citations=[Citation(chunk_id="c", doc_id="d", source="https://x.io", quote="yes")],
        model="m",
    )
    assert '[1] https://x.io (doc_id d): "yes"' in format_answer(cited)
    uncited = Answer(answer="  ", citations=[], model="m")
    assert format_answer(uncited) == "(empty answer)\n\nNo sources were cited."
