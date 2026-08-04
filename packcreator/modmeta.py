"""Read mod metadata straight out of a .jar.

This is how "remove client-only mods" is supposed to work. Guessing from the
file name (the old approach) throws away perfectly good server mods just
because the word "client" appears somewhere in the name, and it misses every
client-only mod that isn't named after its purpose.

Every loader ships a manifest inside the jar that says what it needs:
  * Fabric  -> fabric.mod.json      {"environment": "client"}
  * Quilt   -> quilt.mod.json       {"quilt_loader": {"minecraft": {"environment": "client"}}}
  * NeoForge-> META-INF/neoforge.mods.toml  clientSideOnly = true
  * Forge   -> META-INF/mods.toml            [[mods]] side / clientSideOnly
"""

import json
import re
import zipfile
from dataclasses import dataclass

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - older interpreters
    tomllib = None

CLIENT = "client"
SERVER = "server"
BOTH = "both"
UNKNOWN = "unknown"

_TOML_CANDIDATES = (
    ("META-INF/neoforge.mods.toml", "NeoForge"),
    ("META-INF/mods.toml", "Forge"),
)


@dataclass
class JarMeta:
    mod_id: str = ""
    name: str = ""
    version: str = ""
    environment: str = UNKNOWN
    loader: str = ""
    error: str = ""

    @property
    def client_only(self) -> bool:
        return self.environment == CLIENT


def _normalise_env(value) -> str:
    text = str(value or "").strip().lower()
    if text in ("client", "clientonly", "client_only"):
        return CLIENT
    if text in ("server", "dedicated_server", "serveronly"):
        return SERVER
    if text in ("*", "both", "common"):
        return BOTH
    return UNKNOWN


def _from_fabric(raw: bytes) -> JarMeta:
    data = json.loads(raw.decode("utf-8", "replace"))
    return JarMeta(
        mod_id=str(data.get("id") or ""),
        name=str(data.get("name") or data.get("id") or ""),
        version=str(data.get("version") or ""),
        environment=_normalise_env(data.get("environment", "*")),
        loader="Fabric",
    )


def _from_quilt(raw: bytes) -> JarMeta:
    data = json.loads(raw.decode("utf-8", "replace"))
    loader = data.get("quilt_loader") or {}
    metadata = loader.get("metadata") or {}
    minecraft = data.get("minecraft") or loader.get("minecraft") or {}
    return JarMeta(
        mod_id=str(loader.get("id") or ""),
        name=str(metadata.get("name") or loader.get("id") or ""),
        version=str(loader.get("version") or ""),
        environment=_normalise_env(minecraft.get("environment", "*")),
        loader="Quilt",
    )


def _from_toml(raw: bytes, loader: str) -> JarMeta:
    text = raw.decode("utf-8", "replace")
    meta = JarMeta(environment=UNKNOWN, loader=loader)

    parsed = None
    if tomllib is not None:
        try:
            parsed = tomllib.loads(text)
        except Exception:
            parsed = None

    if isinstance(parsed, dict):
        mods = parsed.get("mods")
        entry = mods[0] if isinstance(mods, list) and mods else {}
        if isinstance(entry, dict):
            meta.mod_id = str(entry.get("modId") or "")
            meta.name = str(entry.get("displayName") or entry.get("modId") or "")
            meta.version = str(entry.get("version") or "")
            if entry.get("clientSideOnly") is True:
                meta.environment = CLIENT
            elif "side" in entry:
                meta.environment = _normalise_env(entry.get("side"))
        if meta.environment == UNKNOWN and parsed.get("clientSideOnly") is True:
            meta.environment = CLIENT
        return meta

    # tomllib missing or the file is malformed: fall back to a targeted scan.
    if re.search(r"^\s*clientSideOnly\s*=\s*true", text, re.IGNORECASE | re.MULTILINE):
        meta.environment = CLIENT
    match = re.search(r'^\s*modId\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if match:
        meta.mod_id = match.group(1)
    match = re.search(r'^\s*version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if match:
        meta.version = match.group(1)
    return meta


def inspect_jar(jar_path: str) -> JarMeta:
    """Return what the jar says about itself. Never raises."""
    try:
        with zipfile.ZipFile(jar_path, "r") as archive:
            names = set(archive.namelist())

            if "fabric.mod.json" in names:
                return _from_fabric(archive.read("fabric.mod.json"))
            if "quilt.mod.json" in names:
                return _from_quilt(archive.read("quilt.mod.json"))
            for candidate, loader in _TOML_CANDIDATES:
                if candidate in names:
                    return _from_toml(archive.read(candidate), loader)
    except (zipfile.BadZipFile, OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        return JarMeta(error=str(exc))
    except Exception as exc:  # a corrupt manifest should never kill a build
        return JarMeta(error=str(exc))

    return JarMeta()
