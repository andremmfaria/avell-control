"""Main window: a sidebar of pages (Overview, Keyboard, Fans, Battery) beside the open page.

Uses only widgets available in libadwaita 1.5 (Ubuntu 24.04) and GTK 4.14. Below 600sp wide the
sidebar and the page collapse into one column with a back button.
"""

from __future__ import annotations

from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from .. import dbus_api  # noqa: E402
from ..dbus_client import ClientError  # noqa: E402
from .common import CSS, DEBOUNCE_MS, Backend, add_css_provider, load_css  # noqa: E402
from .keyboard_page import KeyboardPage  # noqa: E402
from .system_pages import BatteryPage, FansPage, OverviewPage  # noqa: E402

# (name, title, icon) of each page, in sidebar order.
PAGES = (
    ("overview", "Overview", "view-grid-symbolic"),
    ("keyboard", "Keyboard", "input-keyboard-symbolic"),
    ("fans", "Fans", "weather-windy-symbolic"),
    ("battery", "Battery", "battery-good-symbolic"),
)
POLL_SECONDS = 2
DAEMON_MISSING = "The avell-ctld daemon is not running"


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application, client: Backend) -> None:
        super().__init__(
            application=app, title="Avell Control", default_width=920, default_height=720
        )
        self._client = client
        self._present = True
        self._debounce: dict[str, int] = {}
        provider = Gtk.CssProvider()
        load_css(provider, CSS)
        add_css_provider(provider)
        self.overview = OverviewPage(self)
        self.keyboard = KeyboardPage(self)
        self.fans = FansPage(self)
        self.battery = BatteryPage(self)
        self._build()
        client.watch(self._on_presence, self.refresh, self.refresh_system)
        self.refresh()
        self.refresh_system()
        self._poll_id = GLib.timeout_add_seconds(POLL_SECONDS, self._poll)
        self.connect("close-request", self._on_close)

    # --- construction ----------------------------------------------------------------------
    def _build(self) -> None:
        self._stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self._sidebar = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self._sidebar.add_css_class("navigation-sidebar")
        for name, title, icon in PAGES:
            self._stack.add_titled(getattr(self, name), name, title)
            box = Gtk.Box(spacing=12, margin_top=6, margin_bottom=6, margin_start=6)
            box.append(Gtk.Image.new_from_icon_name(icon))
            box.append(Gtk.Label(label=title, xalign=0))
            row = Gtk.ListBoxRow(child=box, name=name)
            row.update_property([Gtk.AccessibleProperty.LABEL], [title])
            self._sidebar.append(row)
        self._sidebar.connect("row-selected", self._on_row_selected)

        self._window_title = Adw.WindowTitle(title="Avell Control", subtitle="")
        sidebar_view = Adw.ToolbarView()
        sidebar_view.add_top_bar(Adw.HeaderBar(title_widget=self._window_title))
        sidebar_view.set_content(
            Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=self._sidebar)
        )

        self._banner = Adw.Banner(title=DAEMON_MISSING, revealed=False)
        content_view = Adw.ToolbarView()
        content_view.add_top_bar(Adw.HeaderBar())
        content_view.add_top_bar(self._banner)
        content_view.set_content(self._stack)
        self._content = Adw.NavigationPage(title=PAGES[0][1], tag="content", child=content_view)

        self._split = Adw.NavigationSplitView(
            sidebar=Adw.NavigationPage(title="Avell Control", child=sidebar_view),
            content=self._content,
            min_sidebar_width=200,
            max_sidebar_width=260,
        )
        self._toasts = Adw.ToastOverlay(child=self._split)
        self.set_content(self._toasts)

        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 600sp"))
        narrow.add_setter(self._split, "collapsed", True)
        self.add_breakpoint(narrow)
        self._sidebar.select_row(self._sidebar.get_row_at_index(0))

    # --- navigation ------------------------------------------------------------------------
    @property
    def page_name(self) -> str:
        return self._stack.get_visible_child_name() or PAGES[0][0]

    def show_page(self, name: str) -> None:
        index = [page[0] for page in PAGES].index(name)
        row = self._sidebar.get_row_at_index(index)
        if self._sidebar.get_selected_row() is not row:
            self._sidebar.select_row(row)  # comes back through _on_row_selected
            return
        self._stack.set_visible_child_name(name)
        self._content.set_title(PAGES[index][1])
        self._split.set_show_content(True)

    def _on_row_selected(self, _box: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if row is not None:
            self.show_page(row.get_name())

    # --- daemon traffic --------------------------------------------------------------------
    def call(
        self,
        method: str,
        params: Any,
        then: Any = None,
        interface: str = dbus_api.INTERFACE,
        quiet: bool = False,
    ) -> None:
        def done(result: Any, error: ClientError | None) -> None:
            if error is not None:
                if error.kind == "DaemonNotRunning":
                    self._on_presence(False)
                if not quiet:
                    self.toast(f"{error.kind}: {error.message}")
            elif then is not None:
                then(result)

        self._client.call_async(method, params, done, interface)

    def toast(self, text: str) -> None:
        self._toasts.add_toast(Adw.Toast(title=text, timeout=4))

    def later(self, key: str, fn: Any) -> None:
        """Run fn after DEBOUNCE_MS of quiet, replacing an earlier call with the same key."""
        old = self._debounce.pop(key, 0)
        if old:
            GLib.source_remove(old)

        def fire() -> bool:
            self._debounce.pop(key, None)
            fn()
            return False

        self._debounce[key] = GLib.timeout_add(DEBOUNCE_MS, fire)

    def _on_presence(self, present: bool) -> None:
        self._present = present
        if not present:
            self._banner.set_title(DAEMON_MISSING)
        self._banner.set_revealed(not present)
        if present:
            self.refresh()
            self.refresh_system()

    def refresh(self) -> None:
        """Keyboard state and profiles."""
        self.call("GetState", None, lambda result: self._apply_keyboard(result[0]))
        self.call("ListProfiles", None, lambda result: self.keyboard.fill_profiles(result[0]))

    def refresh_system(self) -> None:
        """Fans, temperatures and battery. Quiet: it also runs every POLL_SECONDS."""
        self.call(
            "GetCoolingState",
            None,
            lambda result: self._apply_cooling(result[0]),
            dbus_api.COOLING_INTERFACE,
            quiet=True,
        )
        self.call(
            "GetBatteryState",
            None,
            lambda result: self._apply_battery(result[0]),
            dbus_api.BATTERY_INTERFACE,
            quiet=True,
        )

    def _poll(self) -> bool:
        if self._present and self.get_mapped():
            self.refresh_system()
        return True

    def _on_close(self, _window: Any) -> bool:
        if self._poll_id:
            GLib.source_remove(self._poll_id)
            self._poll_id = 0
        return False

    # --- state to pages --------------------------------------------------------------------
    def _apply_keyboard(self, state: dict[str, Any]) -> None:
        self._banner.set_revealed(False)
        if not state.get("device_connected", True):
            self._banner.set_title(
                "Keyboard not found: " + (state.get("last_error") or "unplugged?")
            )
            self._banner.set_revealed(True)
        self.keyboard.apply_state(state)
        self.overview.apply_keyboard(state)

    def _apply_cooling(self, state: dict[str, Any]) -> None:
        self._window_title.set_subtitle(state.get("model") or "")
        self.fans.apply_state(state)
        self.overview.apply_cooling(state)

    def _apply_battery(self, state: dict[str, Any]) -> None:
        self.battery.apply_state(state)
        self.overview.apply_battery(state)
