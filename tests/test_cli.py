import pytest

import citerag_mcp
from citerag_mcp import __version__
from citerag_mcp.cli import main


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_runs_without_arguments():
    assert main([]) == 0


def test_help_shows_description(capsys):
    with pytest.raises(SystemExit):
        main(["--help"])
    out = capsys.readouterr().out
    assert "citerag-mcp" in out
    assert citerag_mcp.__doc__.split()[0] in out
