"""Overview, Fans and Battery pages. They read GetCoolingState and GetBatteryState snapshots."""

from __future__ import annotations

from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from .. import cooling, dbus_api  # noqa: E402
from ..cooling import PERFORMANCE_MODES  # noqa: E402
from ..dbus_client import Client  # noqa: E402
from .common import Host, Page, known, set_temp_class, suffix_label  # noqa: E402

SENSOR_LABELS = {"cpu": "CPU", "fan1_temp": "Fan 1 sensor", "fan2_temp": "Fan 2 sensor"}
NO_DRIVER = (
    "The qc71_laptop kernel module is not loaded. Install avell-control-dkms; with Secure Boot "
    "on, also run sudo avell-control-enroll-key once and reboot."
)
NO_FAN_CONTROL = "The driver reports fan speeds but does not offer fan control on this machine."
UNVERIFIED = (
    "Manual fan control has not been verified on this laptop model yet. If you allow it, watch "
    "the temperatures the first time. The fans go back to firmware control on any error."
)

# (kind, preset name, label) for each entry of the fan mode list.
FAN_MODES: list[tuple[str, str, str]] = [
    ("auto", "", "Automatic (firmware)"),
    ("boost", "", "Full speed (fan boost)"),
    ("fixed", "", "Fixed speed"),
    *[("preset", name, f"{name.capitalize()} curve") for name in cooling.PRESETS],
    ("custom", "", "Custom curve"),
]


def sensor_label(name: str) -> str:
    return SENSOR_LABELS.get(name, name.replace("_", " ").capitalize())


def fan_mode_index(state: dict[str, Any]) -> int:
    mode = state.get("mode", "auto")
    kinds = [kind for kind, _name, _label in FAN_MODES]
    if mode in ("fixed", "boost"):
        return kinds.index(mode)
    if mode == "curve":
        curve = [tuple(point) for point in state.get("curve", [])]
        for index, (kind, name, _label) in enumerate(FAN_MODES):
            if kind == "preset" and list(cooling.PRESETS[name]) == curve:
                return index
        return kinds.index("custom")
    return kinds.index("auto")


def fan_mode_text(state: dict[str, Any]) -> str:
    index = fan_mode_index(state)
    kind, _name, label = FAN_MODES[index]
    text = f"Fixed at {state.get('fixed_percent')} %" if kind == "fixed" else label
    if state.get("performance_mode"):
        text += f", {state['performance_mode']} mode"
    return text


class StatTile(Gtk.Box):
    """A card with a caption, a large value and a line of detail."""

    def __init__(self, caption: str, icon: str) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.add_css_class("card")
        self.add_css_class("stat-tile")
        head = Gtk.Box(spacing=6)
        head.append(Gtk.Image.new_from_icon_name(icon))
        title = Gtk.Label(label=caption, xalign=0)
        title.add_css_class("caption-heading")
        head.append(title)
        self.append(head)
        self.value = Gtk.Label(label="?", xalign=0)
        self.value.add_css_class("stat-value")
        self.append(self.value)
        self.detail = Gtk.Label(label="", xalign=0, wrap=True)
        self.detail.add_css_class("dim-label")
        self.detail.add_css_class("caption")
        self.append(self.detail)

    def show(self, value: str, detail: str, celsius: float | None = None) -> None:
        self.value.set_label(value)
        self.detail.set_label(detail)
        set_temp_class(self.value, celsius)


class OverviewPage(Page):
    def __init__(self, host: Host) -> None:
        super().__init__(host)
        tiles = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE,
            homogeneous=True,
            min_children_per_line=2,
            max_children_per_line=4,
            column_spacing=12,
            row_spacing=12,
        )
        self.cpu_tile = StatTile("CPU", "computer-symbolic")
        self.fan_tiles = [
            StatTile(f"Fan {i + 1}", "weather-windy-symbolic") for i in range(cooling.FAN_COUNT)
        ]
        self.battery_tile = StatTile("Battery", "battery-good-symbolic")
        for tile in (self.cpu_tile, *self.fan_tiles, self.battery_tile):
            tiles.append(tile)
        self.box.append(tiles)

        group = Adw.PreferencesGroup(title="Settings")
        self.keyboard_row = self._nav_row(group, "Keyboard", "keyboard", "input-keyboard-symbolic")
        self.fans_row = self._nav_row(group, "Fans", "fans", "weather-windy-symbolic")
        self.battery_row = self._nav_row(group, "Battery", "battery", "battery-good-symbolic")
        self.box.append(group)

    def _nav_row(self, group: Adw.PreferencesGroup, title: str, page: str, icon: str) -> Any:
        row = Adw.ActionRow(title=title, activatable=True)
        row.add_prefix(Gtk.Image.new_from_icon_name(icon))
        row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        row.connect("activated", lambda _row: self.host.show_page(page))
        group.add(row)
        return row

    def apply_cooling(self, state: dict[str, Any]) -> None:
        temps: dict[str, float] = dict(state.get("temperatures", {}))
        cpu = temps.get("cpu")
        others = ", ".join(
            f"{sensor_label(k).lower()} {v:.0f} °C" for k, v in sorted(temps.items()) if k != "cpu"
        )
        if cpu is None:
            self.cpu_tile.show("?", "No CPU temperature")
        else:
            self.cpu_tile.show(f"{cpu:.0f} °C", others or "Package temperature", cpu)
        rpms = list(state.get("fan_rpm", []))
        percents = list(state.get("fan_percent", []))
        for index, tile in enumerate(self.fan_tiles):
            rpm = rpms[index] if index < len(rpms) else -1
            percent = percents[index] if index < len(percents) else -1
            if not state.get("driver"):
                tile.show("?", "Driver not loaded")
            else:
                duty = f"{percent} % duty" if percent >= 0 else "duty not reported"
                tile.show(known(rpm, " rpm"), duty)
        self.fans_row.set_subtitle(fan_mode_text(state) if state.get("driver") else "No driver")

    def apply_battery(self, state: dict[str, Any]) -> None:
        if not state.get("present"):
            self.battery_tile.show("?", "No battery found")
            self.battery_row.set_subtitle("No battery found")
            return
        limit = state.get("configured_limit", 0)
        status = state.get("status") or ""
        self.battery_tile.show(known(state.get("capacity", -1), " %"), status)
        self.battery_row.set_subtitle(f"Charge limit {limit} %" if limit else "No charge limit")

    def apply_keyboard(self, state: dict[str, Any]) -> None:
        if not state.get("device_connected", True):
            self.keyboard_row.set_subtitle("Keyboard not found")
            return
        if not state.get("power", True):
            self.keyboard_row.set_subtitle("Backlight off")
            return
        effect = (state.get("effect") or {}).get("name") or "static colours"
        running = state.get("software_effect") or ""
        shown = running.replace("-", " ") if running else effect
        self.keyboard_row.set_subtitle(f"Brightness {state.get('brightness')}, {shown}")


class FansPage(Page):
    def __init__(self, host: Host) -> None:
        super().__init__(host)
        self._custom_curve: list[tuple[int, int]] = []

        self._status = Adw.PreferencesGroup(title="Fans")
        self._driver_row = Adw.ActionRow(title="Driver")
        self._status.add(self._driver_row)
        self._fan_rows = []
        for index in range(cooling.FAN_COUNT):
            row = Adw.ActionRow(title=f"Fan {index + 1}")
            label = suffix_label()
            row.add_suffix(label)
            self._fan_rows.append((row, label))
            self._status.add(row)
        self.box.append(self._status)

        self._performance = Adw.PreferencesGroup(
            title="Performance",
            description="Office keeps the CPU at lower power limits with a quieter fan table, "
            "gaming allows more power. The firmware sets the limits.",
        )
        self._perf_row = Adw.ComboRow(
            title="Mode", model=Gtk.StringList.new([m.capitalize() for m in PERFORMANCE_MODES])
        )
        self._perf_row.connect("notify::selected", self._on_performance)
        self._performance.add(self._perf_row)
        self._super_row = Adw.SwitchRow(
            title="Lock the Windows key", subtitle="So it does not open the overview in games"
        )
        self._super_row.connect("notify::active", self._on_super_key)
        self._performance.add(self._super_row)
        self.box.append(self._performance)

        self._temps = Adw.PreferencesGroup(title="Temperatures")
        self._temp_rows: dict[str, tuple[Adw.ActionRow, Gtk.Label]] = {}
        self.box.append(self._temps)

        self._control = Adw.PreferencesGroup(
            title="Control",
            description="The fans run at full speed at or above the full speed temperature, "
            "whatever the mode, and never below "
            f"{cooling.MIN_PERCENT} % in a manual mode.",
        )
        self._allow_row = Adw.SwitchRow(title="Allow manual fan control", subtitle=UNVERIFIED)
        self._control.add(self._allow_row)
        self._mode_row = Adw.ComboRow(
            title="Mode", model=Gtk.StringList.new([label for _k, _n, label in FAN_MODES])
        )
        self._mode_row.connect("notify::selected", self._on_mode)
        self._control.add(self._mode_row)
        self._fixed_row = Adw.SpinRow.new_with_range(cooling.MIN_PERCENT, cooling.MAX_PERCENT, 5)
        self._fixed_row.set_title("Speed")
        self._fixed_row.set_subtitle("Percent, for both fans")
        self._fixed_row.set_value(cooling.DEFAULT_FIXED_PERCENT)
        self._fixed_row.connect("notify::value", self._on_fixed)
        self._control.add(self._fixed_row)
        self._full_row = Adw.SpinRow.new_with_range(
            cooling.FULL_SPEED_TEMP_MIN, cooling.FULL_SPEED_TEMP_MAX, 1
        )
        self._full_row.set_title("Full speed at")
        self._full_row.set_subtitle("°C, on the hottest sensor")
        self._full_row.connect("notify::value", self._on_full_speed)
        self._control.add(self._full_row)
        self._target_row = Adw.ActionRow(title="Target")
        self._target_label = suffix_label()
        self._target_row.add_suffix(self._target_label)
        self._control.add(self._target_row)
        self._error_row = Adw.ActionRow(title="Last problem", visible=False)
        self._error_row.add_prefix(Gtk.Image.new_from_icon_name("dialog-warning-symbolic"))
        self._control.add(self._error_row)
        self.box.append(self._control)

    # --- state to widgets ------------------------------------------------------------------
    def apply_state(self, state: dict[str, Any]) -> None:
        self._updating = True
        try:
            self._apply_status(state)
            self._apply_performance(state)
            self._apply_temperatures(dict(state.get("temperatures", {})))
            self._apply_control(state)
        finally:
            self._updating = False

    def _apply_status(self, state: dict[str, Any]) -> None:
        driver = state.get("driver") or ""
        model = state.get("model") or "unknown model"
        self._driver_row.set_subtitle(f"{driver} on {model}" if driver else NO_DRIVER)
        rpms = list(state.get("fan_rpm", []))
        percents = list(state.get("fan_percent", []))
        for index, (row, label) in enumerate(self._fan_rows):
            rpm = rpms[index] if index < len(rpms) else -1
            percent = percents[index] if index < len(percents) else -1
            duty = f", {percent} %" if percent >= 0 else ""
            label.set_label(f"{known(rpm, ' rpm')}{duty}")
            row.set_sensitive(bool(driver))

    def _apply_performance(self, state: dict[str, Any]) -> None:
        modes = list(state.get("performance_modes", []))
        mode = state.get("performance_mode") or ""
        self._perf_row.set_visible(bool(modes))
        if mode in PERFORMANCE_MODES:
            self._perf_row.set_selected(PERFORMANCE_MODES.index(mode))
        locked = state.get("super_key_lock", -1)
        self._super_row.set_visible(bool(state.get("super_key_lock_available")))
        if locked in (0, 1):
            self._super_row.set_active(bool(locked))
        self._performance.set_visible(bool(modes) or bool(state.get("super_key_lock_available")))

    def _apply_temperatures(self, temps: dict[str, float]) -> None:
        for name, value in sorted(temps.items()):
            if name not in self._temp_rows:
                row = Adw.ActionRow(title=sensor_label(name))
                label = suffix_label()
                label.remove_css_class("dim-label")
                row.add_suffix(label)
                self._temps.add(row)
                self._temp_rows[name] = (row, label)
            _row, label = self._temp_rows[name]
            label.set_label(f"{value:.0f} °C")
            set_temp_class(label, value)
        for name, (row, _label) in self._temp_rows.items():
            row.set_visible(name in temps)

    def _apply_control(self, state: dict[str, Any]) -> None:
        available = bool(state.get("control_available"))
        self._control.set_sensitive(available)
        if not state.get("driver"):
            self._control.set_title("Control (not available)")
        elif not available:
            self._control.set_title("Control (not offered by the driver)")
            self._driver_row.set_subtitle(NO_FAN_CONTROL)
        else:
            self._control.set_title("Control")
        self._allow_row.set_visible(not state.get("verified"))
        self._allow_row.set_active(bool(state.get("allow_unverified")))
        index = fan_mode_index(state)
        self._mode_row.set_selected(index)
        if FAN_MODES[index][0] == "custom":
            self._custom_curve = [(int(t), int(p)) for t, p in state.get("curve", [])]
        self._fixed_row.set_value(state.get("fixed_percent", cooling.DEFAULT_FIXED_PERCENT))
        self._fixed_row.set_visible(FAN_MODES[index][0] == "fixed")
        self._full_row.set_value(state.get("full_speed_temp", cooling.DEFAULT_FULL_SPEED_TEMP))
        target = state.get("target_percent", -1)
        if target is None or target < 0:
            self._target_label.set_label("firmware decides")
        elif state.get("forced_full"):
            self._target_label.set_label(f"{target} % (full speed temperature reached)")
        else:
            self._target_label.set_label(f"{target} %")
        error = state.get("last_error") or ""
        self._error_row.set_subtitle(error)
        self._error_row.set_visible(bool(error))

    # --- widget handlers -------------------------------------------------------------------
    def _options(self) -> dict[str, Any]:
        return {"allow_unverified": self._allow_row.get_active()}

    def _send(self, method: str, params: Any) -> None:
        self.host.call(
            method, params, lambda _r: self.host.refresh_system(), dbus_api.COOLING_INTERFACE
        )

    def _on_mode(self, *_args: Any) -> None:
        if self._updating:
            return
        kind, name, _label = FAN_MODES[self._mode_row.get_selected()]
        self._fixed_row.set_visible(kind == "fixed")
        if kind == "auto":
            self._send("SetFanAuto", None)
        elif kind == "boost":
            self._send("SetFanBoost", None)
        elif kind == "fixed":
            self._send(
                "SetFanFixed", Client.p_percent(int(self._fixed_row.get_value()), self._options())
            )
        elif kind == "preset":
            self._send("SetFanPreset", Client.p_named(name, self._options()))
        elif self._custom_curve:
            self._send("SetFanCurve", Client.p_curve(self._custom_curve, self._options()))
        else:
            self.host.toast("Set a custom curve with: avell-ctl fan curve 45:25 60:40 70:60 80:85")
            self.host.refresh_system()

    def _on_performance(self, *_args: Any) -> None:
        if self._updating:
            return
        mode = PERFORMANCE_MODES[self._perf_row.get_selected()]
        self._send("SetPerformanceMode", Client.p_str(mode))

    def _on_super_key(self, *_args: Any) -> None:
        if self._updating:
            return
        self._send("SetSuperKeyLock", Client.p_bool(self._super_row.get_active()))

    def _on_fixed(self, *_args: Any) -> None:
        if self._updating:
            return
        value = int(self._fixed_row.get_value())
        options = self._options()
        self.host.later(
            "fan-fixed", lambda: self._send("SetFanFixed", Client.p_percent(value, options))
        )

    def _on_full_speed(self, *_args: Any) -> None:
        if self._updating:
            return
        value = int(self._full_row.get_value())
        self.host.later(
            "fan-full", lambda: self._send("SetFullSpeedTemperature", Client.p_uint(value))
        )


class BatteryPage(Page):
    def __init__(self, host: Host) -> None:
        super().__init__(host)
        group = Adw.PreferencesGroup(title="Battery")
        self._charge_row = Adw.ActionRow(title="Charge")
        self._level = Gtk.LevelBar(
            min_value=0, max_value=100, valign=Gtk.Align.CENTER, width_request=140
        )
        self._charge_label = suffix_label()
        self._charge_row.add_suffix(self._level)
        self._charge_row.add_suffix(self._charge_label)
        group.add(self._charge_row)
        self._status_row = Adw.ActionRow(title="Status")
        self._status_label = suffix_label()
        self._status_row.add_suffix(self._status_label)
        group.add(self._status_row)
        self.box.append(group)

        self._limit_group = Adw.PreferencesGroup(
            title="Charge limit",
            description="Keeping the battery below full slows its wear. 80 % is a common "
            "choice for a laptop that stays plugged in.",
        )
        self._limit_switch = Adw.SwitchRow(title="Limit charging")
        self._limit_switch.connect("notify::active", self._on_switch)
        self._limit_group.add(self._limit_switch)
        self._limit_row = Adw.SpinRow.new_with_range(
            cooling.CHARGE_LIMIT_MIN, cooling.CHARGE_LIMIT_MAX, 5
        )
        self._limit_row.set_title("Stop charging at")
        self._limit_row.set_subtitle("Percent")
        self._limit_row.set_value(80)
        self._limit_row.connect("notify::value", self._on_limit)
        self._limit_group.add(self._limit_row)
        self._effect_row = Adw.ActionRow(title="In effect")
        self._effect_label = suffix_label()
        self._effect_row.add_suffix(self._effect_label)
        self._limit_group.add(self._effect_row)
        self._error_row = Adw.ActionRow(title="Last problem", visible=False)
        self._error_row.add_prefix(Gtk.Image.new_from_icon_name("dialog-warning-symbolic"))
        self._limit_group.add(self._error_row)
        self.box.append(self._limit_group)

    def apply_state(self, state: dict[str, Any]) -> None:
        self._updating = True
        try:
            capacity = state.get("capacity", -1)
            self._charge_label.set_label(known(capacity, " %"))
            self._level.set_value(max(0, capacity))
            self._status_label.set_label(
                state.get("status") or ("unknown" if state.get("present") else "no battery")
            )
            available = bool(state.get("limit_available"))
            self._limit_group.set_sensitive(available)
            self._limit_group.set_title(
                "Charge limit" if available else "Charge limit (not offered by the driver)"
            )
            configured = state.get("configured_limit", 0)
            self._limit_switch.set_active(bool(configured))
            if configured:
                self._limit_row.set_value(configured)
            self._limit_row.set_sensitive(bool(configured))
            current = state.get("current_limit", 0)
            self._effect_label.set_label(f"{current} %" if current else "none")
            error = state.get("last_error") or ""
            self._error_row.set_subtitle(error)
            self._error_row.set_visible(bool(error))
        finally:
            self._updating = False

    def _send(self, percent: int) -> None:
        self.host.call(
            "SetChargeLimit",
            Client.p_uint(percent),
            lambda _r: self.host.refresh_system(),
            dbus_api.BATTERY_INTERFACE,
        )

    def _on_switch(self, *_args: Any) -> None:
        self._limit_row.set_sensitive(self._limit_switch.get_active())
        if self._updating:
            return
        self._send(int(self._limit_row.get_value()) if self._limit_switch.get_active() else 0)

    def _on_limit(self, *_args: Any) -> None:
        if self._updating or not self._limit_switch.get_active():
            return
        value = int(self._limit_row.get_value())
        self.host.later("charge-limit", lambda: self._send(value))
