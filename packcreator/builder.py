"""Turn a client modpack into a folder you can drop on a server.

The build runs in five passes:

  1. stage      unpack the archive (or point straight at the folder)
  2. copy       merge overrides/ and server-overrides/ into the output root
  3. download   fetch every mod the pack index only references by URL
  4. clean      drop client-only jars and duplicate mods
  5. finish     write starter files, notes, a report, and optionally a zip

None of this touches Qt, so it can run on a worker thread or under pytest.
"""

import hashlib
import os
import re
import shutil
import tempfile
import threading
import zipfile
from datetime import datetime, timezone

from .downloader import Downloader
from .models import BuildOptions, BuildResult, PackInfo
from .modmeta import CLIENT, inspect_jar
from .parsers import MODRINTH_INDEX, CURSEFORGE_MANIFEST, normalise, safe_extract

# Junk that should never end up in a build, client or server.
JUNK_DIRS = {"logs", "crash-reports", ".mixin.out", ".fabric", "__macosx", ".git", ".idea"}
JUNK_FILES = {".ds_store", "thumbs.db", "desktop.ini"}

# Dropped only when "server pack mode" is on. These are the folders a dedicated
# server never reads.
CLIENT_DIRS = {
    "resourcepacks", "shaderpacks", "shaders", "clientmods", "client",
    "screenshots", "saves", "emotes", "essential", "replay_recordings",
}
CLIENT_FILES = {
    "options.txt", "optionsof.txt", "optionsshaders.txt", "servers.dat",
    "servers.dat_old", "hotbar.nbt", "realms_persistence.json", "launcher_profiles.json",
}

# Index files describe the source pack, not the server, so they stay out of the
# output. Their contents are summarised in BUILD_REPORT.md instead.
INDEX_FILES = {MODRINTH_INDEX.lower(), CURSEFORGE_MANIFEST.lower(), "index.json"}

OVERRIDE_DIRS = ("overrides", "server-overrides", "client-overrides")

PHASES = {
    "stage": (0, 12),
    "copy": (12, 38),
    "download": (38, 84),
    "clean": (84, 92),
    "finish": (92, 100),
}


class BuildCancelled(Exception):
    pass


def _version_key(text: str):
    """Sort key that treats digit runs as numbers, so 1.10 > 1.9."""
    return [int(part) if part.isdigit() else part.lower()
            for part in re.split(r"(\d+)", text or "") if part]


def _sha1(path: str) -> str:
    digest = hashlib.sha1()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def _human(size: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


class PackBuilder:
    def __init__(
        self,
        info: PackInfo,
        output_path: str,
        options: BuildOptions,
        pack_name: str = "",
        minecraft_version: str = "",
        loader: str = "",
        cache_dir: str = "",
        workers: int = 8,
        overwrite_confirmed: bool = False,
        on_progress=None,
        on_log=None,
        cancel: threading.Event | None = None,
    ):
        self.info = info
        self.output_path = os.path.abspath(output_path)
        self.options = options
        self.pack_name = pack_name or info.name or "MyPack"
        self.minecraft_version = minecraft_version or info.minecraft_version or "unknown"
        self.loader = loader or info.loader or "unknown"
        self.cache_dir = cache_dir
        self.workers = workers
        self.overwrite_confirmed = overwrite_confirmed
        self.cancel = cancel or threading.Event()
        self._on_progress = on_progress
        self._on_log = on_log
        self._override_names: set[str] = set()
        self.result = BuildResult(output_path=self.output_path)

    # -- plumbing ----------------------------------------------------------

    def set_callbacks(self, on_progress=None, on_log=None) -> None:
        """Attach progress/log sinks after construction (used by the UI worker)."""
        self._on_progress = on_progress
        self._on_log = on_log

    def log(self, message: str, level: str = "info") -> None:
        if self._on_log is not None:
            self._on_log(level, message)

    def progress(self, phase: str, fraction: float, text: str) -> None:
        start, end = PHASES[phase]
        value = int(start + (end - start) * max(0.0, min(1.0, fraction)))
        if self._on_progress is not None:
            self._on_progress(value, text)

    def _check_cancel(self) -> None:
        if self.cancel.is_set():
            raise BuildCancelled()

    def warn(self, message: str) -> None:
        self.result.warnings.append(message)
        self.log(message, "warn")

    def fail(self, message: str) -> None:
        self.result.failures.append(message)
        self.log(message, "error")

    # -- filtering ---------------------------------------------------------

    def keep(self, rel_path: str) -> tuple[bool, str]:
        """Decide whether a relative path belongs in the output.

        This is a deny-list on purpose. The previous allow-list silently threw
        away anything it did not recognise, which is how packs ended up missing
        their scripts, worlds and loader libraries.
        """
        lowered = normalise(rel_path).lower()
        if not lowered:
            return False, "empty path"

        parts = lowered.split("/")
        filename = parts[-1]

        if filename in JUNK_FILES:
            return False, "junk file"
        if any(part in JUNK_DIRS for part in parts[:-1]):
            return False, "junk folder"
        if filename in INDEX_FILES and len(parts) == 1:
            return False, "pack index"
        if filename.endswith(".part"):
            return False, "partial download"

        if self.options.server_mode:
            if parts[0] in CLIENT_DIRS:
                return False, "client-only folder"
            if len(parts) == 1 and filename in CLIENT_FILES:
                return False, "client-only file"

        return True, ""

    # -- 1. staging --------------------------------------------------------

    def _stage(self) -> tuple[str, str]:
        """Return (root to read from, temp dir to delete afterwards)."""
        source = self.info.source_path

        if os.path.isdir(source):
            self.progress("stage", 1.0, "Reading pack folder")
            self.log(f"Source folder: {source}")
            return source, ""

        staging = tempfile.mkdtemp(prefix="pcs_stage_")
        self.log(f"Unpacking {os.path.basename(source)}")
        with zipfile.ZipFile(source, "r") as archive:
            members = [i for i in archive.infolist() if not i.filename.endswith("/")]
            total = max(1, len(members))
            for index, info in enumerate(members, 1):
                self._check_cancel()
                safe_extract(archive, staging, [info])
                if index % 25 == 0 or index == total:
                    self.progress("stage", index / total, f"Unpacking {index}/{total} files")

        root = self._descend_single_dir(staging)
        return root, staging

    @staticmethod
    def _descend_single_dir(path: str) -> str:
        """Unwrap `MyPack/mods/...` style archives down to the real root."""
        current = path
        for _ in range(4):
            entries = os.listdir(current)
            if len(entries) != 1:
                return current
            only = os.path.join(current, entries[0])
            if not os.path.isdir(only):
                return current
            current = only
        return current

    # -- 2. copying --------------------------------------------------------

    def _layers(self, root: str) -> list[tuple[str, str]]:
        """Source directories in the order they should be merged."""
        present = {name.lower(): name for name in os.listdir(root) if os.path.isdir(os.path.join(root, name))}
        override_names = {present[n] for n in OVERRIDE_DIRS if n in present}

        layers: list[tuple[str, str]] = [(root, "base")]
        if self.options.include_overrides:
            for name in OVERRIDE_DIRS:
                if name not in present:
                    continue
                if name == "client-overrides" and self.options.server_mode:
                    self.log("Skipping client-overrides/ (server pack mode)")
                    continue
                if name == "server-overrides" and not self.options.server_mode:
                    continue
                layers.append((os.path.join(root, present[name]), present[name]))
        elif override_names:
            self.warn("Overrides are present but 'Apply overrides' is switched off.")

        self._override_names = override_names
        return layers

    def _copy_layers(self, root: str) -> None:
        layers = self._layers(root)
        skip_top = {n.lower() for n in self._override_names}

        plan: list[tuple[str, str]] = []
        for source_dir, label in layers:
            for current, dirs, files in os.walk(source_dir):
                rel_dir = normalise(os.path.relpath(current, source_dir))
                rel_dir = "" if rel_dir == "." else rel_dir

                if label == "base" and not rel_dir:
                    # The overrides folders are merged as their own layers.
                    dirs[:] = [d for d in dirs if d.lower() not in skip_top]

                dirs[:] = [d for d in dirs if d.lower() not in JUNK_DIRS]

                for name in files:
                    rel = f"{rel_dir}/{name}" if rel_dir else name
                    plan.append((os.path.join(current, name), rel))

        total = max(1, len(plan))
        self.log(f"Merging {total} bundled files from {len(layers)} layer(s)")

        for index, (source, rel) in enumerate(plan, 1):
            self._check_cancel()
            allowed, reason = self.keep(rel)
            if not allowed:
                if reason in ("client-only folder", "client-only file"):
                    self.result.skipped_client += 1
                continue
            target = os.path.join(self.output_path, rel.replace("/", os.sep))
            os.makedirs(os.path.dirname(target) or self.output_path, exist_ok=True)
            try:
                shutil.copy2(source, target)
                self.result.copied += 1
            except OSError as exc:
                self.fail(f"Could not copy {rel}: {exc}")
            if index % 50 == 0 or index == total:
                self.progress("copy", index / total, f"Copying {index}/{total} files")

        if self.result.skipped_client:
            self.log(f"Left out {self.result.skipped_client} client-only files", "muted")

    # -- 3. downloading ----------------------------------------------------

    def _download(self) -> None:
        wanted = [
            entry for entry in self.info.files
            if entry.wanted_on_server(self.options.include_optional)
        ] if self.options.server_mode else list(self.info.files)

        if self.options.server_mode:
            client_only = [e for e in self.info.files if e.client_only]
            if client_only:
                self.result.skipped_client += len(client_only)
                self.log(f"Pack index marks {len(client_only)} mods as client-only - not downloading them", "muted")

        if not wanted:
            self.progress("download", 1.0, "No indexed downloads")
            return

        if not self.options.download_mods:
            self.warn(
                f"{len(wanted)} mods are listed in the pack index but downloading is switched off. "
                "The mods folder will be incomplete."
            )
            self.progress("download", 1.0, "Downloads skipped")
            return

        self.log(f"Downloading {len(wanted)} mods from the pack index")
        downloader = Downloader(self.cache_dir, self.workers, self.cancel)

        def report(done: int, total: int, outcome) -> None:
            self.progress("download", done / total, f"Downloading {done}/{total} mods")

        outcomes = downloader.fetch_all(wanted, self.output_path, report)
        self._check_cancel()

        for outcome in outcomes:
            if outcome.ok:
                if outcome.from_cache:
                    self.result.from_cache += 1
                else:
                    self.result.downloaded += 1
            else:
                self.fail(f"{outcome.path}: {outcome.error}")

        cached_note = f" ({self.result.from_cache} from cache)" if self.result.from_cache else ""
        self.log(f"Fetched {self.result.mod_total}/{len(wanted)} mods{cached_note}", "ok")

    # -- 4. cleaning -------------------------------------------------------

    def _mods_dir(self) -> str:
        return os.path.join(self.output_path, "mods")

    def _strip_client_mods(self) -> None:
        mods = self._mods_dir()
        if not os.path.isdir(mods):
            return

        jars = sorted(n for n in os.listdir(mods) if n.lower().endswith(".jar"))
        total = max(1, len(jars))
        removed = []

        for index, name in enumerate(jars, 1):
            self._check_cancel()
            full = os.path.join(mods, name)
            meta = inspect_jar(full)
            if meta.environment == CLIENT:
                try:
                    os.remove(full)
                    removed.append(meta.name or meta.mod_id or name)
                    self.result.skipped_client += 1
                except OSError as exc:
                    self.warn(f"Could not remove client mod {name}: {exc}")
            if index % 20 == 0 or index == total:
                self.progress("clean", 0.5 * index / total, f"Checking mods {index}/{total}")

        if removed:
            preview = ", ".join(sorted(removed)[:6])
            more = f" (+{len(removed) - 6} more)" if len(removed) > 6 else ""
            self.log(f"Removed {len(removed)} client-only mods: {preview}{more}", "ok")

    def _dedupe_mods(self) -> None:
        mods = self._mods_dir()
        if not os.path.isdir(mods):
            return

        jars = sorted(n for n in os.listdir(mods) if n.lower().endswith(".jar"))
        by_hash: dict[str, str] = {}
        by_mod_id: dict[str, tuple[str, str]] = {}
        removed = 0

        for index, name in enumerate(jars, 1):
            self._check_cancel()
            self.progress("clean", 0.5 + 0.5 * index / max(1, len(jars)), f"Checking duplicates {index}/{len(jars)}")
            full = os.path.join(mods, name)
            if not os.path.isfile(full):
                continue

            try:
                digest = _sha1(full)
            except OSError:
                continue

            if digest in by_hash:
                os.remove(full)
                removed += 1
                self.log(f"Removed duplicate file {name} (identical to {by_hash[digest]})", "muted")
                continue
            by_hash[digest] = name

            meta = inspect_jar(full)
            if not meta.mod_id:
                continue

            previous = by_mod_id.get(meta.mod_id)
            if previous is None:
                by_mod_id[meta.mod_id] = (name, meta.version)
                continue

            old_name, old_version = previous
            keep_new = _version_key(meta.version or name) > _version_key(old_version or old_name)
            loser = old_name if keep_new else name
            try:
                os.remove(os.path.join(mods, loser))
                removed += 1
                winner = name if keep_new else old_name
                self.log(f"Removed older copy of '{meta.mod_id}': {loser} (kept {winner})", "muted")
            except OSError:
                continue
            if keep_new:
                by_mod_id[meta.mod_id] = (name, meta.version)

        self.result.removed_duplicates = removed
        if removed:
            self.log(f"Removed {removed} duplicate mods", "ok")

    # -- 5. finishing ------------------------------------------------------

    def _write(self, name: str, text: str, newline: str = "\n") -> None:
        try:
            with open(os.path.join(self.output_path, name), "w", encoding="utf-8", newline=newline) as handle:
                handle.write(text)
        except OSError as exc:
            self.fail(f"Could not write {name}: {exc}")

    def _write_beside(self, suffix: str, text: str) -> str:
        """Write a file next to the output folder rather than inside it.

        Reports are for the person running the build, not for the server, so
        they must not end up in the folder that gets uploaded.
        """
        path = f"{self.output_path}-{suffix}"
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
            return path
        except OSError as exc:
            self.fail(f"Could not write {os.path.basename(path)}: {exc}")
            return ""

    def _starter_files(self) -> None:
        eula = os.path.join(self.output_path, "eula.txt")
        if not os.path.exists(eula):
            self._write("eula.txt", (
                "# Set this to true once you have read and accepted the Minecraft EULA:\n"
                "# https://aka.ms/MinecraftEULA\n"
                "eula=false\n"
            ))

        properties = os.path.join(self.output_path, "server.properties")
        if not os.path.exists(properties):
            self._write("server.properties", (
                f"# Generated by Pack Creator Studio for {self.pack_name}\n"
                "motd=A Minecraft server\n"
                "server-port=25565\n"
                "max-players=20\n"
                "online-mode=true\n"
                "view-distance=10\n"
                "simulation-distance=10\n"
                "allow-flight=true\n"
                "enable-command-block=false\n"
                "spawn-protection=0\n"
            ))

        jar_hint = self._launch_hint()
        # Batch files need CRLF; newline="" stops Python translating it again.
        self._write("start.bat", (
            "@echo off\r\n"
            f"REM {self.pack_name} - {self.loader} {self.minecraft_version}\r\n"
            "REM Adjust -Xmx to the amount of RAM you want to give the server.\r\n"
            f"REM {jar_hint}\r\n"
            "java -Xms2G -Xmx6G -jar server.jar nogui\r\n"
            "pause\r\n"
        ), newline="")
        self._write("start.sh", (
            "#!/usr/bin/env bash\n"
            f"# {self.pack_name} - {self.loader} {self.minecraft_version}\n"
            "# Adjust -Xmx to the amount of RAM you want to give the server.\n"
            f"# {jar_hint}\n"
            "java -Xms2G -Xmx6G -jar server.jar nogui\n"
        ))

        script = os.path.join(self.output_path, "start.sh")
        try:
            os.chmod(script, 0o755)
        except OSError:
            pass

    def _launch_hint(self) -> str:
        loader = (self.loader or "").lower()
        if loader in ("neoforge", "forge"):
            return (
                f"Run the {self.loader} {self.loader_version_hint()} installer with --installServer first, "
                "then launch the run script it creates instead of server.jar."
            )
        if loader == "fabric":
            return "Download the Fabric server launcher jar and rename it to server.jar."
        if loader == "quilt":
            return "Download the Quilt server launcher jar and rename it to server.jar."
        if loader in ("paper", "purpur"):
            return f"Download the {self.loader} {self.minecraft_version} jar and rename it to server.jar."
        return "Place the server jar for your loader next to this script as server.jar."

    def loader_version_hint(self) -> str:
        return self.info.loader_version or "(latest)"

    def _install_notes(self) -> None:
        lines = [
            f"# {self.pack_name}",
            "",
            f"- Minecraft: `{self.minecraft_version}`",
            f"- Loader: `{self.loader} {self.info.loader_version}`".rstrip(),
            f"- Built: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
            "",
            "## Install",
            "",
            "1. Upload this whole folder to your server.",
            f"2. {self._launch_hint()}",
            "3. Open `eula.txt` and set `eula=true` if you accept the Minecraft EULA.",
            "4. Check `server.properties` and set the port, MOTD and player limit you want.",
            "5. Start the server with `start.sh` (Linux) or `start.bat` (Windows).",
            "",
            "## Notes",
            "",
            "- Client-only mods and resource/shader packs were left out on purpose.",
            "- Players still need the matching *client* pack to join.",
        ]
        if self.info.unresolved:
            lines += ["- Some mods could not be downloaded automatically; see the missing-mods list."]
        self._write("INSTALL.md", "\n".join(lines) + "\n")

    def _missing_mods(self) -> None:
        if not self.info.unresolved:
            return
        lines = [
            f"# Mods you still need to add to {self.pack_name}",
            "",
            "CurseForge packs reference mods by numeric id, and CurseForge only hands out",
            "download links through an API key. Download these manually and drop them in the",
            f"`mods/` folder of `{os.path.basename(self.output_path)}` before uploading it.",
            "",
            "| Project | File | Required | Link |",
            "| --- | --- | --- | --- |",
        ]
        for entry in self.info.unresolved:
            required = "yes" if entry.required else "optional"
            lines.append(f"| {entry.project_id} | {entry.file_id} | {required} | {entry.file_url} |")

        self.result.missing_path = self._write_beside("missing-mods.md", "\n".join(lines) + "\n")
        self.result.unresolved = len(self.info.unresolved)
        self.warn(
            f"{len(self.info.unresolved)} CurseForge mods must be downloaded by hand "
            f"(listed in {os.path.basename(self.result.missing_path)})."
        )

    def _report(self) -> None:
        mods = self._mods_dir()
        jar_count = len([n for n in os.listdir(mods) if n.lower().endswith(".jar")]) if os.path.isdir(mods) else 0
        result = self.result

        lines = [
            "# Build report",
            "",
            f"- Pack: **{self.pack_name}**",
            f"- Source: `{self.info.source_path}`",
            f"- Source type: {self.info.kind_label}",
            f"- Minecraft: {self.minecraft_version}",
            f"- Loader: {self.loader} {self.info.loader_version}".rstrip(),
            f"- Built: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
            "",
            "## Contents",
            "",
            f"- Mods in `mods/`: {jar_count}",
            f"- Files copied from the pack: {result.copied}",
            f"- Mods downloaded: {result.downloaded}",
            f"- Mods reused from cache: {result.from_cache}",
            f"- Client-only items left out: {result.skipped_client}",
            f"- Duplicate mods removed: {result.removed_duplicates}",
        ]

        if result.warnings:
            lines += ["", "## Warnings", ""] + [f"- {w}" for w in result.warnings]
        if result.failures:
            lines += ["", "## Failures", ""] + [f"- {f}" for f in result.failures]
        if self.info.notes:
            lines += ["", "## Source notes", ""] + [f"- {n}" for n in self.info.notes]

        lines += [
            "",
            "## Options used",
            "",
        ] + [f"- {key.replace('_', ' ')}: {'on' if value else 'off'}"
             for key, value in sorted(self.options.to_dict().items())]

        self.result.report_path = self._write_beside("build-report.md", "\n".join(lines) + "\n")

    def _compress(self) -> None:
        base = os.path.join(os.path.dirname(self.output_path), os.path.basename(self.output_path))
        archive_path = base + ".zip"
        if os.path.exists(archive_path):
            try:
                os.remove(archive_path)
            except OSError as exc:
                self.fail(f"Could not replace {archive_path}: {exc}")
                return

        self.progress("finish", 0.6, "Creating archive")
        try:
            shutil.make_archive(base, "zip", self.output_path)
        except OSError as exc:
            self.fail(f"Could not create the archive: {exc}")
            return

        self.result.archive_path = archive_path
        self.log(f"Archive written: {archive_path} ({_human(os.path.getsize(archive_path))})", "ok")

    # -- entry point -------------------------------------------------------

    def _protected_paths(self) -> set[str]:
        """Folders we refuse to wipe, however the user spells them."""
        home = os.path.expanduser("~")
        names = ("", "Desktop", "Downloads", "Documents", "Pictures", "Music", "Videos", "OneDrive")
        paths = {os.path.normcase(os.path.abspath(os.path.join(home, n))) for n in names}
        drive = os.path.splitdrive(self.output_path)[0]
        if drive:
            paths.add(os.path.normcase(drive + os.sep))
        for variable in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "PUBLIC"):
            value = os.environ.get(variable)
            if value:
                paths.add(os.path.normcase(os.path.abspath(value)))
        return paths

    def _looks_like_our_output(self, path: str) -> bool:
        """Does this folder look like a pack we previously built into?

        Nothing is stamped into the output any more - it has to stay clean
        enough to upload straight to a host - so this goes on pack shape.
        """
        markers = ("mods", "config", "INSTALL.md", "defaultconfigs")
        return any(os.path.exists(os.path.join(path, marker)) for marker in markers)

    def _prepare_output(self) -> None:
        source = os.path.abspath(self.info.source_path)
        output = self.output_path

        if os.path.normcase(output) in self._protected_paths():
            raise ValueError(
                f"Refusing to build into '{output}'. Choose a dedicated subfolder such as "
                f"'{os.path.join(output, 'server-pack')}'."
            )

        if os.path.isdir(source):
            try:
                if os.path.commonpath([source, output]) == source:
                    raise ValueError(
                        "The output folder is inside the source pack folder. Pick a different output folder."
                    )
            except ValueError as exc:
                # commonpath() also raises for paths on different drives, which is fine.
                if "output folder is inside" in str(exc):
                    raise

        if os.path.isdir(output) and os.listdir(output):
            if not (self.overwrite_confirmed or self._looks_like_our_output(output)):
                raise ValueError(
                    f"'{output}' already has files in it and was not built by Pack Creator Studio. "
                    "Pick an empty folder, or confirm the overwrite."
                )
            shutil.rmtree(output)
        elif os.path.isfile(output):
            os.remove(output)

        os.makedirs(output, exist_ok=True)

    def run(self) -> BuildResult:
        staging = ""
        try:
            self._prepare_output()

            root, staging = self._stage()
            self._check_cancel()

            self._copy_layers(root)
            self._check_cancel()

            self._download()
            self._check_cancel()

            if self.options.server_mode and self.options.strip_client_mods:
                self._strip_client_mods()
            if self.options.dedupe:
                self._dedupe_mods()
            self._check_cancel()

            self.progress("finish", 0.1, "Finishing up")
            if self.options.extra_files:
                if self.options.server_mode:
                    self._starter_files()
                self._install_notes()
            self._missing_mods()
            if self.options.write_report:
                self._report()

            if self.options.compress:
                self._compress()

            self.progress("finish", 1.0, "Done")
            self.result.ok = not self.result.failures
            mods = self._mods_dir()
            jars = len([n for n in os.listdir(mods) if n.lower().endswith(".jar")]) if os.path.isdir(mods) else 0

            if self.result.ok:
                self.result.message = (
                    f"Server pack ready to upload: {jars} mods in {self.output_path}"
                )
            else:
                self.result.message = (
                    f"Built with {len(self.result.failures)} problem(s): {jars} mods in {self.output_path}"
                )

        except BuildCancelled:
            self.result.ok = False
            self.result.cancelled = True
            self.result.message = "Build cancelled."
            self.log("Build cancelled.", "warn")
        except Exception as exc:
            self.result.ok = False
            self.result.message = f"Build failed: {exc}"
            self.fail(str(exc))
        finally:
            if staging:
                shutil.rmtree(staging, ignore_errors=True)

        return self.result
