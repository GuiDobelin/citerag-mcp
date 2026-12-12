"""A small synchronous client for the citerag HTTP API.

Only the endpoints the MCP server needs are wrapped. Every failure is raised as `CiteragError`
with a message that is safe to show to a model or a user: it never contains the API key.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import quote, urlsplit

import httpx
from pydantic import BaseModel, TypeAdapter, ValidationError

log = logging.getLogger(__name__)

DEFAULT_URL = "http://localhost:8000"
DEFAULT_TIMEOUT = 120.0

RetrievalMode = Literal["vector", "keyword", "hybrid"]


class CiteragError(Exception):
    """A request to citerag failed. The message is meant to be shown as is."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class CiteragTimeout(CiteragError):
    """citerag did not answer in time; the request may still complete on the server."""


class Citation(BaseModel):
    chunk_id: str
    doc_id: str
    source: str
    page: int | None = None
    quote: str


class Answer(BaseModel):
    answer: str
    citations: list[Citation]
    model: str


class DocumentInfo(BaseModel):
    doc_id: str
    source: str
    chunks: int


@dataclass(frozen=True)
class Settings:
    """Where citerag runs and how to authenticate. Read from the environment by `from_env`."""

    url: str = DEFAULT_URL
    api_key: str | None = None
    timeout: float = DEFAULT_TIMEOUT

    def __post_init__(self) -> None:
        parts = urlsplit(self.url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError(f"citerag URL must be an http(s) URL, got {self.url!r}")
        if parts.username or parts.password:
            raise ValueError("Put the API key in CITERAG_API_KEY, not in the URL")
        if parts.query or parts.fragment:
            raise ValueError(f"citerag URL must not have a query or fragment, got {self.url!r}")
        if not self.timeout > 0 or self.timeout == float("inf"):
            raise ValueError(f"timeout must be a positive number of seconds, got {self.timeout}")

    @property
    def key_in_cleartext(self) -> bool:
        """True when an API key would travel over plain http to a host other than this machine."""
        parts = urlsplit(self.url)
        local = parts.hostname in ("localhost", "127.0.0.1", "::1") or (
            parts.hostname or ""
        ).endswith(".localhost")
        return bool(self.api_key) and parts.scheme == "http" and not local

    def __repr__(self) -> str:
        key = "set" if self.api_key else None
        return f"Settings(url={self.url!r}, api_key={key!r}, timeout={self.timeout!r})"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        """Build settings from `CITERAG_URL`, `CITERAG_API_KEY` and `CITERAG_TIMEOUT`."""
        env = os.environ if env is None else env
        raw_timeout = env.get("CITERAG_TIMEOUT", "").strip()
        try:
            timeout = float(raw_timeout) if raw_timeout else DEFAULT_TIMEOUT
        except ValueError:
            raise ValueError(f"CITERAG_TIMEOUT must be a number, got {raw_timeout!r}") from None
        return cls(
            url=env.get("CITERAG_URL", "").strip() or DEFAULT_URL,
            api_key=env.get("CITERAG_API_KEY", "").strip() or None,
            timeout=timeout,
        )


class CiteragClient:
    """Calls the citerag API. Pass `transport` to swap the network out (tests use this)."""

    def __init__(
        self, settings: Settings | None = None, *, transport: httpx.BaseTransport | None = None
    ) -> None:
        self.settings = settings or Settings()
        if self.settings.key_in_cleartext:
            log.warning(
                "CITERAG_URL is plain http to a remote host: the API key is sent unencrypted. "
                "Use https."
            )
        headers = {"Accept": "application/json"}
        if self.settings.api_key:
            headers["Authorization"] = f"Bearer {self.settings.api_key}"
        self._http = httpx.Client(
            # A trailing slash keeps a proxy prefix such as /citerag when joining paths.
            base_url=self.settings.url.rstrip("/") + "/",
            headers=headers,
            timeout=self.settings.timeout,
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> CiteragClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def health(self) -> dict[str, Any]:
        """`GET /health`: the server status and version. Needs no API key."""
        data = self._request("GET", "health")
        if not isinstance(data, dict):
            raise CiteragError("citerag returned an unexpected /health response")
        return data

    def list_documents(self) -> list[DocumentInfo]:
        """`GET /documents`: every indexed document of the key's tenant."""
        return self._parse(list[DocumentInfo], self._request("GET", "documents"))

    def ask(
        self,
        question: str,
        *,
        top_k: int | None = None,
        doc_ids: list[str] | None = None,
        mode: RetrievalMode | None = None,
    ) -> Answer:
        """`POST /query`: answer a question from the indexed documents, with citations."""
        body: dict[str, Any] = {"question": question}
        if top_k is not None:
            body["top_k"] = top_k
        if doc_ids:
            body["doc_ids"] = doc_ids
        if mode is not None:
            body["mode"] = mode
        return self._parse(Answer, self._request("POST", "query", json=body))

    def ingest_url(self, url: str) -> DocumentInfo:
        """`POST /documents/url`: fetch a web page or file and index it, waiting for the result."""
        data = self._request("POST", "documents/url", json={"url": url, "wait": True})
        return self._parse(DocumentInfo, data)

    def delete_document(self, doc_id: str) -> None:
        """`DELETE /documents/{doc_id}`: remove a document and its chunks."""
        if not doc_id.strip():
            raise CiteragError("doc_id must not be empty")
        # quote() leaves "." alone, and "." or ".." as a path segment would be resolved away.
        self._request("DELETE", "documents/" + quote(doc_id, safe="").replace(".", "%2E"))

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.TimeoutException:
            raise CiteragTimeout(
                f"citerag at {self.settings.url} did not answer within "
                f"{self.settings.timeout:g} s (raise CITERAG_TIMEOUT if answers are slow)"
            ) from None
        except httpx.HTTPError as exc:
            raise CiteragError(
                f"Could not reach citerag at {self.settings.url} ({type(exc).__name__}). "
                "Is `citerag serve` running, and is CITERAG_URL right?"
            ) from None
        if response.is_success:
            if response.status_code == 204 or not response.content:
                return None
            try:
                return response.json()
            except ValueError:
                raise CiteragError(
                    f"citerag returned a non-JSON response to {method} /{path}",
                    response.status_code,
                ) from None
        raise CiteragError(_error_message(response), response.status_code)

    @staticmethod
    def _parse(model: Any, data: Any) -> Any:
        try:
            return TypeAdapter(model).validate_python(data)
        except ValidationError:
            raise CiteragError(
                "citerag returned a response this client does not understand; "
                "check that the server and citerag-mcp versions match"
            ) from None


def _error_message(response: httpx.Response) -> str:
    status = response.status_code
    detail = _detail(response)
    if status == 401:
        return "citerag rejected the request: set CITERAG_API_KEY to a valid key for this server"
    if status == 404 and detail == "Document not found.":
        return "No document with that id (list_documents shows the ids)"
    if response.is_redirect:
        location = response.headers.get("Location", "")
        return (
            f"citerag answered HTTP {status} redirecting to {location or 'another address'}: "
            "set CITERAG_URL to the final address (https?)"
        )
    message = f"citerag returned HTTP {status}"
    if detail:
        message += f": {detail}"
    retry_after = response.headers.get("Retry-After", "").strip()
    if status in (429, 503) and retry_after.isdigit():
        message += f" (try again in {retry_after} s)"
    return message


def _detail(response: httpx.Response) -> str:
    """The `detail` of a FastAPI error body, flattened to one line."""
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        return ""
    if isinstance(detail, str):
        return " ".join(detail.split())[:500]
    if isinstance(detail, list):
        # FastAPI validation errors: [{"loc": [...], "msg": "..."}, ...]
        parts = []
        for item in detail:
            if isinstance(item, dict) and isinstance(item.get("msg"), str):
                loc = ".".join(str(p) for p in item.get("loc", []) if p != "body")
                parts.append(f"{loc}: {item['msg']}" if loc else item["msg"])
        return "; ".join(parts)[:500]
    return ""


def format_answer(answer: Answer) -> str:
    """Render an answer as text: the `[n]` markers in the answer match the numbered sources."""
    lines = [answer.answer.strip() or "(empty answer)"]
    if answer.citations:
        lines += ["", "Sources:"]
        for n, citation in enumerate(answer.citations, start=1):
            where = citation.source + (f", p. {citation.page}" if citation.page else "")
            quote_text = " ".join(citation.quote.split())
            lines.append(f'  [{n}] {where} (doc_id {citation.doc_id}): "{quote_text}"')
    else:
        lines += ["", "No sources were cited."]
    return "\n".join(lines)
