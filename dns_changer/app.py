"""Kivy desktop UI for TondarTech DNS Changer."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable, Dict, List, Optional

from kivy.app import App
from kivy.clock import Clock
from kivy.core.text import LabelBase
from kivy.core.window import Window
from kivy.graphics import Color, Line, PopMatrix, PushMatrix, Rotate, RoundedRectangle
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.dropdown import DropDown
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput

from dns_changer import iconfonts
from dns_changer.backend import DNSBackend, NetworkConnection, NetworkStatus, measure_dns_latency
from dns_changer.presets import DNSPreset, PresetStore, validate_dns_pair


_ASSETS_DIR = Path(__file__).resolve().parent / "assets"
_FONTS_DIR = _ASSETS_DIR / "fonts"
_ICONS_DIR = _ASSETS_DIR / "icons"
iconfonts.register(
    "tabler",
    _FONTS_DIR / "tabler-icons.ttf",
    _FONTS_DIR / "tabler-icons.fontd",
)
_ESTEDAD_FONT = _FONTS_DIR / "Estedad-VariableFont_wght.ttf"
if _ESTEDAD_FONT.exists():
    # Override Kivy's default "Roboto" font so every widget uses Estedad.
    for _font_alias in ("Roboto", "Estedad"):
        LabelBase.register(
            name=_font_alias,
            fn_regular=str(_ESTEDAD_FONT),
            fn_bold=str(_ESTEDAD_FONT),
        )


# Color palette (modern dark theme)
BG_COLOR = (0.09, 0.10, 0.13, 1)
CARD_COLOR = (0.14, 0.16, 0.21, 1)
CARD_HOVER = (0.17, 0.20, 0.27, 1)
CARD_SELECTED = (0.17, 0.24, 0.34, 1)
BORDER_DEFAULT = (0.22, 0.25, 0.32, 0.5)
BORDER_HOVER = (0.42, 0.50, 0.65, 1)
BORDER_SELECTED = (0.20, 0.56, 0.96, 1)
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
        self.markup = True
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


class IconButton(Button):
    """Transparent icon-only button with optional rotation around its center."""

    def __init__(self, angle: float = 0.0, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self.markup = True
        self.halign = "center"
        self.valign = "middle"
        self.background_normal = ""
        self.background_down = ""
        self.background_color = (0, 0, 0, 0)
        with self.canvas.before:
            PushMatrix()
            self._rot = Rotate(angle=angle, origin=self.center)
        with self.canvas.after:
            PopMatrix()
        self.bind(pos=self._sync_origin, size=self._sync_origin)

    def _sync_origin(self, *_args: object) -> None:
        self._rot.origin = self.center
        self.text_size = self.size


class NetworkComboItem(BoxLayout):
    """Single row inside the network selector dropdown."""

    def __init__(
        self,
        connection: NetworkConnection,
        selected: bool,
        on_pick: Callable[[NetworkConnection], None],
    ) -> None:
        super().__init__(
            orientation="horizontal",
            size_hint_y=None,
            height=dp(38),
            padding=[dp(12), dp(4)],
            spacing=dp(8),
        )
        self.connection = connection
        self._selected = selected
        self._hovered = False
        self._on_pick = on_pick

        _apply_card_bg(self, CARD_SELECTED if selected else (0.12, 0.14, 0.19, 1), radius=6)
        Window.bind(mouse_pos=self._on_mouse_pos)

        dot_color = "2ebd73" if connection.is_active else "59637a"
        dot_label = Label(
            text=iconfonts.icon("ti-circle-filled", size=10, color=dot_color),
            markup=True,
            size_hint_x=None,
            width=dp(16),
            halign="center",
            valign="middle",
        )
        dot_label.bind(size=lambda inst, sz: setattr(inst, "text_size", sz))
        self.add_widget(dot_label)

        name_label = Label(
            text=connection.name,
            font_size="13sp",
            bold=connection.is_active,
            color=TEXT_PRIMARY if connection.is_active else TEXT_SECONDARY,
            halign="left",
            valign="middle",
            shorten=True,
            shorten_from="right",
        )
        name_label.bind(size=lambda inst, sz: setattr(inst, "text_size", (sz[0], None)))
        self.add_widget(name_label)

        if connection.is_active:
            active_tag = Label(
                text="Active",
                font_size="11sp",
                bold=True,
                color=SUCCESS_COLOR,
                size_hint_x=None,
                width=dp(48),
                halign="right",
                valign="middle",
            )
            active_tag.bind(size=lambda inst, sz: setattr(inst, "text_size", sz))
            self.add_widget(active_tag)

    def cleanup(self) -> None:
        Window.unbind(mouse_pos=self._on_mouse_pos)

    def _on_mouse_pos(self, _window: object, pos: tuple[float, float]) -> None:
        if not self.get_parent_window():
            return
        local_pos = self.to_widget(*pos)
        hovered = self.collide_point(*local_pos)
        if hovered != self._hovered:
            self._hovered = hovered
            if self._selected:
                self._bg_color_inst.rgba = CARD_SELECTED
            elif hovered:
                self._bg_color_inst.rgba = CARD_HOVER
            else:
                self._bg_color_inst.rgba = (0.12, 0.14, 0.19, 1)

    def on_touch_down(self, touch: object) -> bool:
        if self.collide_point(*touch.pos) and getattr(touch, "button", "left") == "left":
            self._on_pick(self.connection)
            return True
        return super().on_touch_down(touch)


class NetworkComboBox(BoxLayout):
    """Dark-themed combobox listing all device networks with an active indicator."""

    def __init__(self, on_select: Callable[[NetworkConnection], None]) -> None:
        super().__init__(
            orientation="horizontal",
            size_hint_y=None,
            height=dp(36),
            padding=[dp(10), dp(4)],
            spacing=dp(8),
        )
        self._on_select = on_select
        self._connections: List[NetworkConnection] = []
        self._items: List[NetworkComboItem] = []
        self.selected: Optional[NetworkConnection] = None
        self._hovered = False
        self._is_open = False

        _apply_card_bg(self, (0.10, 0.12, 0.16, 1), radius=8)
        with self.canvas.after:
            self._border_color = Color(*BORDER_DEFAULT)
            self._border_line = Line(
                rounded_rectangle=(self.x, self.y, self.width, self.height, dp(8)),
                width=1.0,
            )
        self.bind(pos=self._sync_border, size=self._sync_border)
        Window.bind(mouse_pos=self._on_mouse_pos)

        self._indicator_label = Label(
            text=iconfonts.icon("ti-network", size=14, color="a6b3c7"),
            markup=True,
            size_hint_x=None,
            width=dp(18),
            halign="center",
            valign="middle",
        )
        self._indicator_label.bind(size=lambda inst, sz: setattr(inst, "text_size", sz))
        self.add_widget(self._indicator_label)

        self._text_label = Label(
            text="Loading networks...",
            font_size="13sp",
            color=TEXT_SECONDARY,
            halign="left",
            valign="middle",
            shorten=True,
            shorten_from="right",
        )
        self._text_label.bind(size=lambda inst, sz: setattr(inst, "text_size", (sz[0], None)))
        self.add_widget(self._text_label)

        self._chevron_label = Label(
            text=iconfonts.icon("ti-chevron-down", size=15, color="a6b3c7"),
            markup=True,
            size_hint_x=None,
            width=dp(20),
            halign="center",
            valign="middle",
        )
        self._chevron_label.bind(size=lambda inst, sz: setattr(inst, "text_size", sz))
        self.add_widget(self._chevron_label)

        self._dropdown = DropDown(max_height=dp(260), auto_width=False)
        _apply_card_bg(self._dropdown.container, (0.12, 0.14, 0.19, 1), radius=8)
        self._dropdown.container.padding = [dp(4), dp(4)]
        self._dropdown.container.spacing = dp(2)
        self._dropdown.bind(on_dismiss=self._on_dropdown_dismiss)

    def _sync_border(self, *_args: object) -> None:
        self._border_line.rounded_rectangle = (
            self.x,
            self.y,
            self.width,
            self.height,
            dp(8),
        )

    def _refresh_border(self) -> None:
        if self._is_open:
            self._border_color.rgba = BORDER_SELECTED
            self._border_line.width = 1.4
        elif self._hovered:
            self._border_color.rgba = BORDER_HOVER
            self._border_line.width = 1.2
        else:
            self._border_color.rgba = BORDER_DEFAULT
            self._border_line.width = 1.0

    def _on_mouse_pos(self, _window: object, pos: tuple[float, float]) -> None:
        if not self.get_parent_window():
            return
        local_pos = self.to_widget(*pos)
        hovered = self.collide_point(*local_pos)
        if hovered != self._hovered:
            self._hovered = hovered
            self._refresh_border()

    def set_connections(self, connections: List[NetworkConnection]) -> None:
        self._connections = list(connections)
        if self.selected is not None:
            match = next((c for c in self._connections if c.name == self.selected.name), None)
            self.selected = match
        self._update_trigger_display()
        self._rebuild_dropdown_items()

    def select_connection(self, connection: Optional[NetworkConnection]) -> None:
        self.selected = connection
        self._update_trigger_display()
        self._rebuild_dropdown_items()

    def _update_trigger_display(self) -> None:
        if self.selected is None:
            self._indicator_label.text = iconfonts.icon("ti-network", size=14, color="a6b3c7")
            self._text_label.text = (
                "Select a network..." if self._connections else "No networks found"
            )
            self._text_label.color = TEXT_SECONDARY
            self._text_label.bold = False
        else:
            dot_color = "2ebd73" if self.selected.is_active else "59637a"
            self._indicator_label.text = iconfonts.icon("ti-circle-filled", size=10, color=dot_color)
            suffix = f" ({self.selected.device})" if self.selected.device else ""
            self._text_label.text = f"{self.selected.name}{suffix}"
            self._text_label.color = TEXT_PRIMARY
            self._text_label.bold = True

    def _rebuild_dropdown_items(self) -> None:
        for item in self._items:
            item.cleanup()
        self._items.clear()
        self._dropdown.clear_widgets()

        if not self._connections:
            empty_lbl = Label(
                text="No networks available",
                font_size="13sp",
                color=TEXT_SECONDARY,
                size_hint_y=None,
                height=dp(36),
            )
            self._dropdown.add_widget(empty_lbl)
            return

        for conn in self._connections:
            is_selected = self.selected is not None and self.selected.name == conn.name
            item = NetworkComboItem(
                connection=conn,
                selected=is_selected,
                on_pick=self._handle_pick,
            )
            self._items.append(item)
            self._dropdown.add_widget(item)

    def _handle_pick(self, conn: NetworkConnection) -> None:
        self.selected = conn
        self._update_trigger_display()
        self._rebuild_dropdown_items()
        self._dropdown.dismiss()
        self._on_select(conn)

    def _on_dropdown_dismiss(self, *_args: object) -> None:
        self._is_open = False
        self._chevron_label.text = iconfonts.icon("ti-chevron-down", size=15, color="a6b3c7")
        self._refresh_border()

    def on_touch_down(self, touch: object) -> bool:
        if self.collide_point(*touch.pos) and getattr(touch, "button", "left") == "left":
            if self._is_open:
                self._dropdown.dismiss()
            else:
                self._is_open = True
                self._chevron_label.text = iconfonts.icon("ti-chevron-up", size=15, color="338ff5")
                self._refresh_border()
                self._dropdown.width = max(self.width, dp(280))
                self._dropdown.open(self)
            return True
        return super().on_touch_down(touch)


class PresetRow(BoxLayout):
    """Interactive row representing a single DNS preset."""

    def __init__(
        self,
        preset: DNSPreset,
        on_select: callable,
        on_delete: Optional[callable] = None,
        on_pin: Optional[callable] = None,
        pinned: bool = False,
    ) -> None:
        super().__init__(
            orientation="horizontal",
            size_hint_y=None,
            height=dp(68),
            padding=[dp(14), dp(8)],
            spacing=dp(10),
        )
        self.preset = preset
        self._on_select = on_select
        self._selected = False
        self._hovered = False
        self._pin_btn: Optional[IconButton] = None
        self._del_btn: Optional[RoundedButton] = None

        _apply_card_bg(self, CARD_COLOR, radius=10)
        with self.canvas.after:
            self._border_color = Color(*BORDER_DEFAULT)
            self._border_line = Line(
                rounded_rectangle=(self.x, self.y, self.width, self.height, dp(10)),
                width=1.0,
            )
        self.bind(pos=self._sync_border, size=self._sync_border)
        Window.bind(mouse_pos=self._on_mouse_pos)

        info_box = BoxLayout(orientation="vertical", spacing=dp(2))
        title_text = (
            preset.name
            if preset.is_builtin
            else f"{preset.name}  {iconfonts.icon('ti-brush', size=18, color='f2ad38')}"
        )
        self.title_label = Label(
            text=title_text,
            markup=True,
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
            font_size="16sp",
            bold=True,
            color=TEXT_SECONDARY,
            size_hint_x=None,
            width=dp(90),
            halign="right",
            valign="middle",
        )
        self.latency_label.bind(size=self._wrap_right)
        self.add_widget(self.latency_label)

        if on_pin is not None:
            pin_icon = "ti-pin-filled" if pinned else "ti-pin"
            pin_size = 26 if pinned else 21
            pin_color = "f2ad38" if pinned else "a6b3c7"
            pin_angle = 45.0 if pinned else 0.0
            self._pin_btn = IconButton(
                text=iconfonts.icon(pin_icon, size=pin_size, color=pin_color),
                angle=pin_angle,
                size_hint=(None, None),
                size=(dp(44), dp(44)),
                pos_hint={"center_y": 0.5},
            )
            self._pin_btn.bind(on_release=lambda *_: on_pin(preset))
            self.add_widget(self._pin_btn)

        if not preset.is_builtin and on_delete is not None:
            self._del_btn = RoundedButton(
                text=iconfonts.icon("ti-trash", size=15),
                bg_color=DANGER_COLOR,
                size_hint=(None, None),
                size=(dp(44), dp(36)),
                pos_hint={"center_y": 0.5},
                font_size="12sp",
            )
            self._del_btn.bind(on_release=lambda *_: on_delete(preset))
            self.add_widget(self._del_btn)

    def cleanup(self) -> None:
        Window.unbind(mouse_pos=self._on_mouse_pos)

    def _sync_border(self, *_args: object) -> None:
        self._border_line.rounded_rectangle = (
            self.x,
            self.y,
            self.width,
            self.height,
            dp(10),
        )

    def _refresh_visual_state(self) -> None:
        if self._selected:
            self._bg_color_inst.rgba = CARD_SELECTED
            self._border_color.rgba = BORDER_SELECTED
            self._border_line.width = 1.6
        elif self._hovered:
            self._bg_color_inst.rgba = CARD_HOVER
            self._border_color.rgba = BORDER_HOVER
            self._border_line.width = 1.2
        else:
            self._bg_color_inst.rgba = CARD_COLOR
            self._border_color.rgba = BORDER_DEFAULT
            self._border_line.width = 1.0

    def _on_mouse_pos(self, _window: object, pos: tuple[float, float]) -> None:
        if not self.get_parent_window():
            return
        local_pos = self.to_widget(*pos)
        hovered = self.collide_point(*local_pos)
        if hovered != self._hovered:
            self._hovered = hovered
            self._refresh_visual_state()

    def on_touch_down(self, touch: object) -> bool:
        if self.collide_point(*touch.pos) and getattr(touch, "button", "left") == "left":
            if self._pin_btn is not None and self._pin_btn.collide_point(*touch.pos):
                return super().on_touch_down(touch)
            if self._del_btn is not None and self._del_btn.collide_point(*touch.pos):
                return super().on_touch_down(touch)
            self._on_select(self.preset)
            return True
        return super().on_touch_down(touch)

    @staticmethod
    def _wrap_left(instance: Label, size: tuple[float, float]) -> None:
        instance.text_size = (size[0], None)

    @staticmethod
    def _wrap_right(instance: Label, size: tuple[float, float]) -> None:
        instance.text_size = size

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        self._refresh_visual_state()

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
        self.selected_connection: Optional[NetworkConnection] = None
        self._rows: Dict[str, PresetRow] = {}
        self._latencies: Dict[str, Optional[float]] = {}
        self._sort_mode: str = "default"
        self._busy = False

        Window.clearcolor = BG_COLOR

        self._build_header()
        self._build_body()
        # Bottom status bar temporarily disabled; uncomment to restore:
        # self._build_footer()

        self.refresh_presets()
        self.refresh_networks()

    def _build_header(self) -> None:
        header = BoxLayout(
            orientation="horizontal",
            size_hint_y=None,
            height=dp(76),
            padding=[dp(16), dp(10)],
            spacing=dp(12),
        )
        _apply_card_bg(header, CARD_COLOR, radius=12)

        brand_box = BoxLayout(
            orientation="horizontal",
            size_hint_x=0.36,
            spacing=dp(10),
        )
        brand_icon = Image(
            source=str(_ICONS_DIR / "icon.png"),
            fit_mode="contain",
            size_hint=(None, 1),
            width=dp(48),
        )
        brand_title = Label(
            text=(
                "[size=20sp][b][color=f2f5fa]TondarTech[/color][/b][/size]\n"
                "[size=12sp][b][color=1cc8ff]DNS[/color] [color=a6b3c7]CHANGER[/color][/b][/size]"
            ),
            markup=True,
            line_height=1.0,
            color=TEXT_PRIMARY,
            halign="left",
            valign="middle",
        )
        brand_title.bind(size=lambda inst, sz: setattr(inst, "text_size", (sz[0], None)))
        brand_box.add_widget(brand_icon)
        brand_box.add_widget(brand_title)
        header.add_widget(brand_box)

        self.network_combo = NetworkComboBox(on_select=self._on_network_selected)
        self.network_combo.size_hint_x = 0.31
        self.network_combo.height = dp(38)
        self.network_combo.pos_hint = {"center_y": 0.5}
        header.add_widget(self.network_combo)

        right = BoxLayout(orientation="vertical", size_hint_x=0.33, spacing=dp(2))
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
            text="Select a network",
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
            text=f"{iconfonts.icon('ti-refresh', size=14)}  Refresh",
            bg_color=MUTED_BTN,
            size_hint=(None, None),
            size=(dp(98), dp(38)),
            pos_hint={"center_y": 0.5},
            font_size="13sp",
        )
        refresh_btn.bind(on_release=lambda *_: self.refresh_networks())
        header.add_widget(refresh_btn)

        self.add_widget(header)

    def _build_body(self) -> None:
        body = BoxLayout(orientation="horizontal", spacing=dp(14))

        # Left column: Preset list
        left_col = BoxLayout(orientation="vertical", spacing=dp(8), size_hint_x=0.62)
        list_header = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(36), spacing=dp(6))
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

        self.sort_default_btn = RoundedButton(
            text=f"{iconfonts.icon('ti-arrows-sort', size=14)}  Default",
            bg_color=MUTED_BTN,
            size_hint=(None, None),
            size=(dp(88), dp(34)),
            font_size="12sp",
        )
        self.sort_default_btn.bind(on_release=lambda *_: self.set_sort_mode("default"))
        list_header.add_widget(self.sort_default_btn)

        self.sort_name_btn = RoundedButton(
            text=f"{iconfonts.icon('ti-sort-ascending-letters', size=14)}  Name",
            bg_color=MUTED_BTN,
            size_hint=(None, None),
            size=(dp(82), dp(34)),
            font_size="12sp",
        )
        self.sort_name_btn.bind(on_release=lambda *_: self.toggle_name_sort())
        list_header.add_widget(self.sort_name_btn)

        self.sort_latency_btn = RoundedButton(
            text=f"{iconfonts.icon('ti-sort-ascending', size=14)}  Ping",
            bg_color=MUTED_BTN,
            size_hint=(None, None),
            size=(dp(76), dp(34)),
            font_size="12sp",
        )
        self.sort_latency_btn.bind(on_release=lambda *_: self.toggle_latency_sort())
        list_header.add_widget(self.sort_latency_btn)

        ping_btn = RoundedButton(
            text=f"{iconfonts.icon('ti-activity', size=14)}  Test Latency",
            bg_color=MUTED_BTN,
            size_hint=(None, None),
            size=(dp(124), dp(34)),
            font_size="12sp",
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
        save_btn = RoundedButton(
            text=f"{iconfonts.icon('ti-device-floppy', size=14)}  Save Preset",
            bg_color=MUTED_BTN,
            font_size="13sp",
        )
        save_btn.bind(on_release=lambda *_: self.save_custom_preset())
        apply_btn = RoundedButton(
            text=f"{iconfonts.icon('ti-check', size=15)}  Apply DNS",
            bg_color=ACCENT_COLOR,
            font_size="14sp",
        )
        apply_btn.bind(on_release=lambda *_: self.apply_current_inputs())
        btn_row.add_widget(save_btn)
        btn_row.add_widget(apply_btn)
        right_col.add_widget(btn_row)

        reset_btn = RoundedButton(
            text=f"{iconfonts.icon('ti-rotate-2', size=14)}  Reset to Automatic (DHCP)",
            bg_color=DANGER_COLOR,
            size_hint_y=None,
            height=dp(42),
            font_size="13sp",
        )
        reset_btn.bind(on_release=lambda *_: self.reset_to_dhcp())
        right_col.add_widget(reset_btn)

        flush_btn = RoundedButton(
            text=f"{iconfonts.icon('ti-bolt', size=14)}  Flush DNS Cache",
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

    # Bottom status bar temporarily commented out; uncomment to restore in future:
    # def _build_footer(self) -> None:
    #     footer = BoxLayout(
    #         orientation="horizontal",
    #         size_hint_y=None,
    #         height=dp(36),
    #         padding=[dp(12), dp(4)],
    #     )
    #     _apply_card_bg(footer, CARD_COLOR, radius=8)
    #     self.status_label = Label(
    #         text="Ready.",
    #         font_size="13sp",
    #         color=TEXT_SECONDARY,
    #         halign="left",
    #         valign="middle",
    #     )
    #     self.status_label.bind(size=lambda inst, sz: setattr(inst, "text_size", (sz[0], None)))
    #     footer.add_widget(self.status_label)
    #     self.add_widget(footer)

    @staticmethod
    def _make_input(hint: str) -> TextInput:
        ti = TextInput(
            hint_text=hint,
            multiline=False,
            size_hint_y=None,
            height=dp(38),
            padding=[dp(10), dp(7), dp(10), dp(7)],
            background_normal="",
            background_active="",
            background_color=(0.10, 0.12, 0.16, 1),
            foreground_color=TEXT_PRIMARY,
            hint_text_color=TEXT_SECONDARY,
            cursor_color=ACCENT_COLOR,
            font_size="14sp",
        )

        def _sync_padding(*_args: object) -> None:
            pad_y = max(dp(4), (ti.height - ti.line_height) / 2.0)
            ti.padding = [dp(10), pad_y, dp(10), pad_y]
            ti.scroll_y = 0

        ti.bind(height=_sync_padding, line_height=_sync_padding)
        return ti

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
        if hasattr(self, "status_label"):
            self.status_label.text = message
            self.status_label.color = color

    def set_sort_mode(self, mode: str) -> None:
        self._sort_mode = mode
        if mode == "name_desc":
            self.sort_name_btn.text = f"{iconfonts.icon('ti-sort-descending-letters', size=14)}  Name"
        else:
            self.sort_name_btn.text = f"{iconfonts.icon('ti-sort-ascending-letters', size=14)}  Name"

        if mode == "latency_desc":
            self.sort_latency_btn.text = f"{iconfonts.icon('ti-sort-descending', size=14)}  Ping"
        else:
            self.sort_latency_btn.text = f"{iconfonts.icon('ti-sort-ascending', size=14)}  Ping"

        self.refresh_presets()

    def toggle_name_sort(self) -> None:
        next_mode = "name_desc" if self._sort_mode == "name_asc" else "name_asc"
        self.set_sort_mode(next_mode)

    def toggle_latency_sort(self) -> None:
        next_mode = "latency_desc" if self._sort_mode == "latency_asc" else "latency_asc"
        self.set_sort_mode(next_mode)

    def _sorted_presets(self) -> list[DNSPreset]:
        presets = list(self.store.all_presets())
        if self._sort_mode == "name_asc":
            ordered = sorted(presets, key=lambda p: p.name.lower())
        elif self._sort_mode == "name_desc":
            ordered = sorted(presets, key=lambda p: p.name.lower(), reverse=True)
        elif self._sort_mode == "latency_asc":
            ordered = sorted(
                presets,
                key=lambda p: (
                    self._latencies.get(p.name) is None,
                    self._latencies.get(p.name) if self._latencies.get(p.name) is not None else float("inf"),
                    p.name.lower(),
                ),
            )
        elif self._sort_mode == "latency_desc":
            ordered = sorted(
                presets,
                key=lambda p: (
                    self._latencies.get(p.name) is None,
                    -(self._latencies.get(p.name) or 0.0),
                    p.name.lower(),
                ),
            )
        else:
            ordered = presets

        pinned_group = [p for p in ordered if self.store.is_pinned(p.name)]
        unpinned_group = [p for p in ordered if not self.store.is_pinned(p.name)]
        return pinned_group + unpinned_group

    def toggle_pin_preset(self, preset: DNSPreset) -> None:
        is_now_pinned = self.store.toggle_pin(preset.name)
        self.refresh_presets()
        state = "Pinned" if is_now_pinned else "Unpinned"
        self.set_status(f"{state} preset '{preset.name}'.", WARN_COLOR if is_now_pinned else TEXT_SECONDARY)

    def refresh_presets(self) -> None:
        for row in self._rows.values():
            row.cleanup()
        self.preset_container.clear_widgets()
        self._rows.clear()
        for preset in self._sorted_presets():
            row = PresetRow(
                preset=preset,
                on_select=self.select_preset,
                on_delete=self.delete_custom_preset,
                on_pin=self.toggle_pin_preset,
                pinned=self.store.is_pinned(preset.name),
            )
            if self.selected_preset and preset.name == self.selected_preset.name:
                row.set_selected(True)
            if preset.name in self._latencies:
                row.set_latency(self._latencies[preset.name])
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

    def refresh_networks(self) -> None:
        self.set_status("Loading networks...")
        self._run_async(self.backend.list_connections, self._on_networks_loaded)

    def _on_networks_loaded(self, connections: List[NetworkConnection]) -> None:
        self.network_combo.set_connections(connections)
        self.selected_connection = self.network_combo.selected
        if self.selected_connection is None and connections:
            first_active = next((c for c in connections if c.is_active), None)
            if first_active is not None:
                self.network_combo.select_connection(first_active)
                self.selected_connection = first_active

        if self.selected_connection is not None:
            self.refresh_status()
        else:
            self.dns_badge.text = "DNS: --"
            self.mode_badge.text = "Select a network" if connections else "No networks found"
            self.mode_badge.color = TEXT_SECONDARY
            self.set_status("Select a network from the list.")

    def _on_network_selected(self, connection: NetworkConnection) -> None:
        self.selected_connection = connection
        self.refresh_status()

    def refresh_status(self) -> None:
        if self.selected_connection is None:
            return
        conn_name = self.selected_connection.name
        self.set_status(f"Checking DNS for {conn_name}...")
        self._run_async(lambda: self.backend.get_status(conn_name), self._apply_status_ui)

    def _apply_status_ui(self, status: NetworkStatus) -> None:
        dns_text = ", ".join(status.active_dns) if status.active_dns else "None"
        self.dns_badge.text = f"DNS: {dns_text}"
        self.mode_badge.text = "Mode: Custom DNS" if status.is_custom_dns else "Mode: Automatic (DHCP)"
        self.mode_badge.color = SUCCESS_COLOR if status.is_custom_dns else TEXT_SECONDARY
        self.set_status("Network status updated.")

    def apply_current_inputs(self) -> None:
        if self.selected_connection is None:
            self.mode_badge.text = "Select a network first!"
            self.mode_badge.color = WARN_COLOR
            self.set_status("Please select a network first.", WARN_COLOR)
            return
        primary = self.primary_input.text.strip()
        secondary = self.secondary_input.text.strip()
        err = validate_dns_pair(primary, secondary)
        if err:
            self.set_status(err, DANGER_COLOR)
            return
        servers = [s for s in (primary, secondary) if s]
        conn_name = self.selected_connection.name
        self.set_status(f"Applying DNS ({', '.join(servers)}) to {conn_name}...", WARN_COLOR)
        self._run_async(
            lambda: self.backend.set_dns(servers, connection_name=conn_name),
            self._on_operation_complete,
        )

    def reset_to_dhcp(self) -> None:
        if self.selected_connection is None:
            self.mode_badge.text = "Select a network first!"
            self.mode_badge.color = WARN_COLOR
            self.set_status("Please select a network first.", WARN_COLOR)
            return
        conn_name = self.selected_connection.name
        self.set_status(f"Resetting {conn_name} DNS to automatic (DHCP)...", WARN_COLOR)
        self._run_async(
            lambda: self.backend.reset_dns(connection_name=conn_name),
            self._on_operation_complete,
        )

    def flush_dns_cache(self) -> None:
        self.set_status("Flushing DNS cache...", WARN_COLOR)
        self._run_async(self.backend.flush_cache, self._on_operation_complete)

    def _on_operation_complete(self, result: object) -> None:
        color = SUCCESS_COLOR if result.success else DANGER_COLOR
        self.set_status(result.message, color)
        if result.success:
            self.refresh_networks()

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
        self._latencies[name] = latency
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
        icon_path = _ICONS_DIR / "icon.png"
        if icon_path.exists():
            self.icon = str(icon_path)
        self.backend = backend or DNSBackend()
        self.store = store or PresetStore()

    def build(self) -> DNSChangerRoot:
        Window.size = (1060, 700)
        Window.minimum_width = 775
        Window.minimum_height = 550
        return DNSChangerRoot(backend=self.backend, store=self.store)
