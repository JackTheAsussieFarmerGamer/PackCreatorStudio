"""Work out what a dropped file or folder actually is.

Supported sources:
  * .mrpack                     Modrinth pack index + overrides
  * .zip with manifest.json     CurseForge modpack export
  * .zip / .mcpack              plain archive holding mods/ config/ ...
  * a folder                    an already extracted pack or a server dir
"""

import json
import os
import shutil
import zipfile

from .models import (
    OPTIONAL,
    REQUIRED,
    UNSUPPORTED,
    PackFile,
    PackInfo,
    UnresolvedFile,
)
from .modmeta import inspect_jar

MODRINTH_INDEX = "modrinth.index.json"
CURSEFORGE_MANIFEST = "manifest.json"

ARCHIVE_SUFFIXES = (".mrpack", ".mcpack", ".zip")

# Dependency key -> display name, in match order.
LOADER_KEYS = (
    ("neoforge", "NeoForge"),
    ("fabric-loader", "Fabric"),
    ("quilt-loader", "Quilt"),
    ("forge", "Forge"),
    ("fabric", "Fabric"),
    ("quilt", "Quilt"),
    ("paper", "Paper"),
    ("purpur", "Purpur"),
)

# Folders that only ever exist inside a pack root; used to find the real root
# when an archive wraps everything in one extra directory.
PACK_MARKER_DIRS = (
    "mods", "config", "defaultconfigs", "overrides", "datapacks", "kubejs",
    "scripts", "plugins", "world", "resourcepacks", "shaderpacks",
)


class PackParseError(Exception):
    """Raised when a source exists but cannot be understood."""


# --------------------------------------------------------------------------
# archive helpers
# --------------------------------------------------------------------------

def normalise(path: str) -> str:
    return path.replace("\\", "/").strip("/")


def is_safe_member(name: str) -> bool:
    """Reject absolute paths and ../ escapes (zip-slip).

    The raw name is checked before normalising, otherwise stripping the leading
    separator would hide "/etc/passwd" behind a innocent-looking relative path.
    """
    if not name:
        return False
    raw = name.replace("\\", "/")
    if raw.startswith("/") or os.path.isabs(name):
        return False
    if len(raw) > 1 and raw[1] == ":":  # drive-relative, e.g. C:/Windows
        return False

    cleaned = normalise(name)
    if not cleaned:
        return False
    return not any(part == ".." for part in cleaned.split("/"))


def safe_extract(archive: zipfile.ZipFile, destination: str, members=None) -> int:
    """Extract members below `destination`, skipping anything that escapes it."""
    os.makedirs(destination, exist_ok=True)
    root = os.path.realpath(destination)
    extracted = 0

    for info in members if members is not None else archive.infolist():
        name = info.filename
        if name.endswith("/") or not is_safe_member(name):
            continue
        target = os.path.realpath(os.path.join(destination, normalise(name)))
        if os.path.commonpath([root, target]) != root:
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with archive.open(info) as source, open(target, "wb") as handle:
            shutil.copyfileobj(source, handle)
        extracted += 1

    return extracted


def archive_root(names) -> str:
    """Return the shared top-level directory of an archive, or "".

    Plenty of packs are zipped as `MyPack/mods/...` rather than `mods/...`.
    """
    tops = set()
    for raw in names:
        cleaned = normalise(raw)
        if not cleaned:
            continue
        head = cleaned.split("/", 1)[0]
        tops.add(head)
        if len(tops) > 1:
            return ""

    if len(tops) != 1:
        return ""

    only = tops.pop()
    if only.lower() in PACK_MARKER_DIRS:
        return ""  # a pack that is nothing but mods/ has no wrapper to strip
    # A single top-level entry is only a wrapper if it is a directory. Explicit
    # directory entries end in "/", so a bare match means it is a file.
    if any(normalise(n) == only and not n.endswith("/") for n in names):
        return ""
    return only


def _strip(name: str, root: str) -> str:
    cleaned = normalise(name)
    if root and cleaned.startswith(root + "/"):
        return cleaned[len(root) + 1:]
    return cleaned


# --------------------------------------------------------------------------
# manifest readers
# --------------------------------------------------------------------------

def _loader_from_dependencies(dependencies) -> tuple[str, str]:
    if not isinstance(dependencies, dict):
        return "", ""
    lowered = {str(k).lower(): v for k, v in dependencies.items()}
    for key, label in LOADER_KEYS:
        if key in lowered:
            return label, str(lowered[key] or "")
    return "", ""


def _env_value(env, key: str) -> str:
    if not isinstance(env, dict):
        return REQUIRED
    value = str(env.get(key, REQUIRED)).lower()
    return value if value in (REQUIRED, OPTIONAL, UNSUPPORTED) else REQUIRED


def parse_modrinth_index(data: dict, source_path: str) -> PackInfo:
    if not isinstance(data, dict):
        raise PackParseError("modrinth.index.json is not a JSON object.")

    dependencies = data.get("dependencies") or {}
    loader, loader_version = _loader_from_dependencies(dependencies)

    info = PackInfo(
        source_path=source_path,
        kind="modrinth",
        name=str(data.get("name") or "").strip(),
        pack_version=str(data.get("versionId") or "").strip(),
        minecraft_version=str(dependencies.get("minecraft") or "").strip(),
        loader=loader,
        loader_version=loader_version,
        summary=str(data.get("summary") or "").strip(),
    )

    for raw in data.get("files") or []:
        if not isinstance(raw, dict):
            continue
        path = normalise(str(raw.get("path") or ""))
        if not path or not is_safe_member(path):
            continue
        hashes = raw.get("hashes") if isinstance(raw.get("hashes"), dict) else {}
        downloads = [str(u) for u in (raw.get("downloads") or []) if str(u).startswith("http")]
        env = raw.get("env")
        info.files.append(PackFile(
            path=path,
            downloads=downloads,
            sha1=str(hashes.get("sha1") or ""),
            sha512=str(hashes.get("sha512") or ""),
            size=int(raw.get("fileSize") or 0),
            client=_env_value(env, "client"),
            server=_env_value(env, "server"),
        ))

    without_url = sum(1 for f in info.files if not f.downloads)
    if without_url:
        info.notes.append(f"{without_url} index entries have no download URL and will be skipped.")

    return info


def parse_curseforge_manifest(data: dict, source_path: str) -> PackInfo:
    if not isinstance(data, dict):
        raise PackParseError("manifest.json is not a JSON object.")

    minecraft = data.get("minecraft") if isinstance(data.get("minecraft"), dict) else {}
    loader = ""
    loader_version = ""
    for entry in minecraft.get("modLoaders") or []:
        if not isinstance(entry, dict):
            continue
        identifier = str(entry.get("id") or "")
        name, _, version = identifier.partition("-")
        for key, label in LOADER_KEYS:
            if name.lower() == key:
                loader, loader_version = label, version
                break
        if loader and entry.get("primary", True):
            break

    info = PackInfo(
        source_path=source_path,
        kind="curseforge",
        name=str(data.get("name") or "").strip(),
        pack_version=str(data.get("version") or "").strip(),
        minecraft_version=str(minecraft.get("version") or "").strip(),
        loader=loader,
        loader_version=loader_version,
        summary=f"by {data['author']}" if data.get("author") else "",
    )

    for raw in data.get("files") or []:
        if not isinstance(raw, dict):
            continue
        project_id = str(raw.get("projectID") or "")
        file_id = str(raw.get("fileID") or "")
        if not project_id or not file_id:
            continue
        info.unresolved.append(UnresolvedFile(
            project_id=project_id,
            file_id=file_id,
            required=bool(raw.get("required", True)),
        ))

    if info.unresolved:
        info.notes.append(
            f"CurseForge lists {len(info.unresolved)} mods by id only. They cannot be "
            "downloaded without a CurseForge API key, so they are listed in a missing-mods file."
        )

    return info


# --------------------------------------------------------------------------
# source inspection
# --------------------------------------------------------------------------

def _guess_loader_from_jars(jar_paths) -> str:
    """Sample a handful of mod jars and see which loader manifest they carry."""
    tally: dict[str, int] = {}
    for jar in jar_paths[:12]:
        meta = inspect_jar(jar)
        if meta.loader:
            tally[meta.loader] = tally.get(meta.loader, 0) + 1
    if not tally:
        return ""
    return max(tally.items(), key=lambda item: item[1])[0]


def _inspect_archive(path: str) -> PackInfo:
    try:
        archive = zipfile.ZipFile(path, "r")
    except zipfile.BadZipFile as exc:
        raise PackParseError(f"This file is not a readable archive ({exc}).") from exc

    with archive:
        names = archive.namelist()
        root = archive_root(names)
        stripped = {_strip(n, root): n for n in names if not n.endswith("/")}

        if MODRINTH_INDEX in stripped:
            raw = archive.read(stripped[MODRINTH_INDEX])
            info = parse_modrinth_index(_load_json(raw, MODRINTH_INDEX), path)
        elif CURSEFORGE_MANIFEST in stripped and _looks_like_curseforge(archive, stripped[CURSEFORGE_MANIFEST]):
            raw = archive.read(stripped[CURSEFORGE_MANIFEST])
            info = parse_curseforge_manifest(_load_json(raw, CURSEFORGE_MANIFEST), path)
        else:
            info = PackInfo(source_path=path, kind="zip")
            top_dirs = {p.split("/", 1)[0] for p in stripped if "/" in p}
            if not top_dirs & set(PACK_MARKER_DIRS):
                info.notes.append(
                    "No mods/ or config/ folder found at the top of this archive; "
                    "everything server-safe inside it will still be copied."
                )

        if not info.name:
            info.name = root or os.path.splitext(os.path.basename(path))[0]

        jar_count = sum(1 for p in stripped if p.startswith("mods/") and p.endswith(".jar"))
        override_jars = sum(
            1 for p in stripped
            if p.endswith(".jar") and "/mods/" in p and p.split("/", 1)[0].endswith("overrides")
        )
        bundled = jar_count + override_jars
        if bundled:
            info.notes.append(f"{bundled} mod jars are bundled inside the archive.")

    return info


def _looks_like_curseforge(archive: zipfile.ZipFile, member: str) -> bool:
    try:
        data = json.loads(archive.read(member).decode("utf-8", "replace"))
    except (json.JSONDecodeError, OSError):
        return False
    return isinstance(data, dict) and (
        data.get("manifestType") == "minecraftModpack" or "modLoaders" in (data.get("minecraft") or {})
    )


def _load_json(raw: bytes, label: str) -> dict:
    try:
        return json.loads(raw.decode("utf-8-sig", "replace"))
    except json.JSONDecodeError as exc:
        raise PackParseError(f"{label} is not valid JSON ({exc}).") from exc


def _inspect_folder(path: str) -> PackInfo:
    index_path = os.path.join(path, MODRINTH_INDEX)
    manifest_path = os.path.join(path, CURSEFORGE_MANIFEST)

    if os.path.isfile(index_path):
        with open(index_path, "rb") as handle:
            info = parse_modrinth_index(_load_json(handle.read(), MODRINTH_INDEX), path)
        info.kind = "modrinth"
    elif os.path.isfile(manifest_path):
        with open(manifest_path, "rb") as handle:
            data = _load_json(handle.read(), CURSEFORGE_MANIFEST)
        if isinstance(data, dict) and (data.get("manifestType") == "minecraftModpack" or "minecraft" in data):
            info = parse_curseforge_manifest(data, path)
        else:
            info = PackInfo(source_path=path, kind="folder")
    else:
        info = PackInfo(source_path=path, kind="folder")

    if not info.name:
        info.name = os.path.basename(os.path.normpath(path)) or "MyPack"

    if not info.loader:
        jars = []
        for mods_dir in ("mods", os.path.join("overrides", "mods"), os.path.join("server-overrides", "mods")):
            full = os.path.join(path, mods_dir)
            if os.path.isdir(full):
                jars += [
                    os.path.join(full, n) for n in sorted(os.listdir(full))
                    if n.lower().endswith(".jar")
                ]
        if jars:
            info.loader = _guess_loader_from_jars(jars)
            info.notes.append(f"{len(jars)} mod jars found in the folder.")
        elif os.path.isdir(os.path.join(path, "plugins")):
            info.loader = "Paper"

    return info


def inspect(path: str) -> PackInfo:
    """Identify a pack source. Raises PackParseError on anything unusable."""
    if not path:
        raise PackParseError("No pack path was given.")
    if not os.path.exists(path):
        raise PackParseError(f"'{path}' does not exist.")

    if os.path.isdir(path):
        return _inspect_folder(path)

    if path.lower().endswith(ARCHIVE_SUFFIXES):
        return _inspect_archive(path)

    raise PackParseError(
        "Unsupported file type. Use a .mrpack, .mcpack or .zip pack, or point at a pack folder."
    )
