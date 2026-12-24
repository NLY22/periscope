"""Every registered console script must actually start.

`pyproject.toml` promises seven commands and the README says they are
"开箱即用" (work out of the box). Until now nothing executed a single entry
point: `tests/test_cli_entry_points.py` only checks that the *names* quoted in
prose exist in the scripts table, so a broken `main` reference or an import-time
side effect in one entry module would ship unnoticed -- the table would still
agree with itself.

Seven subprocesses is cheap, and `--help` exercises the real path: module import,
argument parser construction, and exit. It does not fetch, collect or post
anything, so it needs no network, no key and no data directory.
"""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


def registered_scripts() -> dict[str, str]:
    with (REPO_ROOT / "pyproject.toml").open("rb") as handle:
        return dict(tomllib.load(handle)["project"]["scripts"])


@pytest.mark.parametrize("command", sorted(registered_scripts()))
def test_the_entry_point_runs(command: str) -> None:
    """`<command> --help` must exit 0 and print usage.

    Run through `python -c` + the declared `module:callable` rather than through
    the `.exe` wrapper, so this also holds in a checkout where `uv sync` was not
    run and no wrapper exists in `.venv/Scripts`.
    """
    module, _, callable_name = registered_scripts()[command].partition(":")
    assert module and callable_name, f"{command} is not a `module:callable` target"

    script = (
        "import sys, importlib\n"
        f"sys.argv = [{command!r}, '--help']\n"
        f"module = importlib.import_module({module!r})\n"
        f"try:\n"
        f"    getattr(module, {callable_name!r})()\n"
        f"except SystemExit as exc:\n"
        f"    sys.exit(exc.code or 0)\n"
    )
    # `--help` normally raises SystemExit(0); argparse's own message goes to
    # stdout/stderr, which is where a broken parser shows up.
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
    )
    combined = (result.stdout or "") + (result.stderr or "")
    assert result.returncode == 0, (
        f"`{command} --help` exited {result.returncode}\n{combined[-1500:]}"
    )
    assert "usage:" in combined.lower(), (
        f"`{command} --help` printed no usage line:\n{combined[-1500:]}"
    )


def test_the_scan_sees_every_registered_script() -> None:
    """Non-vacuity: a table read as empty would make every case above pass.

    The number is not asserted as a literal. It was `== 7`, and adding
    `periscope-ask` turned that into a failure about a count rather than about a
    broken entry point — the parametrised cases above already cover every name
    that exists. What matters is that the table is read at all.
    """
    scripts = registered_scripts()
    assert len(scripts) >= 7, f"the scripts table looks empty: {scripts}"
    assert "periscope" in scripts


def test_a_missing_target_is_reported_not_skipped() -> None:
    """Bite proof: point a command at a function that does not exist."""
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import importlib, sys; sys.argv=['x','--help'];"
            "getattr(importlib.import_module('src.main'), 'definitely_not_a_main')()",
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
    )
    assert result.returncode != 0
    assert "AttributeError" in (result.stdout + result.stderr)
