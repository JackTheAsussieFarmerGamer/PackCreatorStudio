"""Where things live on Windows, Linux and macOS.

Everything that differs between operating systems goes through this module so
the rest of the code never has to ask which one it is running on.
"""

import os
import re
import shutil
import subprocess
import sys

APP_DIR = "PackCreatorStudio"


def _home(*parts: str) -> str:
    return os.path.join(os.path.expanduser("~"), *parts)


def config_dir() -> str:
    """Per-user settings folder. PCS_CONFIG_DIR overrides it (used by tests)."""
    override = os.environ.get("PCS_CONFIG_DIR")
    if override:
        return override
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or _home("AppData", "Roaming")
    elif sys.platform == "darwin":
        base = _home("Library", "Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or _home(".config")
    return os.path.join(base, APP_DIR)


def default_cache_dir() -> str:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or _home("AppData", "Local")
    elif sys.platform == "darwin":
        base = _home("Library", "Caches")
    else:
        base = os.environ.get("XDG_CACHE_HOME") or _home(".cache")
    return os.path.join(base, APP_DIR, "downloads")


def native_path(path: str) -> str:
    """Return the path, or "" if it was written by a different OS.

    A settings file copied from Windows holds "C:\\Users\\...", which Linux
    would happily treat as an odd relative folder name.
    """
    path = str(path or "").strip()
    if not path:
        return ""
    windows_style = bool(re.match(r"^[A-Za-z]:[\\/]", path)) or path.startswith("\\\\")
    if windows_style != (sys.platform == "win32"):
        return ""
    return os.path.normpath(path) if os.path.isabs(path) else ""


def contains(parent: str, child: str) -> bool:
    """Is `child` the same folder as `parent`, or somewhere inside it?

    Compares real files where they exist, so symlinks (/home -> /var/home) and
    case-insensitive disks on Windows and macOS are handled.
    """
    def same(a: str, b: str) -> bool:
        if os.path.normcase(a) == os.path.normcase(b):
            return True
        try:
            return os.path.samefile(a, b)
        except OSError:
            return False

    parent, current = os.path.realpath(parent), os.path.realpath(child)
    while True:
        if same(parent, current):
            return True
        above = os.path.dirname(current)
        if above == current:
            return False
        current = above


def is_protected(path: str) -> bool:
    """Folders a build must never replace, however they are spelled."""
    path = os.path.realpath(path)
    home = os.path.expanduser("~")

    # The home folder, anything above it, and the root of any drive.
    if contains(path, home) or os.path.ismount(path) or os.path.dirname(path) == path:
        return True
    # /etc, /usr, /mnt ... nothing directly below the root is a pack folder.
    if os.name == "posix" and os.path.dirname(os.path.dirname(path)) == os.path.dirname(path):
        return True

    names = ("Desktop", "Downloads", "Documents", "Pictures", "Music", "Videos", "Movies",
             "OneDrive", "Library", "AppData", ".config", ".local", ".cache", ".minecraft")
    special = [os.path.join(home, name) for name in names]
    special += [os.environ.get(v, "") for v in
                ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData", "PUBLIC")]
    if os.name == "posix":
        # Some systems link these elsewhere (/mnt -> /var/mnt); cover both names.
        try:
            special += [os.path.join(os.sep, name) for name in os.listdir(os.sep)]
        except OSError:
            pass
    return any(folder and contains(path, folder) for folder in special)


def open_folder(path: str) -> bool:
    """Show a folder in the system file manager."""
    if sys.platform.startswith("linux") and shutil.which("xdg-open"):
        # PyInstaller points LD_LIBRARY_PATH at its own bundle. Handing that to
        # the file manager makes it load the wrong libraries and crash.
        env = dict(os.environ)
        for name in ("LD_LIBRARY_PATH", "QT_PLUGIN_PATH"):
            original = env.pop(name + "_ORIG", None)
            if original:
                env[name] = original
            elif getattr(sys, "frozen", False):
                env.pop(name, None)
        try:
            subprocess.Popen(["xdg-open", path], env=env, start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except OSError:
            pass

    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    return QDesktopServices.openUrl(QUrl.fromLocalFile(path))
