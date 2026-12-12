"""GUI smoke tests with a fake backend. Skipped when GTK4, libadwaita or a display is missing."""

from __future__ import annotations

from typing import Any

import pytest

gi = pytest.importorskip("gi")
try:
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gdk, GLib, Gtk
except (ValueError, ImportError):
    pytest.skip("GTK4 or libadwaita typelib missing", allow_module_level=True)

Gtk.init_check()
if Gdk.Display.get_default() is None:
    pytest.skip("no display (run under xvfb-run)", allow_module_level=True)

from avell_control import dbus_api  # noqa: E402
from avell_control.gui import system_pages  # noqa: E402
from avell_control.gui.window import MainWindow  # noqa: E402

COOLING = {
    "driver": "qc71_laptop",
    "model": "Avell G1555 MUV / A62 MUV",
    "control_available": True,
    "verified": False,
    "mode": "auto",
    "fixed_percent": 50,
    "curve": [[45, 25], [60, 40], [70, 60], [80, 85]],
    "full_speed_temp": 90,
    "allow_unverified": False,
    "manual_active": False,
    "pwm_enable": 2,
    "target_percent": -1,
    "forced_full": False,
    "fan_rpm": [2600, 2400],
    "fan_percent": [30, 30],
    "temperatures": {"cpu": 71.0, "fan1_temp": 55.0, "fan2_temp": 50.0},
    "last_error": "",
    "fan_boost_available": True,
    "fan_boost": 0,
    "performance_modes": ["office", "gaming"],
    "performance_mode": "office",
    "configured_performance_mode": "",
    "super_key_lock_available": True,
    "super_key_lock": 0,
    "platform_error": "",
}
BATTERY = {
    "present": True,
    "limit_available": True,
    "configured_limit": 0,
    "current_limit": 100,
    "capacity": 76,
    "status": "Discharging",
    "last_error": "",
}


class FakeBackend:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.interfaces: dict[str, str] = {}
        self.presence: Any = None
        self.changed: Any = None
        self.cooling_changed: Any = None
        self.state: dict[str, Any] = {
            "device_connected": True,
            "power": True,
            "brightness": 20,
            "zones": ["ff0000", "00ff00", "0000ff", "ffffff"],
            "effect": None,
            "software_effect": "",
        }
        self.cooling = dict(COOLING)
        self.battery = dict(BATTERY)

    def call_async(
        self, method: str, params: Any, callback: Any, interface: str = dbus_api.INTERFACE
    ) -> None:
        self.calls.append((method, params.unpack() if params is not None else None))
        self.interfaces[method] = interface
        self._apply(method, self.calls[-1][1])
        if method == "GetState":
            callback((self.state,), None)
        elif method == "ListProfiles":
            callback((["work", "night"],), None)
        elif method == "GetCoolingState":
            callback((self.cooling,), None)
        elif method == "GetBatteryState":
            callback((self.battery,), None)
        else:
            callback(None, None)

    def _apply(self, method: str, args: Any) -> None:
        """Change the fake state the way the daemon would, so refreshes after a call agree."""
        if method == "SetFanAuto":
            self.cooling["mode"] = "auto"
        elif method == "SetFanFixed":
            self.cooling.update(mode="fixed", fixed_percent=args[0])
        elif method == "SetFanPreset":
            preset = system_pages.cooling.PRESETS[args[0]]
            self.cooling.update(mode="curve", curve=[list(p) for p in preset])
        elif method == "SetFanCurve":
            self.cooling.update(mode="curve", curve=[list(p) for p in args[0]])
        elif method == "SetFullSpeedTemperature":
            self.cooling["full_speed_temp"] = args[0]
        elif method == "SetChargeLimit":
            self.battery["configured_limit"] = args[0]
        elif method == "SetFanBoost":
            self.cooling.update(mode="boost", fan_boost=1)
        elif method == "SetPerformanceMode":
            self.cooling["performance_mode"] = args[0]
        elif method == "SetSuperKeyLock":
            self.cooling["super_key_lock"] = int(args[0])
        if method.startswith("SetFan") and args and len(args) > 1:
            self.cooling["allow_unverified"] = bool(args[-1].get("allow_unverified"))

    def watch(self, on_presence: Any, on_changed: Any, on_cooling_changed: Any = None) -> None:
        self.presence, self.changed = on_presence, on_changed
        self.cooling_changed = on_cooling_changed

    def sent(self, method: str) -> list[Any]:
        return [params for name, params in self.calls if name == method]


def pump(ms: int = 400) -> None:
    ctx = GLib.MainContext.default()
    loop = GLib.MainLoop()
    GLib.timeout_add(ms, loop.quit)
    loop.run()
    while ctx.pending():
        ctx.iteration(False)


@pytest.fixture
def win() -> tuple[MainWindow, FakeBackend]:
    backend = FakeBackend()
    app = Adw.Application(application_id="io.github.andremmfaria.AvellControlTest")
    return MainWindow(app, backend), backend


# --- keyboard page (unchanged behaviour) ---------------------------------------------------
def test_initial_state_loaded(win: tuple[MainWindow, FakeBackend]) -> None:
    window, backend = win
    assert ("GetState", None) in backend.calls
    assert window.keyboard._zones == ["ff0000", "00ff00", "0000ff", "ffffff"]
    assert int(window.keyboard._brightness.get_value()) == 20
    assert len(window.keyboard._profile_rows) == 2
    assert not window._banner.get_revealed()


def test_banner_follows_daemon_presence(win: tuple[MainWindow, FakeBackend]) -> None:
    window, backend = win
    backend.presence(False)
    assert window._banner.get_revealed()
    backend.presence(True)
    assert not window._banner.get_revealed()


def test_zone_selection_and_identify(win: tuple[MainWindow, FakeBackend]) -> None:
    window, backend = win
    window.keyboard._zone_buttons[2].set_active(True)
    assert window.keyboard._zone == 3
    window.keyboard._on_identify(None)  # type: ignore[arg-type]
    assert ("IdentifyZone", (3,)) in backend.calls


def test_brightness_is_debounced_and_sent(win: tuple[MainWindow, FakeBackend]) -> None:
    window, backend = win
    backend.calls.clear()
    for v in (30, 31, 32):
        window.keyboard._brightness.set_value(v)
    pump()
    assert backend.sent("SetBrightness") == [(32,)]


def test_effect_selection_sends_effect(win: tuple[MainWindow, FakeBackend]) -> None:
    window, backend = win
    backend.calls.clear()
    window.keyboard._effect_row.set_selected(2)  # wave
    pump()
    sent = backend.sent("SetEffect")
    assert sent and sent[-1][0] == "wave"


def test_state_apply_does_not_echo_back(win: tuple[MainWindow, FakeBackend]) -> None:
    window, backend = win
    backend.calls.clear()
    backend.state["brightness"] = 44
    backend.cooling["full_speed_temp"] = 85
    backend.battery["configured_limit"] = 80
    backend.changed()
    backend.cooling_changed()
    pump()
    assert not [c for c in backend.calls if c[0].startswith("Set")]
    assert int(window.keyboard._brightness.get_value()) == 44
    assert int(window.fans._full_row.get_value()) == 85
    assert int(window.battery._limit_row.get_value()) == 80


# --- sidebar and overview ------------------------------------------------------------------
def test_sidebar_switches_pages(win: tuple[MainWindow, FakeBackend]) -> None:
    window, _backend = win
    assert window.page_name == "overview"
    window._sidebar.select_row(window._sidebar.get_row_at_index(2))
    assert window.page_name == "fans"
    assert window._content.get_title() == "Fans"
    window.show_page("battery")
    assert window.page_name == "battery"
    assert window._sidebar.get_selected_row() is window._sidebar.get_row_at_index(3)


def test_overview_tiles_and_links(win: tuple[MainWindow, FakeBackend]) -> None:
    window, _backend = win
    overview = window.overview
    assert overview.cpu_tile.value.get_label() == "71 °C"
    assert overview.cpu_tile.value.has_css_class("temp-warm")
    assert overview.fan_tiles[0].value.get_label() == "2600 rpm"
    assert overview.fan_tiles[1].detail.get_label() == "30 % duty"
    assert overview.battery_tile.value.get_label() == "76 %"
    assert overview.fans_row.get_subtitle() == "Automatic (firmware), office mode"
    assert overview.battery_row.get_subtitle() == "No charge limit"
    assert overview.keyboard_row.get_subtitle() == "Brightness 20, static colours"
    assert window._window_title.get_subtitle() == "Avell G1555 MUV / A62 MUV"
    overview.fans_row.activate()
    assert window.page_name == "fans"


def test_overview_without_driver(win: tuple[MainWindow, FakeBackend]) -> None:
    window, backend = win
    backend.cooling.update(driver="", control_available=False, fan_rpm=[], fan_percent=[])
    backend.cooling["temperatures"] = {"cpu": 50.0}
    window.refresh_system()
    assert window.overview.fan_tiles[0].detail.get_label() == "Driver not loaded"
    assert window.overview.fans_row.get_subtitle() == "No driver"
    assert not window.fans._control.get_sensitive()
    assert window.fans._driver_row.get_subtitle() == system_pages.NO_DRIVER


# --- fans page -----------------------------------------------------------------------------
def mode_index(kind: str, name: str = "") -> int:
    return next(
        i for i, (k, n, _label) in enumerate(system_pages.FAN_MODES) if k == kind and n == name
    )


def test_fans_page_shows_state(win: tuple[MainWindow, FakeBackend]) -> None:
    window, _backend = win
    fans = window.fans
    assert fans._fan_rows[0][1].get_label() == "2600 rpm, 30 %"
    assert fans._temp_rows["cpu"][1].get_label() == "71 °C"
    assert fans._allow_row.get_visible()  # model not verified
    assert not fans._fixed_row.get_visible()
    assert fans._target_label.get_label() == "firmware decides"


def test_fans_fixed_mode_sends_percent_and_allow(win: tuple[MainWindow, FakeBackend]) -> None:
    window, backend = win
    fans = window.fans
    fans._allow_row.set_active(True)
    fans._mode_row.set_selected(mode_index("fixed"))
    assert backend.sent("SetFanFixed") == [(50, {"allow_unverified": True})]
    assert backend.interfaces["SetFanFixed"] == dbus_api.COOLING_INTERFACE
    assert fans._fixed_row.get_visible()


def test_fans_preset_and_auto(win: tuple[MainWindow, FakeBackend]) -> None:
    window, backend = win
    window.fans._mode_row.set_selected(mode_index("preset", "balanced"))
    assert backend.sent("SetFanPreset") == [("balanced", {"allow_unverified": False})]
    window.fans._mode_row.set_selected(mode_index("auto"))
    assert backend.sent("SetFanAuto") == [None]
    window.fans._mode_row.set_selected(mode_index("boost"))
    assert backend.sent("SetFanBoost") == [None]


def test_fans_state_selects_matching_preset(win: tuple[MainWindow, FakeBackend]) -> None:
    window, backend = win
    backend.cooling.update(
        mode="curve", curve=[list(p) for p in system_pages.cooling.PRESETS["quiet"]]
    )
    window.refresh_system()
    assert system_pages.FAN_MODES[window.fans._mode_row.get_selected()][1] == "quiet"
    backend.cooling.update(curve=[[40, 30], [70, 80]])
    window.refresh_system()
    assert system_pages.FAN_MODES[window.fans._mode_row.get_selected()][0] == "custom"
    backend.calls.clear()
    window.fans._mode_row.set_selected(0)
    window.fans._mode_row.set_selected(len(system_pages.FAN_MODES) - 1)  # back to custom
    assert backend.sent("SetFanCurve")[-1] == ([(40, 30), (70, 80)], {"allow_unverified": False})


def test_fans_forced_full_and_error(win: tuple[MainWindow, FakeBackend]) -> None:
    window, backend = win
    backend.cooling.update(
        mode="fixed", target_percent=100, forced_full=True, last_error="pwm2: refused"
    )
    window.refresh_system()
    assert "full speed temperature" in window.fans._target_label.get_label()
    assert window.fans._error_row.get_visible()
    assert window.fans._error_row.get_subtitle() == "pwm2: refused"


def test_full_speed_temperature_is_debounced(win: tuple[MainWindow, FakeBackend]) -> None:
    window, backend = win
    for value in (80, 81, 82):
        window.fans._full_row.set_value(value)
    pump()
    assert backend.sent("SetFullSpeedTemperature") == [(82,)]


# --- battery page --------------------------------------------------------------------------
def test_battery_limit_switch_and_value(win: tuple[MainWindow, FakeBackend]) -> None:
    window, backend = win
    battery = window.battery
    assert battery._charge_label.get_label() == "76 %"
    assert not battery._limit_row.get_sensitive()
    battery._limit_switch.set_active(True)
    assert backend.sent("SetChargeLimit") == [(80,)]
    assert backend.interfaces["SetChargeLimit"] == dbus_api.BATTERY_INTERFACE
    battery._limit_row.set_value(70)
    pump()
    assert backend.sent("SetChargeLimit")[-1] == (70,)
    battery._limit_switch.set_active(False)
    assert backend.sent("SetChargeLimit")[-1] == (0,)


def test_battery_limit_not_offered(win: tuple[MainWindow, FakeBackend]) -> None:
    window, backend = win
    backend.battery.update(limit_available=False, last_error="no battery charge limit")
    window.refresh_system()
    assert not window.battery._limit_group.get_sensitive()
    assert window.battery._error_row.get_visible()


def test_performance_group(win: tuple[MainWindow, FakeBackend]) -> None:
    window, backend = win
    fans = window.fans
    assert fans._performance.get_visible()
    assert fans._perf_row.get_selected() == 0  # office
    assert window.overview.fans_row.get_subtitle() == "Automatic (firmware), office mode"
    fans._perf_row.set_selected(1)
    assert backend.sent("SetPerformanceMode") == [("gaming",)]
    fans._super_row.set_active(True)
    assert backend.sent("SetSuperKeyLock") == [(True,)]


def test_performance_group_hidden_without_support(win: tuple[MainWindow, FakeBackend]) -> None:
    window, backend = win
    backend.cooling.update(
        performance_modes=[], performance_mode="", super_key_lock_available=False
    )
    window.refresh_system()
    assert not window.fans._performance.get_visible()
