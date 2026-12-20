# Contributing

Fixes of any size are welcome. The most useful one needs no programming: adding a client-only mod to the list.

## Add a client-only mod

Open [data/client-only.json](data/client-only.json) and add a line to `mods`:

```json
{ "name": "Sodium", "ids": ["sodium"] },
```

Each id is compared with the mod's own id, its page name on Modrinth or CurseForge, and the start of its
file name. Only add mods that do nothing on a server or stop it from starting. Say in your pull request how
you know. Apps download the new list within a day of it reaching `main`.

The same file lists client-only folders and files. [data/server-properties.json](data/server-properties.json)
holds the starting values for `server.properties` and updates the same way.

## Where things are

| Folder | What it holds |
| --- | --- |
| `data` | Everything that can be changed without programming |
| `crates/core` | Reading packs, sorting mods, writing `server.jar` |
| `crates/cli` | The `packstudio` command |
| `starter` | The Java program inside every `server.jar`, which sets up the server |
| `app/src-tauri` | The desktop window, which passes work to `crates/core` |
| `app/ui` | The interface, in plain TypeScript |
| `scripts` | The server check and release helpers |
| `packaging` | The build container and the Flatpak |

A conversion goes through `pack::open` (what is in the pack), `plan::make` (which mods to keep) and
`export::run` (write the file). The app and the CLI both call these three.

Settings live in `data/settings.json`. Add one there and it shows up in the app and as a CLI flag. Then read
it in the core with `ctx.settings`.

## Build it

You need [Rust](https://rustup.rs) and [Node.js](https://nodejs.org) 24, plus:

- **Windows:** the Visual Studio C++ Build Tools. WebView2 comes with Windows 10 and 11.
- **macOS:** Xcode Command Line Tools, from `xcode-select --install`.
- **Debian and Ubuntu:** `sudo apt install build-essential libwebkit2gtk-4.1-dev librsvg2-dev libayatana-appindicator3-dev rpm xdg-utils`
- **Fedora:** `sudo dnf install gcc webkit2gtk4.1-devel librsvg2-devel libappindicator-gtk3-devel openssl-devel rpm-build`
- **Arch:** `sudo pacman -S --needed base-devel webkit2gtk-4.1 librsvg libappindicator-gtk3`

Then:

```sh
cd app
npm ci
npm run tauri dev      # run the app, reloading as you edit
npm run tauri build    # make the packages for your system
```

The CLI needs only Rust: `cargo run -p packstudio -- convert pack.mrpack`.

### Bazzite, Silverblue and other immutable systems

Build inside a container so you do not have to layer packages. With Distrobox:

```sh
podman build -t packstudio-dev packaging/container
distrobox create --name packstudio --image packstudio-dev
distrobox enter packstudio
```

Your home folder is available inside, so the commands above work as they are. Windows opened by
`npm run tauri dev` appear on your desktop. With Toolbox, make a Fedora one with `toolbox create` and install
the Fedora packages listed above.

VS Code users can choose **Reopen in Container** instead, which uses the same image.

Release packages are built on Ubuntu 22.04 because a program built there also runs on newer systems. That is
why the container uses it too.

### The Flatpak

After a release build:

```sh
packaging/flatpak/build.sh target/release/pack-creator-studio PackCreatorStudio-linux.flatpak
```

This packaging was written with AI help, and so was much of the app. Flathub does not accept AI-written
manifests or submissions, and needs AI-written code to be disclosed. If the app goes there, a person has to
write that manifest and send it in.

## Test it

```sh
cargo test --workspace
cargo clippy --workspace --all-targets -- -D warnings
cd app && npm run build
```

The tests above work offline. To prove that exported files start, this makes one for every loader on six
Minecraft versions and runs each server twice. It needs Java and Linux:

```sh
cargo build --release -p packstudio
node scripts/check-servers.mjs                        # everything; several GB of downloads
node scripts/check-servers.mjs --only fabric:1.21.1   # only one
node scripts/check-servers.mjs --pack my.mrpack       # a real pack
```

It accepts the [Minecraft EULA](https://aka.ms/MinecraftEULA) for the test servers, so read that first.

## Change what the server does

An exported `server.jar` is `starter/starter.jar` with two things added: `setup.txt`, which lists the mods and
the loader to install, and `files/`, which holds the pack's own files. `crates/core/src/export.rs` writes them
and `starter/packstudio/Starter.java` reads them, so change both together.

After editing `Starter.java`, run `starter/build.sh` and commit the new `starter.jar`. You need a JDK, version 9
to 21. The starter has to run on Java 8, because servers for old Minecraft versions do.

## How versions stay current

No Minecraft or loader version is written in the code. The app asks these sources and keeps each answer for a
day. With no internet it uses the last one it saved.

| What | Source |
| --- | --- |
| Minecraft versions, server jar and Java version | Mojang's version manifest |
| Fabric and Quilt | Their meta APIs |
| Forge and NeoForge | Their Maven repositories |
| Java, when a server has the wrong one | Adoptium |

A GitHub job exports a file for the newest versions and starts it every day. If one fails, it opens an issue,
or comments on the one already open.

## Add a loader

1. Add an entry to [data/loaders.json](data/loaders.json). The note at the top explains the placeholders.
   If its versions come from a Fabric-style meta API or a Maven repository like Forge's, copy the closest
   entry.
2. If it lists versions some other way, add a case in `crates/core/src/versions.rs`.
3. If it installs or starts some other way, change `crates/core/src/loaders.rs` and `Starter.java`.
4. Add the hosts it downloads from to [data/hosts.json](data/hosts.json).
5. If its mods have their own metadata file, read it in `crates/core/src/jar.rs`.
6. Run `node scripts/check-servers.mjs --only yourloader:1.21.1`.

`loaders.json` and `hosts.json` ship inside the app and never update over the network. They decide which
programs run and where downloads come from, so a change to them needs a release.

## Make a release

Once only, set up one-click updates:

1. Run `npx tauri signer generate -w packstudio.key` in `app`, outside any shared folder. Back up the key and
   its password. Without them, installed apps can never update again.
2. In the repository settings, under **Secrets and variables > Actions**, add the secrets
   `TAURI_SIGNING_PRIVATE_KEY` and `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`, and the variable
   `PACKSTUDIO_UPDATE_PUBKEY` with the contents of `packstudio.key.pub`.

Without the key, releases still build, and the app links to the download page.

For each release:

1. Change `version` in `Cargo.toml` and `app/package.json`, and add it to the Flatpak's `metainfo.xml`.
2. Add the version and what changed to [data/whats-new.json](data/whats-new.json). `major` is for fixes to things
   that broke the app or something everyone used, then `new`, then `fixes` for small bugs. The app shows this once
   after the update. A test fails if you forget.
3. Push a tag such as `v3.0.0`. GitHub builds everything and makes a draft release.
4. Try the downloads, then publish the draft.
