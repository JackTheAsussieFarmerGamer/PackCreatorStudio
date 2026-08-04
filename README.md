# Pack Creator Studio

Takes a Minecraft modpack built for players and turns it into a folder you can
upload to a server.

```
pip install -r requirements.txt
python main.py
```

## What it accepts

| Source | What happens |
| --- | --- |
| `.mrpack` (Modrinth) | Reads `modrinth.index.json`, **downloads every mod it lists**, merges `overrides/` and `server-overrides/` |
| `.zip` (CurseForge export) | Reads `manifest.json`, copies `overrides/`, lists the mods it cannot fetch in `MISSING_MODS.md` |
| `.zip` / `.mcpack` | Copies the server-relevant contents, unwrapping a single top-level folder if there is one |
| a folder | Same, straight from disk |

## The version and loader lock

When an imported pack states its own Minecraft version and loader, those two
fields are filled in and then **locked**, so a stray click cannot turn a
NeoForge 1.21.1 pack into a Forge 1.20.2 build. A pack with no metadata (a plain
`.zip` or a bare folder) leaves them editable, since there is nothing to trust.

**Change anyway** unlocks them behind a confirmation, and if the values still
disagree with the pack when you press build, you get one final warning. Loading
another pack re-locks to the new values.

## Why downloading matters

A `.mrpack` **does not contain any mods**. It is a zip holding an index of
download URLs plus an `overrides/` folder of configs. Extracting it and copying
the files gives you a pack with an empty `mods/` directory. Pack Creator Studio
fetches each mod from the URL in the index, checks it against the SHA-512 in
the index, and caches it so the next build of the same pack is near-instant.

## What gets left out of a server build

- Mods the pack index marks `"server": "unsupported"`.
- Mods whose own jar metadata says they are client-only: `fabric.mod.json`
  (`"environment": "client"`), `quilt.mod.json`, or `clientSideOnly = true` in
  `META-INF/mods.toml` / `neoforge.mods.toml`. This is read from the jar, not
  guessed from the file name, so `clientcommands.jar` survives and an
  innocuously named client mod does not.
- `resourcepacks/`, `shaderpacks/`, `saves/`, `screenshots/`, `options.txt`,
  `servers.dat` and friends.
- `logs/`, `crash-reports/` and editor leftovers.

Filtering is a deny-list. Anything not on it is kept, so `kubejs/`, `world/`,
`libraries/` and whatever else your pack ships all survive.

## What you get out

The output folder holds **pack content only**, so you can upload it straight to
a host like Modrinth Servers and start the server:

```
your-pack-server/          <- upload the contents of this
  mods/                    only what a dedicated server loads
  config/                  overrides and server-overrides merged into place
  kubejs/  scripts/  ...   whatever else the pack ships
```

Nothing is generated inside it — no launch scripts, no `eula.txt`, no reports.
Managed hosts provide those, and a stray `server.properties` can override the
settings you configured in the host's panel.

Anything meant for *you* rather than the server is written **next to** the
folder:

```
your-pack-server-build-report.md    copied / downloaded / skipped / failed
your-pack-server-missing-mods.md    CurseForge packs only
```

The **How to upload** button on the build page (also offered when a build
finishes) shows the short version of what to do with the folder — both for a
server you just bought and for one where you are replacing an older pack.

If you are hosting it yourself instead, tick **Add self-hosting extras** and the
build also writes `eula.txt`, `server.properties`, `start.bat`, `start.sh` and
`INSTALL.md` into the folder. The loader itself is never installed for you.

## Layout

```
main.py                  entry point
packcreator/
  models.py              dataclasses shared by everything
  parsers.py             identify + read .mrpack / CurseForge / zip / folder
  modmeta.py             read mod side info out of a .jar
  downloader.py          hash-verified, cached, parallel downloads
  builder.py             the build pipeline (no Qt - unit testable)
  settings.py            settings.json
  theme.py               palette-driven stylesheet + generated icons
  widgets.py             reusable UI pieces
  ui.py                  the window
```

The build pipeline never imports Qt, and the UI never does file work — builds
run on a worker thread with real progress, so the window stays responsive and
can be cancelled.

## Tests

```
python -m unittest test_export_workflow test_ui_smoke
```

`test_export_workflow.py` covers parsing, filtering, overrides, deduplication,
zip-slip protection, output-path safety and the download logic (with the
network faked out). `test_ui_smoke.py` builds the window under Qt's `offscreen`
platform. No test touches the network.

## Notes and limits

- CurseForge hands out download links only through an API key, so those mods
  are listed in the missing-mods file for you to add by hand.
- Downloads are restricted to the hosts Modrinth allows in a pack index
  (`cdn.modrinth.com`, GitHub, GitLab, Forge CDN), over HTTPS only.
- A mod that does not declare its side in its own metadata is kept.
- The app refuses to build into your home folder, Desktop, Downloads or a drive
  root, and will not wipe a non-empty folder it did not create without you
  confirming first.

## Credits

Written by an AI — Claude, working in VS Code. A human decided what to build
and tested it. The source is open: read it, change it, share it.
