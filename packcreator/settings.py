"""Load and save settings.json next to the app."""

import json
import os
from dataclasses import dataclass, field, asdict

from .downloader import default_cache_dir
from .models import BuildOptions

SETTINGS_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "settings.json"
)


@dataclass
class Settings:
    dark: bool = True
    default_version: str = "1.21.9"
    default_loader: str = "NeoForge"
    output_folder: str = ""
    cache_dir: str = ""
    download_workers: int = 8
    options: BuildOptions = field(default_factory=BuildOptions)

    def __post_init__(self):
        if not self.cache_dir:
            self.cache_dir = default_cache_dir()

    @classmethod
    def load(cls, path: str = SETTINGS_FILE) -> "Settings":
        settings = cls()
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, json.JSONDecodeError):
            return settings

        if not isinstance(data, dict):
            return settings

        settings.dark = bool(data.get("dark", settings.dark))
        settings.default_version = str(data.get("default_version") or settings.default_version)
        settings.default_loader = str(data.get("default_loader") or settings.default_loader)
        settings.output_folder = os.path.normpath(str(data.get("output_folder") or "")) if data.get("output_folder") else ""
        settings.cache_dir = str(data.get("cache_dir") or default_cache_dir())
        try:
            settings.download_workers = max(1, min(int(data.get("download_workers", 8)), 16))
        except (TypeError, ValueError):
            settings.download_workers = 8
        settings.options = BuildOptions.from_dict(data.get("options"))
        return settings

    def save(self, path: str = SETTINGS_FILE) -> None:
        payload = asdict(self)
        payload["options"] = self.options.to_dict()
        try:
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2)
        except OSError:
            pass  # a read-only folder should not stop the app from closing
