# -*- mode: python ; coding: utf-8 -*-
# Build with:  pyinstaller "Pack Creator Studio.spec"
# Windows -> dist/Pack Creator Studio.exe
# Linux   -> dist/pack-creator-studio
# macOS   -> dist/Pack Creator Studio.app

import re
import sys

with open('packcreator/__init__.py', encoding='utf-8') as handle:
    VERSION = re.search(r'APP_VERSION = "([^"]+)"', handle.read()).group(1)

MAC = sys.platform == 'darwin'
NAME = 'pack-creator-studio' if sys.platform.startswith('linux') else 'Pack Creator Studio'

a = Analysis(
    ['main.py'],
    excludes=['tkinter', 'PIL', 'PySide6.QtNetwork', 'PySide6.QtQml', 'PySide6.QtQuick'],
)
pyz = PYZ(a.pure)

# One file on Windows and Linux; macOS wants a folder inside the .app bundle.
exe = EXE(
    pyz,
    a.scripts,
    *([] if MAC else [a.binaries, a.datas]),
    exclude_binaries=MAC,
    name=NAME,
    icon='assets/icon.png',
    console=False,
    upx=False,  # UPX-packed programs get flagged by antivirus
)

if MAC:
    app = BUNDLE(
        COLLECT(exe, a.binaries, a.datas, name=NAME),
        name=NAME + '.app',
        icon='assets/icon.png',
        bundle_identifier='io.github.jacktheaussiefarmergamer.packcreatorstudio',
        version=VERSION,
    )
