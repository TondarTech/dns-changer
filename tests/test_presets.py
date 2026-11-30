"""Tests for DNS preset validation and persistence."""

from pathlib import Path

import pytest

from dns_changer.presets import (
    BUILTIN_PRESETS,
    PresetStore,
    validate_dns_pair,
    validate_ip,
)


def test_validate_ip_accepts_ipv4_and_ipv6() -> None:
    assert validate_ip("1.1.1.1") is True
    assert validate_ip("2606:4700:4700::1111") is True
    assert validate_ip("  8.8.8.8 ") is True


def test_validate_ip_rejects_invalid_values() -> None:
    assert validate_ip("") is False
    assert validate_ip("999.999.1.1") is False
    assert validate_ip("not-an-ip") is False


def test_validate_dns_pair() -> None:
    assert validate_dns_pair("1.1.1.1", "1.0.0.1") is None
    assert validate_dns_pair("1.1.1.1", "") is None
    assert validate_dns_pair("", "1.0.0.1") is not None
    assert validate_dns_pair("1.1.1.1", "bad-ip") is not None


def test_preset_store_add_persist_and_remove(tmp_path: Path) -> None:
    cfg = tmp_path / "presets.json"
    store = PresetStore(config_path=cfg)
    assert len(store.all_presets()) == len(BUILTIN_PRESETS)

    added = store.add_custom("My Home DNS", "192.168.1.2", "1.1.1.1")
    assert added.name == "My Home DNS"
    assert not added.is_builtin

    # Reload from disk
    reloaded = PresetStore(config_path=cfg)
    names = [p.name for p in reloaded.all_presets()]
    assert "My Home DNS" in names

    assert reloaded.remove_custom("My Home DNS") is True
    assert reloaded.remove_custom("My Home DNS") is False
    assert "My Home DNS" not in [p.name for p in reloaded.all_presets()]


def test_preset_store_prevents_overwriting_builtin(tmp_path: Path) -> None:
    store = PresetStore(config_path=tmp_path / "presets.json")
    with pytest.raises(ValueError, match="built-in"):
        store.add_custom("Cloudflare", "8.8.8.8")


def test_preset_store_pin_persistence_and_cleanup(tmp_path: Path) -> None:
    cfg = tmp_path / "presets.json"
    store = PresetStore(config_path=cfg)
    assert store.is_pinned("Cloudflare") is False

    assert store.toggle_pin("Cloudflare") is True
    assert store.is_pinned("cloudflare") is True

    store.add_custom("Work DNS", "10.0.0.53")
    assert store.toggle_pin("Work DNS") is True

    reloaded = PresetStore(config_path=cfg)
    assert reloaded.is_pinned("Cloudflare") is True
    assert reloaded.is_pinned("Work DNS") is True

    assert reloaded.toggle_pin("Cloudflare") is False
    assert reloaded.is_pinned("Cloudflare") is False

    assert reloaded.remove_custom("Work DNS") is True
    assert reloaded.is_pinned("Work DNS") is False
