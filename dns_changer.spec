# -*- mode: python ; coding: utf-8 -*-
"""Cross-platform PyInstaller spec for TondarTech DNS Changer."""

import os
import sys

os.environ.setdefault("KIVY_GL_BACKEND", "mock")

from kivy.tools.packaging.pyinstaller_hooks import (
    get_deps_minimal,
    hookspath,
    runtime_hooks,
)

block_cipher = None

datas = [
    ("dns_changer/assets/fonts/tabler-icons.ttf", "dns_changer/assets/fonts"),
    ("dns_changer/assets/fonts/tabler-icons.fontd", "dns_changer/assets/fonts"),
    ("dns_changer/assets/fonts/Estedad-VariableFont_wght.ttf", "dns_changer/assets/fonts"),
    ("dns_changer/assets/icons/icon.png", "dns_changer/assets/icons"),
    ("dns_changer/assets/icons/logo.png", "dns_changer/assets/icons"),
    ("dns_changer/assets/icons/icon.ico", "dns_changer/assets/icons"),
]

# Keep Kivy's minimal dependencies and specify desktop providers directly so
# get_deps_minimal() does not import kivy.core.window / OpenGL at build time.
kivy_deps_kwargs = get_deps_minimal(
    video=None,
    audio=None,
    camera=None,
    spelling=None,
    text="sdl2",
    window="sdl2",
)

win_trees = []
if sys.platform == "win32":
    for _dep in ("sdl2", "glew", "angle"):
        try:
            _mod = __import__(f"kivy_deps.{_dep}", fromlist=["dep_bins"])
            win_trees.extend(Tree(p) for p in _mod.dep_bins)
        except ImportError:
            pass

a = Analysis(
    ["main.py"],
    pathex=[],
    datas=datas,
    hookspath=hookspath(),
    hooksconfig={},
    runtime_hooks=runtime_hooks(),
    noarchive=False,
    **kivy_deps_kwargs,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

if sys.platform == "darwin":
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="DNS Changer",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.zipfiles,
        a.datas,
        strip=False,
        upx=False,
        name="DNS Changer",
    )
    app = BUNDLE(
        coll,
        name="DNS Changer.app",
        icon=None,
        bundle_identifier="tech.tondar.dns-changer",
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.zipfiles,
        a.datas,
        *win_trees,
        name="dns-changer",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=True,
        console=False,
        icon="dns_changer/assets/icons/icon.ico" if sys.platform == "win32" else None,
        uac_admin=(sys.platform == "win32"),
    )
