"""Kivy iconfonts helper for registering and rendering .ttf icon fonts via markup.

Follows the kivy-garden/garden.iconfonts convention:
- ``register(name, ttf_path, fontd_path)`` registers the font and codepoint map.
- ``icon(code, size=None, color=None)`` returns a Kivy markup string such as
  ``[font=lucide]...[/font]``.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, Optional, Tuple


_REGISTER: Dict[str, Tuple[str, str, Dict[str, int]]] = {}
_CSS_PATTERN = re.compile(
    r"\.(?P<name>[a-zA-Z0-9_-]+):{1,2}before\s*\{\s*content:\s*[\"']\\(?P<hex>[0-9a-fA-F]+)[\"']\s*;?\s*\}"
)


def create_fontdict_file(css_path: str | Path, output_path: str | Path) -> Dict[str, int]:
    """Parse a CSS icon-font file into a JSON ``.fontd`` mapping file."""
    css_text = Path(css_path).read_text(encoding="utf-8")
    fontd: Dict[str, int] = {}
    for match in _CSS_PATTERN.finditer(css_text):
        fontd[match.group("name")] = int(match.group("hex"), 16)
    Path(output_path).write_text(json.dumps(fontd, indent=2), encoding="utf-8")
    return fontd


def register(name: str, ttf_fname: str | Path, fontd_fname: str | Path) -> None:
    """Register an icon font family and its codepoint dictionary."""
    ttf_path = str(ttf_fname)
    fontd_path = Path(fontd_fname)
    if fontd_path.suffix.lower() == ".css":
        css_text = fontd_path.read_text(encoding="utf-8")
        fontd = {
            m.group("name"): int(m.group("hex"), 16)
            for m in _CSS_PATTERN.finditer(css_text)
        }
    else:
        raw = json.loads(fontd_path.read_text(encoding="utf-8"))
        fontd = {str(k): int(v) for k, v in raw.items()}

    _REGISTER[name] = (ttf_path, str(fontd_path), fontd)


def icon(code: str, size: Optional[int] = None, color: Optional[str] = None) -> str:
    """Return a Kivy markup string for the given icon name.

    Example: ``icon('icon-shield-check', size=18, color='338ff5')``
    """
    font_name, fontd = _lookup_font(code)
    char = chr(fontd[code])
    markup = f"[font={font_name}]{char}[/font]"
    if size is not None:
        markup = f"[size={int(size)}]{markup}[/size]"
    if color is not None:
        clean_color = color.lstrip("#")
        markup = f"[color=#{clean_color}]{markup}[/color]"
    return markup


def _lookup_font(code: str) -> Tuple[str, Dict[str, int]]:
    for _alias, (ttf_path, _fontd_path, fontd) in _REGISTER.items():
        if code in fontd:
            return ttf_path, fontd
    raise ValueError(f"Icon {code!r} not found in any registered icon font.")
