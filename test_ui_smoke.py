"""Headless smoke test: build the window, visit every page, toggle the theme.

Runs under the offscreen Qt platform so it works in CI and over SSH.
"""

import atexit
import json
import os
import shutil
import tempfile
import time
import unittest
import zipfile
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Keep the tests away from the settings of whoever is running them.
_config = tempfile.mkdtemp(prefix="pcs_config_")
atexit.register(shutil.rmtree, _config, True)
os.environ["PCS_CONFIG_DIR"] = _config

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QScrollArea  # noqa: E402

from packcreator.models import BuildOptions  # noqa: E402
from packcreator.ui import MainWindow, UploadGuide, human_size, safe_folder_name  # noqa: E402


class UISmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = MainWindow()
        self.addCleanup(self.window.deleteLater)

    def test_every_page_builds_and_shows(self):
        self.assertEqual(self.window.pages.count(), 3)
        for index in range(self.window.pages.count()):
            self.window.show_page(index)
            self.assertEqual(self.window.pages.currentIndex(), index)

    def test_pages_never_clip_content_silently(self):
        """A bigger system font must produce a scrollbar, not a cut-off column."""
        for index in range(self.window.pages.count()):
            scroll = self.window.pages.widget(index).findChild(QScrollArea)
            self.assertEqual(scroll.horizontalScrollBarPolicy(), Qt.ScrollBarAsNeeded)

    def test_options_stack_on_a_narrow_window(self):
        self.window.show()
        for width, columns in ((1240, 3), (780, 1), (1240, 3)):
            self.window.resize(width, 700)
            self.app.processEvents()
            self.assertEqual(self.window.option_grid.property("columns"), columns)
        self.window.hide()

    def test_options_match_the_build_option_fields(self):
        self.assertEqual(sorted(self.window.options), sorted(BuildOptions().to_dict()))
        self.assertIsInstance(self.window.current_options(), BuildOptions)

    def test_theme_toggles_both_ways(self):
        start = self.window.settings.dark
        self.window.toggle_theme()
        self.assertNotEqual(self.window.settings.dark, start)
        self.assertGreater(len(self.window.styleSheet()), 1000)
        self.window.toggle_theme()
        self.assertEqual(self.window.settings.dark, start)

    def test_bad_source_reports_instead_of_raising(self):
        self.window.load_source(os.path.join(os.path.dirname(__file__), "does_not_exist.mrpack"))
        self.assertIsNone(self.window.info)
        self.assertEqual(self.window.status_label.property("role"), "error")

    def guide_text(self, *args, **kwargs) -> str:
        guide = UploadGuide(self.window, *args, **kwargs)
        self.addCleanup(guide.deleteLater)
        return " ".join(child.text() for child in guide.findChildren(QLabel))

    def test_upload_guide_covers_both_cases(self):
        text = self.guide_text("1.21.1", "NeoForge")

        self.assertIn("Minecraft 1.21.1 with NeoForge", text)
        self.assertIn("A server you just bought", text)
        self.assertIn("A server that already has the pack", text)
        self.assertIn("Delete the old mods folder", text)

    def test_upload_guide_falls_back_without_a_detected_version(self):
        text = self.guide_text("", "")
        self.assertIn("same Minecraft version and loader", text)

    def test_server_mode_gates_dependent_options(self):
        self.window.options["server_mode"].setChecked(False)
        self.assertFalse(self.window.options["strip_client_mods"].isEnabled())
        self.window.options["server_mode"].setChecked(True)
        self.assertTrue(self.window.options["strip_client_mods"].isEnabled())


class PackWindowCase(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = MainWindow()
        self.addCleanup(self.window.deleteLater)
        self.tmp = tempfile.mkdtemp(prefix="pcs_lock_")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def make_mrpack(self, name="Locked Pack", minecraft="1.21.1", loader_key="neoforge") -> str:
        path = os.path.join(self.tmp, f"{name}.mrpack")
        index = {
            "formatVersion": 1,
            "name": name,
            "versionId": "1.0.0",
            "dependencies": {"minecraft": minecraft, loader_key: "21.1.73"},
            "files": [],
        }
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("modrinth.index.json", json.dumps(index))
            archive.writestr("overrides/config/a.toml", "a=1")
        return path

    def make_plain_zip(self) -> str:
        path = os.path.join(self.tmp, "plain.zip")
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("config/a.toml", "a=1")
        return path


class FieldLockTests(PackWindowCase):
    """An imported pack decides its own version and loader; you cannot nudge them."""

    def test_importing_a_modrinth_pack_locks_version_and_loader(self):
        self.window.load_source(self.make_mrpack())

        self.assertEqual(self.window.locked_fields, {"version", "loader"})
        self.assertFalse(self.window.version_combo.isEnabled())
        self.assertFalse(self.window.loader_combo.isEnabled())
        self.assertEqual(self.window.version_combo.currentText(), "1.21.1")
        self.assertEqual(self.window.loader_combo.currentText(), "NeoForge")
        # isHidden(), not isVisibleTo(): the build page itself is not the
        # current page here, so nothing on it is "visible" either way.
        self.assertFalse(self.window.lock_note.isHidden())
        self.assertFalse(self.window.unlock_button.isHidden())
        self.assertIn("NeoForge", self.window.lock_note.text())
        self.assertIn("1.21.1", self.window.lock_note.text())

    def test_a_pack_without_metadata_stays_editable(self):
        self.window.load_source(self.make_plain_zip())

        self.assertEqual(self.window.locked_fields, set())
        self.assertTrue(self.window.version_combo.isEnabled())
        self.assertTrue(self.window.loader_combo.isEnabled())
        self.assertTrue(self.window.lock_note.isHidden())
        self.assertTrue(self.window.unlock_button.isHidden())

    def test_loading_a_second_pack_relocks_to_the_new_values(self):
        self.window.load_source(self.make_mrpack())
        self.window.locked_fields.clear()
        self.window._apply_field_lock()

        self.window.load_source(self.make_mrpack("Other", "1.20.1", "fabric-loader"))

        self.assertEqual(self.window.locked_fields, {"version", "loader"})
        self.assertEqual(self.window.version_combo.currentText(), "1.20.1")
        self.assertEqual(self.window.loader_combo.currentText(), "Fabric")

    def test_a_failed_import_releases_the_lock(self):
        self.window.load_source(self.make_mrpack())
        self.window.load_source(os.path.join(self.tmp, "nope.mrpack"))

        self.assertEqual(self.window.locked_fields, set())
        self.assertTrue(self.window.version_combo.isEnabled())

    def test_lock_survives_the_busy_state(self):
        self.window.load_source(self.make_mrpack())
        self.window._set_busy(True)
        self.assertFalse(self.window.version_combo.isEnabled())

        self.window._set_busy(False)
        self.assertFalse(self.window.version_combo.isEnabled(), "still locked after the build")
        self.assertTrue(self.window.pack_name_input.isEnabled())

    def test_build_is_blocked_when_the_choice_contradicts_the_pack(self):
        self.window.load_source(self.make_mrpack())
        self.window.locked_fields.clear()
        self.window.version_combo.setCurrentText("1.20.2")

        with mock.patch.object(QMessageBox, "warning", return_value=QMessageBox.No) as warned:
            self.assertFalse(self.window._confirm_version_mismatch())
        self.assertIn("1.20.2", warned.call_args.args[2])

        with mock.patch.object(QMessageBox, "warning", return_value=QMessageBox.Yes):
            self.assertTrue(self.window._confirm_version_mismatch())

    def test_matching_values_need_no_confirmation(self):
        self.window.load_source(self.make_mrpack())

        with mock.patch.object(QMessageBox, "warning") as warned:
            self.assertTrue(self.window._confirm_version_mismatch())
        warned.assert_not_called()


class BuildFlowTests(PackWindowCase):
    """Drive a build through the window, worker thread included."""

    def run_build(self):
        self.window.start_build()
        deadline = time.monotonic() + 30
        while self.window.thread is not None and time.monotonic() < deadline:
            self.app.processEvents()
        self.assertIsNone(self.window.thread, "build did not finish")

    def test_build_button_needs_a_pack(self):
        self.assertFalse(self.window.build_button.isEnabled())
        self.window.load_source(self.make_mrpack())
        self.assertTrue(self.window.build_button.isEnabled())

    def test_build_fills_the_result_card(self):
        self.window.load_source(self.make_mrpack())
        output = self.window.output_row.text()
        self.assertEqual(output, os.path.join(self.tmp, "Locked-Pack-server"))

        self.run_build()

        self.assertTrue(os.path.isfile(os.path.join(output, "config", "a.toml")))
        self.assertFalse(self.window.result_card.isHidden())
        self.assertEqual(self.window.result_title.text(), "Server pack ready")
        self.assertIn(output, self.window.settings.built_outputs)

    def test_foreign_folder_is_always_confirmed(self):
        self.window.options["warn_overwrite"].setChecked(False)
        self.window.load_source(self.make_mrpack())
        output = self.window.output_row.text()
        os.makedirs(os.path.join(output, "mods"))
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.No) as asked:
            self.window.start_build()
        asked.assert_called_once()
        self.assertTrue(os.path.isdir(os.path.join(output, "mods")))

    def test_rebuilding_our_own_folder_can_skip_the_question(self):
        self.window.options["warn_overwrite"].setChecked(False)
        self.window.load_source(self.make_mrpack())
        self.run_build()
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.No) as asked:
            self.run_build()
            asked.assert_not_called()
            world = os.path.join(self.window.output_row.text(), "world")
            os.makedirs(world)
            open(os.path.join(world, "level.dat"), "w").close()
            self.window.start_build()
            asked.assert_called_once()

    def test_browsing_to_a_full_folder_suggests_a_subfolder(self):
        self.window.load_source(self.make_mrpack())
        self.assertEqual(self.window._output_for(self.tmp), os.path.join(self.tmp, "Locked-Pack-server"))
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(empty)
        self.assertEqual(self.window._output_for(empty), empty)

    def test_output_follows_the_pack_until_edited(self):
        self.window.load_source(self.make_mrpack("One"))
        self.window.load_source(self.make_mrpack("Two"))
        self.assertTrue(self.window.output_row.text().endswith("Two-server"))
        self.window._mark_output_edited()
        self.window.load_source(self.make_mrpack("Three"))
        self.assertTrue(self.window.output_row.text().endswith("Two-server"))


class HelperTests(unittest.TestCase):
    def test_safe_folder_name(self):
        self.assertEqual(safe_folder_name("All the Mods 9"), "All-the-Mods-9")
        self.assertEqual(safe_folder_name('bad:name/with*chars'), "badnamewithchars")
        self.assertEqual(safe_folder_name("   "), "server-pack")
        self.assertEqual(safe_folder_name("CON"), "pack-CON")

    def test_human_size(self):
        self.assertEqual(human_size(512), "512 B")
        self.assertEqual(human_size(2048), "2.0 KB")


if __name__ == "__main__":
    unittest.main(verbosity=2)
