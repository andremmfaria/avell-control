"""deploy/libexec/sysfs-helper against the fake sysfs tree (no root needed for "release")."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from .conftest import FakeSysfs

HELPER = Path(__file__).resolve().parent.parent / "deploy" / "libexec" / "sysfs-helper"

pytestmark = pytest.mark.skipif(shutil.which("sh") is None, reason="needs sh")


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["sh", str(HELPER), *args], capture_output=True, text=True, check=False)


def test_release_hands_manual_fans_back(sysfs: FakeSysfs) -> None:
    sysfs.add_qc71()
    (sysfs.pwm / "pwm1_enable").write_text("1\n")
    (sysfs.platform / "manual_control").write_text("1\n")
    result = run("release", str(sysfs.root))
    assert result.returncode == 0
    assert sysfs.read(sysfs.pwm / "pwm1_enable") == "2"
    assert sysfs.read(sysfs.platform / "manual_control") == "0"
    assert "handing the fans back" in result.stderr


def test_release_leaves_firmware_mode_alone(sysfs: FakeSysfs) -> None:
    sysfs.add_qc71()
    result = run("release", str(sysfs.root))
    assert result.returncode == 0
    assert result.stderr == ""


def test_release_without_the_module(sysfs: FakeSysfs) -> None:
    sysfs.root.mkdir(parents=True, exist_ok=True)
    assert run("release", str(sysfs.root)).returncode == 0


def test_access_never_fails_the_caller(sysfs: FakeSysfs) -> None:
    # The avell-control group does not exist here, so chgrp fails; udev and ExecStartPre must
    # still see success, and the problem is reported.
    sysfs.add_qc71()
    sysfs.add_battery(limit=80)
    result = run("access", str(sysfs.root))
    assert result.returncode == 0


def test_unknown_action() -> None:
    assert run("frobnicate").returncode == 2
