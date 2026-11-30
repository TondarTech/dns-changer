"""Tests for the iconfonts helper and Tabler Icons font registration."""

from pathlib import Path

import pytest

from dns_changer import iconfonts


def test_create_fontdict_and_register_from_css(tmp_path: Path) -> None:
    css = tmp_path / "sample.css"
    css.write_text(
        '.ti-star:before {\n  content: "\\e100";\n}\n'
        '.ti-check::before { content: "\\e200"; }\n',
        encoding="utf-8",
    )
    fontd_path = tmp_path / "sample.fontd"
    mapping = iconfonts.create_fontdict_file(css, fontd_path)
    assert mapping == {"ti-star": 0xE100, "ti-check": 0xE200}

    ttf_path = tmp_path / "sample.ttf"
    ttf_path.write_bytes(b"")
    iconfonts.register("sample", ttf_path, fontd_path)

    markup = iconfonts.icon("ti-star", size=16, color="#ff00aa")
    assert f"[font={ttf_path}]\ue100[/font]" in markup
    assert "[size=16]" in markup
    assert "[color=#ff00aa]" in markup


def test_tabler_assets_registered_and_icons_exist() -> None:
    fonts_dir = Path(__file__).resolve().parent.parent / "dns_changer" / "assets" / "fonts"
    iconfonts.register("tabler", fonts_dir / "tabler-icons.ttf", fonts_dir / "tabler-icons.fontd")

    for name in (
        "ti-shield-check",
        "ti-refresh",
        "ti-activity",
        "ti-device-floppy",
        "ti-check",
        "ti-rotate-2",
        "ti-bolt",
        "ti-trash",
        "ti-bookmark",
        "ti-arrows-sort",
        "ti-sort-ascending-letters",
        "ti-sort-descending-letters",
        "ti-sort-ascending",
        "ti-sort-descending",
    ):
        result = iconfonts.icon(name)
        assert "[font=" in result and "[/font]" in result


def test_unknown_icon_raises_value_error() -> None:
    with pytest.raises(ValueError, match="not found"):
        iconfonts.icon("ti-does-not-exist-xyz")
