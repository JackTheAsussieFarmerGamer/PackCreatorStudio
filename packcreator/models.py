"""Plain data types shared by the parser, the builder and the UI.

Nothing in here imports Qt, so the whole build pipeline can be unit tested
without spinning up a QApplication.
"""

from dataclasses import dataclass, field, asdict

VERSIONS = [
    "26.4.1", "26.4", "26.3", "26.2", "26.1.2", "26.1.1", "26.1",
    "1.21.11", "1.21.10", "1.21.9", "1.21.8", "1.21.7", "1.21.6", "1.21.5",
    "1.21.4", "1.21.3", "1.21.2", "1.21.1", "1.21",
    "1.20.6", "1.20.4", "1.20.2", "1.20.1",
    "1.19.4", "1.19.2", "1.18.2", "1.17.1",
    "1.16.5", "1.12.2", "1.8.9", "1.7.10",
]

LOADERS = ["NeoForge", "Forge", "Fabric", "Quilt", "Paper", "Purpur", "Vanilla"]

# Environment values used by the Modrinth index format.
REQUIRED = "required"
OPTIONAL = "optional"
UNSUPPORTED = "unsupported"


@dataclass
class PackFile:
    """One entry from a pack index that has to be downloaded."""

    path: str
    downloads: list[str] = field(default_factory=list)
    sha1: str = ""
    sha512: str = ""
    size: int = 0
    client: str = REQUIRED
    server: str = REQUIRED

    def wanted_on_server(self, include_optional: bool = True) -> bool:
        if self.server == UNSUPPORTED:
            return False
        if self.server == OPTIONAL and not include_optional:
            return False
        return True

    @property
    def client_only(self) -> bool:
        return self.server == UNSUPPORTED and self.client != UNSUPPORTED


@dataclass
class UnresolvedFile:
    """A pack entry we know about but cannot download ourselves.

    CurseForge modpacks reference mods by numeric id and the download URLs are
    only available through an API key, so those land here and get written into
    the missing-mods file instead of silently disappearing.
    """

    project_id: str
    file_id: str
    required: bool = True

    @property
    def page_url(self) -> str:
        return f"https://www.curseforge.com/projects/{self.project_id}"

    @property
    def file_url(self) -> str:
        return f"https://www.curseforge.com/projects/{self.project_id}/files/{self.file_id}"


@dataclass
class PackInfo:
    """Everything we managed to learn about a source pack."""

    source_path: str
    kind: str = "folder"  # modrinth | curseforge | zip | folder
    name: str = ""
    pack_version: str = ""
    minecraft_version: str = ""
    loader: str = ""
    loader_version: str = ""
    summary: str = ""
    files: list[PackFile] = field(default_factory=list)
    unresolved: list[UnresolvedFile] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def kind_label(self) -> str:
        return {
            "modrinth": "Modrinth pack (.mrpack)",
            "curseforge": "CurseForge pack (.zip)",
            "zip": "Plain archive (.zip)",
            "folder": "Pack folder",
        }.get(self.kind, self.kind)

    @property
    def server_file_count(self) -> int:
        return sum(1 for entry in self.files if entry.wanted_on_server())

    @property
    def client_only_count(self) -> int:
        return sum(1 for entry in self.files if entry.client_only)


@dataclass
class BuildOptions:
    """The checkbox state from the build page."""

    server_mode: bool = True
    strip_client_mods: bool = True
    include_optional: bool = True
    download_mods: bool = True
    include_overrides: bool = True
    dedupe: bool = True
    # Off by default: managed hosts (Modrinth Servers, Bisect, ...) supply the
    # server jar, eula.txt and server.properties themselves. The output folder
    # should hold pack content only, so it can be uploaded as-is.
    extra_files: bool = False
    # Written NEXT TO the output folder, never inside it.
    write_report: bool = True
    compress: bool = False
    warn_overwrite: bool = True

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data) -> "BuildOptions":
        if not isinstance(data, dict):
            return cls()
        known = {f for f in cls().to_dict()}
        return cls(**{k: bool(v) for k, v in data.items() if k in known})


@dataclass
class BuildResult:
    ok: bool = False
    cancelled: bool = False
    published: bool = False  # the output folder now holds this build
    output_path: str = ""
    archive_path: str = ""
    report_path: str = ""
    missing_path: str = ""
    copied: int = 0
    downloaded: int = 0
    from_cache: int = 0
    skipped_client: int = 0
    removed_duplicates: int = 0
    unresolved: int = 0
    failures: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    message: str = ""

    @property
    def mod_total(self) -> int:
        return self.downloaded + self.from_cache
