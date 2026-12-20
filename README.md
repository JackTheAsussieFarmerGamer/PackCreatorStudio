<div align="center">

# Pack Creator Studio

**Turn a Minecraft modpack into a server.**

Drop in a modpack and you get one small `server.jar`.<br>
Put it on an empty server, press start, and the server sets itself up.

### Download

<a href="https://github.com/JackTheAsussieFarmerGamer/PackCreatorStudio/releases/latest/download/PackCreatorStudio-windows-setup.exe"><img src="docs/images/buttons/windows.png" width="280" alt="Download for Windows, installer"></a>
<a href="https://github.com/JackTheAsussieFarmerGamer/PackCreatorStudio/releases/latest/download/PackCreatorStudio-linux.AppImage"><img src="docs/images/buttons/linux.png" width="280" alt="Download for Linux, AppImage"></a>
<br>
<a href="https://github.com/JackTheAsussieFarmerGamer/PackCreatorStudio/releases/latest/download/PackCreatorStudio-linux.flatpak"><img src="docs/images/buttons/flatpak.png" width="280" alt="Download for Bazzite and Steam Deck, Flatpak"></a>
<a href="https://github.com/JackTheAsussieFarmerGamer/PackCreatorStudio/releases/latest/download/PackCreatorStudio-macos.dmg"><img src="docs/images/buttons/macos.png" width="280" alt="Download for macOS with Apple silicon"></a>

Free and open source. [More downloads](#more-downloads) · [Help opening it](#opening-it-the-first-time) · [Report a problem](https://github.com/JackTheAsussieFarmerGamer/PackCreatorStudio/issues/new/choose)

</div>

![The mod list, showing which mods are kept and why others are left out](docs/images/mods-dark.png)

## What it does

Modpacks are made for players. Put one straight on a server and it usually crashes, because many of its mods
only work on a player's computer. This app sorts that out.

- **Leaves out client-only mods,** and tells you why for each one. You can change any of them.
- **Makes one small file.** The server downloads the mods, the loader and the right Java by itself.
- **Asks nothing about your server.** No memory, Java version or start command to fill in.
- **Works with** Forge, NeoForge, Fabric and Quilt, from Minecraft 1.7.10 to the newest.
- **Opens** Modrinth `.mrpack` files, CurseForge `.zip` files, other pack archives, and plain folders.

**Jump to:** [Make a server](#make-a-server) · [CurseForge packs](#curseforge-packs) ·
[Fix a problem](#fix-a-problem) · [Settings](#settings) · [Command line](#command-line) ·
[For developers](#for-developers)

---

# Using the app

## Make a server

**1. Make the file**

| Step | What you do |
| --- | --- |
| **Pack** | Drop in the modpack. Its Minecraft version and loader fill themselves in. |
| **Mods** | Look over what is kept and left out. Tick or untick anything you disagree with. |
| **Settings** | Leave these alone, or choose where files are saved and which mods are left out. |
| **Export** | Tick the [Minecraft EULA](https://aka.ms/MinecraftEULA) box if you agree to it, then make the file. |

You get a folder in Downloads with `server.jar` in it, and a `READ ME.md` that lists what happened to every mod.

**2. Put it on a server**

*On a hosting panel,* such as Pterodactyl or Pelican: pick a generic Java server, upload `server.jar` to the
empty server folder, and press start.

*On your own computer:* install [Java](https://adoptium.net), put `server.jar` in an empty folder, open a
terminal there, and run:

```sh
java -jar server.jar
```

The first start takes a few minutes while it downloads everything. After that it starts like any other server.

**3. Update it later**

Make a new `server.jar` from the newer pack and replace the old one. The pack's old mods are swapped for the
new ones. Your worlds, the settings you changed and the mods you added yourself stay.

<details>
<summary><b>More screenshots</b></summary>

![The first step, where you drop in a pack](docs/images/pack-light.png)
![The export step](docs/images/export-dark.png)

</details>

## More downloads

Every button downloads the newest version straight away. All files are also on the
[releases page](https://github.com/JackTheAsussieFarmerGamer/PackCreatorStudio/releases).

**The app**

<a href="https://github.com/JackTheAsussieFarmerGamer/PackCreatorStudio/releases/latest/download/PackCreatorStudio-windows-portable.exe"><img src="docs/images/buttons/windows-portable.png" width="240" alt="Download portable Windows app"></a>
<a href="https://github.com/JackTheAsussieFarmerGamer/PackCreatorStudio/releases/latest/download/PackCreatorStudio-linux.deb"><img src="docs/images/buttons/deb.png" width="240" alt="Download for Debian and Ubuntu, deb"></a>
<a href="https://github.com/JackTheAsussieFarmerGamer/PackCreatorStudio/releases/latest/download/PackCreatorStudio-linux.rpm"><img src="docs/images/buttons/rpm.png" width="240" alt="Download for Fedora and openSUSE, rpm"></a>

**The [command line](#command-line) version, for scripts and machines without a screen**

<a href="https://github.com/JackTheAsussieFarmerGamer/PackCreatorStudio/releases/latest/download/packstudio-cli-windows.exe"><img src="docs/images/buttons/cli-windows.png" width="240" alt="Download the command line version for Windows"></a>
<a href="https://github.com/JackTheAsussieFarmerGamer/PackCreatorStudio/releases/latest/download/packstudio-cli-linux"><img src="docs/images/buttons/cli-linux.png" width="240" alt="Download the command line version for Linux"></a>
<a href="https://github.com/JackTheAsussieFarmerGamer/PackCreatorStudio/releases/latest/download/packstudio-cli-macos"><img src="docs/images/buttons/cli-macos.png" width="240" alt="Download the command line version for macOS"></a>

## Opening it the first time

**Windows 10 and 11.** Run the installer. The app is not signed with a paid certificate, so Windows may say it
protected your PC. Choose **More info**, then **Run anyway**.

**Linux AppImage.** Right-click the file, open its properties and allow it to run as a program, then open it. Or:

```sh
chmod +x PackCreatorStudio-linux.AppImage
./PackCreatorStudio-linux.AppImage
```

**Flatpak.** Open the file with your software store, or run this. The app then shows up in your menu.

```sh
flatpak install --user ./PackCreatorStudio-linux.flatpak
```

**macOS.** Open the disk image and drag the app to Applications. Apple has not checked the app, so macOS blocks
it the first time. Go to **System Settings > Privacy & Security** and choose **Open Anyway**.

The app tells you when there is a new version. Nothing updates until you say so.

## CurseForge packs

CurseForge packs only list numbers for their mods, so downloading them needs a key. It is free:

1. Sign in at [console.curseforge.com](https://console.curseforge.com/) and create an organisation.
2. Open **API keys** and copy your key.
3. Paste it into **App settings > CurseForge API key**.

The key stays on your computer and is never put in the exported file.

**Without a key,** the app looks for the same mods on Modrinth and asks you to confirm each match. Some authors
only allow downloads from the CurseForge website. The app links to those, so you can download them and drop
them in.

## Fix a problem

| What happens | What to do |
| --- | --- |
| The server stops and mentions the EULA | Open `eula.txt` in the server folder, read the [EULA](https://aka.ms/MinecraftEULA), and change `false` to `true` if you agree. |
| The server crashes while loading mods | Read the last lines of its log. Usually a client-only mod was kept: untick it in the Mods step and export again. |
| The log says a mod needs another one | Tick that mod in the Mods step and export again. |
| A mod says **Need you** | The app could not download it. Use its link, then drop the file into the Mods step. |
| The server uses too much or too little memory | Start it with your own amount, such as `java -Xmx6G -jar server.jar`. Otherwise it picks one that suits the machine. |
| `java` is not found | Install [Java](https://adoptium.net). Any version from 8 up will do, because the server gets its own copy if the pack needs a different one. |

Still stuck? [Report it](https://github.com/JackTheAsussieFarmerGamer/PackCreatorStudio/issues/new/choose).
**Help > Report a problem** in the app fills in your version and system for you. Issues are public, so take out
anything private first.

## Settings

The defaults suit most packs.

| Setting | Default | What it does |
| --- | --- | --- |
| Client-only mods | Remove | Remove them, keep them with a warning, or keep everything |
| Remove client-only files | On | Leaves out resource packs, shaders, screenshots, saves and player options |
| Include optional mods | On | Keeps mods the pack says a server can do without |
| Remove duplicate mods | On | Keeps only the newest when a mod is in the pack twice |
| Download mods | On | Off means mods the pack links to are only listed |
| Include the pack's own files | On | Configs, scripts and other files from the pack |
| Save to | Downloads | Where the finished folder goes |
| Folder name | `{pack}-{version}-server` | `{mc}` and `{loader}` work too |
| Message of the day | From the pack | The text players see in their server list |
| Ask before replacing a file | On | Off replaces an older `server.jar` for the same pack |
| Save notes next to the file | On | Writes `READ ME.md` |

**App settings** has the theme, your CurseForge key, where downloads are kept, and which updates are checked for.

| | Settings | Downloaded mods |
| --- | --- | --- |
| Windows | `%APPDATA%\PackCreatorStudio` | `%LOCALAPPDATA%\PackCreatorStudio\cache` |
| Linux | `~/.config/PackCreatorStudio` | `~/.cache/PackCreatorStudio` |
| Flatpak | in `~/.var/app/io.github.jacktheasussiefarmergamer.PackCreatorStudio` | the same folder |
| macOS | `~/Library/Application Support/PackCreatorStudio` | `~/Library/Caches/PackCreatorStudio` |

## Command line

`packstudio` is one file that needs nothing installed. [Download it](#more-downloads) and rename it to
`packstudio`. On Linux and macOS, also run `chmod +x packstudio`.

```sh
packstudio convert pack.mrpack -o server.jar --accept-eula
packstudio preview pack.mrpack          # see which mods would be kept
packstudio versions 1.21.1              # newest loader versions for a Minecraft version
packstudio update                       # get the newest client-only mod list
packstudio convert --help               # every option
```

| Option | What it does |
| --- | --- |
| `--accept-eula` | Says you have read and accept the Minecraft EULA. Without it, the server waits until you edit `eula.txt`. |
| `--keep`, `--remove`, `--add` | Keep or remove a mod by name, or add a `.jar`. Use them as often as you need. |
| `--minecraft`, `--loader`, `--loader-version` | Use these instead of what the pack says |
| `--force` | Replaces an existing `server.jar` |
| `--json` | Prints output that a script can read |

Every setting has an option too, such as `--client-mods warn`. The command returns an error code when it fails.
For CurseForge packs, put your key in the `CURSEFORGE_API_KEY` environment variable.

---

# For developers

You are welcome to learn from the code, change it, and send your changes back. You do not need to be a
programmer for the most useful fix: [adding a client-only mod to the list](#easy-ways-to-help).

It is a [Tauri 2](https://tauri.app) app. The work is done in Rust, the window is plain TypeScript without a
framework, and the part that runs on the server is one Java file.

## Build and run it

You need [Rust](https://rustup.rs), [Node.js](https://nodejs.org) 24, and a few system packages.
[CONTRIBUTING.md](CONTRIBUTING.md#build-it) lists those for each system, and has a ready-made container for
Bazzite and other immutable systems.

```sh
git clone https://github.com/JackTheAsussieFarmerGamer/PackCreatorStudio
cd PackCreatorStudio/app
npm ci
npm run tauri dev      # run the app, reloading as you edit
npm run tauri build    # make the packages for your system
```

Only want the command line version? That needs just Rust:

```sh
cargo run -p packstudio -- convert pack.mrpack
```

## How it works

```mermaid
flowchart LR
  pack["Modpack"] --> open["pack::open<br>what is in it"]
  open --> plan["plan::make<br>which mods to keep"]
  plan --> run["export::run<br>write the file"]
  run --> jar["server.jar"]
  jar --> starter["Starter.java<br>sets up the server"]
```

The app and the command line version both call the same three functions in `crates/core`.

**Sorting the mods.** Each mod is checked against what the pack says about it, what Modrinth says, the mod's own
metadata, and the community list in `data/client-only.json`. A mod stays unless something says it is
client-only, and the reason is shown next to it. What the user picks by hand always wins.

**The exported file.** `server.jar` is `starter/starter.jar` with two things added:

| Inside | What it is |
| --- | --- |
| `setup.txt` | The mods to download with their checksums, the loader to install, and the Java version |
| `files/` | The pack's own configs and scripts, mods that came inside the pack, and mods added by hand |

**On the server.** When it first starts, or when `server.jar` has changed, the starter:

1. Unpacks the pack's files, without touching configs the owner has changed.
2. Downloads the mods and checks each one against its checksum.
3. Gets Java from [Adoptium](https://adoptium.net) if the server has the wrong version, into `.packstudio`.
4. Runs the loader's own installer.
5. Starts Minecraft, with a memory limit that suits the machine unless the start command sets one.

**Staying current.** No Minecraft or loader version is written in the code. The app asks Mojang, Fabric, Quilt,
Forge and NeoForge, and remembers the answers for a day.

**Staying safe.** The app only downloads from the sites in `data/hosts.json`, even after a redirect. Your pack
is only read. A `server.jar` is replaced only once the new one is complete.

## Where things are

| Folder | What it holds |
| --- | --- |
| [`data`](data) | Everything that can be changed without programming: mod lists, settings, loaders, update notes |
| [`crates/core`](crates/core) | Reading packs, sorting mods, writing `server.jar` |
| [`crates/cli`](crates/cli) | The `packstudio` command |
| [`starter`](starter) | The Java program inside every `server.jar` |
| [`app/src-tauri`](app/src-tauri) | The desktop window, which passes work to `crates/core` |
| [`app/ui`](app/ui) | The interface: `main.ts` has the screens, `styles.css` has the look |
| [`scripts`](scripts) | The server check and release helpers |
| [`packaging`](packaging) | The build container and the Flatpak |
| [`docs`](docs) | The plan for this version, and screenshots |

## Easy ways to help

| I want to… | Change this |
| --- | --- |
| Add a client-only mod | [`data/client-only.json`](data/client-only.json). Apps get the new list within a day. |
| Change a setting's default or wording | [`data/settings.json`](data/settings.json). The app and the command line both read it. |
| Change the starting `server.properties` | [`data/server-properties.json`](data/server-properties.json) |
| Change the colours or the look | The top of [`app/ui/styles.css`](app/ui/styles.css) |
| Add a mod loader | [The steps in CONTRIBUTING.md](CONTRIBUTING.md#add-a-loader) |
| Change what the server does | [`Starter.java`](starter/packstudio/Starter.java), then [rebuild it](CONTRIBUTING.md#change-what-the-server-does) |
| Make a release | [The steps in CONTRIBUTING.md](CONTRIBUTING.md#make-a-release) |

To send a change, fork the repo, make a branch, and open a pull request that says what you changed and how you
checked it. Not sure about an idea?
[Open an issue](https://github.com/JackTheAsussieFarmerGamer/PackCreatorStudio/issues/new/choose) first.

## Test it

```sh
cargo test --workspace
cargo clippy --workspace --all-targets -- -D warnings
cd app && npm run build
```

Once everything is downloaded, those work offline. The next one makes real servers and starts each of them twice. It needs Linux, Java and several
GB of downloads, and it accepts the Minecraft EULA for the test servers:

```sh
cargo build --release -p packstudio
node scripts/check-servers.mjs                        # every loader on six Minecraft versions
node scripts/check-servers.mjs --only fabric:1.21.1   # just one
node scripts/check-servers.mjs --pack my.mrpack       # a real pack
```

GitHub runs the first set on Windows, Linux and macOS for every push, and starts a server on the newest versions
every day.

---

# About this project

Pack Creator Studio was created and is directed by
[**Jack The Aussie Farmer Gamer**](https://github.com/JackTheAsussieFarmerGamer), to give the Minecraft community
a useful free tool that others can learn from and improve.

AI tools are used as a programming assistant to turn ideas into working code, and they wrote much of version 3.
The idea, the features and the decisions about where the project goes are Jack's.

Thank you to everyone who uses it, tests it, reports problems or helps make it better.

**Licence:** [GPL-3.0](LICENSE). You can use it, change it and share it. If you share a changed version, share its
source code under the same licence. The pixel font is
[Jersey 10](https://github.com/scfried/soft-type-jersey), under the [SIL Open Font License](app/ui/fonts/OFL.txt).

Not affiliated with Mojang, Microsoft, Modrinth or CurseForge.
