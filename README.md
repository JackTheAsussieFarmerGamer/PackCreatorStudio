# Pack Creator Studio

Pack Creator Studio is a tool that takes Minecraft modpacks made for players and turns them into server-ready folders.

It is designed to make preparing Minecraft servers easier by handling mod downloads, file filtering, configuration merging, and server pack creation.

---

# About This Project

Pack Creator Studio was created by **JackTheAussieFarmerGamer**.

AI tools were used during development as a programming assistant to help turn ideas into working code, fix problems, and speed up development.

However, the project itself was created and directed by a human. The ideas, features, design decisions, testing, improvements, and overall goals of the program were created and managed by **JackTheAussieFarmerGamer**.

AI was used as a tool to help build the project, not as the creator of the project.

The goal of Pack Creator Studio is to create a useful free tool for the Minecraft community and allow others to learn from, improve, and contribute to the project.

---

# Download / Use

Most users do **not** need Python installed.

Download and run:

```
Pack Creator Studio.exe
```

The Windows application includes everything needed to run the program.

The `.exe` version is created using PyInstaller.

---

# For Developers

If you want to edit, improve, or build the program yourself, the source code is available.

Install the required packages:

```bash
pip install -r requirements.txt
```

Run the program:

```bash
python main.py
```

The source code is available for learning, modifications, and improvements.

---

# What it accepts

| Source                     | What happens                                                                                               |
| -------------------------- | ---------------------------------------------------------------------------------------------------------- |
| `.mrpack` (Modrinth)       | Reads `modrinth.index.json`, downloads every mod it lists, and merges `overrides/` and `server-overrides/` |
| `.zip` (CurseForge export) | Reads `manifest.json`, copies `overrides/`, and lists mods it cannot fetch in `MISSING_MODS.md`            |
| `.zip` / `.mcpack`         | Copies server-relevant contents and unwraps single top-level folders when needed                           |
| A folder                   | Builds directly from the selected folder                                                                   |

---

# Version and Loader Lock

When an imported pack contains Minecraft version and loader information, those values are automatically filled in and locked.

This prevents accidentally creating a mismatched server build, such as changing a NeoForge 1.21.1 pack into a Forge 1.20.2 build.

Packs without metadata leave these options editable.

The **Change anyway** option allows unlocking them with confirmation.

Loading another pack automatically updates and locks the values again.

---

# Why Downloading Matters

A `.mrpack` file does **not** contain the actual mods.

It contains:

* A mod list
* Download URLs
* File hashes
* Configuration files

Simply extracting an `.mrpack` creates a pack with an empty `mods/` folder.

Pack Creator Studio:

* Downloads required mods
* Checks files using SHA-512 hashes
* Caches downloaded files
* Reuses cached files for faster builds

---

# What Gets Removed From Server Builds

The program removes files that are normally not required on dedicated servers.

Examples:

* Client-only mods
* Resource packs
* Shader packs
* Saves
* Screenshots
* Client settings
* Logs
* Crash reports
* Editor files

Client-only mods are detected using mod metadata instead of filename guessing.

Files that are not blocked are kept, including:

* `kubejs/`
* `scripts/`
* `world/`
* `libraries/`
* Other pack-specific files

---

# Output Folder

The generated folder contains server-ready content.

Example:

```
your-pack-server/

  mods/
  config/
  kubejs/
  scripts/
  libraries/
```

The output contains only pack content.

The program does not automatically create:

* Server launchers
* EULA files
* Reports
* Extra server configuration

This keeps it compatible with different Minecraft hosting providers.

---

# Build Reports

After creating a server pack, reports are created next to the output folder.

Example:

```
your-pack-server-build-report.md
```

Contains:

* Downloaded files
* Skipped files
* Failed downloads
* Build information

For CurseForge packs:

```
your-pack-server-missing-mods.md
```

Contains mods that could not be automatically downloaded.

---

# Self Hosting Extras

If enabled:

```
Add self-hosting extras
```

The program can create:

```
eula.txt
server.properties
start.bat
start.sh
INSTALL.md
```

The Minecraft loader itself is never installed automatically.

---

# Project Layout

```
main.py                  Program entry point

packcreator/

  models.py              Shared data classes
  parsers.py             Modpack detection and reading
  modmeta.py             Reads mod metadata
  downloader.py          Downloads and verifies mods
  builder.py             Server pack build system
  settings.py            Settings handling
  theme.py               UI styling
  widgets.py             Reusable UI components
  ui.py                  Main application window
```

The build system and interface are separated to make the project easier to maintain.

---

# Testing

Run:

```bash
python -m unittest test_export_workflow test_ui_smoke
```

Tests cover:

* Modpack importing
* File filtering
* Override merging
* Download handling
* Safety checks
* UI loading

---

# Notes and Limitations

* CurseForge downloads require their API system, so unavailable mods are listed in the missing mods file.
* Downloads are limited to approved HTTPS sources.
* Mods without side information are kept.
* The program prevents unsafe output locations.
* Existing non-empty folders will not be deleted without confirmation.

---

# License and Usage

This project is open source.

You are allowed to:

* Use it
* Edit it
* Improve it
* Share it

This project is provided free for the community.

It is not intended to be sold or redistributed as a paid product.

---

# Credits

Created by **JackTheAussieFarmerGamer**.

AI tools were used as a programming assistant during development, helping turn ideas into working code.

The ideas, design, features, testing, improvements, and direction of the project were created and managed by a human.

Thank you to everyone who uses, tests, improves, or contributes to Pack Creator Studio.
