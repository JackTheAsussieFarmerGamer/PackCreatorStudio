"""Tests for the pack parsing and build pipeline.

Nothing here needs Qt - the whole pipeline is plain Python on purpose.
Run with:  python -m unittest discover -v
"""

import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import zipfile
from unittest import mock

from packcreator.builder import PackBuilder, _version_key
from packcreator.downloader import Downloader
from packcreator.models import BuildOptions, PackFile, PackInfo
from packcreator.modmeta import CLIENT, inspect_jar
from packcreator import paths
from packcreator.settings import Settings
from packcreator.parsers import PackParseError, archive_root, inspect, is_safe_member, safe_extract


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def write(path: str, text: str = "x") -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return path


def make_jar(path: str, mod_id: str, version: str = "1.0.0", environment: str = "*") -> str:
    """A minimal Fabric mod jar."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("fabric.mod.json", json.dumps({
            "schemaVersion": 1,
            "id": mod_id,
            "name": mod_id.replace("-", " ").title(),
            "version": version,
            "environment": environment,
        }))
        archive.writestr("META-INF/MANIFEST.MF", f"Manifest-Version: 1.0\nName: {mod_id}\n")
    return path


def make_forge_jar(path: str, mod_id: str, client_only: bool = False) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    toml = f'modLoader="javafml"\n\n[[mods]]\nmodId="{mod_id}"\nversion="1.0.0"\n'
    if client_only:
        toml += "clientSideOnly=true\n"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("META-INF/neoforge.mods.toml", toml)
    return path


def make_mrpack(path: str, index: dict, extra_files=None) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("modrinth.index.json", json.dumps(index))
        for name, content in (extra_files or {}).items():
            archive.writestr(name, content)
    return path


DEFAULT_INDEX = {
    "formatVersion": 1,
    "game": "minecraft",
    "versionId": "2.1.0",
    "name": "Test Pack",
    "dependencies": {"minecraft": "1.21.1", "neoforge": "21.1.73"},
    "files": [
        {
            "path": "mods/serverside.jar",
            "hashes": {"sha1": "a" * 40},
            "downloads": ["https://cdn.modrinth.com/data/x/versions/y/serverside.jar"],
            "fileSize": 1024,
            "env": {"client": "required", "server": "required"},
        },
        {
            "path": "mods/shaders-only.jar",
            "hashes": {"sha1": "b" * 40},
            "downloads": ["https://cdn.modrinth.com/data/x/versions/y/shaders-only.jar"],
            "fileSize": 2048,
            "env": {"client": "required", "server": "unsupported"},
        },
    ],
}


class TempCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pcs_test_")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def path(self, *parts) -> str:
        return os.path.join(self.tmp, *parts)

    def build(self, info: PackInfo, options: BuildOptions | None = None, **kwargs):
        output = kwargs.pop("output", self.path("out"))
        builder = PackBuilder(
            info=info,
            output_path=output,
            options=options or BuildOptions(download_mods=False, compress=False),
            cache_dir=self.path("cache"),
            overwrite_confirmed=True,
            **kwargs,
        )
        return builder.run(), output


# ---------------------------------------------------------------------------
# parsing
# ---------------------------------------------------------------------------

class ParserTests(TempCase):
    def test_reads_modrinth_index(self):
        pack = make_mrpack(self.path("test.mrpack"), DEFAULT_INDEX)
        info = inspect(pack)

        self.assertEqual(info.kind, "modrinth")
        self.assertEqual(info.name, "Test Pack")
        self.assertEqual(info.minecraft_version, "1.21.1")
        self.assertEqual(info.loader, "NeoForge")
        self.assertEqual(info.loader_version, "21.1.73")
        self.assertEqual(len(info.files), 2)
        self.assertEqual(info.server_file_count, 1)
        self.assertEqual(info.client_only_count, 1)

    def test_reads_curseforge_manifest(self):
        manifest = {
            "manifestType": "minecraftModpack",
            "name": "CF Pack",
            "version": "1.4",
            "minecraft": {"version": "1.20.1", "modLoaders": [{"id": "forge-47.2.0", "primary": True}]},
            "files": [{"projectID": 238222, "fileID": 4712124, "required": True}],
        }
        pack = self.path("cf.zip")
        with zipfile.ZipFile(pack, "w") as archive:
            archive.writestr("manifest.json", json.dumps(manifest))
            archive.writestr("overrides/config/thing.toml", "a=1")

        info = inspect(pack)
        self.assertEqual(info.kind, "curseforge")
        self.assertEqual(info.loader, "Forge")
        self.assertEqual(info.loader_version, "47.2.0")
        self.assertEqual(info.minecraft_version, "1.20.1")
        self.assertEqual(len(info.unresolved), 1)
        self.assertEqual(info.unresolved[0].project_id, "238222")

    def test_reads_plain_zip(self):
        pack = self.path("plain.zip")
        with zipfile.ZipFile(pack, "w") as archive:
            archive.writestr("mods/a.jar", "jar")
            archive.writestr("config/a.toml", "a=1")

        info = inspect(pack)
        self.assertEqual(info.kind, "zip")
        self.assertEqual(info.name, "plain")

    def test_reads_folder(self):
        write(self.path("packdir", "config", "a.toml"), "a=1")
        make_jar(self.path("packdir", "mods", "alpha.jar"), "alpha")

        info = inspect(self.path("packdir"))
        self.assertEqual(info.kind, "folder")
        self.assertEqual(info.name, "packdir")
        self.assertEqual(info.loader, "Fabric")

    def test_rejects_unknown_file(self):
        target = write(self.path("notes.txt"), "hello")
        with self.assertRaises(PackParseError):
            inspect(target)

    def test_rejects_missing_path(self):
        with self.assertRaises(PackParseError):
            inspect(self.path("nope.mrpack"))

    def test_archive_root_detects_wrapper_folder(self):
        self.assertEqual(archive_root(["MyPack/", "MyPack/mods/a.jar"]), "MyPack")
        self.assertEqual(archive_root(["mods/a.jar", "config/b.toml"]), "")
        self.assertEqual(archive_root(["only.jar"]), "")


class ZipSlipTests(TempCase):
    def test_rejects_escaping_members(self):
        self.assertFalse(is_safe_member("../evil.txt"))
        self.assertFalse(is_safe_member("a/../../evil.txt"))
        self.assertFalse(is_safe_member("/etc/passwd"))
        self.assertFalse(is_safe_member("C:/Windows/evil.txt"))
        self.assertTrue(is_safe_member("mods/a.jar"))

    def test_safe_extract_skips_traversal(self):
        pack = self.path("evil.zip")
        with zipfile.ZipFile(pack, "w") as archive:
            archive.writestr("../escaped.txt", "nope")
            archive.writestr("mods/fine.jar", "yes")

        destination = self.path("extracted")
        with zipfile.ZipFile(pack, "r") as archive:
            extracted = safe_extract(archive, destination)

        self.assertEqual(extracted, 1)
        self.assertTrue(os.path.exists(os.path.join(destination, "mods", "fine.jar")))
        self.assertFalse(os.path.exists(self.path("escaped.txt")))


# ---------------------------------------------------------------------------
# jar metadata
# ---------------------------------------------------------------------------

class ModMetaTests(TempCase):
    def test_reads_fabric_metadata(self):
        jar = make_jar(self.path("m", "sodium.jar"), "sodium", "0.5.8", environment="client")
        meta = inspect_jar(jar)
        self.assertEqual(meta.mod_id, "sodium")
        self.assertEqual(meta.version, "0.5.8")
        self.assertEqual(meta.environment, CLIENT)
        self.assertEqual(meta.loader, "Fabric")
        self.assertTrue(meta.client_only)

    def test_reads_neoforge_client_flag(self):
        jar = make_forge_jar(self.path("m", "guiextras.jar"), "guiextras", client_only=True)
        meta = inspect_jar(jar)
        self.assertEqual(meta.mod_id, "guiextras")
        self.assertEqual(meta.loader, "NeoForge")
        self.assertTrue(meta.client_only)

    def test_broken_jar_does_not_raise(self):
        broken = write(self.path("m", "broken.jar"), "not a zip")
        meta = inspect_jar(broken)
        self.assertFalse(meta.client_only)
        self.assertTrue(meta.error)


# ---------------------------------------------------------------------------
# building
# ---------------------------------------------------------------------------

class BuildFilterTests(TempCase):
    def test_keeps_server_content_and_drops_client_folders(self):
        source = self.path("pack")
        make_jar(self.path("pack", "mods", "server_mod.jar"), "servermod")
        write(self.path("pack", "config", "server-common.toml"), "[server]")
        write(self.path("pack", "datapacks", "data.zip"), "data")
        write(self.path("pack", "resourcepacks", "vanilla.zip"), "client")
        write(self.path("pack", "shaderpacks", "complementary.zip"), "shader")
        write(self.path("pack", "options.txt"), "fov:70")
        write(self.path("pack", "logs", "latest.log"), "log")

        result, output = self.build(inspect(source))

        self.assertTrue(result.ok, result.failures)
        self.assertTrue(os.path.exists(os.path.join(output, "mods", "server_mod.jar")))
        self.assertTrue(os.path.exists(os.path.join(output, "config", "server-common.toml")))
        self.assertTrue(os.path.exists(os.path.join(output, "datapacks", "data.zip")))
        self.assertFalse(os.path.exists(os.path.join(output, "resourcepacks")))
        self.assertFalse(os.path.exists(os.path.join(output, "shaderpacks")))
        self.assertFalse(os.path.exists(os.path.join(output, "options.txt")))
        self.assertFalse(os.path.exists(os.path.join(output, "logs")))

    def test_keeps_unrecognised_server_content(self):
        """The old allow-list silently dropped anything it did not know about."""
        write(self.path("pack", "kubejs", "server_scripts", "recipes.js"), "// js")
        write(self.path("pack", "world", "level.dat"), "nbt")
        write(self.path("pack", "libraries", "net", "loader.jar"), "lib")
        write(self.path("pack", "packmenu", "custom.dat"), "data")

        _result, output = self.build(inspect(self.path("pack")))

        self.assertTrue(os.path.exists(os.path.join(output, "kubejs", "server_scripts", "recipes.js")))
        self.assertTrue(os.path.exists(os.path.join(output, "world", "level.dat")))
        self.assertTrue(os.path.exists(os.path.join(output, "libraries", "net", "loader.jar")))
        self.assertTrue(os.path.exists(os.path.join(output, "packmenu", "custom.dat")))

    def test_does_not_drop_files_merely_named_client(self):
        write(self.path("pack", "config", "clientside-common.toml"), "[client]")
        make_jar(self.path("pack", "mods", "clientcommands.jar"), "clientcommands")

        _result, output = self.build(inspect(self.path("pack")))

        self.assertTrue(os.path.exists(os.path.join(output, "config", "clientside-common.toml")))
        self.assertTrue(os.path.exists(os.path.join(output, "mods", "clientcommands.jar")))


class OverrideTests(TempCase):
    def test_overrides_are_flattened_into_the_root(self):
        pack = make_mrpack(self.path("p.mrpack"), DEFAULT_INDEX, {
            "overrides/config/base.toml": "base=1",
            "overrides/mods/bundled.jar": "jar",
        })

        _result, output = self.build(inspect(pack))

        self.assertTrue(os.path.exists(os.path.join(output, "config", "base.toml")))
        self.assertTrue(os.path.exists(os.path.join(output, "mods", "bundled.jar")))
        self.assertFalse(os.path.exists(os.path.join(output, "overrides")))

    def test_server_overrides_win_over_overrides(self):
        pack = make_mrpack(self.path("p.mrpack"), DEFAULT_INDEX, {
            "overrides/config/shared.toml": "side=client",
            "server-overrides/config/shared.toml": "side=server",
            "client-overrides/config/only-client.toml": "nope",
        })

        _result, output = self.build(inspect(pack))

        with open(os.path.join(output, "config", "shared.toml"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "side=server")
        self.assertFalse(os.path.exists(os.path.join(output, "config", "only-client.toml")))

    def test_wrapper_folder_is_unwrapped(self):
        pack = self.path("wrapped.zip")
        with zipfile.ZipFile(pack, "w") as archive:
            archive.writestr("MyPack/mods/a.jar", "jar")
            archive.writestr("MyPack/config/a.toml", "a=1")

        _result, output = self.build(inspect(pack))

        self.assertTrue(os.path.exists(os.path.join(output, "mods", "a.jar")))
        self.assertFalse(os.path.exists(os.path.join(output, "MyPack")))


class CleanupTests(TempCase):
    def test_removes_client_only_mods_by_metadata(self):
        make_jar(self.path("pack", "mods", "sodium.jar"), "sodium", environment="client")
        make_jar(self.path("pack", "mods", "carpet.jar"), "carpet", environment="*")
        make_forge_jar(self.path("pack", "mods", "hudtweaks.jar"), "hudtweaks", client_only=True)

        result, output = self.build(inspect(self.path("pack")))

        mods = os.path.join(output, "mods")
        self.assertTrue(os.path.exists(os.path.join(mods, "carpet.jar")))
        self.assertFalse(os.path.exists(os.path.join(mods, "sodium.jar")))
        self.assertFalse(os.path.exists(os.path.join(mods, "hudtweaks.jar")))
        self.assertGreaterEqual(result.skipped_client, 2)

    def test_keeps_client_mods_when_option_is_off(self):
        make_jar(self.path("pack", "mods", "sodium.jar"), "sodium", environment="client")

        options = BuildOptions(download_mods=False, strip_client_mods=False)
        _result, output = self.build(inspect(self.path("pack")), options)

        self.assertTrue(os.path.exists(os.path.join(output, "mods", "sodium.jar")))

    def test_removes_older_copy_of_the_same_mod(self):
        make_jar(self.path("pack", "mods", "alpha-1.2.0.jar"), "alpha", "1.2.0")
        make_jar(self.path("pack", "mods", "alpha-1.10.0.jar"), "alpha", "1.10.0")

        result, output = self.build(inspect(self.path("pack")))

        remaining = sorted(os.listdir(os.path.join(output, "mods")))
        self.assertEqual(remaining, ["alpha-1.10.0.jar"])
        self.assertEqual(result.removed_duplicates, 1)

    def test_version_key_orders_numerically(self):
        self.assertGreater(_version_key("1.10.0"), _version_key("1.2.0"))
        self.assertGreater(_version_key("2.0.0"), _version_key("1.99.9"))


class OutputTests(TempCase):
    def test_output_holds_only_pack_content_by_default(self):
        """What you upload to a host must be pack files and nothing else."""
        make_jar(self.path("pack", "mods", "carpet.jar"), "carpet")
        write(self.path("pack", "config", "carpet.conf"), "a=1")

        result, output = self.build(inspect(self.path("pack")))

        self.assertTrue(result.ok, result.failures)
        self.assertEqual(sorted(os.listdir(output)), ["config", "mods"])
        for generated in ("eula.txt", "server.properties", "start.bat", "start.sh",
                          "INSTALL.md", "BUILD_REPORT.md", "MISSING_MODS.md", ".packcreator"):
            self.assertFalse(os.path.exists(os.path.join(output, generated)), generated)

    def test_report_lands_next_to_the_pack_not_inside_it(self):
        make_jar(self.path("pack", "mods", "carpet.jar"), "carpet")

        result, output = self.build(inspect(self.path("pack")))

        self.assertTrue(result.report_path)
        self.assertTrue(os.path.exists(result.report_path))
        self.assertEqual(os.path.dirname(result.report_path), os.path.dirname(output))
        self.assertNotIn("build-report", os.listdir(output))

    def test_extra_files_are_opt_in(self):
        make_jar(self.path("pack", "mods", "carpet.jar"), "carpet")

        options = BuildOptions(download_mods=False, extra_files=True)
        result, output = self.build(inspect(self.path("pack")), options)

        for name in ("eula.txt", "server.properties", "start.bat", "start.sh", "INSTALL.md"):
            self.assertTrue(os.path.exists(os.path.join(output, name)), name)
        with open(os.path.join(output, "eula.txt"), encoding="utf-8") as handle:
            self.assertIn("eula=false", handle.read())
        self.assertTrue(result.ok)

    def test_existing_server_properties_is_not_overwritten(self):
        write(self.path("pack", "server.properties"), "server-port=25577")

        options = BuildOptions(download_mods=False, extra_files=True)
        _result, output = self.build(inspect(self.path("pack")), options)

        with open(os.path.join(output, "server.properties"), encoding="utf-8") as handle:
            self.assertIn("25577", handle.read())

    def test_writes_missing_mods_for_curseforge(self):
        manifest = {
            "manifestType": "minecraftModpack",
            "name": "CF Pack",
            "minecraft": {"version": "1.20.1", "modLoaders": [{"id": "forge-47.2.0"}]},
            "files": [{"projectID": 1, "fileID": 2, "required": True}],
        }
        pack = self.path("cf.zip")
        with zipfile.ZipFile(pack, "w") as archive:
            archive.writestr("manifest.json", json.dumps(manifest))

        result, output = self.build(inspect(pack))

        self.assertEqual(result.unresolved, 1)
        self.assertTrue(os.path.exists(result.missing_path))
        self.assertEqual(os.path.dirname(result.missing_path), os.path.dirname(output))
        with open(result.missing_path, encoding="utf-8") as handle:
            self.assertIn("curseforge.com", handle.read())

    def test_compresses_when_asked(self):
        make_jar(self.path("pack", "mods", "carpet.jar"), "carpet")

        options = BuildOptions(download_mods=False, compress=True)
        result, output = self.build(inspect(self.path("pack")), options)

        self.assertTrue(result.archive_path.endswith(".zip"))
        self.assertTrue(os.path.exists(result.archive_path))
        with zipfile.ZipFile(result.archive_path) as archive:
            names = archive.namelist()
        self.assertIn("mods/carpet.jar", names)
        self.assertEqual([n for n in names if "report" in n], [], "reports must stay out of the zip")

    def test_index_files_stay_out_of_the_output(self):
        pack = make_mrpack(self.path("p.mrpack"), DEFAULT_INDEX, {"overrides/config/a.toml": "a=1"})
        _result, output = self.build(inspect(pack))
        self.assertFalse(os.path.exists(os.path.join(output, "modrinth.index.json")))


class SafetyTests(TempCase):
    def test_refuses_to_wipe_a_foreign_folder(self):
        make_jar(self.path("pack", "mods", "carpet.jar"), "carpet")
        output = self.path("important")
        write(os.path.join(output, "my_thesis.docx"), "do not delete")

        builder = PackBuilder(
            info=inspect(self.path("pack")),
            output_path=output,
            options=BuildOptions(download_mods=False),
            cache_dir=self.path("cache"),
            overwrite_confirmed=False,
        )
        result = builder.run()

        self.assertFalse(result.ok)
        self.assertIn("already has files", result.message)
        self.assertTrue(os.path.exists(os.path.join(output, "my_thesis.docx")))

    def test_refuses_output_inside_the_source_folder(self):
        make_jar(self.path("pack", "mods", "carpet.jar"), "carpet")

        result, _output = self.build(inspect(self.path("pack")), output=self.path("pack", "out"))

        self.assertFalse(result.ok)
        self.assertIn("inside the source", result.message)

    def test_refuses_protected_folders(self):
        make_jar(self.path("pack", "mods", "carpet.jar"), "carpet")

        result, _output = self.build(inspect(self.path("pack")), output=os.path.expanduser("~"))

        self.assertFalse(result.ok)
        self.assertIn("Refusing to build into", result.message)

    def test_refuses_to_delete_the_source_pack(self):
        pack = make_mrpack(self.path("dl", "pack.mrpack"), DEFAULT_INDEX)
        write(self.path("dl", "photo.txt"), "keep")

        result, _output = self.build(inspect(pack), output=self.path("dl"))

        self.assertFalse(result.ok)
        self.assertIn("inside the output folder", result.message)
        self.assertTrue(os.path.exists(pack))
        self.assertTrue(os.path.exists(self.path("dl", "photo.txt")))

    def test_failed_or_cancelled_build_keeps_the_old_output(self):
        make_jar(self.path("pack", "mods", "carpet.jar"), "carpet")
        info = inspect(self.path("pack"))
        old = write(self.path("out", "mods", "old.jar"), "old")

        cancel = threading.Event()
        cancel.set()
        result, _output = self.build(info, cancel=cancel)
        self.assertTrue(result.cancelled)
        with mock.patch.object(PackBuilder, "_copy_layers", side_effect=OSError("disk full")):
            result, _output = self.build(info)
        self.assertIn("disk full", result.message)

        self.assertTrue(os.path.exists(old))
        self.assertEqual(sorted(os.listdir(self.tmp)), ["cache", "out", "pack"]
                         if os.path.exists(self.path("cache")) else ["out", "pack"])

    def test_old_output_is_restored_when_the_swap_fails(self):
        make_jar(self.path("pack", "mods", "carpet.jar"), "carpet")
        old = write(self.path("out", "mods", "old.jar"), "old")
        real = os.replace

        def flaky(source, target):
            if os.path.basename(source) == "new":
                raise OSError("locked")
            return real(source, target)

        with mock.patch("packcreator.builder.os.replace", side_effect=flaky):
            result, _output = self.build(inspect(self.path("pack")))
        self.assertFalse(result.published)
        self.assertTrue(os.path.exists(old))


class PathTests(TempCase):
    def test_system_and_home_folders_are_protected(self):
        home = os.path.expanduser("~")
        for path in (home, os.path.dirname(home), os.path.join(home, "Downloads"),
                     os.path.abspath(os.sep)):
            self.assertTrue(paths.is_protected(path), path)
        self.assertFalse(paths.is_protected(os.path.join(home, "Downloads", "my-server")))
        self.assertFalse(paths.is_protected(self.path("out")))

    @unittest.skipIf(sys.platform == "win32", "POSIX paths")
    def test_posix_top_level_folders_are_protected(self):
        for path in ("/etc", "/usr", "/home", "/mnt"):
            self.assertTrue(paths.is_protected(path), path)

    def test_paths_from_another_system_are_ignored(self):
        with mock.patch.object(paths.sys, "platform", "linux"):
            self.assertEqual(paths.native_path("C:\\Users\\me\\out"), "")
        with mock.patch.object(paths.sys, "platform", "win32"):
            self.assertEqual(paths.native_path("/home/me/out"), "")
        self.assertEqual(paths.native_path(self.tmp), os.path.normpath(self.tmp))

    def test_settings_round_trip(self):
        target = self.path("new", "settings.json")
        Settings(dark=False, output_folder=self.tmp, built_outputs=[self.path("out")]).save(target)
        loaded = Settings.load(target)
        self.assertFalse(loaded.dark)
        self.assertEqual(loaded.output_folder, os.path.normpath(self.tmp))
        self.assertEqual(loaded.built_outputs, [self.path("out")])


class PackShapeTests(TempCase):
    def test_archive_with_only_mods_keeps_its_mods_folder(self):
        pack = self.path("pack.zip")
        with zipfile.ZipFile(pack, "w") as archive:
            archive.writestr("mods/a.jar", "a")
        _result, output = self.build(inspect(pack))
        self.assertEqual(os.listdir(output), ["mods"])

    def test_mixed_version_styles_do_not_break_the_build(self):
        make_jar(self.path("pack", "mods", "a.jar"), "thing", "1.0")
        make_jar(self.path("pack", "mods", "b.jar"), "thing", "v1.1")
        result, _output = self.build(inspect(self.path("pack")))
        self.assertTrue(result.ok, result.message)

    def test_mods_folder_case_is_normalised(self):
        make_jar(self.path("pack", "Mods", "a.jar"), "a")
        _result, output = self.build(inspect(self.path("pack")))
        self.assertEqual(os.listdir(output), ["mods"])

    def test_pack_name_cannot_add_lines_to_the_start_script(self):
        make_jar(self.path("pack", "mods", "a.jar"), "a")
        _result, output = self.build(
            inspect(self.path("pack")), BuildOptions(download_mods=False, extra_files=True),
            pack_name="Nice\nrm -rf ~\r\ndel *",
        )
        for script in ("start.sh", "start.bat"):
            with open(os.path.join(output, script), encoding="utf-8") as handle:
                for line in handle:
                    self.assertFalse(line.startswith(("rm ", "del ")), line)


class FakeDownloader(Downloader):
    """Downloader with the network swapped for a dict of url -> bytes."""

    payloads: dict[str, bytes] = {}
    calls: list[str] = []

    def _download_to(self, url, target):
        FakeDownloader.calls.append(url)
        body = FakeDownloader.payloads.get(url)
        if body is None:
            raise urllib.error.URLError("404")
        with open(target, "wb") as handle:
            handle.write(body)
        return len(body)


class DownloadTests(TempCase):
    def setUp(self):
        super().setUp()
        FakeDownloader.payloads = {}
        FakeDownloader.calls = []

    def entry(self, body: bytes, url: str = "https://cdn.modrinth.com/data/a/mod.jar",
              extra_urls=(), corrupt=False) -> PackFile:
        digest = hashlib.sha512(b"different" if corrupt else body).hexdigest()
        FakeDownloader.payloads[url] = body
        return PackFile(path="mods/mod.jar", downloads=[url, *extra_urls], sha512=digest, size=len(body))

    def test_downloads_and_verifies(self):
        entry = self.entry(b"jar contents")
        outcome = FakeDownloader(self.path("cache")).fetch_one(entry, self.path("out"))

        self.assertTrue(outcome.ok, outcome.error)
        self.assertFalse(outcome.from_cache)
        with open(self.path("out", "mods", "mod.jar"), "rb") as handle:
            self.assertEqual(handle.read(), b"jar contents")

    def test_second_build_reuses_the_cache(self):
        entry = self.entry(b"jar contents")
        cache = self.path("cache")

        FakeDownloader(cache).fetch_one(entry, self.path("out1"))
        self.assertEqual(len(FakeDownloader.calls), 1)

        outcome = FakeDownloader(cache).fetch_one(entry, self.path("out2"))
        self.assertTrue(outcome.ok)
        self.assertTrue(outcome.from_cache)
        self.assertEqual(len(FakeDownloader.calls), 1, "cache hit should not hit the network")

    def test_checksum_mismatch_is_rejected(self):
        entry = self.entry(b"tampered", corrupt=True)
        outcome = FakeDownloader(self.path("cache")).fetch_one(entry, self.path("out"))

        self.assertFalse(outcome.ok)
        self.assertIn("checksum mismatch", outcome.error)
        self.assertFalse(os.path.exists(self.path("out", "mods", "mod.jar")))

    def test_falls_back_to_the_next_mirror(self):
        body = b"jar contents"
        mirror = "https://github.com/x/releases/mod.jar"
        entry = PackFile(
            path="mods/mod.jar",
            downloads=["https://cdn.modrinth.com/dead.jar", mirror],
            sha512=hashlib.sha512(body).hexdigest(),
        )
        FakeDownloader.payloads[mirror] = body

        outcome = FakeDownloader(self.path("cache")).fetch_one(entry, self.path("out"))

        self.assertTrue(outcome.ok, outcome.error)
        self.assertEqual(len(FakeDownloader.calls), 2)

    def test_cancel_stops_the_batch(self):
        cancel = threading.Event()
        cancel.set()
        entry = self.entry(b"jar contents")

        outcome = FakeDownloader(self.path("cache"), cancel=cancel).fetch_one(entry, self.path("out"))

        self.assertFalse(outcome.ok)
        self.assertEqual(outcome.error, "cancelled")
        self.assertEqual(FakeDownloader.calls, [])


class EndToEndTests(TempCase):
    """The bug this whole rewrite is about: a .mrpack has no mods inside it."""

    def setUp(self):
        super().setUp()
        FakeDownloader.payloads = {}
        FakeDownloader.calls = []

    def test_mrpack_build_actually_contains_the_mods(self):
        server_body = b"server mod jar"
        client_body = b"client mod jar"
        index = {
            "formatVersion": 1,
            "name": "Downloading Pack",
            "versionId": "1.0.0",
            "dependencies": {"minecraft": "1.21.1", "fabric-loader": "0.16.9"},
            "files": [
                {
                    "path": "mods/serverside.jar",
                    "hashes": {"sha512": hashlib.sha512(server_body).hexdigest()},
                    "downloads": ["https://cdn.modrinth.com/data/a/serverside.jar"],
                    "env": {"client": "required", "server": "required"},
                },
                {
                    "path": "mods/clientside.jar",
                    "hashes": {"sha512": hashlib.sha512(client_body).hexdigest()},
                    "downloads": ["https://cdn.modrinth.com/data/b/clientside.jar"],
                    "env": {"client": "required", "server": "unsupported"},
                },
            ],
        }
        FakeDownloader.payloads = {
            "https://cdn.modrinth.com/data/a/serverside.jar": server_body,
            "https://cdn.modrinth.com/data/b/clientside.jar": client_body,
        }

        pack = make_mrpack(self.path("dl.mrpack"), index, {"overrides/config/tweaks.toml": "a=1"})
        info = inspect(pack)
        self.assertEqual(info.loader, "Fabric")

        with mock.patch("packcreator.builder.Downloader", FakeDownloader):
            result, output = self.build(info, BuildOptions(download_mods=True))

        self.assertTrue(result.ok, result.failures)
        self.assertEqual(result.downloaded, 1)

        mods = os.path.join(output, "mods")
        self.assertTrue(os.path.exists(os.path.join(mods, "serverside.jar")),
                        "the server mod should have been downloaded")
        self.assertFalse(os.path.exists(os.path.join(mods, "clientside.jar")),
                         "the client-only mod should have been skipped")
        self.assertTrue(os.path.exists(os.path.join(output, "config", "tweaks.toml")),
                        "overrides should be flattened into the root")

    def test_progress_is_monotonic_and_reaches_100(self):
        make_jar(self.path("pack", "mods", "carpet.jar"), "carpet")
        seen = []

        builder = PackBuilder(
            info=inspect(self.path("pack")),
            output_path=self.path("out"),
            options=BuildOptions(download_mods=False),
            cache_dir=self.path("cache"),
            overwrite_confirmed=True,
            on_progress=lambda value, _text: seen.append(value),
        )
        result = builder.run()

        self.assertTrue(result.ok, result.failures)
        self.assertEqual(seen, sorted(seen), "progress must never go backwards")
        self.assertEqual(seen[-1], 100)


class DownloadPolicyTests(TempCase):
    def test_warns_when_index_mods_are_not_downloaded(self):
        pack = make_mrpack(self.path("p.mrpack"), DEFAULT_INDEX)

        result, _output = self.build(inspect(pack))

        self.assertTrue(any("downloading is switched off" in w for w in result.warnings))

    def test_blocks_downloads_from_unexpected_hosts(self):
        from packcreator.downloader import url_allowed

        self.assertTrue(url_allowed("https://cdn.modrinth.com/data/a/b.jar"))
        self.assertFalse(url_allowed("https://evil.example.com/payload.jar"))
        self.assertFalse(url_allowed("http://cdn.modrinth.com/data/a/b.jar"))

        entry = PackFile(path="mods/x.jar", downloads=["https://evil.example.com/x.jar"])
        outcome = Downloader(self.path("cache")).fetch_one(entry, self.path("dest"))
        self.assertFalse(outcome.ok)
        self.assertIn("not allowed", outcome.error)


if __name__ == "__main__":
    unittest.main(verbosity=2)
