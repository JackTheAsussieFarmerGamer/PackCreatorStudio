# PRD: Pack Creator Studio rewrite

> **Changed on 20 December 2026, after the first build.** Jack asked for one file instead of a whole server,
> and no questions about the server's specs. The export is now a small `server.jar`. On its first start it
> downloads the mods, installs the loader and gets the right Java. This replaces everything below about
> zips, installing loaders at export, start scripts, memory, Java on the user's computer, player limits and
> `server.properties` presets.

Status: **approved on 20 December 2026**. Background is in [AUDIT.md](AUDIT.md).

## Introduction

Pack Creator Studio turns a Minecraft modpack made for players into a zip that runs a server. You
upload the zip to an empty server and press start. The loader, mods and configs are already in place.

The current app stops short of that: you still install the loader and collect CurseForge mods yourself.

## Goals

- Turn a Modrinth `.mrpack` or CurseForge `.zip` into one server zip, with no terminal and nothing to install first.
- The zip starts on a VPS, a home PC, and a generic Java egg on Pterodactyl or Pelican.
- New Minecraft and loader versions work without a new release of the app.
- People can download a normal app for Windows, Linux or macOS, or use the CLI.
- Other people can read, change and build it on any of those systems.

## Decisions

| Topic | Decision |
| --- | --- |
| Stack | Tauri 2: Rust core, TypeScript interface |
| Licence | GPL-3.0. Copies already shared under MIT stay MIT |
| CurseForge | Each user adds their own key; Modrinth is tried first |
| Java for installers | Use a matching one if found, otherwise ask, then download a private copy |
| Look | Modern Minecraft: clean layout, with grass, dirt and stone colours |
| Main screen | Four steps: Pack, Mods, Settings, Export |
| EULA | Unticked box on every export |
| Oldest supported Minecraft | 1.7.10. Older versions are attempted and may fail with a clear message |
| Intro | Blocks stack into the grass block logo, then the welcome text and credit, about 4 seconds |
| Downloads | Windows installer and portable `.exe`, AppImage, Flatpak, `.deb`, `.rpm`, `.dmg`, CLI. No AUR at first |
| App updates | One click where the platform allows it |
| Pushing | Work stays on the local `rewrite` branch until Jack says otherwise |

### Stack

Tauri builds the Windows installer, AppImage, `.deb`, `.rpm` and `.dmg` from one project, with signed
updates. The Rust core is shared by the GUI and the CLI, and the CLI is a single file with nothing to
install. Downloads are smaller than Electron's, except the AppImage, which carries its own WebKit.
There are two costs. Rust is harder for newcomers than Python, so anything people are likely to tweak lives in
data files, and the interface is plain TypeScript. Tauri also uses the system's web engine on Linux, so the
AppImage must be built on an old base (Ubuntu 22.04) and tested on several distros.

## Changes to the brief

1. **Flathub.** Flathub does not accept manifests with AI-written or AI-assisted content, AI tools may not
   open or write the submission, and AI-written app code must be disclosed. Reviewers can reject an app over it. So:
   - Releases include a `.flatpak` file that installs on Bazzite and other distros.
   - The manifest used for that is marked as AI-assisted and is not for Flathub.
   - If Jack wants the app on Flathub, Jack writes that manifest and submits it.
2. **CurseForge without a key.** CurseForge manifests hold only project and file numbers, so hash lookups need
   the key. Many exports also include `modlist.html`, which links to each project. Without a key, the app uses
   those links to suggest Modrinth matches. The exact file is not known, so the user confirms them.
3. **`.flatpak` updates.** A bundle installed from a file does not update by itself. Those users get the notice
   with a link, until the app is on Flathub or has its own Flatpak repository.
4. **Pre-installed zips** contain Mojang's server files. They are for your own server, not for sharing. The
   export screen says so, and first-boot install avoids it.
5. **Scheduled checks** only run from the default branch, so they start once `rewrite` is merged. GitHub also
   pauses them in public repos after 60 days without activity.

## User stories

Every story also needs: tests pass, `cargo clippy` and the TypeScript check are clean, and UI stories are
checked in the running app in both themes.

### Milestone 1: Core and CLI

#### US-001: Project skeleton
**Description:** As a contributor, I want one clear project layout so that I can find and build each part.

- [ ] Rust workspace with `core`, `cli` and `app` (Tauri), and the interface in `ui`
- [ ] A container definition builds everything on an immutable distro
- [ ] `LICENSE` is GPL-3.0 and the old Python app is removed from the branch

#### US-002: Read packs
**Description:** As a user, I want my pack recognised so that I do not type in its details.

- [ ] Reads `.mrpack`, CurseForge `.zip`, plain archives and folders
- [ ] The pack quirks covered by the current tests have matching Rust tests
- [ ] Archive entries that escape the target folder are rejected

#### US-003: Live versions
**Description:** As a user, I want new Minecraft versions to work the day they appear.

- [ ] Versions come from Mojang, Fabric, Quilt, Forge and NeoForge; none are listed in code
- [ ] The Java version comes from Mojang's `javaVersion`
- [ ] With no network, the last saved list is used and its date is shown

#### US-004: Download mods safely
**Description:** As a user, I want mods fetched and checked so that the server gets the right files.

- [ ] Parallel downloads with hash checks, mirrors, retries, caching and cancel
- [ ] Only allowed hosts are contacted, including after redirects

#### US-005: Resolve CurseForge mods
**Description:** As a user, I want CurseForge packs to work as far as CurseForge allows.

- [ ] With a key, files are resolved and checked through the API
- [ ] Without a key, suggested Modrinth matches need confirming
- [ ] Blocked mods are listed with links, and files the user adds are checked by hash where one is known

#### US-006: Decide which mods to keep
**Description:** As a user, I want client-only mods found, with the reason given.

- [ ] Order: user's choice, pack's own data, Modrinth data, community list, data inside the jar
- [ ] Each result records its reason, and unknown mods are kept

#### US-007: Install loaders
**Description:** As a user, I want the loader already installed so that I only press start.

- [ ] Fabric, Quilt, Forge and NeoForge, each behind the same interface
- [ ] NeoForge for 1.20.1 uses its separate package
- [ ] Java is downloaded only after a yes; in the CLI, with `--allow-java-download`
- [ ] A failed install explains why and offers first-boot install

#### US-008: Write the server zip
**Description:** As a server owner, I want a zip I can upload and start.

- [ ] Contains the pack, `server.jar`, start scripts, `eula.txt`, `server.properties` and `SERVER_README.md`
- [ ] Pre-installed and first-boot modes both work
- [ ] `java -jar server.jar` starts every supported loader
- [ ] An existing zip is replaced only after the new one is complete

#### US-009: CLI
**Description:** As an admin, I want to convert packs in a terminal or CI.

- [ ] `packstudio convert pack.mrpack -o out/` works, and every setting has a flag
- [ ] Settings load from a file; `--json` gives machine-readable output; failures return a non-zero code
- [ ] The welcome message shows once, and never when output is piped

#### US-010: Prove it on real servers
**Description:** As Jack, I want proof that the zips start.

- [ ] Real packs reach "Done" in a clean container for each loader, on 1.7.10, 1.12.2, 1.16.5, 1.20.1, 1.21.1 and the latest, where that loader exists
- [ ] Tested with the Java image and start command used by a generic Pterodactyl egg

### Milestone 2: The app

#### US-011: Design
**Description:** As Jack, I want to approve the look before it is built.

- [ ] Mock-ups of the four steps and the settings screen, in dark and light, approved by Jack

#### US-012: Pack step
**Description:** As a user, I want to drop in a pack and see what it is.

- [ ] Drag and drop and a file picker both work, with name, version, loader and mod count shown
- [ ] Version and loader lock to the pack, with **Change anyway**

#### US-013: Mods step
**Description:** As a user, I want to see and change which mods are kept.

- [ ] Kept, removed and needs-download groups, with search and the reason for each mod
- [ ] Any mod can be switched, and stays responsive with 500 mods
- [ ] Files for blocked mods can be dropped in

#### US-014: Settings step and settings screen
**Description:** As a user, I want to control each automatic step.

- [ ] Every setting below is present, saved, and can be exported, imported and reset
- [ ] An exported settings file leaves out the CurseForge key unless the user includes it

#### US-015: Export step
**Description:** As a user, I want one button that makes the zip.

- [ ] Progress, log and cancel; then buttons to open the folder and read the upload guide
- [ ] The EULA box starts unticked, with a link and a warning if it is left that way

#### US-016: Intro and walkthrough
**Description:** As a new user, I want a short welcome and an optional tour.

- [ ] The intro plays on first launch only and skips on any click or key
- [ ] The credit links to `https://github.com/JackTheAsussieFarmerGamer`
- [ ] The five-step tour has Next, Back and Skip, and both can be replayed
- [ ] With reduced motion set on the system, the intro is a simple fade

#### US-017: Design review
**Description:** As Jack, I want the interface checked against the design skills.

- [ ] Reviewed with web-design-guidelines and impeccable, and the findings fixed
- [ ] Everything works by keyboard, and text contrast meets WCAG AA

### Milestone 3: Staying current

#### US-018: Data updates
**Description:** As a user, I want community fixes without a new app release.

- [ ] Data files update from the repo and are checked before use; a bad file is ignored
- [ ] A note says when data changed, and updates can be turned off

#### US-019: App updates
**Description:** As a user, I want to know about new versions without being nagged.

- [ ] One-click update for the Windows installer, AppImage and macOS app; a link for the others
- [ ] A dismissed version is not shown again

#### US-020: Daily check
**Description:** As Jack, I want to hear about breakage before users do.

- [ ] A scheduled job converts and starts test packs on the latest versions
- [ ] A failure opens one issue, or updates the one already open

### Milestone 4: Release

#### US-021: Packages
**Description:** As a user, I want a normal download for my system.

- [ ] GitHub Actions tests on Linux, Windows and macOS, and builds every package for a tag
- [ ] AppImage starts on Ubuntu, Fedora, Arch and Bazzite, on X11 and Wayland
- [ ] The app shows its icon and name in each system's menu

#### US-022: Docs
**Description:** As a newcomer, I want to understand the project quickly.

- [ ] README with screenshots, one download link per system, CLI use and how to get a CurseForge key
- [ ] CONTRIBUTING covers building, adding a client-only mod, adding a loader, and live versions
- [ ] All docs are edited with the unslop skill

## Functional requirements

- FR-1: The output is always one `.zip`, saved to the system's Downloads folder unless another is chosen. The choice is remembered.
- FR-2: Modrinth files marked `unsupported` for servers are dropped; `required` and `optional` are kept by default.
- FR-3: `overrides/` is applied first, then `server-overrides/`. `client-overrides/` is never applied.
- FR-4: The app never accepts the EULA by itself. In the CLI it takes `--accept-eula`.
- FR-5: The CurseForge key is read from settings or `CURSEFORGE_API_KEY`, and is never logged or written to a zip.
- FR-6: Text from a pack is cleaned before it goes into a script.
- FR-7: `SERVER_README.md` lists the Minecraft, loader and Java versions, the start command and jar name, removed mods with reasons, and mods still needed.
- FR-8: An unexpected version or failure shows what happened and suggests checking for an update. It never crashes the app.
- FR-9: Versions refresh on start, once a day while the app is open, and with a **Refresh versions** button.
- FR-10: These are data files: client-only mods, loader definitions, `server.properties` presets, default settings, download hosts.
- FR-11: Downloaded data files can never contain commands for the app to run.

### Settings

| Setting | Default | From the current app |
| --- | --- | --- |
| Client-only mods: remove, warn only, or keep all | remove | `server_mode`, `strip_client_mods` |
| Client-only folders and files: remove or keep | remove | `server_mode` |
| Include optional mods | on | `include_optional` |
| Download mods | on | `download_mods` |
| Apply overrides | on | `include_overrides` |
| Remove duplicate mods | on | `dedupe` |
| Install loader: at export or on first boot | at export | new |
| Start scripts: `start.sh`, `start.bat` | both | `extra_files` |
| Server memory | 4 GB | new |
| `server.properties` preset, MOTD, players, view distance | Default preset | `extra_files` |
| Include `SERVER_README.md` | on | `extra_files` |
| Save a build report beside the zip | on | `write_report` |
| Also keep the unzipped folder | off | replaces `compress` |
| Ask before replacing a file | on | `warn_overwrite` |
| Output folder | Downloads | `output_folder` |
| Zip name | `{pack}-{version}-server.zip` | new |
| CurseForge key | empty | new |
| Downloads at once | 8 | `download_workers` |
| Cache folder, and delete cached mods | Per-user cache | `cache_dir` |
| Version and loader for packs that state neither | ask | `default_version`, `default_loader` |
| Theme: system, dark or light | system | `dark` |
| Refresh versions automatically | on | new |
| Update data files automatically | on | new |
| Check for app updates | on | new |
| Replay intro and walkthrough | button | new |

## Non-goals

- Hosting, uploading to or managing servers.
- Making or editing modpacks, or building client packs.
- Bedrock packs, and installing Paper or Purpur. Packs that use plugins are converted without a loader, with a note.
- Paid code signing. Windows and macOS will warn on first open.
- ARM builds for Windows and Linux in the first release.

## Design considerations

- Builds on the green v3 look: grass, dirt and stone colours, small corner radii and the grass block logo.
- Minecraft's own textures, fonts and logo are not used.
- Plain words in the interface. Technical details go in the log.

## Technical considerations

- Newer Forge and NeoForge have no single server jar. NeoForge's ServerStarterJar (LGPL-2.1) is the planned
  `server.jar`. It is tested first in US-007, because the plan depends on it.
- Forge and NeoForge installers are third-party programs run on the user's computer. They come only from the official sources.
- App updates are signed. Jack keeps the private key as a GitHub secret. If it is lost, installed apps cannot update.

## Success metrics

- Every loader and version pair in US-010 starts from an empty folder with one command.
- A new user goes from opening the app to a finished zip without reading the docs.
- A new Minecraft release with a working loader needs no change to the app.

## Plan

| Milestone | Result | Needed from Jack |
| --- | --- | --- |
| 1. Core and CLI | A command that makes working server zips | A CurseForge key for testing, kept out of the repo |
| 2. The app | The finished interface | Approve the mock-ups |
| 3. Staying current | Data updates, app updates, daily check | Create the update signing key |
| 4. Release | Packages and docs, then 3.0.0 | Permission to push; test on Windows; approve the release |

Stories are done in order, in small commits. After approval they are turned into `prd.json` for ralph.

## Open questions

- Does Jack want to submit to Flathub later?
- Should the old `.exe` be removed from `main` before the new release? It can delete a user's source pack.
