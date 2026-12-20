"""Load and save settings.json in the per-user settings folder."""

import json
import os
from dataclasses import dataclass, field, asdict

from .models import BuildOptions
from .paths import config_dir, default_cache_dir, native_path

# Version 2 kept settings next to the program. Still read once so nobody loses
# their choices, but never written: an installed app's folder may be read-only.
LEGACY_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "settings.json"
)


def settings_file() -> str:
    return os.path.join(config_dir(), "settings.json")


@dataclass
class Settings:
    dark: bool = True
    default_version: str = "1.21.1"
    default_loader: str = "NeoForge"
    output_folder: str = ""  # packs are built into subfolders of this
    cache_dir: str = ""
    download_workers: int = 8
    options: BuildOptions = field(default_factory=BuildOptions)
    built_outputs: list[str] = field(default_factory=list)

    def __post_init__(self):
        if not self.cache_dir:
            self.cache_dir = default_cache_dir()

    @classmethod
    def load(cls, path: str = "") -> "Settings":
        settings = cls()
        if not path:
            path = settings_file()
            if not os.path.exists(path):
                path = LEGACY_FILE
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return settings

        if not isinstance(data, dict):
            return settings

        settings.dark = bool(data.get("dark", settings.dark))
        settings.default_version = str(data.get("default_version") or settings.default_version)
        settings.default_loader = str(data.get("default_loader") or settings.default_loader)
        settings.output_folder = native_path(data.get("output_folder"))
        settings.cache_dir = native_path(data.get("cache_dir")) or default_cache_dir()
        try:
            settings.download_workers = max(1, min(int(data.get("download_workers", 8)), 16))
        except (TypeError, ValueError):
            settings.download_workers = 8
        built = data.get("built_outputs")
        settings.built_outputs = [p for p in map(native_path, built) if p] if isinstance(built, list) else []
        settings.options = BuildOptions.from_dict(data.get("options"))
        return settings

    def save(self, path: str = "") -> None:
        path = path or settings_file()
        payload = asdict(self)
        payload["options"] = self.options.to_dict()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2)
        except OSError:
            pass  # a read-only folder should not stop the app from closing
