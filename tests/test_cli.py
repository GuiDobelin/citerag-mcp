import httpx
import pytest

import citerag_mcp
from citerag_mcp import __version__, cli
from citerag_mcp.cli import main


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("CITERAG_URL", "CITERAG_API_KEY", "CITERAG_TIMEOUT"):
        monkeypatch.delenv(name, raising=False)


def use_transport(monkeypatch, handler):
    """Make the CLI's client talk to `handler` instead of the network."""
    real = cli.CiteragClient
    created = []

    def factory(settings):
        client = real(settings, transport=httpx.MockTransport(handler))
        created.append(client)
        return client

    monkeypatch.setattr(cli, "CiteragClient", factory)
    return created


def citerag(request):
    if request.url.path == "/health":
        return httpx.Response(200, json={"status": "ok", "version": "0.8.0"})
    return httpx.Response(200, json=[{"doc_id": "a", "source": "a.md", "chunks": 1}])


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_help_shows_description_and_configuration(capsys):
    with pytest.raises(SystemExit):
        main(["--help"])
    out = capsys.readouterr().out
    assert "citerag-mcp" in out
    assert citerag_mcp.__doc__.split()[0] in out
    assert "CITERAG_API_KEY" in out


def test_check_reports_version_and_documents(monkeypatch, capsys):
    use_transport(monkeypatch, citerag)
    assert main(["--check", "--url", "http://rag.local:8000"]) == 0
    assert capsys.readouterr().out == (
        "citerag 0.8.0 at http://rag.local:8000: OK\n1 document indexed\n"
    )


def test_check_fails_with_a_clear_error(monkeypatch, capsys):
    use_transport(monkeypatch, lambda request: httpx.Response(401, json={"detail": "x"}))
    assert main(["--check"]) == 1
    assert "CITERAG_API_KEY" in capsys.readouterr().err


def test_bad_configuration_exits_2(monkeypatch, capsys):
    monkeypatch.setenv("CITERAG_TIMEOUT", "soon")
    assert main(["--check"]) == 2
    assert "CITERAG_TIMEOUT" in capsys.readouterr().err


def test_url_flag_overrides_the_environment(monkeypatch, capsys):
    monkeypatch.setenv("CITERAG_URL", "http://wrong:1")
    created = use_transport(monkeypatch, citerag)
    main(["--check", "--url", "http://right:2"])
    assert created[0].settings.url == "http://right:2"


def test_serves_over_stdio_with_the_chosen_tools(monkeypatch):
    use_transport(monkeypatch, citerag)
    seen = {}

    class FakeServer:
        def run(self, transport):
            seen["transport"] = transport

    def fake_build(client, *, allow_ingest, allow_delete):
        seen.update(allow_ingest=allow_ingest, allow_delete=allow_delete)
        return FakeServer()

    monkeypatch.setattr(cli, "build_server", fake_build)
    assert main(["--read-only", "--allow-delete"]) == 0
    assert seen == {"transport": "stdio", "allow_ingest": False, "allow_delete": True}


def test_ctrl_c_exits_quietly(monkeypatch):
    use_transport(monkeypatch, citerag)

    class InterruptedServer:
        def run(self, transport):
            raise KeyboardInterrupt

    monkeypatch.setattr(cli, "build_server", lambda client, **options: InterruptedServer())
    assert main([]) == 130


def test_client_import_does_not_load_the_mcp_sdk():
    import subprocess
    import sys

    code = "import sys, citerag_mcp; citerag_mcp.CiteragClient; print('mcp' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"
    assert callable(citerag_mcp.build_server)
