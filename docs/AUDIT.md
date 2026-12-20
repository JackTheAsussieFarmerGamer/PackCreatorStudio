# Audit

State of Pack Creator Studio on 2026-12-20, before the rewrite.

Two versions are covered:

- **v2**: what is on `main` on GitHub.
- **v3**: cross-platform work that was never pushed. It is the first commit on the `rewrite` branch.

## Summary

The pack reading, filtering and download code is sound and well tested. The output is not what the
new brief asks for: the app produces a folder of mods and configs, and the user still has to install
the loader and fetch CurseForge mods by hand. Loader installation, CurseForge downloads, a CLI,
live version data and a mod preview do not exist yet.

## Where the brief and the repo differ

| Brief says | What is there |
| --- | --- |
| An `.exe` is in GitHub Releases | There are no releases or tags. The `.exe` is committed to the repo on `main`, and makes up nearly all of its 45 MB. |
| Other branches may hold work | `main` is the only branch on GitHub. There are no pull requests, issues or workflows. |
| Choose a licence | The repo is already MIT. The README also says it is "not intended to be sold", which MIT does not enforce. |

## What works

Checked by the 76 automated tests, and by building the Adrenaline pack from Modrinth on Linux with v3.

- Reads `.mrpack`, CurseForge `.zip`, plain archives and folders, including packs wrapped in an extra folder.
- Follows `env.server` in Modrinth indexes.
- Applies `overrides/`, then `server-overrides/`, and skips `client-overrides/` in server mode.
- Downloads in parallel from an allow-list of hosts, checks SHA-512 or SHA-1, tries mirrors, and caches files.
- Spots client-only mods from metadata inside the jar, and removes duplicate mods.
- Rejects archive entries that try to write outside the target folder.

## What is broken or missing

| Problem | v2 | v3 |
| --- | --- | --- |
| Deletes the source pack when it is inside the output folder | Broken | Fixed |
| A failed or cancelled build destroys the previous output | Broken | Fixed |
| Linux system folders are not protected | Broken | Fixed |
| A zip holding only `mods/` loses that folder | Broken | Fixed |
| Duplicate mods with different version styles crash the build | Broken | Fixed |
| Line breaks in a pack name can add commands to `start.sh` | Broken | Fixed |
| The packaged `.exe` loses its settings, because they are saved in a temporary folder | Broken (from reading the code) | Fixed |
| Windows-only fonts and default paths | Broken | Fixed |
| CurseForge mods are listed, not downloaded | Missing | Missing |
| The loader is not installed | Missing | Missing |
| Client-only mods with no metadata are missed; there is no list to fall back on | Missing | Missing |
| No preview or per-mod choice | Missing | Missing |
| No CLI, self-update or data updates | Missing | Missing |

v3 has only run on Linux, without a visible window. Its Windows and macOS builds are untested.

## Minecraft versions and loaders

The version is copied through as text, so any version can be processed. The loader choices are
NeoForge, Forge, Fabric, Quilt, Paper, Purpur and Vanilla, but they only change labels and notes.
Nothing is installed for any of them.

### Hardcoded values that block new versions

| Where | What |
| --- | --- |
| `packcreator/models.py`, `VERSIONS` | Minecraft version list |
| `packcreator/models.py`, `LOADERS` | Loader list |
| `packcreator/parsers.py`, `LOADER_KEYS` | Loader names used in pack files |
| `packcreator/settings.py` | Default version `1.21.1` and loader `NeoForge` |
| `packcreator/builder.py`, `_launch_hint` | Per-loader install notes |
| `packcreator/builder.py`, `CLIENT_DIRS`, `CLIENT_FILES` | Client-only folders and files |
| `packcreator/downloader.py`, `ALLOWED_HOSTS` | Allowed download hosts |

## Every setting

All of these must survive the rewrite.

### Build options

| Key | Label | Default |
| --- | --- | --- |
| `server_mode` | Server pack mode | on |
| `strip_client_mods` | Remove client-only mods | on |
| `include_optional` | Include optional mods | on |
| `download_mods` | Download mods from the pack index | on |
| `include_overrides` | Apply overrides | on |
| `dedupe` | Remove duplicate mods | on |
| `extra_files` | Add self-hosting extras (`eula.txt`, `server.properties`, start scripts, `INSTALL.md`) | off |
| `write_report` | Save a build report | on |
| `compress` | Zip the finished pack | off |
| `warn_overwrite` | Ask before replacing the output folder | on |

### Per build

Source file or folder, output folder, pack name, Minecraft version, loader. Version and loader lock to
what the pack states, with **Change anyway** to unlock them.

### App settings

| Key | Where it can be changed | Default |
| --- | --- | --- |
| `dark` | Settings page and sidebar button | on |
| `output_folder` | v2: set by the first build. v3: Settings page | empty |
| `download_workers` | v2: file only. v3: Settings page | 8 (1 to 16) |
| `cache_dir` | File only | Per-user cache folder |
| `default_version`, `default_loader` | File only | `1.21.1`, `NeoForge` |
| `built_outputs` | Internal, v3 only | empty |
| Delete cached mods | v3: Settings page | |

### Menus and pages

- v2: Overview, Build, Settings (dark theme only), About, and a "How to upload" dialog.
- v3: Build, Settings, Help, and the same dialog.

## How the current `.exe` is built

- PyInstaller, one-file mode, no console, from `Pack Creator Studio.spec`.
- Python 3.14 and PySide6 (Qt 6), 64-bit Windows, 47,086,329 bytes.
- Made by hand, with no build script or CI. Not signed and no version information in the spec.
- Contains parts of Qt the app never uses, such as Qml, Quick, Pdf and VirtualKeyboard.
- SHA-256: `c32cab3d1fc2af13e6d78668d6cc04f91a5c821dba6c7c7a757cdda90fd6e9f4`

## Worth keeping

- The rules in `parsers.py`, `modmeta.py`, `downloader.py` and `paths.py`, and the build-then-swap approach.
- The tests. They describe real pack quirks and can be carried over as cases in any language.
- The version and loader lock, and the Build / Settings / Help layout.

## Live version sources

All checked on 2026-12-20.

| Source | Result |
| --- | --- |
| Mojang manifest | 105 releases, newest 26.4.1 |
| Mojang `javaVersion` | Present on every version tried, from 1.2.5 (Java 8) to 26.4.1 (Java 25) |
| Fabric meta | Stable from 1.14 to 26.4.1 |
| Quilt meta | Stable from 1.14.4 to 26.3, so it trails new Minecraft releases |
| Forge promotions | 1.1 to 26.4.1 |
| NeoForge maven | Through 26.4.1 (beta). 1.20.1 is published separately as `net.neoforged:forge` |
| CurseForge API | Refuses requests without a key |

## Problems to settle in the plan

1. **Forge and NeoForge need Java at export time.** Pre-installing runs their installer. Most users will
   not have the right Java, so the app should download one itself.
2. **Forge and NeoForge have no single `server.jar` on newer versions.** A generic Java egg runs one jar.
   NeoForge publishes [ServerStarterJar](https://github.com/neoforged/ServerStarterJar) (LGPL-2.1) for
   this. It needs testing with both loaders.
3. **Pre-installed zips contain Mojang's server files.** That suits a user's own server, but such a zip
   should not be shared publicly. First-boot install avoids this. The app should say so.
4. **"Press start" depends on the EULA.** If the user does not accept it during export, the server stops
   on first start. The app should ask at export.
5. **CurseForge needs a key from each user**, unless the project runs its own proxy. A key inside an
   open-source app would be public.
6. **Old loader versions may not install headlessly.** "All versions" needs a tested minimum, with a
   clear message below it.
7. **Unsigned apps show warnings** on Windows and macOS. Avoiding that costs money.

## Proposed stack

**TypeScript with Electron for the GUI and Node for the CLI, sharing one core package.** One tool,
electron-builder, produces the Windows installer and portable `.exe`, AppImage, `.deb`, `.rpm` and
`.dmg`, and supports self-updates. The window looks the same everywhere because the browser engine is
bundled, whereas Tauri uses each distro's own WebKit, a common cause of AppImage trouble. TypeScript is
widely known, so the GUI, CLI and core can all be edited in one language with no compiler to set up.
The cost is size, roughly 100 MB per download, against 73 MB for the v3 Linux build. Staying on Python
would keep the existing code, but PyInstaller makes only the program itself: installers, AppImage and
updates would each need separate tools.
