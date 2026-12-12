"""Keyboard page: zone colours, backlight, firmware and software effects, profiles."""

from __future__ import annotations

from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

from .. import protocol  # noqa: E402
from ..dbus_client import Client  # noqa: E402
from .common import Host, Page, add_css_provider, load_css  # noqa: E402

EFFECT_LABELS = ["Static colours", *[n.capitalize() for n in protocol.FIRMWARE_EFFECTS]]
EFFECT_NAMES = ["static", *protocol.FIRMWARE_EFFECTS]
SOFTWARE_NAMES = ["cpu-temp", "battery", "fade"]
SOFTWARE_LABELS = ["CPU temperature", "Battery level", "Slow fade"]


def rgba_to_hex(rgba: Gdk.RGBA) -> str:
    return "{:02x}{:02x}{:02x}".format(
        *(max(0, min(255, round(c * 255))) for c in (rgba.red, rgba.green, rgba.blue))
    )


def hex_to_rgba(text: str) -> Gdk.RGBA:
    rgba = Gdk.RGBA()
    rgba.parse("#" + text)
    return rgba


class KeyboardPage(Page):
    def __init__(self, host: Host) -> None:
        super().__init__(host)
        self._zone = 1
        self._zones = ["ffffff"] * protocol.ZONE_COUNT
        self._profile_rows: list[Gtk.Widget] = []
        self._zone_css = Gtk.CssProvider()
        add_css_provider(self._zone_css)
        self.box.append(self._build_keyboard())
        self.box.append(self._build_zone_group())
        self.box.append(self._build_light_group())
        self.box.append(self._build_effect_group())
        self.box.append(self._build_software_group())
        self._profiles_group = Adw.PreferencesGroup(title="Profiles")
        self.box.append(self._profiles_group)
        self._build_profile_entry()
        # Select zone 1 only now: its handler needs the colour button built above.
        self._zone_buttons[0].set_active(True)

    def _build_keyboard(self) -> Gtk.Widget:
        row = Gtk.Box(spacing=8, homogeneous=True)
        row.add_css_class("kbd-outline")
        row.set_tooltip_text("Click a band to select that zone")
        self._zone_buttons: list[Gtk.ToggleButton] = []
        first: Gtk.ToggleButton | None = None
        for i in range(protocol.ZONE_COUNT):
            button = Gtk.ToggleButton(hexpand=True)
            button.add_css_class("kbd-zone")
            button.add_css_class(f"zone-{i + 1}")
            button.update_property([Gtk.AccessibleProperty.LABEL], [f"Zone {i + 1}"])
            if first is None:
                first = button
            else:
                button.set_group(first)
            button.connect("toggled", self._on_zone_toggled, i + 1)
            self._zone_buttons.append(button)
            row.append(button)
        return row

    def _build_zone_group(self) -> Gtk.Widget:
        self._zone_group = Adw.PreferencesGroup(title="Zone 1")
        self._color_button = Gtk.ColorDialogButton(
            dialog=Gtk.ColorDialog(), valign=Gtk.Align.CENTER
        )
        self._color_button.connect("notify::rgba", self._on_color_set)
        color_row = Adw.ActionRow(title="Colour", subtitle="Applies to the selected band")
        color_row.add_suffix(self._color_button)
        self._zone_group.add(color_row)
        flash = Gtk.Button(label="Flash", valign=Gtk.Align.CENTER)
        flash.connect("clicked", self._on_identify)
        identify_row = Adw.ActionRow(
            title="Flash this zone", subtitle="Blinks the zone to show which one it is"
        )
        identify_row.add_suffix(flash)
        self._zone_group.add(identify_row)
        return self._zone_group

    def _build_light_group(self) -> Gtk.Widget:
        group = Adw.PreferencesGroup(title="Backlight")
        self._power_row = Adw.SwitchRow(title="Backlight on")
        self._power_row.connect("notify::active", self._on_power)
        group.add(self._power_row)
        self._brightness = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, protocol.BRIGHTNESS_MIN, protocol.BRIGHTNESS_MAX, 1
        )
        self._brightness.set_hexpand(True)
        self._brightness.set_size_request(200, -1)
        self._brightness.connect("value-changed", self._on_brightness)
        row = Adw.ActionRow(title="Brightness")
        row.add_suffix(self._brightness)
        group.add(row)
        return group

    def _build_effect_group(self) -> Gtk.Widget:
        group = Adw.PreferencesGroup(
            title="Keyboard effect", description="Run by the keyboard itself"
        )
        self._effect_row = Adw.ComboRow(title="Effect", model=Gtk.StringList.new(EFFECT_LABELS))
        self._effect_row.connect("notify::selected", self._on_effect)
        group.add(self._effect_row)
        self._speed_row = Adw.SpinRow.new_with_range(protocol.SPEED_MIN, protocol.SPEED_MAX, 1)
        self._speed_row.set_title("Speed")
        self._speed_row.set_subtitle("0 slowest, 10 fastest")
        self._speed_row.set_value(5)
        self._speed_row.connect("notify::value", self._on_effect)
        group.add(self._speed_row)
        return group

    def _build_software_group(self) -> Gtk.Widget:
        group = Adw.PreferencesGroup(
            title="Software effect",
            description="Driven by the daemon, updates up to 10 times a second",
        )
        self._software_row = Adw.ComboRow(title="Effect", model=Gtk.StringList.new(SOFTWARE_LABELS))
        group.add(self._software_row)
        start = Gtk.Button(label="Start", valign=Gtk.Align.CENTER)
        start.add_css_class("suggested-action")
        start.connect("clicked", self._on_software_start)
        stop = Gtk.Button(label="Stop", valign=Gtk.Align.CENTER)
        stop.connect("clicked", lambda _b: self.host.call("StopSoftwareEffect", None))
        row = Adw.ActionRow(title="Run")
        self._software_status = row
        row.add_suffix(stop)
        row.add_suffix(start)
        group.add(row)
        return group

    def _build_profile_entry(self) -> None:
        self._name_row = Adw.EntryRow(title="Save current setup as")
        save = Gtk.Button(icon_name="document-save-symbolic", valign=Gtk.Align.CENTER)
        save.set_tooltip_text("Save profile")
        save.update_property([Gtk.AccessibleProperty.LABEL], ["Save profile"])
        save.connect("clicked", self._on_save_profile)
        self._name_row.add_suffix(save)
        self._name_row.connect("apply", self._on_save_profile)
        self._profiles_group.add(self._name_row)

    # --- state to widgets --------------------------------------------------
    def apply_state(self, state: dict[str, Any]) -> None:
        self._updating = True
        try:
            self._zones = list(state.get("zones", self._zones))
            self._power_row.set_active(bool(state.get("power", True)))
            self._brightness.set_value(state.get("brightness", 25))
            effect = state.get("effect") or {}
            name = effect.get("name", "static")
            self._effect_row.set_selected(EFFECT_NAMES.index(name) if name in EFFECT_NAMES else 0)
            if effect:
                self._speed_row.set_value(effect.get("speed", 5))
            running = state.get("software_effect", "")
            self._software_status.set_subtitle(f"Running: {running}" if running else "Stopped")
            if running in SOFTWARE_NAMES:
                self._software_row.set_selected(SOFTWARE_NAMES.index(running))
            self._paint_zones()
        finally:
            self._updating = False

    def _paint_zones(self) -> None:
        css = "".join(f".zone-{i + 1} {{ background: #{c}; }}\n" for i, c in enumerate(self._zones))
        load_css(self._zone_css, css.encode())
        self._color_button.set_rgba(hex_to_rgba(self._zones[self._zone - 1]))
        self._zone_group.set_title(f"Zone {self._zone}")

    def fill_profiles(self, names: list[str]) -> None:
        for row in self._profile_rows:
            self._profiles_group.remove(row)
        self._profile_rows = []
        for name in names:
            row = Adw.ActionRow(title=GLib.markup_escape_text(name))
            load = Gtk.Button(label="Load", valign=Gtk.Align.CENTER)
            load.connect(
                "clicked", lambda _b, n=name: self.host.call("LoadProfile", Client.p_str(n))
            )
            delete = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER)
            delete.add_css_class("destructive-action")
            delete.update_property([Gtk.AccessibleProperty.LABEL], [f"Delete profile {name}"])
            delete.connect(
                "clicked",
                lambda _b, n=name: self.host.call(
                    "DeleteProfile", Client.p_str(n), lambda _r: self.host.refresh()
                ),
            )
            row.add_suffix(load)
            row.add_suffix(delete)
            self._profiles_group.add(row)
            self._profile_rows.append(row)

    # --- widget handlers ---------------------------------------------------
    def _on_zone_toggled(self, button: Gtk.ToggleButton, zone: int) -> None:
        if button.get_active():
            self._zone = zone
            self._updating = True
            try:
                self._paint_zones()
            finally:
                self._updating = False

    def _on_color_set(self, button: Gtk.ColorDialogButton, _pspec: Any) -> None:
        if self._updating:
            return
        color = rgba_to_hex(button.get_rgba())
        zone = self._zone
        self._zones[zone - 1] = color
        self._updating = True
        try:
            self._paint_zones()
        finally:
            self._updating = False
        self.host.later(
            f"zone{zone}", lambda: self.host.call("SetZone", Client.p_zone(zone, color))
        )

    def _on_identify(self, _button: Gtk.Button) -> None:
        self.host.call("IdentifyZone", Client.p_uint(self._zone))

    def _on_power(self, row: Adw.SwitchRow, _pspec: Any) -> None:
        if not self._updating:
            self.host.call("SetPower", Client.p_bool(row.get_active()))

    def _on_brightness(self, scale: Gtk.Scale) -> None:
        if not self._updating:
            value = int(scale.get_value())
            self.host.later(
                "brightness", lambda: self.host.call("SetBrightness", Client.p_uint(value))
            )

    def _on_effect(self, *_args: Any) -> None:
        if self._updating:
            return
        name = EFFECT_NAMES[self._effect_row.get_selected()]
        options = {} if name == "static" else {"speed": int(self._speed_row.get_value())}
        self.host.later(
            "effect", lambda: self.host.call("SetEffect", Client.p_named(name, options))
        )

    def _on_software_start(self, _button: Gtk.Button) -> None:
        name = SOFTWARE_NAMES[self._software_row.get_selected()]
        self.host.call("StartSoftwareEffect", Client.p_named(name, {}))

    def _on_save_profile(self, *_args: Any) -> None:
        name = self._name_row.get_text().strip()
        if not name:
            return
        self.host.call(
            "SaveProfile",
            Client.p_str(name),
            lambda _r: self._profile_saved(name),
        )

    def _profile_saved(self, name: str) -> None:
        self._name_row.set_text("")
        self.host.toast(f"Saved profile {name}")
        self.host.refresh()
