#!/usr/bin/env python3
"""Elgato Key Light Air controller — GTK4 / Libadwaita"""

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, GLib

import concurrent.futures
import socket
import threading
import requests

from zeroconf import ServiceBrowser, ServiceStateChange, Zeroconf

PORT = 9123
POLL_MS = 5_000
DEBOUNCE_MS = 150


# ── helpers ──────────────────────────────────────────────────────────────────

def mired_to_kelvin(m: int) -> int:
    return round(1_000_000 / m)

def kelvin_to_mired(k: int) -> int:
    return round(1_000_000 / k)

def local_subnet() -> str | None:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ".".join(ip.split(".")[:3])
    except Exception:
        return None


# ── model ─────────────────────────────────────────────────────────────────────

class ElgatoLight:
    def __init__(self, ip: str, name: str = ""):
        self.ip = ip
        self.name = name or f"Key Light ({ip})"
        self.on = False
        self.brightness = 50
        self.temperature_k = 4500
        self.online = False

    def fetch(self) -> bool:
        try:
            info = requests.get(
                f"http://{self.ip}:{PORT}/elgato/accessory-info", timeout=1.5
            ).json()
            self.name = info.get("displayName", self.name)
            state = requests.get(
                f"http://{self.ip}:{PORT}/elgato/lights", timeout=1.5
            ).json()
            if lights := state.get("lights", []):
                s = lights[0]
                self.on = bool(s.get("on", 0))
                self.brightness = int(s.get("brightness", 50))
                self.temperature_k = mired_to_kelvin(
                    s.get("temperature", kelvin_to_mired(4500))
                )
            self.online = True
            return True
        except Exception:
            self.online = False
            return False

    def push(self, *, on=None, brightness=None, temperature_k=None) -> bool:
        payload: dict = {}
        if on is not None:
            payload["on"] = 1 if on else 0
        if brightness is not None:
            payload["brightness"] = int(brightness)
        if temperature_k is not None:
            payload["temperature"] = kelvin_to_mired(int(temperature_k))
        try:
            requests.put(
                f"http://{self.ip}:{PORT}/elgato/lights",
                json={"lights": [payload]},
                timeout=2,
            )
            return True
        except Exception:
            return False


# ── light card widget ─────────────────────────────────────────────────────────

class LightCard(Gtk.Box):
    def __init__(self, light: ElgatoLight):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.light = light
        self._inhibit = False
        self._brightness_timer: int | None = None
        self._temp_timer: int | None = None

        self.group = Adw.PreferencesGroup()
        self.append(self.group)

        # Power
        self.power_row = Adw.SwitchRow(title="Power")
        self.power_row.set_active(light.on)
        self.power_row.connect("notify::active", self._on_power_changed)
        self.group.add(self.power_row)

        # Brightness
        (self.brightness_row,
         self.brightness_scale,
         self.brightness_label) = self._slider_row(
            "Brightness", 0, 100, 1, light.brightness, lambda v: f"{int(v)} %"
        )
        self.brightness_scale.connect("value-changed", self._on_brightness_changed)
        self.group.add(self.brightness_row)

        # Temperature
        (self.temp_row,
         self.temp_scale,
         self.temp_label) = self._slider_row(
            "Color Temp", 2900, 7000, 50, light.temperature_k, lambda v: f"{int(v)} K"
        )
        self.temp_scale.connect("value-changed", self._on_temp_changed)
        self.group.add(self.temp_row)

        self._refresh_header()

    # ── factory ──────────────────────────────────────────────────────────────

    @staticmethod
    def _slider_row(
        title: str, lo: float, hi: float, step: float, value: float, fmt
    ) -> tuple[Adw.ActionRow, Gtk.Scale, Gtk.Label]:
        row = Adw.ActionRow(title=title)
        row.set_activatable(False)

        suffix = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=8,
            hexpand=True,
            valign=Gtk.Align.CENTER,
        )
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, step)
        scale.set_hexpand(True)
        scale.set_draw_value(False)
        scale.set_value(value)
        scale.set_size_request(220, -1)

        label = Gtk.Label(label=fmt(value))
        label.set_width_chars(7)
        label.add_css_class("dim-label")

        suffix.append(scale)
        suffix.append(label)
        row.add_suffix(suffix)
        return row, scale, label

    # ── state refresh ─────────────────────────────────────────────────────────

    def _refresh_header(self):
        status = "Online" if self.light.online else "Offline"
        self.group.set_title(self.light.name)
        self.group.set_description(f"{self.light.ip}  ·  {status}")

    def update_from_light(self):
        """Sync UI to model — must be called from the main thread."""
        self._inhibit = True
        self._refresh_header()
        sensitive = self.light.online
        self.power_row.set_sensitive(sensitive)
        self.brightness_row.set_sensitive(sensitive)
        self.temp_row.set_sensitive(sensitive)
        if self.light.online:
            self.power_row.set_active(self.light.on)
            self.brightness_scale.set_value(self.light.brightness)
            self.brightness_label.set_text(f"{self.light.brightness} %")
            self.temp_scale.set_value(self.light.temperature_k)
            self.temp_label.set_text(f"{self.light.temperature_k} K")
        self._inhibit = False

    # ── user interactions ─────────────────────────────────────────────────────

    def _on_power_changed(self, row, _param):
        if self._inhibit:
            return
        val = row.get_active()
        self.light.on = val
        threading.Thread(
            target=self.light.push, kwargs={"on": val}, daemon=True
        ).start()

    def _on_brightness_changed(self, scale):
        if self._inhibit:
            return
        val = int(scale.get_value())
        self.light.brightness = val
        self.brightness_label.set_text(f"{val} %")
        if self._brightness_timer:
            GLib.source_remove(self._brightness_timer)
        self._brightness_timer = GLib.timeout_add(
            DEBOUNCE_MS, self._send_brightness, val
        )

    def _send_brightness(self, val: int) -> bool:
        self._brightness_timer = None
        threading.Thread(
            target=self.light.push, kwargs={"brightness": val}, daemon=True
        ).start()
        return GLib.SOURCE_REMOVE

    def _on_temp_changed(self, scale):
        if self._inhibit:
            return
        val = int(scale.get_value())
        self.light.temperature_k = val
        self.temp_label.set_text(f"{val} K")
        if self._temp_timer:
            GLib.source_remove(self._temp_timer)
        self._temp_timer = GLib.timeout_add(
            DEBOUNCE_MS, self._send_temp, val
        )

    def _send_temp(self, val: int) -> bool:
        self._temp_timer = None
        threading.Thread(
            target=self.light.push, kwargs={"temperature_k": val}, daemon=True
        ).start()
        return GLib.SOURCE_REMOVE


# ── main window ───────────────────────────────────────────────────────────────

class KeyLightWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application):
        super().__init__(application=app, title="Key Light Control")
        self.set_default_size(500, 600)

        self._lights: dict[str, ElgatoLight] = {}
        self._cards:  dict[str, LightCard]   = {}
        self._scanning = False
        self._zeroconf: Zeroconf | None = None

        # ── layout ───────────────────────────────────────────────────────────
        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header = Adw.HeaderBar()
        self._scan_btn = Gtk.Button(
            icon_name="view-refresh-symbolic",
            tooltip_text="Scan for devices",
        )
        self._scan_btn.connect("clicked", lambda _: self._start_scan())
        header.pack_end(self._scan_btn)
        toolbar_view.add_top_bar(header)

        self._spinner_btn = Gtk.Spinner()
        header.pack_end(self._spinner_btn)

        # Stack
        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        toolbar_view.set_content(self._stack)

        # Status page
        self._status_page = Adw.StatusPage(
            title="Scanning…",
            description="Looking for Key Light Air devices on your network.",
            icon_name="content-loading-symbolic",
        )
        retry_btn = Gtk.Button(
            label="Scan Again",
            halign=Gtk.Align.CENTER,
            css_classes=["suggested-action", "pill"],
        )
        retry_btn.connect("clicked", lambda _: self._start_scan())
        self._status_page.set_child(retry_btn)
        self._stack.add_named(self._status_page, "status")

        # Lights view
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._lights_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=24,
            margin_top=24,
            margin_bottom=24,
            margin_start=24,
            margin_end=24,
        )
        clamp = Adw.Clamp(maximum_size=560)
        clamp.set_child(self._lights_box)
        scroll.set_child(clamp)
        self._stack.add_named(scroll, "lights")

        # Kick off initial scan
        self._start_scan()
        GLib.timeout_add(POLL_MS, self._poll)

    # ── discovery ─────────────────────────────────────────────────────────────

    def _start_scan(self):
        if self._scanning:
            return
        self._scanning = True
        self._scan_btn.set_sensitive(False)
        self._spinner_btn.start()
        if not self._cards:
            self._status_page.set_title("Scanning…")
            self._status_page.set_icon_name("content-loading-symbolic")
            self._stack.set_visible_child_name("status")

        threading.Thread(target=self._subnet_scan, daemon=True).start()
        self._start_mdns()

    def _start_mdns(self):
        if self._zeroconf:
            try:
                self._zeroconf.close()
            except Exception:
                pass

        def on_change(zeroconf, service_type, name, state_change):
            if state_change is not ServiceStateChange.Added:
                return
            info = zeroconf.get_service_info(service_type, name)
            if info and info.parsed_addresses():
                ip = info.parsed_addresses()[0]
                GLib.idle_add(self._add_light, ip, "")

        self._zeroconf = Zeroconf()
        ServiceBrowser(self._zeroconf, "_elgato._tcp.local.", handlers=[on_change])
        ServiceBrowser(self._zeroconf, "_elg._tcp.local.",    handlers=[on_change])

    def _subnet_scan(self):
        subnet = local_subnet()
        if not subnet:
            GLib.idle_add(self._finish_scan)
            return

        def probe(i: int):
            ip = f"{subnet}.{i}"
            try:
                r = requests.get(
                    f"http://{ip}:{PORT}/elgato/accessory-info", timeout=0.8
                )
                return ip, r.json().get("displayName", "")
            except Exception:
                return None

        with concurrent.futures.ThreadPoolExecutor(max_workers=30) as pool:
            for future in concurrent.futures.as_completed(
                {pool.submit(probe, i): i for i in range(1, 255)}
            ):
                if result := future.result():
                    GLib.idle_add(self._add_light, *result)

        GLib.idle_add(self._finish_scan)

    def _add_light(self, ip: str, name: str):
        if ip in self._lights:
            return
        light = ElgatoLight(ip, name)
        self._lights[ip] = light
        threading.Thread(target=self._fetch_then_show, args=(light,), daemon=True).start()

    def _fetch_then_show(self, light: ElgatoLight):
        light.fetch()
        GLib.idle_add(self._show_light, light)

    def _show_light(self, light: ElgatoLight):
        if light.ip in self._cards:
            self._cards[light.ip].update_from_light()
            return
        card = LightCard(light)
        self._cards[light.ip] = card
        self._lights_box.append(card)
        self._stack.set_visible_child_name("lights")

    def _finish_scan(self):
        self._scanning = False
        self._scan_btn.set_sensitive(True)
        self._spinner_btn.stop()
        if not self._cards:
            self._status_page.set_title("No Lights Found")
            self._status_page.set_icon_name("network-wireless-symbolic")
            self._stack.set_visible_child_name("status")

    # ── polling ───────────────────────────────────────────────────────────────

    def _poll(self) -> bool:
        def fetch_and_update(light: ElgatoLight, card: LightCard):
            light.fetch()
            GLib.idle_add(card.update_from_light)

        for ip, light in list(self._lights.items()):
            if card := self._cards.get(ip):
                threading.Thread(
                    target=fetch_and_update, args=(light, card), daemon=True
                ).start()
        return GLib.SOURCE_CONTINUE


# ── application ───────────────────────────────────────────────────────────────

class KeyLightApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id="io.github.keylight-control")

    def do_activate(self):
        win = self.get_active_window() or KeyLightWindow(self)
        win.present()


if __name__ == "__main__":
    import sys
    KeyLightApp().run(sys.argv)
