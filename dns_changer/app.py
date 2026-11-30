"""Kivy desktop UI for TondarTech DNS Changer."""

from __future__ import annotations

import threading
from typing import Dict, Optional

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, RoundedRectangle
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput

from dns_changer.backend import DNSBackend, NetworkStatus, measure_dns_latency
from dns_changer.presets import DNSPreset, PresetStore, validate_dns_pair


# Color palette (modern dark theme)
BG_COLOR = (0.09, 0.10, 0.13, 1)
CARD_COLOR = (0.14, 0.16, 0.21, 1)
CARD_SELECTED = (0.17, 0.24, 0.34, 1)
ACCENT_COLOR = (0.20, 0.56, 0.96, 1)
SUCCESS_COLOR = (0.18, 0.74, 0.45, 1)
WARN_COLOR = (0.95, 0.68, 0.22, 1)
DANGER_COLOR = (0.86, 0.28, 0.32, 1)
MUTED_BTN = (0.23, 0.26, 0.33, 1)
TEXT_PRIMARY = (0.95, 0.96, 0.98, 1)
TEXT_SECONDARY = (0.65, 0.70, 0.78, 1)


def _apply_card_bg(widget: BoxLayout, color: tuple[float, float, float, float], radius: float = 10) -> None:
    """Attach a rounded rectangle background that tracks widget size and position."""
    widget.canvas.before.clear()
    with widget.canvas.before:
        color_inst = Color(*color)
        rect = RoundedRectangle(pos=widget.pos, size=widget.size, radius=[dp(radius)])
    widget._bg_color_inst = color_inst  # type: ignore[attr-defined]
    widget._bg_rect = rect  # type: ignore[attr-defined]

    def _sync(*_args: object) -> None:
        rect.pos = widget.pos
        rect.size = widget.size

    widget.bind(pos=_sync, size=_sync)


class RoundedButton(Button):
    """Styled flat rounded button for Kivy."""

    def __init__(
        self,
        bg_color: tuple[float, float, float, float] = ACCENT_COLOR,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)
        self.background_normal = ""
        self.background_down = ""
        self.background_color = (0, 0, 0, 0)
        self.color = TEXT_PRIMARY
        self.bold = True
        self._base_color = bg_color
        self._draw_bg(bg_color)
        self.bind(pos=self._update_rect, size=self._update_rect, state=self._on_state)

    def _draw_bg(self, color: tuple[float, float, float, float]) -> None:
        self.canvas.before.clear()
        with self.canvas.before:
            self._color_inst = Color(*color)
            self._rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(8)])

    def _update_rect(self, *_args: object) -> None:
        self._rect.pos = self.pos
        self._rect.size = self.size

    def _on_state(self, _instance: object, value: str) -> None:
        if value == "down":
            self._color_inst.rgba = tuple(max(0.0, c - 0.08) for c in self._base_color[:3]) + (1.0,)
        else:
            self._color_inst.rgba = self._base_color


class PresetRow(BoxLayout):
    """Interactive row representing a single DNS preset."""

    def __init__(
        self,
        preset: DNSPreset,
        on_select: callable,
        on_delete: Optional[callable] = None,
    ) -> None:
        super().__init__(
            orientation="horizontal",
            size_hint_y=None,
            height=dp(68),
            padding=[dp(14), dp(8)],
            spacing=dp(10),
        )
        self.preset = preset
        self._selected = False
        _apply_card_bg(self, CARD_COLOR, radius=10)

        info_box = BoxLayout(orientation="vertical", spacing=dp(2))
        title_text = preset.name if preset.is_builtin else f"{preset.name}  [Custom]"
        self.title_label = Label(
            text=title_text,
            font_size="15sp",
            bold=True,
            color=TEXT_PRIMARY,
            halign="left",
            valign="bottom",
            size_hint_y=0.55,
        )
        self.title_label.bind(size=self._wrap_left)

        servers_str = " / ".join(preset.servers())
        subtitle = f"{servers_str}  •  {preset.description}" if preset.description else servers_str
        self.sub_label = Label(
            text=subtitle,
            font_size="12sp",
            color=TEXT_SECONDARY,
            halign="left",
            valign="top",
            size_hint_y=0.45,
        )
        self.sub_label.bind(size=self._wrap_left)

        info_box.add_widget(self.title_label)
        info_box.add_widget(self.sub_label)
        self.add_widget(info_box)

        self.latency_label = Label(
            text="-- ms",
            font_size="13sp",
            bold=True,
            color=TEXT_SECONDARY,
            size_hint_x=None,
            width=dp(76),
            halign="right",
            valign="middle",
        )
        self.latency_label.bind(size=self._wrap_right)
        self.add_widget(self.latency_label)

        select_btn = RoundedButton(
            text="Select",
            bg_color=MUTED_BTN,
            size_hint=(None, None),
            size=(dp(76), dp(36)),
            pos_hint={"center_y": 0.5},
            font_size="13sp",
        )
        select_btn.bind(on_release=lambda *_: on_select(preset))
        self.add_widget(select_btn)

        if not preset.is_builtin and on_delete is not None:
            del_btn = RoundedButton(
                text="Del",
                bg_color=DANGER_COLOR,
                size_hint=(None, None),
                size=(dp(52), dp(36)),
                pos_hint={"center_y": 0.5},
                font_size="12sp",
            )
            del_btn.bind(on_release=lambda *_: on_delete(preset))
            self.add_widget(del_btn)

    @staticmethod
    def _wrap_left(instance: Label, size: tuple[float, float]) -> None:
        instance.text_size = (size[0], None)

    @staticmethod
    def _wrap_right(instance: Label, size: tuple[float, float]) -> None:
        instance.text_size = size

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        self._bg_color_inst.rgba = CARD_SELECTED if selected else CARD_COLOR

    def set_latency(self, latency_ms: Optional[float]) -> None:
        if latency_ms is None:
            self.latency_label.text = "Timeout"
            self.latency_label.color = DANGER_COLOR
        else:
            self.latency_label.text = f"{latency_ms:.0f} ms"
            if latency_ms < 60:
                self.latency_label.color = SUCCESS_COLOR
            elif latency_ms < 140:
                self.latency_label.color = WARN_COLOR
            else:
                self.latency_label.color = DANGER_COLOR


class DNSChangerRoot(BoxLayout):
    """Main application layout."""

    def __init__(self, backend: DNSBackend, store: PresetStore) -> None:
        super().__init__(orientation="vertical", padding=dp(16), spacing=dp(12))
        self.backend = backend
        self.store = store
        self.selected_preset: Optional[DNSPreset] = None
        self._rows: Dict[str, PresetRow] = {}
        self._busy = False

        Window.clearcolor = BG_COLOR

        self._build_header()
        self._build_body()
        self._build_footer()

        self.refresh_presets()
        self.refresh_status()

    def _build_header(self) -> None:
        header = BoxLayout(
            orientation="horizontal",
            size_hint_y=None,
            height=dp(76),
            padding=[dp(16), dp(10)],
            spacing=dp(12),
        )
        _apply_card_bg(header, CARD_COLOR, radius=12)

        left = BoxLayout(orientation="vertical", spacing=dp(2))
        title = Label(
            text="TondarTech DNS Changer",
            font_size="20sp",
            bold=True,
            color=TEXT_PRIMARY,
            halign="left",
            valign="bottom",
        )
        title.bind(size=lambda inst, sz: setattr(inst, "text_size", (sz[0], None)))

        self.conn_label = Label(
            text="Detecting active network...",
            font_size="13sp",
            color=TEXT_SECONDARY,
            halign="left",
            valign="top",
        )
        self.conn_label.bind(size=lambda inst, sz: setattr(inst, "text_size", (sz[0], None)))
        left.add_widget(title)
        left.add_widget(self.conn_label)
        header.add_widget(left)

        right = BoxLayout(orientation="vertical", size_hint_x=0.45, spacing=dp(2))
        self.dns_badge = Label(
            text="DNS: --",
            font_size="14sp",
            bold=True,
            color=ACCENT_COLOR,
            halign="right",
            valign="bottom",
        )
        self.dns_badge.bind(size=lambda inst, sz: setattr(inst, "text_size", (sz[0], None)))

        self.mode_badge = Label(
            text="Mode: --",
            font_size="12sp",
            color=TEXT_SECONDARY,
            halign="right",
            valign="top",
        )
        self.mode_badge.bind(size=lambda inst, sz: setattr(inst, "text_size", (sz[0], None)))
        right.add_widget(self.dns_badge)
        right.add_widget(self.mode_badge)
        header.add_widget(right)

        refresh_btn = RoundedButton(
            text="Refresh",
            bg_color=MUTED_BTN,
            size_hint=(None, None),
            size=(dp(84), dp(38)),
            pos_hint={"center_y": 0.5},
            font_size="13sp",
        )
        refresh_btn.bind(on_release=lambda *_: self.refresh_status())
        header.add_widget(refresh_btn)

        self.add_widget(header)

    def _build_body(self) -> None:
        body = BoxLayout(orientation="horizontal", spacing=dp(14))

        # Left column: Preset list
        left_col = BoxLayout(orientation="vertical", spacing=dp(8), size_hint_x=0.62)
        list_header = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(36))
        list_title = Label(
            text="DNS Presets",
            font_size="16sp",
            bold=True,
            color=TEXT_PRIMARY,
            halign="left",
            valign="middle",
        )
        list_title.bind(size=lambda inst, sz: setattr(inst, "text_size", (sz[0], None)))
        list_header.add_widget(list_title)

        ping_btn = RoundedButton(
            text="Test Latency",
            bg_color=MUTED_BTN,
            size_hint=(None, None),
            size=(dp(116), dp(34)),
            font_size="13sp",
        )
        ping_btn.bind(on_release=lambda *_: self.test_all_latencies())
        list_header.add_widget(ping_btn)
        left_col.add_widget(list_header)

        scroll = ScrollView(do_scroll_x=False, bar_width=dp(6))
        self.preset_container = BoxLayout(
            orientation="vertical",
            spacing=dp(8),
            size_hint_y=None,
        )
        self.preset_container.bind(minimum_height=self.preset_container.setter("height"))
        scroll.add_widget(self.preset_container)
        left_col.add_widget(scroll)
        body.add_widget(left_col)

        # Right column: Custom DNS & Actions
        right_col = BoxLayout(
            orientation="vertical",
            spacing=dp(12),
            size_hint_x=0.38,
            padding=dp(16),
        )
        _apply_card_bg(right_col, CARD_COLOR, radius=12)

        custom_title = Label(
            text="Custom / Active DNS",
            font_size="16sp",
            bold=True,
            color=TEXT_PRIMARY,
            size_hint_y=None,
            height=dp(28),
            halign="left",
            valign="middle",
        )
        custom_title.bind(size=lambda inst, sz: setattr(inst, "text_size", (sz[0], None)))
        right_col.add_widget(custom_title)

        self.name_input = self._make_input("Preset Name (optional for quick apply)")
        self.primary_input = self._make_input("Primary DNS (e.g. 1.1.1.1)")
        self.secondary_input = self._make_input("Secondary DNS (optional)")

        right_col.add_widget(self._labeled_field("Name", self.name_input))
        right_col.add_widget(self._labeled_field("Primary DNS", self.primary_input))
        right_col.add_widget(self._labeled_field("Secondary DNS", self.secondary_input))

        btn_row = BoxLayout(orientation="horizontal", spacing=dp(8), size_hint_y=None, height=dp(42))
        save_btn = RoundedButton(text="Save Preset", bg_color=MUTED_BTN, font_size="13sp")
        save_btn.bind(on_release=lambda *_: self.save_custom_preset())
        apply_btn = RoundedButton(text="Apply DNS", bg_color=ACCENT_COLOR, font_size="14sp")
        apply_btn.bind(on_release=lambda *_: self.apply_current_inputs())
        btn_row.add_widget(save_btn)
        btn_row.add_widget(apply_btn)
        right_col.add_widget(btn_row)

        reset_btn = RoundedButton(
            text="Reset to Automatic (DHCP)",
            bg_color=DANGER_COLOR,
            size_hint_y=None,
            height=dp(42),
            font_size="13sp",
        )
        reset_btn.bind(on_release=lambda *_: self.reset_to_dhcp())
        right_col.add_widget(reset_btn)

        flush_btn = RoundedButton(
            text="Flush DNS Cache",
            bg_color=MUTED_BTN,
            size_hint_y=None,
            height=dp(38),
            font_size="13sp",
        )
        flush_btn.bind(on_release=lambda *_: self.flush_dns_cache())
        right_col.add_widget(flush_btn)

        right_col.add_widget(BoxLayout())  # spacer
        body.add_widget(right_col)

        self.add_widget(body)

    def _build_footer(self) -> None:
        footer = BoxLayout(
            orientation="horizontal",
            size_hint_y=None,
            height=dp(36),
            padding=[dp(12), dp(4)],
        )
        _apply_card_bg(footer, CARD_COLOR, radius=8)
        self.status_label = Label(
            text="Ready.",
            font_size="13sp",
            color=TEXT_SECONDARY,
            halign="left",
            valign="middle",
        )
        self.status_label.bind(size=lambda inst, sz: setattr(inst, "text_size", (sz[0], None)))
        footer.add_widget(self.status_label)
        self.add_widget(footer)

    @staticmethod
    def _make_input(hint: str) -> TextInput:
        return TextInput(
            hint_text=hint,
            multiline=False,
            size_hint_y=None,
            height=dp(38),
            padding=[dp(10), dp(9)],
            background_normal="",
            background_active="",
            background_color=(0.10, 0.12, 0.16, 1),
            foreground_color=TEXT_PRIMARY,
            hint_text_color=TEXT_SECONDARY,
            cursor_color=ACCENT_COLOR,
            font_size="14sp",
        )

    @staticmethod
    def _labeled_field(label_text: str, field: TextInput) -> BoxLayout:
        box = BoxLayout(orientation="vertical", spacing=dp(4), size_hint_y=None, height=dp(60))
        lbl = Label(
            text=label_text,
            font_size="12sp",
            color=TEXT_SECONDARY,
            size_hint_y=None,
            height=dp(18),
            halign="left",
            valign="middle",
        )
        lbl.bind(size=lambda inst, sz: setattr(inst, "text_size", (sz[0], None)))
        box.add_widget(lbl)
        box.add_widget(field)
        return box

    def set_status(self, message: str, color: tuple[float, float, float, float] = TEXT_SECONDARY) -> None:
        self.status_label.text = message
        self.status_label.color = color

    def refresh_presets(self) -> None:
        self.preset_container.clear_widgets()
        self._rows.clear()
        for preset in self.store.all_presets():
            row = PresetRow(
                preset=preset,
                on_select=self.select_preset,
                on_delete=self.delete_custom_preset,
            )
            self._rows[preset.name] = row
            self.preset_container.add_widget(row)

    def select_preset(self, preset: DNSPreset) -> None:
        self.selected_preset = preset
        for name, row in self._rows.items():
            row.set_selected(name == preset.name)
        self.name_input.text = "" if preset.is_builtin else preset.name
        self.primary_input.text = preset.primary
        self.secondary_input.text = preset.secondary
        self.set_status(f"Selected {preset.name} ({', '.join(preset.servers())}). Click 'Apply DNS' to activate.")

    def save_custom_preset(self) -> None:
        name = self.name_input.text.strip()
        primary = self.primary_input.text.strip()
        secondary = self.secondary_input.text.strip()
        try:
            preset = self.store.add_custom(name, primary, secondary)
        except ValueError as exc:
            self.set_status(str(exc), DANGER_COLOR)
            return
        self.refresh_presets()
        self.select_preset(preset)
        self.set_status(f"Saved custom preset '{preset.name}'.", SUCCESS_COLOR)

    def delete_custom_preset(self, preset: DNSPreset) -> None:
        if self.store.remove_custom(preset.name):
            self.refresh_presets()
            self.set_status(f"Removed custom preset '{preset.name}'.", WARN_COLOR)

    def _run_async(self, task: callable, on_done: callable) -> None:
        if self._busy:
            self.set_status("Another operation is already in progress...", WARN_COLOR)
            return
        self._busy = True

        def _worker() -> None:
            try:
                result = task()
            except Exception as exc:  # pragma: no cover - defensive UI guard
                Clock.schedule_once(lambda *_: self._finish_async(on_done, exc, is_error=True))
                return
            Clock.schedule_once(lambda *_: self._finish_async(on_done, result, is_error=False))

        threading.Thread(target=_worker, daemon=True).start()

    def _finish_async(self, on_done: callable, payload: object, is_error: bool) -> None:
        self._busy = False
        if is_error:
            self.set_status(f"Error: {payload}", DANGER_COLOR)
        else:
            on_done(payload)

    def refresh_status(self) -> None:
        self.set_status("Checking network status...")
        self._run_async(self.backend.get_status, self._apply_status_ui)

    def _apply_status_ui(self, status: NetworkStatus) -> None:
        dev_info = f" ({status.device})" if status.device else ""
        self.conn_label.text = f"Connection: {status.connection_name}{dev_info}  [{status.backend_name}]"
        dns_text = ", ".join(status.active_dns) if status.active_dns else "None"
        self.dns_badge.text = f"DNS: {dns_text}"
        self.mode_badge.text = "Mode: Custom DNS" if status.is_custom_dns else "Mode: Automatic (DHCP)"
        self.mode_badge.color = SUCCESS_COLOR if status.is_custom_dns else TEXT_SECONDARY
        self.set_status("Network status updated.")

    def apply_current_inputs(self) -> None:
        primary = self.primary_input.text.strip()
        secondary = self.secondary_input.text.strip()
        err = validate_dns_pair(primary, secondary)
        if err:
            self.set_status(err, DANGER_COLOR)
            return
        servers = [s for s in (primary, secondary) if s]
        self.set_status(f"Applying DNS ({', '.join(servers)})...", WARN_COLOR)
        self._run_async(
            lambda: self.backend.set_dns(servers),
            self._on_operation_complete,
        )

    def reset_to_dhcp(self) -> None:
        self.set_status("Resetting DNS to automatic (DHCP)...", WARN_COLOR)
        self._run_async(self.backend.reset_dns, self._on_operation_complete)

    def flush_dns_cache(self) -> None:
        self.set_status("Flushing DNS cache...", WARN_COLOR)
        self._run_async(self.backend.flush_cache, self._on_operation_complete)

    def _on_operation_complete(self, result: object) -> None:
        color = SUCCESS_COLOR if result.success else DANGER_COLOR
        self.set_status(result.message, color)
        if result.success:
            # Refresh displayed DNS status after successful change
            threading.Thread(
                target=lambda: Clock.schedule_once(
                    lambda *_, st=self.backend.get_status(): self._apply_status_ui(st)
                ),
                daemon=True,
            ).start()

    def test_all_latencies(self) -> None:
        self.set_status("Testing DNS server latencies...", WARN_COLOR)
        presets = self.store.all_presets()

        def _worker() -> None:
            for preset in presets:
                latency = measure_dns_latency(preset.primary)
                Clock.schedule_once(
                    lambda *_, name=preset.name, lat=latency: self._update_row_latency(name, lat)
                )
            Clock.schedule_once(lambda *_: self.set_status("Latency test complete.", SUCCESS_COLOR))

        threading.Thread(target=_worker, daemon=True).start()

    def _update_row_latency(self, name: str, latency: Optional[float]) -> None:
        row = self._rows.get(name)
        if row is not None:
            row.set_latency(latency)


class DNSChangerApp(App):
    """Kivy application entry class."""

    def __init__(
        self,
        backend: Optional[DNSBackend] = None,
        store: Optional[PresetStore] = None,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)
        self.title = "TondarTech DNS Changer"
        self.backend = backend or DNSBackend()
        self.store = store or PresetStore()

    def build(self) -> DNSChangerRoot:
        Window.size = (940, 640)
        Window.minimum_width = 760
        Window.minimum_height = 520
        return DNSChangerRoot(backend=self.backend, store=self.store)
