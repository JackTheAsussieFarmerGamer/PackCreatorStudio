# Pack Creator Studio

Turn a Minecraft modpack into a server. Drop in a Modrinth `.mrpack` or a CurseForge `.zip` and you get
one small `server.jar`. Put it on an empty server and press start. The server does the rest.

- Leaves out mods that only work on a player's computer, and tells you why for each one
- The server downloads the mods and installs Fabric, Quilt, Forge or NeoForge by itself
- Nothing to fill in about your server: no memory, Java version or start command
- Works with Minecraft 1.7.10 and newer, including versions that came out after the app did
- Runs on Windows, Linux and macOS, with a command line version for servers and scripts

![The mod list, showing which mods are kept and why others are left out](docs/images/mods-dark.png)

<details>
<summary>More screenshots</summary>

![The first step, where you drop in a pack](docs/images/pack-light.png)
![The export step](docs/images/export-dark.png)

</details>

## Download

| System | Download |
| --- | --- |
| Windows 10 and 11 | [Installer](https://github.com/JackTheAsussieFarmerGamer/PackCreatorStudio/releases/latest/download/PackCreatorStudio-windows-setup.exe) |
| Linux | [AppImage](https://github.com/JackTheAsussieFarmerGamer/PackCreatorStudio/releases/latest/download/PackCreatorStudio-linux.AppImage) |
| Bazzite, Silverblue, Steam Deck | [Flatpak](https://github.com/JackTheAsussieFarmerGamer/PackCreatorStudio/releases/latest/download/PackCreatorStudio-linux.flatpak) |
| macOS (Apple silicon) | [Disk image](https://github.com/JackTheAsussieFarmerGamer/PackCreatorStudio/releases/latest/download/PackCreatorStudio-macos.dmg) |

The [releases page](https://github.com/JackTheAsussieFarmerGamer/PackCreatorStudio/releases) also has a
portable Windows `.exe`, `.deb` and `.rpm` packages, and the command line version.

### Windows

Run the installer. The app is not signed with a paid certificate, so Windows may say it protected your PC.
Choose **More info**, then **Run anyway**.

### Linux

For the AppImage, allow it to run and open it:

```sh
chmod +x PackCreatorStudio-linux.AppImage
./PackCreatorStudio-linux.AppImage
```

For the Flatpak, which adds the app to your menu:

```sh
flatpak install --user ./PackCreatorStudio-linux.flatpak
```

The Flatpak does not update itself. The app tells you when there is a new version to download.

### macOS

Open the disk image and drag the app to Applications. The app is not notarised by Apple, so the first time
you open it, macOS blocks it. Go to **System Settings > Privacy & Security** and choose **Open Anyway**.

## Using it

1. **Pack.** Drop in the modpack. The Minecraft version and loader fill themselves in.
2. **Mods.** Look over what is kept and left out. Tick or untick anything you disagree with.
3. **Settings.** Choose where files are saved and which kinds of mods are left out, or leave the defaults.
4. **Export.** Accept the [Minecraft EULA](https://aka.ms/MinecraftEULA) if you agree to it, then make the file. It goes in its own folder in Downloads.

Then put `server.jar` in an empty server folder and start it. On a hosting panel such as Pterodactyl or
Pelican, pick a generic Java server, upload the file and press start. On your own computer, install
[Java](https://adoptium.net) and run this in the folder:

```sh
java -jar server.jar
```

The first start takes a few minutes. The server downloads the mods, the loader and Minecraft, and checks each
mod against its checksum. If the pack needs another version of Java, it gets its own copy. Later starts skip all that.

When the start command does not set the memory, the server picks an amount that suits the machine. To choose
it yourself, use `java -Xmx6G -jar server.jar`.

To update a pack, replace `server.jar` with one made from the new version. Old mods are swapped for the new
ones. Worlds, changed configs and mods you added stay.

## CurseForge packs

CurseForge packs only list numbers for their mods, so downloading them needs an API key. Keys are free:

1. Sign in at [console.curseforge.com](https://console.curseforge.com/) and create an organisation.
2. Open **API keys** and copy your key.
3. Paste it into **App settings > CurseForge API key**.

The key stays on your computer. It is never put in the exported file.

Without a key, the app looks for the same mods on Modrinth and asks you to confirm each match. Some authors
only allow downloads from the CurseForge website. The app links to those mods so you can download them and
drop them in.

## Command line

`packstudio` is a single file that needs nothing installed. Download it from the releases page, then:

```sh
packstudio convert pack.mrpack -o server.jar --accept-eula
packstudio preview pack.mrpack          # see which mods would be kept
packstudio versions 1.21.1              # newest loader versions for a Minecraft version
packstudio convert --help               # every setting has a flag
```

`--accept-eula` means you have read and accept the Minecraft EULA. Leave it out and the server waits until
you edit `eula.txt`. Add `--json` for output a script can read. The command returns an error code when it
fails. For CurseForge packs, put your key in the `CURSEFORGE_API_KEY` environment variable.

## If the server does not start

Read the last lines of its log. Usually a client-only mod was kept: untick it in the Mods step and export
again. If the log says a mod needs one that was left out, tick that one. Then please
[open an issue](https://github.com/JackTheAsussieFarmerGamer/PackCreatorStudio/issues) so the mod list can
be fixed for everyone.

## Contributing

[CONTRIBUTING.md](CONTRIBUTING.md) explains how to build the app, add a client-only mod, or add a loader.

## Licence

[GPL-3.0](LICENSE). Made by [Jack The Aussie Farmer Gamer](https://github.com/JackTheAsussieFarmerGamer).

Not affiliated with Mojang, Microsoft, Modrinth or CurseForge.
