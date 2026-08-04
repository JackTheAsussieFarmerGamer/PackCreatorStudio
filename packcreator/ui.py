"""The Pack Creator Studio window."""

import html
import os
import re
import threading

from PySide6.QtCore import QObject, QThread, QUrl, Qt, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import APP_NAME, APP_VERSION
from .builder import PackBuilder
from .models import LOADERS, VERSIONS, BuildOptions, PackInfo
from .parsers import PackParseError, inspect
from .settings import Settings
from .theme import app_icon, palette_for, stylesheet
from .widgets import Card, DropZone, InfoGrid, OptionRow, PathRow, Separator, label, restyle

PACK_FILTER = "Modpacks (*.mrpack *.mcpack *.zip);;All files (*)"

OPTION_GROUPS = [
    ("Server filtering", [
        ("server_mode", "Server pack mode",
         "Leave out resourcepacks, shaderpacks, saves and the other files a dedicated server never loads."),
        ("strip_client_mods", "Remove client-only mods",
         "Reads each jar's own metadata (fabric.mod.json, mods.toml) rather than guessing from the file name."),
        ("include_optional", "Include optional mods",
         "Keep mods the pack marks as optional on the server side."),
    ]),
    ("Pack contents", [
        ("download_mods", "Download mods from the pack index",
         "A .mrpack stores download links, not jars. Without this the mods folder comes out empty."),
        ("include_overrides", "Apply overrides",
         "Merge overrides/ and server-overrides/ into the pack root, the way a launcher would."),
        ("dedupe", "Remove duplicate mods",
         "Drops identical jars and older copies of the same mod id."),
    ]),
    ("Output", [
        ("extra_files", "Add self-hosting extras",
         "eula.txt, server.properties, start.bat/.sh and INSTALL.md. Leave this off for a "
         "managed host like Modrinth Servers — it provides those itself."),
        ("write_report", "Save a build report",
         "Written next to the pack folder, never inside it."),
        ("compress", "Zip the finished pack",
         "Also produce <output>.zip next to the folder."),
        ("warn_overwrite", "Ask before replacing the output folder",
         "Show a confirmation when the output folder already has files in it."),
    ]),
]

INFO_KEYS = ["Pack", "Source type", "Minecraft", "Loader", "Indexed mods", "Client-only"]


def safe_folder_name(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*]+', "", name or "").strip(" .")
    cleaned = re.sub(r"\s+", "-", cleaned)
    return cleaned or "server-pack"


def human_size(size: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


class UploadGuide(QDialog):
    """Short 'so what do I do with this folder' explainer.

    Deliberately brief: two cases, four steps each, one warning.
    """

    def __init__(self, parent, minecraft_version: str = "", loader: str = "", output_path: str = ""):
        super().__init__(parent)
        self.output_path = output_path

        self.setWindowTitle("Putting the pack on a server")
        self.setMinimumWidth(540)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(14)

        if minecraft_version and loader:
            target = f"Minecraft {minecraft_version} with {loader}"
        else:
            target = "the same Minecraft version and loader as the pack"

        fresh = Card("A server you just bought")
        for number, step in enumerate([
            f"Set the server to {target}.",
            "Open its file manager and go to the server's main folder.",
            "Upload everything inside your output folder there.",
            "Start the server.",
        ], 1):
            fresh.body.addWidget(label(f"{number}.  {step}", wrap=True))
        layout.addWidget(fresh)

        update = Card("A server that already has the pack")
        for number, step in enumerate([
            "Stop the server and back up the world.",
            "Delete the old mods folder on the server.",
            "Upload the new folders the same way.",
            "Start the server.",
        ], 1):
            update.body.addWidget(label(f"{number}.  {step}", wrap=True))
        update.body.addWidget(label(
            "Old mod jars left behind are the usual reason an updated pack will not start.",
            "hint", wrap=True,
        ))
        layout.addWidget(update)

        buttons = QHBoxLayout()
        buttons.addStretch()
        if output_path and os.path.isdir(output_path):
            open_button = QPushButton("Open output folder")
            open_button.clicked.connect(self._open_folder)
            buttons.addWidget(open_button)
        done = QPushButton("Got it")
        done.setProperty("accent", True)
        done.setDefault(True)
        done.clicked.connect(self.accept)
        buttons.addWidget(done)
        layout.addLayout(buttons)

    def _open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.output_path))


class BuildWorker(QObject):
    """Runs PackBuilder off the GUI thread."""

    progress = Signal(int, str)
    logged = Signal(str, str)
    done = Signal(object)

    def __init__(self, builder: PackBuilder):
        super().__init__()
        self.builder = builder
        builder.set_callbacks(on_progress=self.progress.emit, on_log=self.logged.emit)

    @Slot()
    def run(self):
        self.done.emit(self.builder.run())


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = Settings.load()
        self.info: PackInfo | None = None
        self.options: dict[str, OptionRow] = {}
        self.nav_buttons: list[tuple[QPushButton, int]] = []
        self.thread: QThread | None = None
        self.worker: BuildWorker | None = None
        self.cancel_event: threading.Event | None = None
        self.last_output = ""
        # Fields the imported pack decided for us. Kept read-only so a stray
        # click cannot turn a NeoForge 1.21.1 pack into a Forge 1.20.2 build.
        self.locked_fields: set[str] = set()

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon())
        self.resize(1240, 820)
        # Wide enough that the build page's three option columns fit without
        # scrolling sideways: sidebar (228) + margins/spacing (48) + page (848).
        self.setMinimumSize(1140, 700)
        self.setAcceptDrops(True)

        self._build_ui()
        self.apply_theme()
        self.log("Ready. Drop a modpack on the build page to get started.", "muted")

    # ------------------------------------------------------------------
    # layout
    # ------------------------------------------------------------------

    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)

        layout = QHBoxLayout(root)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(16)

        self.pages = QStackedWidget()
        layout.addWidget(self._sidebar(), 0)
        layout.addWidget(self.pages, 1)

        for title, page in (
            ("Overview", self._home_page()),
            ("Build", self._build_page()),
            ("Settings", self._settings_page()),
            ("About", self._about_page()),
        ):
            scroll = QScrollArea()
            scroll.setWidget(page)
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            # As-needed, not always-off: a larger system font or display scale
            # pushes the page past its usual width, and silently clipping the
            # right-hand column is worse than showing a scrollbar.
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            index = self.pages.addWidget(scroll)
            self._nav_button(title, index)

        self.nav_layout.addStretch()
        self.nav_layout.addWidget(self.theme_button)
        self.show_page(0)

    def _sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(228)

        self.nav_layout = QVBoxLayout(sidebar)
        self.nav_layout.setContentsMargins(14, 20, 14, 16)
        self.nav_layout.setSpacing(6)

        title = label(APP_NAME.replace(" Studio", "\nStudio"), "title")
        title.setAlignment(Qt.AlignLeft)
        title.setStyleSheet("font-size: 21px;")
        self.nav_layout.addWidget(title)
        self.nav_layout.addWidget(label("Client packs → server packs", "hint", wrap=True))
        self.nav_layout.addSpacing(14)

        self.theme_button = QPushButton()
        self.theme_button.clicked.connect(self.toggle_theme)

        return sidebar

    def _nav_button(self, title: str, index: int):
        button = QPushButton(title)
        button.setProperty("nav", True)
        button.setProperty("active", False)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(lambda _=False, target=index: self.show_page(target))
        self.nav_layout.addWidget(button)
        self.nav_buttons.append((button, index))

    def show_page(self, index: int):
        self.pages.setCurrentIndex(index)
        for button, target in self.nav_buttons:
            button.setProperty("active", target == index)
            restyle(button)

    # ------------------------------------------------------------------
    # pages
    # ------------------------------------------------------------------

    @staticmethod
    def _page(title: str, subtitle: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(22, 20, 22, 24)
        layout.setSpacing(16)
        layout.addWidget(label(title, "title"))
        if subtitle:
            layout.addWidget(label(subtitle, "subtitle", wrap=True))
        return page, layout

    def _home_page(self) -> QWidget:
        page, layout = self._page(
            "Overview",
            "Take a modpack built for players and turn it into a folder you can upload to a server.",
        )

        steps = Card("How it works")
        for number, text in enumerate([
            "Drop a .mrpack, .zip or pack folder onto the build page.",
            "The pack index is read: name, Minecraft version and loader fill themselves in.",
            "Mods listed in the index are downloaded and checksum-verified.",
            "Client-only mods, resourcepacks and shaderpacks are stripped out.",
            "You get a server folder with starter scripts, install notes and a build report.",
        ], 1):
            steps.body.addWidget(label(f"{number}.  {text}", wrap=True))
        layout.addWidget(steps)

        grid = QGridLayout()
        grid.setSpacing(14)

        supported = Card("Supported sources")
        for text in (
            "Modrinth  ·  .mrpack",
            "CurseForge  ·  exported .zip",
            "Plain archives  ·  .zip / .mcpack",
            "Folders  ·  an already extracted pack",
        ):
            supported.body.addWidget(label(text))
        grid.addWidget(supported, 0, 0)

        removed = Card("Left out of a server build")
        for text in (
            "resourcepacks/  ·  shaderpacks/  ·  saves/",
            "Mods whose own metadata says client-only",
            "options.txt, servers.dat and other client state",
            "logs/, crash-reports/ and editor leftovers",
        ):
            removed.body.addWidget(label(text, wrap=True))
        grid.addWidget(removed, 0, 1)

        hosting = Card("Uploading to a host")
        hosting.body.addWidget(label(
            "The output folder holds pack content only — no launch scripts, no eula.txt, no "
            "reports. Upload its contents to your server and start it.",
            "hint", wrap=True,
        ))
        for text in (
            "Buy or open your server (Modrinth Servers, Bisect, …)",
            "Pick the same Minecraft version and loader",
            "Upload the output folder's contents to the server root",
            "Start it — mods/ and config/ are already in place",
        ):
            hosting.body.addWidget(label("• " + text, wrap=True))
        grid.addWidget(hosting, 1, 0)

        start = Card("Ready?")
        start.body.addWidget(label(
            "Everything happens locally. Downloaded mods are cached, so building the same pack again is quick.",
            "hint", wrap=True,
        ))
        start.body.addStretch()
        go = QPushButton("Go to the build page")
        go.setProperty("accent", True)
        go.clicked.connect(lambda: self.show_page(1))
        start.body.addWidget(go)
        grid.addWidget(start, 1, 1)

        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)
        layout.addStretch()
        return page

    def _build_page(self) -> QWidget:
        page, layout = self._page(
            "Build a server pack",
            "Pick a source, check the detected details, then build.",
        )

        self.dropzone = DropZone()
        self.dropzone.dropped.connect(self.load_source)
        self.dropzone.browse_file.connect(self.pick_pack_file)
        self.dropzone.browse_folder.connect(self.pick_pack_folder)
        layout.addWidget(self.dropzone)

        paths = Card("Paths")
        self.source_row = PathRow("No pack selected", [
            ("File…", self.pick_pack_file),
            ("Folder…", self.pick_pack_folder),
        ])
        self.source_row.changed.connect(self.load_source)
        paths.body.addWidget(label("Source pack", "sectionTitle"))
        paths.body.addWidget(self.source_row)

        self.output_row = PathRow("Where the server pack should go", [
            ("Browse…", self.pick_output_folder),
        ])
        if self.settings.output_folder:
            self.output_row.setText(self.settings.output_folder)
        paths.body.addWidget(label("Output folder", "sectionTitle"))
        paths.body.addWidget(self.output_row)
        layout.addWidget(paths)

        detected = Card("Detected")
        self.info_grid = InfoGrid(INFO_KEYS)
        detected.body.addWidget(self.info_grid)
        detected.body.addWidget(Separator())

        fields = QHBoxLayout()
        fields.setSpacing(14)

        self.pack_name_input = QLineEdit()
        self.pack_name_input.setPlaceholderText("Pack name")
        fields.addLayout(self._field("Pack name", self.pack_name_input), 2)

        self.version_combo = QComboBox()
        self.version_combo.setEditable(True)
        self.version_combo.addItems(VERSIONS)
        self.version_combo.setCurrentText(self.settings.default_version)
        fields.addLayout(self._field("Minecraft", self.version_combo), 1)

        self.loader_combo = QComboBox()
        self.loader_combo.addItems(LOADERS)
        self.loader_combo.setCurrentText(self.settings.default_loader)
        fields.addLayout(self._field("Loader", self.loader_combo), 1)

        detected.body.addLayout(fields)

        lock_row = QHBoxLayout()
        lock_row.setSpacing(10)
        self.lock_note = label("", "hint", wrap=True)
        lock_row.addWidget(self.lock_note, 1)
        self.unlock_button = QPushButton("Change anyway")
        self.unlock_button.clicked.connect(self.unlock_fields)
        lock_row.addWidget(self.unlock_button)
        detected.body.addLayout(lock_row)

        self.notes_label = label("", "hint", wrap=True)
        self.notes_label.setVisible(False)
        detected.body.addWidget(self.notes_label)
        layout.addWidget(detected)

        option_grid = QGridLayout()
        option_grid.setSpacing(14)
        saved = self.settings.options.to_dict()
        for column, (group_title, entries) in enumerate(OPTION_GROUPS):
            card = Card(group_title)
            for key, title, description in entries:
                row = OptionRow(key, title, description, checked=bool(saved.get(key, False)))
                self.options[key] = row
                card.body.addWidget(row)
            card.body.addStretch()
            option_grid.addWidget(card, 0, column)
            option_grid.setColumnStretch(column, 1)
        layout.addLayout(option_grid)

        self.options["server_mode"].checkbox.toggled.connect(self._sync_option_state)

        run = Card("Build")
        controls = QHBoxLayout()
        controls.setSpacing(10)

        self.build_button = QPushButton("Build server pack")
        self.build_button.setProperty("accent", True)
        self.build_button.setCursor(Qt.PointingHandCursor)
        self.build_button.clicked.connect(self.start_build)
        controls.addWidget(self.build_button)

        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.cancel_build)
        controls.addWidget(self.cancel_button)

        self.open_button = QPushButton("Open output folder")
        self.open_button.setEnabled(False)
        self.open_button.clicked.connect(self.open_output)
        controls.addWidget(self.open_button)

        guide_button = QPushButton("How to upload")
        guide_button.clicked.connect(self.show_upload_guide)
        controls.addWidget(guide_button)
        controls.addStretch()
        run.body.addLayout(controls)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setVisible(False)
        run.body.addWidget(self.progress_bar)

        self.status_label = label("Waiting for a pack.", "hint")
        run.body.addWidget(self.status_label)

        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("log")
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(190)
        run.body.addWidget(self.log_view)
        layout.addWidget(run)

        self._sync_option_state()
        self._apply_field_lock()
        return page

    @staticmethod
    def _field(caption: str, widget: QWidget) -> QVBoxLayout:
        column = QVBoxLayout()
        column.setSpacing(4)
        column.addWidget(label(caption.upper(), "sectionTitle"))
        column.addWidget(widget)
        return column

    def _settings_page(self) -> QWidget:
        page, layout = self._page("Settings", "")

        appearance = Card("Appearance")
        self.dark_check = OptionRow(
            "dark", "Dark theme", "Switch between the dark and light palette.",
            checked=self.settings.dark,
        )
        self.dark_check.checkbox.toggled.connect(self.set_dark)
        appearance.body.addWidget(self.dark_check)
        layout.addWidget(appearance)

        # Deliberately left roomy: the build options live on the build page for
        # now, and this is where anything more permanent will go.
        reserved = Card("")
        reserved.setMinimumHeight(260)
        reserved.body.addStretch()
        placeholder = label("More settings will live here later.", "hint")
        placeholder.setAlignment(Qt.AlignCenter)
        reserved.body.addWidget(placeholder)
        reserved.body.addStretch()
        layout.addWidget(reserved)

        layout.addStretch()
        return page

    def _about_page(self) -> QWidget:
        page, layout = self._page("About", "")

        card = Card(APP_NAME)
        card.body.addWidget(label(f"Version {APP_VERSION}", "value"))
        card.body.addWidget(label(
            "Reads Modrinth, CurseForge and plain archive modpacks, resolves what a dedicated "
            "server actually needs, and writes it out as a ready-to-upload folder.",
            wrap=True,
        ))
        card.body.addWidget(Separator())
        card.body.addWidget(label(
            "Mods are downloaded straight from the hosts listed in the pack index. "
            "Nothing is uploaded anywhere, and no account or API key is needed for Modrinth packs.",
            "hint", wrap=True,
        ))
        layout.addWidget(card)

        credit = Card("Made by an AI")
        credit.body.addWidget(label(
            "This app was written by an AI — Claude, working in VS Code — from a description of "
            "what it should do. A human decided what to build and tested it; the AI wrote the code.",
            wrap=True,
        ))
        credit.body.addWidget(label(
            "So: thanks to the AI for doing something genuinely useful. Not every day a chatbot "
            "saves you an afternoon of hand-sorting mod jars.",
            wrap=True,
        ))
        credit.body.addWidget(Separator())
        credit.body.addWidget(label(
            "The source will be open — free to read, change and share. If you learn something "
            "from it or improve it, that is the whole point.",
            "hint", wrap=True,
        ))
        layout.addWidget(credit)

        limits = Card("Known limits")
        for text in (
            "CurseForge packs reference mods by numeric id. Those links need a CurseForge API key, "
            "so they are listed in a missing-mods file next to your pack for you to grab by hand.",
            "The loader itself (NeoForge, Fabric, Paper…) is not installed for you. Your host "
            "normally handles that when you pick the loader and version.",
            "Client-only detection reads mod metadata. A mod that does not declare its side is kept.",
        ):
            limits.body.addWidget(label("• " + text, "hint", wrap=True))
        layout.addWidget(limits)
        layout.addStretch()
        return page

    # ------------------------------------------------------------------
    # theme
    # ------------------------------------------------------------------

    def apply_theme(self):
        self.setStyleSheet(stylesheet(self.settings.dark))
        self.theme_button.setText("Light theme" if self.settings.dark else "Dark theme")

    def toggle_theme(self):
        self.set_dark(not self.settings.dark)
        self.dark_check.setChecked(self.settings.dark)

    def set_dark(self, enabled: bool):
        if bool(enabled) == self.settings.dark:
            return
        self.settings.dark = bool(enabled)
        self.settings.save()
        self.apply_theme()

    # ------------------------------------------------------------------
    # logging / status
    # ------------------------------------------------------------------

    def log(self, message: str, level: str = "info"):
        palette = palette_for(self.settings.dark)
        colour = {
            "ok": palette["ok"],
            "warn": palette["warn"],
            "error": palette["error"],
            "muted": palette["text_muted"],
        }.get(level, palette["text"])
        self.log_view.appendHtml(
            f'<span style="color:{colour};">{html.escape(message)}</span>'
        )
        self.log_view.verticalScrollBar().setValue(self.log_view.verticalScrollBar().maximum())

    def set_status(self, text: str, role: str = "hint"):
        self.status_label.setText(text)
        self.status_label.setProperty("role", role)
        restyle(self.status_label)

    # ------------------------------------------------------------------
    # source selection
    # ------------------------------------------------------------------

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path:
                self.show_page(1)
                self.load_source(path)
                break
        event.acceptProposedAction()

    def pick_pack_file(self):
        start = os.path.dirname(self.source_row.text()) or self.settings.output_folder or ""
        path, _ = QFileDialog.getOpenFileName(self, "Choose a modpack", start, PACK_FILTER)
        if path:
            self.load_source(path)

    def pick_pack_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Choose a pack folder", self.source_row.text())
        if path:
            self.load_source(path)

    def pick_output_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Choose an output folder", self.output_row.text())
        if path:
            self.output_row.setText(path)

    def load_source(self, path: str):
        path = (path or "").strip().strip('"')
        if not path:
            return
        if self.source_row.text() != path:
            self.source_row.setText(path)

        try:
            info = inspect(path)
        except PackParseError as exc:
            self.info = None
            self.info_grid.clear()
            self.notes_label.setVisible(False)
            self.locked_fields.clear()
            self._apply_field_lock()
            self.set_status(str(exc), "error")
            self.log(str(exc), "error")
            return
        except OSError as exc:
            self.info = None
            self.locked_fields.clear()
            self._apply_field_lock()
            self.set_status(f"Could not read that pack: {exc}", "error")
            self.log(f"Could not read that pack: {exc}", "error")
            return

        self.info = info
        self._apply_info(info)

    def _apply_info(self, info: PackInfo):
        self.info_grid.set("Pack", info.name)
        self.info_grid.set("Source type", info.kind_label)
        self.info_grid.set("Minecraft", info.minecraft_version or "not stated")
        loader_text = info.loader or "not stated"
        if info.loader and info.loader_version:
            loader_text = f"{info.loader} {info.loader_version}"
        self.info_grid.set("Loader", loader_text)

        indexed = len(info.files) + len(info.unresolved)
        self.info_grid.set("Indexed mods", str(indexed) if indexed else "none")
        client_only = info.client_only_count
        self.info_grid.set("Client-only", str(client_only) if client_only else "0")

        self.pack_name_input.setText(info.name)
        if info.minecraft_version:
            self.version_combo.setCurrentText(info.minecraft_version)
        if info.loader in LOADERS:
            self.loader_combo.setCurrentText(info.loader)

        if not self.output_row.text():
            base = os.path.dirname(os.path.abspath(info.source_path))
            self.output_row.setText(os.path.join(base, safe_folder_name(info.name) + "-server"))

        self._lock_detected_fields(info)

        if info.notes:
            self.notes_label.setText("  ·  ".join(info.notes))
            self.notes_label.setVisible(True)
        else:
            self.notes_label.setVisible(False)

        self.log(f"Loaded {info.kind_label}: {info.name}", "ok")
        for note in info.notes:
            self.log(note, "muted")

        if info.files and not self.options["download_mods"].isChecked():
            self.log(
                "This pack only references its mods by URL. Turn on "
                "'Download mods from the pack index' or the build will have no mods.",
                "warn",
            )

        self.set_status(f"{info.name} is ready to build.", "ok")

    # ------------------------------------------------------------------
    # options
    # ------------------------------------------------------------------

    def current_options(self) -> BuildOptions:
        return BuildOptions(**{key: row.isChecked() for key, row in self.options.items()})

    def _sync_option_state(self):
        server = self.options["server_mode"].isChecked()
        for key in ("strip_client_mods", "include_optional"):
            self.options[key].setEnabled(server)

    # ------------------------------------------------------------------
    # version / loader lock
    # ------------------------------------------------------------------

    def _lock_detected_fields(self, info: PackInfo):
        """Freeze whatever the pack told us about itself."""
        locked = set()
        if info.minecraft_version:
            locked.add("version")
        if info.loader in LOADERS:
            locked.add("loader")
        self.locked_fields = locked
        self._apply_field_lock()

    def _apply_field_lock(self):
        busy = self.thread is not None
        self.version_combo.setEnabled(not busy and "version" not in self.locked_fields)
        self.loader_combo.setEnabled(not busy and "loader" not in self.locked_fields)

        showing = bool(self.locked_fields)
        self.lock_note.setVisible(showing)
        self.unlock_button.setVisible(showing)
        self.unlock_button.setEnabled(not busy)

        if showing:
            parts = []
            if "loader" in self.locked_fields:
                parts.append(self.loader_combo.currentText())
            if "version" in self.locked_fields:
                parts.append(self.version_combo.currentText())
            self.lock_note.setText(
                f"Locked to what the pack says it needs: {' · '.join(parts)}. "
                "Building for anything else will not work."
            )

    def unlock_fields(self):
        if not self.locked_fields:
            return
        reply = QMessageBox.question(
            self,
            "Change the Minecraft version or loader?",
            "This pack states which Minecraft version and loader it was built for.\n\n"
            "Changing them almost always means the mods will not load. Only do this if "
            "you know the pack works on something else.\n\nUnlock the fields?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        self.locked_fields.clear()
        self._apply_field_lock()
        self.log("Minecraft version and loader unlocked — mods may not load if you change them.", "warn")

    # ------------------------------------------------------------------
    # building
    # ------------------------------------------------------------------

    def start_build(self):
        if self.thread is not None:
            return

        if self.info is None:
            self.set_status("Choose a pack first.", "warn")
            self.log("No pack selected.", "warn")
            return

        output = self.output_row.text()
        if not output:
            self.set_status("Choose an output folder first.", "warn")
            self.log("No output folder selected.", "warn")
            return

        if not self._confirm_version_mismatch():
            return

        output = os.path.abspath(output)
        options = self.current_options()
        confirmed = False

        if os.path.isdir(output) and os.listdir(output):
            if options.warn_overwrite:
                reply = QMessageBox.question(
                    self,
                    "Replace the output folder?",
                    f"{output}\n\nalready has files in it. Everything in it will be deleted "
                    "and replaced by the new server pack.\n\nCarry on?",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if reply != QMessageBox.Yes:
                    self.set_status("Build cancelled.", "warn")
                    return
            confirmed = True

        self.settings.options = options
        self.settings.output_folder = self.settings.output_folder or os.path.dirname(output)
        self.settings.save()

        self.log_view.clear()
        self.log(f"Building '{self.pack_name_input.text().strip() or self.info.name}'", "ok")

        self.cancel_event = threading.Event()
        builder = PackBuilder(
            info=self.info,
            output_path=output,
            options=options,
            pack_name=self.pack_name_input.text().strip(),
            minecraft_version=self.version_combo.currentText().strip(),
            loader=self.loader_combo.currentText().strip(),
            cache_dir=self.settings.cache_dir,
            workers=self.settings.download_workers,
            overwrite_confirmed=confirmed,
            cancel=self.cancel_event,
        )

        self.thread = QThread(self)
        self.worker = BuildWorker(builder)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self.on_progress)
        self.worker.logged.connect(lambda level, message: self.log(message, level))
        self.worker.done.connect(self.on_build_finished)
        self.thread.start()

        self._set_busy(True)

    def _confirm_version_mismatch(self) -> bool:
        """Last line of defence once the fields have been unlocked."""
        if self.info is None:
            return True

        differences = []
        if self.info.minecraft_version and self.version_combo.currentText().strip() != self.info.minecraft_version:
            differences.append(
                f"Minecraft: pack says {self.info.minecraft_version}, "
                f"you chose {self.version_combo.currentText().strip()}"
            )
        if self.info.loader and self.loader_combo.currentText().strip() != self.info.loader:
            differences.append(
                f"Loader: pack says {self.info.loader}, you chose {self.loader_combo.currentText().strip()}"
            )

        if not differences:
            return True

        reply = QMessageBox.warning(
            self,
            "This does not match the pack",
            "\n".join(differences) + "\n\nThe mods in this pack were built for the pack's own "
            "version and loader. Building for something else will almost certainly fail to "
            "start.\n\nBuild anyway?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        return reply == QMessageBox.Yes

    def _set_busy(self, busy: bool):
        self.build_button.setEnabled(not busy)
        self.build_button.setText("Building…" if busy else "Build server pack")
        self.cancel_button.setEnabled(busy)
        self.source_row.setEnabled(not busy)
        self.output_row.setEnabled(not busy)
        self.dropzone.setEnabled(not busy)
        self.pack_name_input.setEnabled(not busy)
        for row in self.options.values():
            row.setEnabled(not busy)
        self._apply_field_lock()
        if not busy:
            self._sync_option_state()
        self.progress_bar.setVisible(busy)
        if busy:
            self.progress_bar.setValue(0)

    @Slot(int, str)
    def on_progress(self, value: int, text: str):
        self.progress_bar.setValue(value)
        self.set_status(f"{text}  ·  {value}%")

    @Slot(object)
    def on_build_finished(self, result):
        if self.thread is not None:
            self.thread.quit()
            self.thread.wait(5000)
            self.thread.deleteLater()
        self.thread = None
        self.worker = None
        self.cancel_event = None

        self._set_busy(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(100 if result.ok else self.progress_bar.value())

        self.last_output = result.output_path
        self.open_button.setEnabled(os.path.isdir(result.output_path))

        if result.cancelled:
            self.set_status("Build cancelled.", "warn")
            return

        level = "ok" if result.ok else "error"
        self.log(result.message, level)
        self.set_status(result.message, level if result.ok else "warn")

        summary = [
            result.message,
            "",
            "Upload the contents of that folder to your server.",
            "",
            f"Copied from the pack: {result.copied}",
            f"Downloaded: {result.downloaded}  (cached: {result.from_cache})",
            f"Client-only items left out: {result.skipped_client}",
            f"Duplicates removed: {result.removed_duplicates}",
        ]
        if result.archive_path:
            summary.append(f"Archive: {result.archive_path}")
        if result.report_path:
            summary.append(f"Report: {os.path.basename(result.report_path)} (beside the folder)")
        if result.unresolved:
            summary.append(
                f"Needs manual download: {result.unresolved}  "
                f"(see {os.path.basename(result.missing_path) or 'the missing-mods list'})"
            )
        if result.failures:
            shown = result.failures[:6]
            summary += ["", "Problems:"] + [f"• {f}" for f in shown]
            if len(result.failures) > len(shown):
                summary.append(f"• …and {len(result.failures) - len(shown)} more (see the build report)")

        box = QMessageBox(self)
        box.setWindowTitle("Build finished" if result.ok else "Build finished with problems")
        box.setIcon(QMessageBox.Information if result.ok else QMessageBox.Warning)
        box.setText("\n".join(summary))
        guide_button = box.addButton("How to upload", QMessageBox.HelpRole)
        open_button = box.addButton("Open folder", QMessageBox.AcceptRole)
        box.addButton("Close", QMessageBox.RejectRole)
        box.exec()

        if box.clickedButton() is open_button:
            self.open_output()
        elif box.clickedButton() is guide_button:
            self.show_upload_guide()

    def cancel_build(self):
        if self.cancel_event is not None:
            self.cancel_event.set()
            self.cancel_button.setEnabled(False)
            self.set_status("Cancelling…", "warn")

    def open_output(self):
        path = self.last_output or self.output_row.text()
        if path and os.path.isdir(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def show_upload_guide(self):
        UploadGuide(
            self,
            minecraft_version=self.version_combo.currentText().strip(),
            loader=self.loader_combo.currentText().strip(),
            output_path=self.last_output or self.output_row.text(),
        ).exec()

    # ------------------------------------------------------------------

    def closeEvent(self, event):
        if self.thread is not None:
            reply = QMessageBox.question(
                self, "Stop the build?",
                "A build is still running. Stop it and quit?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                event.ignore()
                return
            if self.cancel_event is not None:
                self.cancel_event.set()
            self.thread.quit()
            self.thread.wait(8000)

        self.settings.options = self.current_options()
        self.settings.save()
        event.accept()
