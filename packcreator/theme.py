"""Palette-driven styling.

Both themes come from the same template, so a tweak to spacing or radius only
has to be made once. Checkbox ticks and combo arrows are painted at runtime and
written to a temp folder, because Qt stylesheets can only reference icons by
file path.
"""

import atexit
import os
import shutil
import tempfile
from string import Template

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

# Grass, dirt and stone. `accent` fills buttons and always carries white text;
# `accent_line` is the brighter one for borders and focus rings.
DARK = {
    "bg": "#171815",
    "surface": "#20221d",
    "surface_alt": "#2a2d26",
    "border": "#34382f",
    "border_strong": "#50564a",
    "text": "#eceee6",
    "text_muted": "#a5ab9b",
    "accent": "#3a7f33",
    "accent_hover": "#438f3b",
    "accent_pressed": "#316c2b",
    "accent_soft": "#283524",
    "accent_line": "#6fbf5f",
    "on_accent": "#ffffff",
    "input_bg": "#191b17",
    "hover": "#31352c",
    "track": "#2c3028",
    "ok": "#7fcf6f",
    "warn": "#e8b45a",
    "error": "#f08a7a",
}

LIGHT = {
    "bg": "#eceee6",
    "surface": "#fbfcf8",
    "surface_alt": "#f1f3eb",
    "border": "#d9ddd0",
    "border_strong": "#b3baa7",
    "text": "#20231c",
    "text_muted": "#5c6353",
    "accent": "#3a7f33",
    "accent_hover": "#438f3b",
    "accent_pressed": "#316c2b",
    "accent_soft": "#e0ecd9",
    "accent_line": "#3a7f33",
    "on_accent": "#ffffff",
    "input_bg": "#ffffff",
    "hover": "#e4e8db",
    "track": "#dfe3d6",
    "ok": "#2f7029",
    "warn": "#8d5a0b",
    "error": "#b3382a",
}

_icon_dir = ""


def _icon_folder() -> str:
    global _icon_dir
    if not _icon_dir:
        _icon_dir = tempfile.mkdtemp(prefix="pcs_icons_")
        atexit.register(shutil.rmtree, _icon_dir, True)
    return _icon_dir


def _as_url(path: str) -> str:
    return path.replace("\\", "/")


def _stroke_icon(name: str, size: int, points, colour: str, width: float) -> str:
    """Paint a polyline icon once and return its path for use in QSS."""
    path = os.path.join(_icon_folder(), name)
    if os.path.exists(path):
        return _as_url(path)

    scale = 3  # supersample so the stroke stays smooth on high-DPI screens
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.fill(Qt.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(colour))
    pen.setWidthF(width * scale)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)
    painter.drawPolyline([QPoint(int(x * scale), int(y * scale)) for x, y in points])
    painter.end()

    pixmap.save(path, "PNG")
    return _as_url(path)


def _theme_icons(dark: bool) -> dict:
    suffix = "dark" if dark else "light"
    palette = DARK if dark else LIGHT
    return {
        "check": _stroke_icon(
            f"check_{suffix}.png", 16,
            [(3.5, 8.5), (6.6, 11.6), (12.5, 4.6)],
            palette["on_accent"], 2.0,
        ),
        "chevron": _stroke_icon(
            f"chevron_{suffix}.png", 14,
            [(3.5, 5.5), (7, 9), (10.5, 5.5)],
            palette["text_muted"], 1.6,
        ),
        "chevron_up": _stroke_icon(
            f"chevron_up_{suffix}.png", 14,
            [(3.5, 8.5), (7, 5), (10.5, 8.5)],
            palette["text_muted"], 1.6,
        ),
    }


TEMPLATE = Template("""
/* ---------- base ---------- */
QWidget {
    background: transparent;
    color: $text;
    font-size: 13px;
}
QMainWindow, QDialog {
    background: $bg;
}
QLabel, QCheckBox, QRadioButton {
    background: transparent;
}
QToolTip {
    background: $surface_alt;
    color: $text;
    border: 1px solid $border_strong;
    border-radius: 6px;
    padding: 6px 9px;
}

/* ---------- typography ---------- */
QLabel[role="title"]        { font-size: 24px; font-weight: 700; }
QLabel[role="subtitle"]     { font-size: 13px; color: $text_muted; }
QLabel[role="cardTitle"]    { font-size: 15px; font-weight: 600; }
QLabel[role="fieldTitle"]   { font-size: 12px; color: $text_muted; }
QLabel[role="muted"]        { color: $text_muted; }
QLabel[role="value"]        { font-size: 16px; font-weight: 600; }
QLabel[role="hint"]         { color: $text_muted; font-size: 12px; }
QLabel[role="ok"]           { color: $ok; font-weight: 600; }
QLabel[role="warn"]         { color: $warn; font-weight: 600; }
QLabel[role="error"]        { color: $error; font-weight: 600; }

/* ---------- surfaces ---------- */
QFrame#card {
    background: $surface;
    border: 1px solid $border;
    border-radius: 6px;
}
QFrame#sidebar {
    background: $surface;
    border: none;
    border-right: 1px solid $border;
}
QFrame#footer {
    background: $surface;
    border: none;
    border-top: 1px solid $border;
}
QFrame#dropzone {
    background: $surface_alt;
    border: 2px dashed $border_strong;
    border-radius: 6px;
}
QFrame#dropzone[hot="true"] {
    background: $accent_soft;
    border: 2px dashed $accent_line;
}
QFrame#separator {
    background: $border;
    border: none;
    max-height: 1px;
    min-height: 1px;
}

/* ---------- buttons ---------- */
QPushButton {
    background: $surface_alt;
    color: $text;
    border: 1px solid $border_strong;
    border-radius: 6px;
    padding: 8px 15px;
    font-weight: 600;
}
QPushButton:hover   { background: $hover; border-color: $border_strong; }
QPushButton:pressed { background: $track; }
QPushButton:disabled {
    color: $text_muted;
    border-color: $border;
    background: transparent;
}

QPushButton[accent="true"] {
    background: $accent;
    color: $on_accent;
    border: 1px solid $accent;
    padding: 11px 22px;
    font-size: 14px;
}
QPushButton[accent="true"]:hover    { background: $accent_hover; border-color: $accent_hover; }
QPushButton[accent="true"]:pressed  { background: $accent_pressed; }
QPushButton[accent="true"]:disabled { background: $track; color: $text_muted; border-color: $border; }

QPushButton[nav="true"] {
    background: transparent;
    border: 1px solid transparent;
    text-align: left;
    padding: 9px 12px;
    color: $text_muted;
}
QPushButton[nav="true"]:hover { background: $hover; color: $text; }
QPushButton[nav="true"][active="true"] { background: $accent_soft; color: $text; }
QPushButton:focus, QPushButton[nav="true"]:focus { border-color: $accent_line; }
QPushButton[accent="true"]:focus { border-color: $text; }

/* ---------- inputs ---------- */
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {
    background: $input_bg;
    color: $text;
    border: 1px solid $border_strong;
    border-radius: 6px;
    padding: 8px 11px;
    selection-background-color: $accent;
    selection-color: $on_accent;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus {
    border-color: $accent_line;
}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {
    color: $text_muted;
    background: $track;
}
QLineEdit[readOnly="true"] { background: $track; color: $text_muted; }

QComboBox::drop-down {
    border: none;
    width: 26px;
    subcontrol-origin: padding;
    subcontrol-position: center right;
}
QComboBox::down-arrow       { image: url($chevron); width: 14px; height: 14px; }
QComboBox::down-arrow:on    { image: url($chevron_up); }
QComboBox QAbstractItemView {
    background: $surface;
    color: $text;
    border: 1px solid $border_strong;
    border-radius: 6px;
    padding: 4px;
    outline: none;
    selection-background-color: $accent;
    selection-color: $on_accent;
}

QSpinBox::up-button, QSpinBox::down-button { width: 16px; border: none; background: transparent; }
QSpinBox::up-arrow   { image: url($chevron_up); width: 12px; height: 12px; }
QSpinBox::down-arrow { image: url($chevron); width: 12px; height: 12px; }

/* ---------- checkboxes ---------- */
QCheckBox { spacing: 9px; }
QCheckBox::indicator {
    width: 17px;
    height: 17px;
    border-radius: 3px;
    border: 1px solid $border_strong;
    background: $input_bg;
}
QCheckBox::indicator:hover, QCheckBox::indicator:focus { border-color: $accent_line; }
QCheckBox::indicator:checked {
    background: $accent;
    border-color: $accent;
    image: url($check);
}
QCheckBox:disabled { color: $text_muted; }

/* ---------- progress ---------- */
QProgressBar {
    background: $track;
    border: none;
    border-radius: 3px;
    min-height: 6px;
    max-height: 6px;
}
QProgressBar::chunk {
    background: $accent_line;
    border-radius: 3px;
}

/* ---------- log ---------- */
QPlainTextEdit#log {
    background: $input_bg;
    border: 1px solid $border;
    border-radius: 6px;
    padding: 10px;
    font-family: "Cascadia Mono", "Consolas", "Menlo", "DejaVu Sans Mono", monospace;
    font-size: 12px;
}

/* ---------- scroll ---------- */
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical {
    background: transparent;
    width: 11px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: $border_strong;
    border-radius: 5px;
    min-height: 34px;
}
QScrollBar::handle:vertical:hover { background: $text_muted; }
QScrollBar:horizontal {
    background: transparent;
    height: 11px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: $border_strong;
    border-radius: 5px;
    min-width: 34px;
}
QScrollBar::handle:horizontal:hover { background: $text_muted; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
""")


def stylesheet(dark: bool) -> str:
    palette = dict(DARK if dark else LIGHT)
    palette.update(_theme_icons(dark))
    return TEMPLATE.substitute(palette)


def palette_for(dark: bool) -> dict:
    return DARK if dark else LIGHT


def icon_pixmap(size: int) -> QPixmap:
    """A grass block: green top, two dirt sides with a grass fringe."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.scale(size / 128, size / 128)

    def face(colour: str, *points) -> None:
        painter.setBrush(QColor(colour))
        painter.drawPolygon([QPoint(x, y) for x, y in points])

    face("#8a6242", (10, 36), (64, 64), (64, 122), (10, 93))
    face("#6d4c33", (118, 36), (64, 64), (64, 122), (118, 93))
    face("#4f9a43", (10, 36), (64, 64), (64, 82), (46, 73), (46, 66), (28, 56), (28, 63), (10, 54))
    face("#3f8036", (118, 36), (64, 64), (64, 82), (82, 73), (82, 80), (100, 70), (100, 56), (118, 47))
    face("#74c463", (64, 8), (118, 36), (64, 64), (10, 36))
    painter.end()
    return pixmap


def app_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(icon_pixmap(size))
    return icon
