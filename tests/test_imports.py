"""Import checks with PyGObject made unavailable.

The portable CI job runs the test suite on a Python without PyGObject. These tests pin which
modules must stay importable there and which ones need `gi`.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

# Blocking gi through sys.modules makes `import gi` raise ImportError, even when it is installed.
_BLOCK_GI = (
    "import sys; sys.modules['gi'] = None; import importlib; importlib.import_module(sys.argv[1])"
)

GTK_FREE = [
    "avell_control",
    "avell_control.protocol",
    "avell_control.state",
    "avell_control.effects",
    "avell_control.hidraw",
    "avell_control.controller",
    "avell_control.cli",
    "avell_control.dbus_api",
    "avell_control.cooling",
]

NEEDS_GI = [
    "avell_control.dbus_client",
    "avell_control.dbus_service",
    "avell_control.daemon",
    "avell_control.gui.app",
    "avell_control.gui.window",
    "avell_control.gui.common",
    "avell_control.gui.keyboard_page",
    "avell_control.gui.system_pages",
]


def _import_without_gi(module: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", _BLOCK_GI, module],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


@pytest.mark.parametrize("module", GTK_FREE)
def test_imports_without_gi(module: str) -> None:
    result = _import_without_gi(module)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("module", NEEDS_GI)
def test_gi_modules_fail_cleanly_without_gi(module: str) -> None:
    result = _import_without_gi(module)
    assert result.returncode != 0
    # A ModuleNotFoundError (an ImportError) about gi, not some unrelated crash.
    assert "ModuleNotFoundError: import of gi halted" in result.stderr


def test_cli_main_does_not_import_gi_for_parsing() -> None:
    code = (
        "import sys; sys.modules['gi'] = None; "
        "from avell_control import cli; cli.build_parser().parse_args(['status'])"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=False
    )
    assert result.returncode == 0, result.stderr
