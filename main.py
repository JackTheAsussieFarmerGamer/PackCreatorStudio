"""Pack Creator Studio - entry point.

Run with:  python main.py
"""

import os
import sys

if "--smoke-test" in sys.argv:
    # Build the window without a display and exit; used to check packaged builds.
    os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from packcreator import APP_NAME
from packcreator.theme import app_icon
from packcreator.ui import MainWindow


def main() -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName("PackCreatorStudio")
    app.setWindowIcon(app_icon())
    app.setDesktopFileName("pack-creator-studio")  # ties the window to its icon on Wayland
    if sys.platform == "win32":
        app.setFont(QFont("Segoe UI", 10))  # elsewhere the system font is already right

    window = MainWindow()
    window.show()
    if "--smoke-test" in sys.argv:
        app.processEvents()
        return 0
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
