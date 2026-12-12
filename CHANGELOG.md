# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.0] - 2026-12-12

### Added

- MCP server over stdio (`citerag-mcp`) with the tools `ask_documents` (answers with numbered
  sources and exact quotes), `list_documents`, `ingest_url` (off with `--read-only`) and
  `delete_document` (only with `--allow-delete`), annotated as read-only or destructive.
- `citerag-mcp --check` to verify the URL and API key.
- `CiteragClient` for the citerag HTTP API, configured by `CITERAG_URL`, `CITERAG_API_KEY` and
  `CITERAG_TIMEOUT`, with error messages that never include the key.
