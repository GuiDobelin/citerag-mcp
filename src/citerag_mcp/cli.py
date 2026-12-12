import argparse
import logging
import os
import sys

import citerag_mcp
from citerag_mcp import __version__
from citerag_mcp.client import CiteragClient, CiteragError, Settings
from citerag_mcp.server import build_server


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="citerag-mcp",
        description=citerag_mcp.__doc__,
        epilog=(
            "Configuration comes from the environment: CITERAG_URL (default "
            "http://localhost:8000), CITERAG_API_KEY and CITERAG_TIMEOUT (seconds, default 120). "
            "Without --check, the server talks MCP over stdin/stdout."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--url", help="citerag API URL (overrides CITERAG_URL)")
    parser.add_argument(
        "--check",
        action="store_true",
        help="check that citerag is reachable and the API key works, then exit",
    )
    parser.add_argument(
        "--read-only",
        action="store_true",
        help="do not offer the ingest_url tool",
    )
    parser.add_argument(
        "--allow-delete",
        action="store_true",
        help="offer the delete_document tool (off by default)",
    )
    return parser


def check(client: CiteragClient) -> int:
    """Print what the server would see; exit code 1 if citerag is not usable."""
    try:
        health = client.health()
        documents = client.list_documents()
    except CiteragError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    version = health.get("version", "unknown version")
    count = len(documents)
    print(f"citerag {version} at {client.settings.url}: OK")
    print(f"{count} document{'' if count == 1 else 's'} indexed")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    # stdout carries the MCP protocol, so logs must go to stderr.
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr, format="citerag-mcp: %(message)s")
    env = dict(os.environ)
    if args.url:
        env["CITERAG_URL"] = args.url
    try:
        settings = Settings.from_env(env)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    with CiteragClient(settings) as client:
        if args.check:
            return check(client)
        server = build_server(
            client, allow_ingest=not args.read_only, allow_delete=args.allow_delete
        )
        try:
            server.run("stdio")
        except KeyboardInterrupt:
            return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
