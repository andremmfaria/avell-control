"""The polkit policy must name the daemon user as action owner (see the policy comment)."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from avell_control import dbus_api

DEPLOY = Path(__file__).resolve().parent.parent / "deploy"
OWNER_KEY = "org.freedesktop.policykit.owner"


def actions() -> dict[str, ET.Element]:
    root = ET.parse(DEPLOY / "io.github.andremmfaria.AvellControl.policy").getroot()
    return {action.get("id", ""): action for action in root.findall("action")}


def policy_owner(action_id: str) -> str | None:
    for note in actions()[action_id].findall("annotate"):
        if note.get("key") == OWNER_KEY:
            return (note.text or "").strip()
    return None


def unit_user() -> str:
    match = re.search(r"^User=(\S+)$", (DEPLOY / "avell-ctld.service").read_text(), re.M)
    assert match is not None
    return match.group(1)


def sysusers_name() -> str:
    for line in (DEPLOY / "avell-control.sysusers").read_text().splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[0] == "u":
            return fields[1]
    raise AssertionError("no user line in the sysusers file")


def test_policy_declares_the_actions_the_daemon_checks() -> None:
    assert set(actions()) == set(dbus_api.POLKIT_ACTIONS.values())


@pytest.mark.parametrize("action_id", sorted(set(dbus_api.POLKIT_ACTIONS.values())))
def test_every_action_has_owner_annotation(action_id: str) -> None:
    owner = policy_owner(action_id)
    assert owner is not None, f"{action_id} lacks the polkit owner annotation"
    assert owner == f"unix-user:{unit_user()}"
    assert unit_user() == sysusers_name()


def test_hardware_action_asks_for_an_admin() -> None:
    defaults = actions()[dbus_api.POLKIT_ACTION_HARDWARE].find("defaults")
    assert defaults is not None
    assert defaults.findtext("allow_active") == "auth_admin_keep"
    assert defaults.findtext("allow_any") == "no"
