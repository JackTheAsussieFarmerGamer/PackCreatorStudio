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

DARK = {
    "bg": "#0f1420",
    "surface": "#171e2e",
    "surface_alt": "#1d2537",
    "border": "#29344a",
    "border_strong": "#3d4a66",
    "text": "#e8edf7",
    "text_muted": "#93a1bd",
    "accent": "#6c7cff",
    "accent_hover": "#8290ff",
    "accent_pressed": "#5866e8",
    "accent_soft": "rgba(108, 124, 255, 0.15)",
    "on_accent": "#ffffff",
    "input_bg": "#121926",
    "hover": "#212b40",
    "track": "#202a3d",
    "ok": "#4ade80",
    "warn": "#fbbf24",
    "error": "#f87171",
    "shadow": "rgba(0, 0, 0, 0.35)",
}

LIGHT = {
    "bg": "#eff3fa",
    "surface": "#ffffff",
    "surface_alt": "#f6f9ff",
    "border": "#e1e8f4",
    "border_strong": "#c7d3e8",
    "text": "#16213a",
    "text_muted": "#5f6f8c",
    "accent": "#4f5ee8",
    "accent_hover": "#5f6dff",
    "accent_pressed": "#4250d0",
    "accent_soft": "rgba(79, 94, 232, 0.10)",
    "on_accent": "#ffffff",
    "input_bg": "#ffffff",
    "hover": "#edf1fd",
    "track": "#e5ebf7",
    "ok": "#15803d",
    "warn": "#b45309",
    "error": "#dc2626",
    "shadow": "rgba(20, 32, 60, 0.10)",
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
    border-radius: 8px;
    padding: 6px 9px;
}

/* ---------- typography ---------- */
QLabel[role="title"]        { font-size: 25px; font-weight: 700; letter-spacing: -0.3px; }
QLabel[role="subtitle"]     { font-size: 13px; color: $text_muted; }
QLabel[role="sectionTitle"] { font-size: 11px; font-weight: 700; color: $text_muted;
                              letter-spacing: 1.1px; }
QLabel[role="muted"]        { color: $text_muted; }
QLabel[role="value"]        { font-size: 14px; font-weight: 600; }
QLabel[role="hint"]         { color: $text_muted; font-size: 12px; }
QLabel[role="ok"]           { color: $ok; font-weight: 600; }
QLabel[role="warn"]         { color: $warn; font-weight: 600; }
QLabel[role="error"]        { color: $error; font-weight: 600; }

/* ---------- surfaces ---------- */
QFrame#card {
    background: $surface;
    border: 1px solid $border;
    border-radius: 14px;
}
QFrame#sidebar {
    background: $surface;
    border: 1px solid $border;
    border-radius: 16px;
}
QFrame#banner {
    background: $accent_soft;
    border: 1px solid $accent;
    border-radius: 12px;
}
QFrame#dropzone {
    background: $surface_alt;
    border: 2px dashed $border_strong;
    border-radius: 14px;
}
QFrame#dropzone[hot="true"] {
    background: $accent_soft;
    border: 2px dashed $accent;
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
    border-radius: 9px;
    padding: 8px 15px;
    font-weight: 600;
}
QPushButton:hover   { background: $hover; border-color: $accent; }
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
    padding: 10px 14px;
    font-weight: 600;
    color: $text_muted;
}
QPushButton[nav="true"]:hover { background: $hover; color: $text; }
QPushButton[nav="true"][active="true"] {
    background: $accent;
    color: $on_accent;
    border-color: $accent;
}

/* ---------- inputs ---------- */
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {
    background: $input_bg;
    color: $text;
    border: 1px solid $border_strong;
    border-radius: 9px;
    padding: 8px 11px;
    selection-background-color: $accent;
    selection-color: $on_accent;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus {
    border-color: $accent;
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
    border-radius: 9px;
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
    border-radius: 5px;
    border: 1px solid $border_strong;
    background: $input_bg;
}
QCheckBox::indicator:hover   { border-color: $accent; }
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
    border-radius: 6px;
    min-height: 10px;
    max-height: 10px;
}
QProgressBar::chunk {
    background: $accent;
    border-radius: 6px;
}

/* ---------- log ---------- */
QPlainTextEdit#log {
    background: $input_bg;
    border: 1px solid $border;
    border-radius: 11px;
    padding: 10px;
    font-family: "Cascadia Mono", "Consolas", monospace;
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
QScrollBar::handle:vertical:hover { background: $accent; }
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
QScrollBar::handle:horizontal:hover { background: $accent; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
""")


def stylesheet(dark: bool) -> str:
    palette = dict(DARK if dark else LIGHT)
    palette.update(_theme_icons(dark))
    return TEMPLATE.substitute(palette)


def palette_for(dark: bool) -> dict:
    return DARK if dark else LIGHT


def app_icon() -> QIcon:
    """A rounded badge with a stylised pack shape, drawn at a few sizes."""
    icon = QIcon()
    for size in (16, 32, 64, 128, 256):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.transparent)

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        unit = size / 128

        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(DARK["accent"]))
        painter.drawRoundedRect(int(6 * unit), int(6 * unit), int(116 * unit), int(116 * unit),
                                int(28 * unit), int(28 * unit))

        pen = QPen(QColor("#ffffff"))
        pen.setWidthF(max(1.4, 8 * unit))
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)

        # An open box: lid line plus the two visible side edges.
        painter.drawPolyline([
            QPoint(int(34 * unit), int(50 * unit)),
            QPoint(int(64 * unit), int(34 * unit)),
            QPoint(int(94 * unit), int(50 * unit)),
            QPoint(int(94 * unit), int(84 * unit)),
            QPoint(int(64 * unit), int(100 * unit)),
            QPoint(int(34 * unit), int(84 * unit)),
            QPoint(int(34 * unit), int(50 * unit)),
        ])
        painter.drawLine(int(34 * unit), int(50 * unit), int(64 * unit), int(66 * unit))
        painter.drawLine(int(94 * unit), int(50 * unit), int(64 * unit), int(66 * unit))
        painter.drawLine(int(64 * unit), int(66 * unit), int(64 * unit), int(100 * unit))
        painter.end()

        icon.addPixmap(pixmap)
    return icon
