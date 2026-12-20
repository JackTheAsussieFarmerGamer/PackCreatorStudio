"""The Pack Creator Studio window."""

import html
import os
import re
import threading

from PySide6.QtCore import QObject, QThread, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import APP_NAME, APP_VERSION
from .builder import PackBuilder
from .downloader import Downloader
from .models import LOADERS, VERSIONS, BuildOptions, PackInfo
from .parsers import PackParseError, inspect
from .paths import is_protected, open_folder
from .settings import Settings
from .theme import app_icon, icon_pixmap, palette_for, stylesheet
from .widgets import Card, DropZone, OptionRow, PathRow, label, restyle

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
         "managed host like Modrinth Servers, which provides those itself."),
        ("write_report", "Save a build report",
         "Written next to the pack folder, never inside it."),
        ("compress", "Zip the finished pack",
         "Also produce <output>.zip next to the folder."),
        ("warn_overwrite", "Ask before replacing the output folder",
         "Turn this off to rebuild over an earlier pack without being asked each time."),
    ]),
]

SIDEBAR_WIDTH = 188
WIDE_PAGE = 820  # below this the option columns stack


def safe_folder_name(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*]+', "", name or "").strip(" .")
    cleaned = re.sub(r"\s+", "-", cleaned)
    # Windows reserves these names in every folder, whatever follows the dot.
    if re.match(r"(con|prn|aux|nul|com\d|lpt\d)(\.|$)", cleaned, re.IGNORECASE):
        cleaned = "pack-" + cleaned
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
        open_folder(self.output_path)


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
        self.output_edited = False  # True once the user picked the folder themselves
        self.closing = False
        # Fields the imported pack decided for us. Kept read-only so a stray
        # click cannot turn a NeoForge 1.21.1 pack into a Forge 1.20.2 build.
        self.locked_fields: set[str] = set()

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon())
        self.resize(1120, 800)
        self.setMinimumSize(760, 520)
        self.setAcceptDrops(True)

        self._build_ui()
        self.apply_theme()
        self.log("Ready. Drop a modpack above to get started.", "muted")

    # ------------------------------------------------------------------
    # layout
    # ------------------------------------------------------------------

    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)

        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.pages = QStackedWidget()
        layout.addWidget(self._sidebar(), 0)
        layout.addWidget(self.pages, 1)

        for title, page, footer in (
            ("Build", self._build_page(), self._build_footer()),
            ("Settings", self._settings_page(), None),
            ("Help", self._help_page(), None),
        ):
            scroll = QScrollArea()
            scroll.setWidget(page)
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            # As-needed, not always-off: a larger system font or display scale
            # pushes the page past its usual width, and silently clipping the
            # right-hand column is worse than showing a scrollbar.
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)

            holder = QWidget()
            column = QVBoxLayout(holder)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(0)
            column.addWidget(scroll, 1)
            if footer is not None:
                column.addWidget(footer)
            self._nav_button(title, self.pages.addWidget(holder))

        self.nav_layout.addStretch()
        self.nav_layout.addWidget(self.theme_button)
        self._sync_option_state()
        self._apply_field_lock()
        self._arrange_options()
        self.show_page(0)

    def _sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(SIDEBAR_WIDTH)

        self.nav_layout = QVBoxLayout(sidebar)
        self.nav_layout.setContentsMargins(12, 20, 12, 16)
        self.nav_layout.setSpacing(4)

        brand = QHBoxLayout()
        brand.setContentsMargins(6, 0, 0, 0)
        brand.setSpacing(10)
        badge = QLabel()
        pixmap = icon_pixmap(72)
        pixmap.setDevicePixelRatio(2)
        badge.setPixmap(pixmap)
        brand.addWidget(badge)
        brand.addWidget(label(APP_NAME.replace(" Studio", "\nStudio"), "cardTitle"), 1)
        self.nav_layout.addLayout(brand)
        self.nav_layout.addSpacing(18)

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
        if index == 1:
            self.refresh_cache_label()

    # ------------------------------------------------------------------
    # pages
    # ------------------------------------------------------------------

    @staticmethod
    def _page(title: str, subtitle: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 22, 28, 28)
        layout.setSpacing(16)
        layout.addWidget(label(title, "title"))
        if subtitle:
            layout.addWidget(label(subtitle, "subtitle", wrap=True))
        return page, layout

    def _build_page(self) -> QWidget:
        page, layout = self._page(
            "Build a server pack",
            "Take a modpack built for players and turn it into a folder you can upload to a server.",
        )

        self.dropzone = DropZone()
        self.dropzone.dropped.connect(self.load_source)
        self.dropzone.browse_file.connect(self.pick_pack_file)
        self.dropzone.browse_folder.connect(self.pick_pack_folder)
        layout.addWidget(self.dropzone)

        # Filled in and shown when a build ends.
        self.result_card = Card("Build finished")
        self.result_title = self.result_card.title
        self.result_text = label("", wrap=True)
        self.result_text.setTextFormat(Qt.PlainText)
        self.result_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.result_card.body.addWidget(self.result_text)
        result_buttons = QHBoxLayout()
        self.open_button = QPushButton("Open output folder")
        self.open_button.clicked.connect(self.open_output)
        guide_button = QPushButton("How to upload it")
        guide_button.clicked.connect(self.show_upload_guide)
        result_buttons.addWidget(self.open_button)
        result_buttons.addWidget(guide_button)
        result_buttons.addStretch()
        self.result_card.body.addLayout(result_buttons)
        self.result_card.setVisible(False)
        layout.addWidget(self.result_card)

        details = Card("Pack details")
        fields = QHBoxLayout()
        fields.setSpacing(14)

        self.pack_name_input = QLineEdit()
        self.pack_name_input.setPlaceholderText("Filled in from the pack")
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
        details.body.addLayout(fields)

        lock_row = QHBoxLayout()
        lock_row.setSpacing(10)
        self.lock_note = label("", "hint", wrap=True)
        lock_row.addWidget(self.lock_note, 1)
        self.unlock_button = QPushButton("Change anyway")
        self.unlock_button.clicked.connect(self.unlock_fields)
        lock_row.addWidget(self.unlock_button)
        details.body.addLayout(lock_row)

        self.output_row = PathRow("Chosen for you when you load a pack", [
            ("Browse…", self.pick_output_folder),
        ])
        self.output_row.edit.textEdited.connect(self._mark_output_edited)
        details.body.addLayout(self._field("Output folder", self.output_row))
        layout.addWidget(details)

        options_card = Card("Options")
        self.option_grid = QGridLayout()
        self.option_grid.setHorizontalSpacing(28)
        self.option_grid.setVerticalSpacing(20)
        self.option_groups: list[QWidget] = []
        saved = self.settings.options.to_dict()
        for group_title, entries in OPTION_GROUPS:
            group = QWidget()
            column = QVBoxLayout(group)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(12)
            column.addWidget(label(group_title, "fieldTitle"))
            for key, title, description in entries:
                row = OptionRow(key, title, description, checked=bool(saved.get(key, False)))
                self.options[key] = row
                column.addWidget(row)
            column.addStretch()
            self.option_groups.append(group)
        options_card.body.addLayout(self.option_grid)
        layout.addWidget(options_card)
        self.options["server_mode"].checkbox.toggled.connect(self._sync_option_state)

        log_card = Card("Log")
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("log")
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(190)
        log_card.body.addWidget(self.log_view)
        layout.addWidget(log_card)
        return page

    def _build_footer(self) -> QFrame:
        """Status and the build button, always in reach below the scrolling page."""
        footer = QFrame()
        footer.setObjectName("footer")
        row = QHBoxLayout(footer)
        row.setContentsMargins(28, 12, 28, 12)
        row.setSpacing(10)

        status = QVBoxLayout()
        status.setSpacing(6)
        self.status_label = label("Choose a pack to begin.", "hint", wrap=True)
        self.status_label.setTextFormat(Qt.PlainText)
        status.addWidget(self.status_label)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setVisible(False)
        status.addWidget(self.progress_bar)
        row.addLayout(status, 1)

        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setVisible(False)
        self.cancel_button.clicked.connect(self.cancel_build)
        row.addWidget(self.cancel_button)

        self.build_button = QPushButton("Build server pack")
        self.build_button.setProperty("accent", True)
        self.build_button.setEnabled(False)
        self.build_button.clicked.connect(self.start_build)
        row.addWidget(self.build_button)
        return footer

    def _arrange_options(self):
        """Three option columns when there is room, one when there is not."""
        columns = 3 if self.width() - SIDEBAR_WIDTH >= WIDE_PAGE else 1
        if self.option_grid.property("columns") == columns:
            return
        self.option_grid.setProperty("columns", columns)
        for index, group in enumerate(self.option_groups):
            self.option_grid.addWidget(group, index // columns, index % columns)
            self.option_grid.setColumnStretch(index, 1 if index < columns else 0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange_options()

    @staticmethod
    def _field(caption: str, widget: QWidget) -> QVBoxLayout:
        column = QVBoxLayout()
        column.setSpacing(4)
        column.addWidget(label(caption, "fieldTitle"))
        column.addWidget(widget)
        return column

    def _settings_page(self) -> QWidget:
        page, layout = self._page("Settings", "Changes are saved as you make them.")

        appearance = Card("Appearance")
        self.dark_check = OptionRow(
            "dark", "Dark theme", "Easier on the eyes at night.", checked=self.settings.dark,
        )
        self.dark_check.checkbox.toggled.connect(self.set_dark)
        appearance.body.addWidget(self.dark_check)
        layout.addWidget(appearance)

        folders = Card("Where packs go")
        self.default_output_row = PathRow("Next to the pack you load", [
            ("Browse…", self.pick_default_output),
            ("Reset", lambda: self.set_default_output("")),
        ])
        self.default_output_row.setText(self.settings.output_folder)
        self.default_output_row.changed.connect(self.set_default_output)
        folders.body.addLayout(self._field("Default location", self.default_output_row))
        folders.body.addWidget(label(
            "Each pack gets its own subfolder here. Leave it empty to build next to the pack file.",
            "hint", wrap=True,
        ))
        layout.addWidget(folders)

        downloads = Card("Downloads")
        self.workers_spin = QSpinBox()
        self.workers_spin.setRange(1, 16)
        self.workers_spin.setValue(self.settings.download_workers)
        self.workers_spin.setFixedWidth(90)
        self.workers_spin.valueChanged.connect(self.set_workers)
        downloads.body.addLayout(self._field("Mods to download at once", self.workers_spin))

        cache_row = QHBoxLayout()
        self.cache_label = label("", "hint", wrap=True)
        self.cache_label.setTextFormat(Qt.PlainText)
        cache_row.addWidget(self.cache_label, 1)
        self.clear_cache_button = QPushButton("Delete cached mods")
        self.clear_cache_button.clicked.connect(self.clear_cache)
        cache_row.addWidget(self.clear_cache_button)
        downloads.body.addLayout(cache_row)
        layout.addWidget(downloads)

        layout.addStretch()
        return page

    def _help_page(self) -> QWidget:
        page, layout = self._page("Help", f"{APP_NAME} {APP_VERSION}")

        for title, lines in (
            ("How a build works", (
                "Load a Modrinth .mrpack, a CurseForge .zip, any other pack archive, or a folder.",
                "The name, Minecraft version and loader fill themselves in when the pack states them.",
                "Mods the pack links to are downloaded and checked against the pack's checksums.",
                "Client-only mods, resource packs, shaders, saves and logs are left out.",
                "The finished pack replaces the output folder only once the whole build has worked.",
            )),
            ("What it cannot do", (
                "CurseForge packs list mods by number, and fetching those needs a CurseForge API key. "
                "They are listed in a missing-mods file next to your pack so you can add them by hand.",
                "It does not install the loader (NeoForge, Fabric, Paper). Your host normally does "
                "that when you pick the loader and version.",
                "A mod that does not say whether it is client-only is kept.",
            )),
            ("About", (
                "Created by JackTheAussieFarmerGamer, with AI tools used as a programming assistant.",
                "Free for the community: use it, change it, improve it and share it.",
                "Nothing you load is uploaded anywhere.",
            )),
        ):
            card = Card(title)
            for line in lines:
                card.body.addWidget(label(line, wrap=True))
            if title == "How a build works":
                row = QHBoxLayout()
                guide = QPushButton("How to upload a pack")
                guide.clicked.connect(self.show_upload_guide)
                row.addWidget(guide)
                row.addStretch()
                card.body.addLayout(row)
            layout.addWidget(card)
        layout.addStretch()
        return page

    # ------------------------------------------------------------------
    # settings
    # ------------------------------------------------------------------

    def set_default_output(self, path: str):
        path = path.strip()
        self.default_output_row.setText(path)
        if path != self.settings.output_folder:
            self.settings.output_folder = path
            self.settings.save()
            if self.info is not None and not self.output_edited:
                self.output_row.setText(self._suggest_output(self.info))

    def pick_default_output(self):
        path = QFileDialog.getExistingDirectory(self, "Choose a default location", self.settings.output_folder)
        if path:
            self.set_default_output(os.path.normpath(path))

    def set_workers(self, value: int):
        self.settings.download_workers = value
        self.settings.save()

    def refresh_cache_label(self):
        size = Downloader(self.settings.cache_dir).cache_size()
        self.cache_label.setText(f"{human_size(size)} of downloaded mods kept in {self.settings.cache_dir}")
        self.clear_cache_button.setEnabled(size > 0 and self.thread is None)

    def clear_cache(self):
        if self.thread is None:
            Downloader(self.settings.cache_dir).clear_cache()
        self.refresh_cache_label()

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
        if self.thread is None and event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path:
                self.show_page(0)
                self.load_source(path)
                break
        event.acceptProposedAction()

    def pick_pack_file(self):
        start = os.path.dirname(self.info.source_path) if self.info else ""
        path, _ = QFileDialog.getOpenFileName(self, "Choose a modpack", start, PACK_FILTER)
        if path:
            self.load_source(path)

    def pick_pack_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Choose a pack folder", "")
        if path:
            self.load_source(path)

    def pick_output_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Choose an output folder", self.output_row.text())
        if path:
            self._mark_output_edited()
            self.output_row.setText(self._output_for(os.path.normpath(path)))

    def load_source(self, path: str):
        path = (path or "").strip().strip('"')
        if not path or self.thread is not None:
            return

        try:
            info = inspect(path)
        except (PackParseError, OSError) as exc:
            message = str(exc) if isinstance(exc, PackParseError) else f"Could not read that pack: {exc}"
            self.info = None
            self.dropzone.reset()
            self.build_button.setEnabled(False)
            self.locked_fields.clear()
            self._apply_field_lock()
            self.set_status(message, "error")
            self.log(message, "error")
            return

        self.info = info
        self._apply_info(info)

    def _mark_output_edited(self, _text: str = ""):
        self.output_edited = True

    def _suggest_output(self, info: PackInfo) -> str:
        source = os.path.abspath(info.source_path)
        base = self.settings.output_folder or os.path.dirname(source)
        return os.path.join(base, safe_folder_name(info.name) + "-server")

    def _output_for(self, chosen: str) -> str:
        """Picking "Downloads" means "put it in Downloads", not "replace Downloads"."""
        try:
            in_use = is_protected(chosen) or bool(os.listdir(chosen))
        except OSError:
            in_use = True
        if not in_use or chosen in self.settings.built_outputs:
            return chosen
        return os.path.join(chosen, safe_folder_name(self.info.name if self.info else "") + "-server")

    def _apply_info(self, info: PackInfo):
        facts = [info.kind_label]
        if info.minecraft_version:
            facts.append(f"Minecraft {info.minecraft_version}")
        if info.loader:
            facts.append(f"{info.loader} {info.loader_version}".rstrip())
        indexed = len(info.files) + len(info.unresolved)
        if indexed:
            mods = f"{indexed} linked files"
            if info.client_only_count:
                mods += f", {info.client_only_count} client-only"
            facts.append(mods)
        self.dropzone.show_pack(info.name, "  ·  ".join(facts))
        self.result_card.setVisible(False)
        self.build_button.setEnabled(True)

        self.pack_name_input.setText(info.name)
        if info.minecraft_version:
            self.version_combo.setCurrentText(info.minecraft_version)
        if info.loader in LOADERS:
            self.loader_combo.setCurrentText(info.loader)

        if not self.output_edited or not self.output_row.text():
            self.output_edited = False
            self.output_row.setText(self._suggest_output(info))

        self._lock_detected_fields(info)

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
            # Only skip the question for a folder this app built, and never when
            # a world has been created in it since.
            has_world = os.path.exists(os.path.join(output, "world", "level.dat"))
            ours = output in self.settings.built_outputs
            if options.warn_overwrite or has_world or not ours:
                detail = "It contains a world. " if has_world else ""
                reply = QMessageBox.question(
                    self,
                    "Replace the output folder?",
                    f"{output}\n\nalready has files in it. {detail}Everything in it will be deleted "
                    "and replaced by the new server pack.\n\nCarry on?",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if reply != QMessageBox.Yes:
                    self.set_status("Build cancelled.", "warn")
                    return
            confirmed = True

        self.settings.options = options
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
        # A bound slot, not a lambda: a lambda would run on the worker thread and
        # touch the log widget from there.
        self.worker.logged.connect(self.on_logged)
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
        self.build_button.setEnabled(not busy and self.info is not None)
        self.build_button.setText("Building…" if busy else "Build server pack")
        self.cancel_button.setEnabled(busy)
        self.cancel_button.setVisible(busy)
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
            self.result_card.setVisible(False)

    @Slot(str, str)
    def on_logged(self, level: str, message: str):
        self.log(message, level)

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
        if self.closing:
            return
        self.last_output = result.output_path

        if result.cancelled:
            self.set_status("Build cancelled. Nothing was changed.", "warn")
            return

        published = result.published
        if published:
            outputs = [p for p in self.settings.built_outputs if p != result.output_path]
            self.settings.built_outputs = (outputs + [result.output_path])[-50:]
            self.settings.save()

        self.log(result.message, "ok" if result.ok else "error")
        self.set_status(
            "Server pack ready." if result.ok else
            "Built, but some files are missing." if published else "Build failed.",
            "ok" if result.ok else "warn" if published else "error",
        )

        lines = [result.message]
        if published:
            lines += [
                "",
                f"{result.copied} files copied from the pack, {result.downloaded} mods downloaded, "
                f"{result.from_cache} reused from earlier builds.",
                f"{result.skipped_client} client-only files and {result.removed_duplicates} duplicate mods left out.",
            ]
        if result.archive_path:
            lines.append(f"Zip: {result.archive_path}")
        if result.report_path:
            lines.append(f"Report: {result.report_path}")
        if result.unresolved:
            lines.append(f"{result.unresolved} mods need downloading by hand. They are listed in {result.missing_path}")
        if published and result.failures:
            shown = result.failures[:6]
            lines += ["", "Problems:"] + shown
            if len(result.failures) > len(shown):
                lines.append(f"and {len(result.failures) - len(shown)} more, listed in the log")

        self.result_title.setText(
            "Server pack ready" if result.ok else "Built with problems" if published else "Build failed"
        )
        self.result_text.setText("\n".join(lines))
        self.open_button.setVisible(published)
        self.result_card.setVisible(True)
        self.pages.currentWidget().findChild(QScrollArea).verticalScrollBar().setValue(0)

    def cancel_build(self):
        if self.cancel_event is not None:
            self.cancel_event.set()
            self.cancel_button.setEnabled(False)
            self.set_status("Cancelling…", "warn")

    def open_output(self):
        path = self.last_output or self.output_row.text()
        if path and os.path.isdir(path):
            open_folder(path)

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
            self.closing = True

        self.settings.options = self.current_options()
        self.settings.save()
        event.accept()
