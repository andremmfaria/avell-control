"""Shared GUI pieces: the backend protocols, CSS, small helpers and the page base class.

Uses only widgets available in libadwaita 1.5 (Ubuntu 24.04) and GTK 4.14.
"""

from __future__ import annotations

from typing import Any, Protocol

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gtk  # noqa: E402

from .. import dbus_api  # noqa: E402

DEBOUNCE_MS = 150

# Temperature colours follow the app icon's gauge (cool, warm, hot) through the theme's own
# success, warning and error colours, so they keep their contrast in light and dark styles.
CSS = b"""
.kbd-outline { border: 3px solid alpha(currentColor, 0.5); border-radius: 18px; padding: 10px; }
.kbd-zone { min-height: 120px; border-radius: 10px; border: 3px solid transparent; }
.kbd-zone:checked { border-color: @accent_bg_color; }
.stat-tile { padding: 14px 18px; }
.stat-value { font-size: 2em; font-weight: 800; font-feature-settings: "tnum"; }
.temp-cool { color: @success_color; }
.temp-warm { color: @warning_color; }
.temp-hot { color: @error_color; }
"""

TEMP_CLASSES = ("temp-cool", "temp-warm", "temp-hot")
WARM_C = 65
HOT_C = 85


class Backend(Protocol):
    """What the window needs from the D-Bus client (a fake in tests)."""

    def call_async(
        self, method: str, params: Any, callback: Any, interface: str = dbus_api.INTERFACE
    ) -> None: ...
    def watch(self, on_presence: Any, on_changed: Any, on_cooling_changed: Any = None) -> None: ...


class Host(Protocol):
    """What a page needs from the window."""

    def call(
        self, method: str, params: Any, then: Any = None, interface: str = dbus_api.INTERFACE
    ) -> None: ...
    def toast(self, text: str) -> None: ...
    def later(self, key: str, fn: Any) -> None: ...
    def show_page(self, name: str) -> None: ...
    def refresh(self) -> None: ...
    def refresh_system(self) -> None: ...


def load_css(provider: Gtk.CssProvider, data: bytes) -> None:
    # load_from_string needs GTK 4.12; Ubuntu 24.04 ships 4.14 but keep the older call as fallback.
    if hasattr(provider, "load_from_string"):
        provider.load_from_string(data.decode())
    else:
        provider.load_from_data(data)


def add_css_provider(provider: Gtk.CssProvider) -> None:
    display = Gdk.Display.get_default()
    if display is not None:
        Gtk.StyleContext.add_provider_for_display(
            display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )


def temp_class(celsius: float) -> str:
    if celsius >= HOT_C:
        return "temp-hot"
    if celsius >= WARM_C:
        return "temp-warm"
    return "temp-cool"


def set_temp_class(widget: Gtk.Widget, celsius: float | None) -> None:
    for name in TEMP_CLASSES:
        widget.remove_css_class(name)
    if celsius is not None:
        widget.add_css_class(temp_class(celsius))


def known(value: int | None, suffix: str = "") -> str:
    return "unknown" if value is None or value < 0 else f"{value}{suffix}"


def suffix_label(text: str = "") -> Gtk.Label:
    label = Gtk.Label(label=text, valign=Gtk.Align.CENTER)
    label.add_css_class("dim-label")
    label.add_css_class("numeric")
    return label


class Page(Gtk.ScrolledWindow):
    """A scrolling, width-clamped column of preference groups."""

    def __init__(self, host: Host) -> None:
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        self.host = host
        self._updating = False
        self.box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=18,
            margin_top=18,
            margin_bottom=18,
            margin_start=12,
            margin_end=12,
        )
        self.set_child(Adw.Clamp(maximum_size=640, child=self.box))
