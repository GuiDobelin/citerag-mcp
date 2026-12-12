# citerag-mcp

**MCP server that lets Claude, Cursor and other MCP clients search and ask your citerag documents, with citations**

[![CI](https://github.com/GuiDobelin/citerag-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/GuiDobelin/citerag-mcp/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

[citerag](https://github.com/GuiDobelin/citerag) answers questions about your own documents
(contracts, policies, manuals, wikis) and cites the exact passage behind every claim.
`citerag-mcp` connects it to the assistant you already use. Claude Desktop, Claude Code, Cursor or
any other [Model Context Protocol](https://modelcontextprotocol.io) client can then look things up
in your documents mid-conversation and show where each answer comes from. The server is a thin,
stateless layer over citerag's HTTP API: your documents and the index stay in your citerag
deployment.

## Tools

| Tool              | What it does                                                         | Enabled                 |
| ----------------- | -------------------------------------------------------------------- | ----------------------- |
| `ask_documents`   | Answer a question with numbered sources `[n]` and exact quotes. Optional `top_k`, `doc_ids` and `mode` (`vector`, `keyword`, `hybrid`). | always |
| `list_documents`  | List indexed documents with `doc_id`, source and chunk count.        | always                  |
| `ingest_url`      | Fetch a web page, PDF, DOCX, text or Markdown URL and index it.      | unless `--read-only`    |
| `delete_document` | Remove a document and its chunks.                                    | only with `--allow-delete` |

Tools carry MCP annotations (`readOnlyHint`, `destructiveHint`), so clients can ask for
confirmation before anything that changes the index. The server also sends instructions telling
the model to cite the returned sources.

## Install

```bash
pip install "git+https://github.com/GuiDobelin/citerag-mcp"
```

You need a running citerag (`citerag serve`, Docker or a hosted deployment). Check that the
MCP server can reach it:

```console
$ CITERAG_URL=http://localhost:8765 citerag-mcp --check
citerag 0.8.0 at http://localhost:8765: OK
1 document indexed
```

## Configuration

| Variable          | Default                 | Meaning                                                     |
| ----------------- | ----------------------- | ----------------------------------------------------------- |
| `CITERAG_URL`     | `http://localhost:8000` | citerag API URL; a path prefix behind a proxy is kept (`--url` overrides it). |
| `CITERAG_API_KEY` | none                    | Sent as `Authorization: Bearer` when citerag has `CITERAG_API_KEYS` set. The key decides the tenant. |
| `CITERAG_TIMEOUT` | `120`                   | Seconds to wait for an answer.                              |

Put the key in the environment, never in the URL; plain `http://` to a remote host with a key
logs a warning. Standard `HTTPS_PROXY`/`NO_PROXY` and `SSL_CERT_FILE` variables are honoured.

## Usage

### Claude Code

```bash
claude mcp add citerag --env CITERAG_URL=http://localhost:8000 -- citerag-mcp
```

### Claude Desktop

In `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "citerag": {
      "command": "citerag-mcp",
      "env": { "CITERAG_URL": "http://localhost:8000", "CITERAG_API_KEY": "<your key>" }
    }
  }
}
```

### Cursor

In `.cursor/mcp.json` (project) or `~/.cursor/mcp.json` (global), the same block as above under
`"mcpServers"`. Add `"args": ["--read-only"]` to keep the model from adding documents, or
`"args": ["--allow-delete"]` to let it remove them.

### What the model sees

The output below is real: an `ask_documents` call over stdio against a citerag 0.8.0 instance
with one Markdown file indexed. The server ran offline with `CITERAG_GENERATOR=extractive`, so
the "answer" is the best-matching passage. With Claude as the generator, you get a written
answer instead.

```text
# Refund policy

Customers may request a full refund within 30 days of purchase. Refunds are paid back to the
original payment method within 5 business days.

After 30 days, purchases can be exchanged for store credit but are not refunded.

# Shipping

Orders over 50 EUR ship for free inside the EU. Other orders pay a flat 4.90 EUR fee. [1]

Sources:
  [1] refund-policy.md (doc_id 59bb1c10431cc387): "# Refund policy Customers may request a full refund within 30 days of purchase. Refunds are paid back to the original payment method within 5 business days. After 30 days, purchases can be exchanged for store credit but are not refunded. # Shipping Orders over 50 EUR ship for free inside the EU. Other orders pay a flat 4.90 EUR fee."
```

Errors come back as MCP tool errors, with messages that say what to fix and never contain the
key, for example:

```text
Error executing tool ingest_url: citerag returned HTTP 400: '127.0.0.1' resolves to a non-public address (127.0.0.1). Set CITERAG_ALLOW_PRIVATE_URLS=true to allow internal hosts.
```

### Python

The client works on its own, and `build_server` lets you embed the tools in your own MCP server
or test them in-process:

```python
from citerag_mcp import CiteragClient, Settings, build_server, format_answer

with CiteragClient(Settings.from_env()) as client:
    for doc in client.list_documents():
        print(doc.doc_id, doc.source)
    print(format_answer(client.ask("How long do customers have to ask for a refund?")))

    server = build_server(client, allow_ingest=False)  # an mcp MCPServer
    server.run("stdio")
```

## Development

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
ruff check . && ruff format --check .
```

Tests run offline: the citerag API is replaced by an `httpx.MockTransport`, and the MCP tools are
exercised through the SDK's in-process client.

## Ecosystem

Part of a set of small tools around [citerag](https://github.com/GuiDobelin/citerag), a self-hostable
RAG API that answers questions about your documents with verifiable citations.

## License

[MIT](LICENSE)
