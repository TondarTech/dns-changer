"""DNS preset definitions, IP validation, and custom preset persistence."""

from __future__ import annotations

import ipaddress
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import List, Optional


@dataclass(frozen=True)
class DNSPreset:
    """Represents a DNS server pair preset."""

    name: str
    primary: str
    secondary: str = ""
    description: str = ""
    is_builtin: bool = False

    def servers(self) -> List[str]:
        """Return non-empty DNS server addresses."""
        return [addr for addr in (self.primary.strip(), self.secondary.strip()) if addr]


BUILTIN_PRESETS: List[DNSPreset] = [
    DNSPreset(
        name="Cloudflare",
        primary="1.1.1.1",
        secondary="1.0.0.1",
        description="Fast & privacy-focused DNS",
        is_builtin=True,
    ),
    DNSPreset(
        name="Google",
        primary="8.8.8.8",
        secondary="8.8.4.4",
        description="Reliable global public DNS",
        is_builtin=True,
    ),
    DNSPreset(
        name="Quad9",
        primary="9.9.9.9",
        secondary="149.112.112.112",
        description="Security & malware blocking",
        is_builtin=True,
    ),
    DNSPreset(
        name="AdGuard DNS",
        primary="94.140.14.14",
        secondary="94.140.15.15",
        description="Blocks ads and trackers",
        is_builtin=True,
    ),
    DNSPreset(
        name="OpenDNS",
        primary="208.67.222.222",
        secondary="208.67.220.220",
        description="Cisco reliable filtering DNS",
        is_builtin=True,
    ),
    DNSPreset(
        name="Shecan",
        primary="178.22.122.100",
        secondary="185.51.200.2",
        description="Anti-sanction DNS",
        is_builtin=True,
    ),
    DNSPreset(
        name="Electro",
        primary="78.157.42.100",
        secondary="78.157.42.101",
        description="Gaming & anti-sanction DNS",
        is_builtin=True,
    ),
    DNSPreset(
        name="403.online",
        primary="10.202.10.202",
        secondary="10.202.10.102",
        description="Developer-friendly anti-sanction DNS",
        is_builtin=True,
    ),
]


def validate_ip(address: str) -> bool:
    """Return True if address is a valid IPv4 or IPv6 address."""
    cleaned = address.strip()
    if not cleaned:
        return False
    try:
        ipaddress.ip_address(cleaned)
        return True
    except ValueError:
        return False


def validate_dns_pair(primary: str, secondary: str = "") -> Optional[str]:
    """Validate a primary/secondary DNS pair. Returns an error message or None."""
    if not primary.strip():
        return "Primary DNS address is required."
    if not validate_ip(primary):
        return f"Invalid primary DNS IP: {primary!r}"
    if secondary.strip() and not validate_ip(secondary):
        return f"Invalid secondary DNS IP: {secondary!r}"
    return None


class PresetStore:
    """Manages built-in and user-defined DNS presets."""

    def __init__(self, config_path: Optional[Path] = None) -> None:
        self.config_path = config_path or (
            Path.home() / ".config" / "dns-changer" / "presets.json"
        )
        self.pins_path = self.config_path.with_name("pins.json")
        self._custom_presets: List[DNSPreset] = self._load_custom()
        self._pinned_names: List[str] = self._load_pins()

    def _load_custom(self) -> List[DNSPreset]:
        if not self.config_path.exists():
            return []
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        if not isinstance(raw, list):
            return []

        loaded: List[DNSPreset] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", "")).strip()
            primary = str(item.get("primary", "")).strip()
            secondary = str(item.get("secondary", "")).strip()
            description = str(item.get("description", "Custom DNS")).strip()
            if name and validate_dns_pair(primary, secondary) is None:
                loaded.append(
                    DNSPreset(
                        name=name,
                        primary=primary,
                        secondary=secondary,
                        description=description,
                        is_builtin=False,
                    )
                )
        return loaded

    def _save_custom(self) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        payload = [
            {k: v for k, v in asdict(p).items() if k != "is_builtin"}
            for p in self._custom_presets
        ]
        self.config_path.write_text(
            json.dumps(payload, indent=2), encoding="utf-8"
        )

    def _load_pins(self) -> List[str]:
        if not self.pins_path.exists():
            return []
        try:
            raw = json.loads(self.pins_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        if not isinstance(raw, list):
            return []
        return [str(item).strip().lower() for item in raw if str(item).strip()]

    def _save_pins(self) -> None:
        self.pins_path.parent.mkdir(parents=True, exist_ok=True)
        self.pins_path.write_text(
            json.dumps(self._pinned_names, indent=2), encoding="utf-8"
        )

    def is_pinned(self, name: str) -> bool:
        """Return True if the preset is pinned."""
        return name.strip().lower() in self._pinned_names

    def toggle_pin(self, name: str) -> bool:
        """Toggle pinned state for a preset and persist. Returns new pinned state."""
        key = name.strip().lower()
        if not key:
            return False
        if key in self._pinned_names:
            self._pinned_names = [n for n in self._pinned_names if n != key]
            self._save_pins()
            return False
        self._pinned_names.append(key)
        self._save_pins()
        return True

    def all_presets(self) -> List[DNSPreset]:
        """Return built-in presets followed by custom presets."""
        return [*BUILTIN_PRESETS, *self._custom_presets]

    def add_custom(
        self, name: str, primary: str, secondary: str = "", description: str = "Custom DNS"
    ) -> DNSPreset:
        """Add or update a custom preset and persist to disk."""
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Preset name is required.")
        if any(p.name.lower() == clean_name.lower() for p in BUILTIN_PRESETS):
            raise ValueError(f"Cannot overwrite built-in preset {clean_name!r}.")
        err = validate_dns_pair(primary, secondary)
        if err:
            raise ValueError(err)

        preset = DNSPreset(
            name=clean_name,
            primary=primary.strip(),
            secondary=secondary.strip(),
            description=description.strip() or "Custom DNS",
            is_builtin=False,
        )
        self._custom_presets = [
            p for p in self._custom_presets if p.name.lower() != clean_name.lower()
        ]
        self._custom_presets.append(preset)
        self._save_custom()
        return preset

    def remove_custom(self, name: str) -> bool:
        """Delete a custom preset by name. Returns True if removed."""
        key = name.strip().lower()
        before = len(self._custom_presets)
        self._custom_presets = [
            p for p in self._custom_presets if p.name.lower() != key
        ]
        if len(self._custom_presets) == before:
            return False
        self._save_custom()
        if key in self._pinned_names:
            self._pinned_names = [n for n in self._pinned_names if n != key]
            self._save_pins()
        return True
