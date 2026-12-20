//! Whole conversions with small made-up packs. Nothing here uses the network:
//! the lists and files the app would fetch are put in its cache first.

use packstudio_core::http::Hashes;
use packstudio_core::plan::{Decision, Plan};
use packstudio_core::settings::Settings;
use packstudio_core::{export, pack, plan, Ctx, Level};
use serde_json::{json, Value};
use std::collections::BTreeMap;
use std::fs;
use std::io::{Cursor, Read, Write};
use std::path::{Path, PathBuf};
use tempfile::TempDir;
use zip::{write::SimpleFileOptions, ZipArchive, ZipWriter};

const MOJANG: &str = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json";

fn zip(files: &[(&str, Vec<u8>)]) -> Vec<u8> {
    let mut zip = ZipWriter::new(Cursor::new(vec![]));
    for (name, bytes) in files {
        zip.start_file(*name, SimpleFileOptions::default()).unwrap();
        zip.write_all(bytes).unwrap();
    }
    zip.finish().unwrap().into_inner()
}

fn fabric(id: &str, version: &str, extra: Value) -> Vec<u8> {
    let mut data = json!({ "schemaVersion": 1, "id": id, "name": id, "version": version });
    data.as_object_mut().unwrap().extend(extra.as_object().cloned().unwrap_or_default());
    zip(&[("fabric.mod.json", data.to_string().into_bytes())])
}

struct World {
    dir: TempDir,
    ctx: Ctx,
}

impl World {
    fn new(settings: &[(&str, Value)]) -> Self {
        let dir = tempfile::tempdir().unwrap();
        let mut all = Settings::default();
        all.set("cache_folder", json!(dir.path().join("cache"))).unwrap();
        all.set("output_folder", json!(dir.path().join("out"))).unwrap();
        for (key, value) in settings {
            all.set(key, value.clone()).unwrap();
        }
        let mut ctx = Ctx::new(all, |_| {});
        // No host is allowed, so a test that forgot to prepare something fails at once.
        ctx.http = packstudio_core::http::Http::new(vec![], ctx.settings.cache_dir());
        let version = "https://piston-meta.mojang.com/v1/1.21.1.json";
        ctx.http.save_list(MOJANG, &json!({ "versions": [{ "id": "1.21.1", "type": "release", "url": version }] }).to_string()).unwrap();
        ctx.http.save_list(version, &json!({ "javaVersion": { "majorVersion": 21 },
            "downloads": { "server": { "url": "https://piston-data.mojang.com/server.jar" } } }).to_string()).unwrap();
        let world = World { dir, ctx };
        world.cache("https://piston-data.mojang.com/server.jar", b"minecraft");
        world
    }

    fn with_fabric() -> Self {
        let world = World::new(&[]);
        let save = |url: &str, text: &str| world.ctx.http.save_list(url, text).unwrap();
        save("https://meta.fabricmc.net/v2/versions/loader/1.21.1", r#"[{"loader":{"version":"0.16.9"}}]"#);
        save("https://maven.fabricmc.net/net/fabricmc/fabric-installer/maven-metadata.xml", "<version>1.0.1</version>");
        save("https://maven.fabricmc.net/net/fabricmc/fabric-installer/1.0.1/fabric-installer-1.0.1.jar.sha1", &"a".repeat(40));
        world
    }

    fn cache(&self, url: &str, bytes: &[u8]) {
        let path = self.ctx.http.cached_file(&[url.into()], &Hashes::default());
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(path, bytes).unwrap();
    }

    fn file(&self, name: &str, bytes: &[u8]) -> PathBuf {
        let path = self.dir.path().join(name);
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(&path, bytes).unwrap();
        path
    }

    fn plan(&self, path: &Path) -> Plan {
        plan::make(&self.ctx, &pack::open(path).unwrap()).unwrap()
    }

    fn export(&self, plan: &Plan) -> BTreeMap<String, String> {
        let options = export::Options { accept_eula: true, ..Default::default() };
        contents(&export::run(&self.ctx, plan, &options).unwrap().file)
    }
}

fn contents(path: &Path) -> BTreeMap<String, String> {
    let mut zip = ZipArchive::new(fs::File::open(path).unwrap()).unwrap();
    (0..zip.len())
        .map(|i| {
            let mut file = zip.by_index(i).unwrap();
            let mut bytes = vec![];
            file.read_to_end(&mut bytes).unwrap();
            (file.name().unwrap().trim_start_matches("files/").to_string(), String::from_utf8_lossy(&bytes).into_owned())
        })
        .collect()
}

fn index(extra: Value) -> Vec<u8> {
    let mut data = json!({ "formatVersion": 1, "game": "minecraft", "name": "Test Pack", "versionId": "2.1",
        "dependencies": { "minecraft": "1.21.1", "fabric-loader": "0.16.9" }, "files": [] });
    data.as_object_mut().unwrap().extend(extra.as_object().cloned().unwrap_or_default());
    data.to_string().into_bytes()
}

fn mrpack(files: Vec<(&str, Vec<u8>)>, extra: Value) -> Vec<u8> {
    let mut all = vec![("modrinth.index.json", index(extra))];
    all.extend(files);
    zip(&all)
}

fn decision<'a>(plan: &'a Plan, path: &str) -> (Decision, &'a str) {
    let entry = plan.entries.iter().find(|e| e.path == path).unwrap_or_else(|| panic!("no {path}"));
    (entry.decision, &entry.reason)
}

#[test]
fn mrpack_becomes_one_server_jar() {
    let world = World::with_fabric();
    let lithium = "https://cdn.modrinth.com/data/a/versions/b/lithium.jar";
    world.cache(lithium, &fabric("lithium", "1.0", json!({})));
    let pack = mrpack(
        vec![
            ("overrides/config/a.toml", b"pack".to_vec()),
            ("overrides/config/b.toml", b"pack".to_vec()),
            ("server-overrides/config/a.toml", b"server".to_vec()),
            ("client-overrides/config/b.toml", b"client".to_vec()),
            ("overrides/options.txt", b"x".to_vec()),
            ("overrides/resourcepacks/r.zip", b"x".to_vec()),
            ("overrides/server.properties", b"motd=From the pack\nview-distance=12\n".to_vec()),
        ],
        json!({ "files": [
            { "path": "mods/lithium.jar", "downloads": [lithium], "hashes": {}, "env": { "client": "optional", "server": "optional" } },
            { "path": "mods/zoom.jar", "downloads": ["https://cdn.modrinth.com/z.jar"], "hashes": {}, "env": { "client": "required", "server": "unsupported" } },
            { "path": "../evil.jar", "downloads": ["https://cdn.modrinth.com/e.jar"], "hashes": {} }
        ] }),
    );
    let mut world = world;
    // Planning only keeps addresses on allowed hosts. The file itself is already cached.
    world.ctx.http = packstudio_core::http::Http::new(vec!["cdn.modrinth.com".into()], world.ctx.settings.cache_dir());
    let plan = world.plan(&world.file("pack.mrpack", &pack));

    assert_eq!((plan.name.as_str(), plan.minecraft.as_str(), plan.loader.as_str()), ("Test Pack", "1.21.1", "fabric"));
    assert_eq!(plan.entries.len(), 2);
    assert_eq!(decision(&plan, "mods/lithium.jar").0, Decision::Keep);
    assert_eq!(decision(&plan, "mods/zoom.jar"), (Decision::Remove, "The pack says servers do not need it"));

    let files = world.export(&plan);
    assert!(world.dir.path().join("out/Test-Pack-2.1-server/server.jar").is_file());
    assert!(files.contains_key("packstudio/Starter.class") && files["META-INF/MANIFEST.MF"].contains("packstudio.Starter"));
    assert_eq!(files["config/a.toml"], "server");
    assert_eq!(files["config/b.toml"], "pack");
    // The server downloads this one, so only its address and checksum are in the file.
    assert!(!files.contains_key("mods/lithium.jar") && !files["setup.txt"].contains("zoom"));
    assert!(files["setup.txt"].lines().any(|l| l.starts_with("mod\tmods/lithium.jar\tsha512:") && l.ends_with(lithium)));
    let installer = "https://maven.fabricmc.net/net/fabricmc/fabric-installer/1.0.1/fabric-installer-1.0.1.jar";
    let install = format!("install\tFabric 0.16.9 for Minecraft 1.21.1\t21\t{installer}\tsha1:{}\tserver\t-mcversion\t1.21.1\t-loader\t0.16.9", "a".repeat(40));
    assert!(files["setup.txt"].contains(&install), "{}", files["setup.txt"]);
    assert_eq!(files["fabric-server-launcher.properties"], "serverJar=loader/server.jar\n");
    assert!(!files.keys().any(|f| f.contains("options.txt") || f.contains("resourcepacks") || f.contains("modrinth.index")));
    assert!(files["eula.txt"].ends_with("eula=true\n"));
    assert!(files["server.properties"].contains("motd=From the pack\nview-distance=12\n"));
    assert!(files["server.properties"].contains("allow-flight=true"));
    let notes = fs::read_to_string(world.dir.path().join("out/Test-Pack-2.1-server/READ ME.md")).unwrap();
    for text in ["1.21.1", "Fabric 0.16.9", "Java: 21", "zoom.jar: The pack says", "`server.jar`"] {
        assert!(notes.contains(text), "{text} is missing from\n{notes}");
    }
}

#[test]
fn the_eula_is_never_accepted_by_itself() {
    let world = World::new(&[]);
    let plan = world.plan(&world.file("p.mrpack", &mrpack(vec![("overrides/config/a", b"1".to_vec())], json!({ "dependencies": { "minecraft": "1.21.1" } }))));
    let done = export::run(&world.ctx, &plan, &export::Options::default()).unwrap();
    assert!(contents(&done.file)["eula.txt"].ends_with("eula=false\n"));
    assert!(done.warnings[0].contains("EULA"));
}

#[test]
fn an_existing_file_is_only_replaced_when_allowed() {
    let world = World::new(&[]);
    let plan = world.plan(&world.file("p.mrpack", &mrpack(vec![], json!({ "dependencies": { "minecraft": "1.21.1" } }))));
    let old = world.file("out/Test-Pack-2.1-server/server.jar", b"old");
    let error = export::run(&world.ctx, &plan, &export::Options::default()).unwrap_err();
    assert!(error.to_string().contains("already exists"));
    assert_eq!(fs::read(&old).unwrap(), b"old");

    // Even when allowed, a failed export leaves the old one alone and nothing behind.
    let mut broken = world.plan(&world.dir.path().join("p.mrpack"));
    broken.files.push(("x".into(), "not in the pack".into()));
    let replace = export::Options { replace: true, ..Default::default() };
    assert!(export::run(&world.ctx, &broken, &replace).is_err());
    assert_eq!(fs::read(&old).unwrap(), b"old");
    assert_eq!(fs::read_dir(old.parent().unwrap()).unwrap().count(), 1);

    export::run(&world.ctx, &plan, &replace).unwrap();
    assert!(contents(&old).contains_key("setup.txt"));
}

#[test]
fn odd_archives_are_understood() {
    let world = World::new(&[]);
    let jar = fabric("a", "1", json!({}));
    for (name, files) in [
        ("plain.zip", vec![("mods/a.jar", jar.clone())]),
        ("wrapped.zip", vec![("My Pack/mods/a.jar", jar.clone()), ("My Pack/config/x", vec![1])]),
        ("twice.zip", vec![("A/B/Mods/a.jar", jar.clone())]),
        ("windows.zip", vec![("mods\\a.jar", jar.clone()), ("config\\x", vec![1])]),
    ] {
        let plan = world.plan(&world.file(name, &zip(&files)));
        assert_eq!(plan.entries.len(), 1, "{name}");
        assert_eq!(plan.entries[0].path, "mods/a.jar", "{name}");
        assert_eq!(plan.loader, "fabric", "{name}");
        assert!(!plan.stated_loader);
    }
    assert!(pack::open(&world.file("bad.zip", b"not a zip")).is_err());
    assert!(pack::open(&world.dir.path().join("missing.zip")).is_err());
}

#[test]
fn folders_work_like_archives() {
    let world = World::new(&[]);
    world.file("folder/mods/a.jar", &fabric("a", "1", json!({})));
    world.file("folder/logs/latest.log", b"x");
    world.file("folder/kubejs/a.js", b"x");
    let plan = world.plan(&world.dir.path().join("folder"));
    assert_eq!(plan.name, "folder");
    assert_eq!(plan.files.iter().map(|(p, _)| p.as_str()).collect::<Vec<_>>(), ["kubejs/a.js"]);
}

#[test]
fn client_only_mods_are_found_with_a_reason() {
    let world = World::new(&[]);
    let forge = |id: &str, extra: &str| {
        let text = format!("modLoader=\"javafml\"\n[[mods]]\nmodId=\"{id}\"\nversion=\"1\"\n{extra}");
        zip(&[("META-INF/neoforge.mods.toml", text.into_bytes())])
    };
    let pack = zip(&[
        ("mods/declared.jar", fabric("declared", "1", json!({ "environment": "client" }))),
        ("mods/toml.jar", forge("toml", "clientSideOnly=true\n")),
        ("mods/iris-fabric-1.8.0.jar", b"not even a zip".to_vec()),
        ("mods/renamed.jar", fabric("entityculling", "1", json!({}))),
        ("mods/irisflw.jar", forge("irisflw", "")),
        ("mods/sodium-server-addon-1.0.jar", forge("addon", "")),
        ("mods/client-sounding.jar", forge("clientcommands", "")),
    ]);
    let path = world.file("p.zip", &pack);
    let plan = world.plan(&path);
    for (file, reason) in [("declared", "The mod itself"), ("toml", "The mod itself"), ("iris-fabric-1.8.0", "community"), ("renamed", "community")] {
        let (found, why) = decision(&plan, &format!("mods/{file}.jar"));
        assert_eq!(found, Decision::Remove, "{file}");
        assert!(why.contains(reason), "{file}: {why}");
    }
    for file in ["irisflw", "sodium-server-addon-1.0", "client-sounding"] {
        assert_eq!(decision(&plan, &format!("mods/{file}.jar")).0, Decision::Keep, "{file}");
    }

    let mut world = world;
    world.ctx.settings.set("client_mods", json!("warn")).unwrap();
    let plan = world.plan(&path);
    assert!(plan.entries.iter().all(|e| e.decision == Decision::Keep));
    assert_eq!(plan.entries.iter().filter(|e| e.client_only).count(), 4);
}

#[test]
fn the_user_has_the_final_say() {
    let world = World::with_fabric();
    let pack = mrpack(
        vec![
            ("overrides/mods/a.jar", fabric("a", "1", json!({ "environment": "client" }))),
            ("overrides/mods/b.jar", fabric("b", "1", json!({}))),
        ],
        json!({}),
    );
    let mut plan = world.plan(&world.file("p.mrpack", &pack));
    plan.choose("mods/a.jar", true).unwrap();
    plan.choose("mods/b.jar", false).unwrap();
    let files = world.export(&plan);
    assert!(files.contains_key("mods/a.jar") && !files.contains_key("mods/b.jar"));
}

#[test]
fn duplicates_go_and_missing_requirements_are_reported() {
    let world = World::with_fabric();
    let pack = mrpack(
        vec![
            ("overrides/mods/thing-1.9.jar", fabric("thing", "1.9", json!({}))),
            ("overrides/mods/thing-1.10.jar", fabric("thing", "v1.10", json!({}))),
            ("overrides/mods/needy.jar", fabric("needy", "1", json!({ "depends": { "lost_lib": "*", "thing": "*", "fabricloader": "*" } }))),
        ],
        json!({}),
    );
    let plan = world.plan(&world.file("p.mrpack", &pack));
    let files = world.export(&plan);
    assert!(files.contains_key("mods/thing-1.10.jar") && !files.contains_key("mods/thing-1.9.jar"));
    let notes = fs::read_to_string(world.dir.path().join("out/Test-Pack-2.1-server/READ ME.md")).unwrap();
    assert!(notes.contains("needy may not start: it asks for lost_lib,"), "{notes}");
}

#[test]
fn curseforge_without_a_key_says_what_is_needed() {
    let world = World::new(&[]);
    let manifest = json!({ "manifestType": "minecraftModpack", "name": "CF", "version": "1",
        "minecraft": { "version": "1.21.1", "modLoaders": [{ "id": "neoforge-21.1.73", "primary": true }] },
        "files": [{ "projectID": 238222, "fileID": 4712124, "required": true }] });
    let pack = zip(&[
        ("manifest.json", manifest.to_string().into_bytes()),
        ("modlist.html", br#"<ul><li><a href="https://www.curseforge.com/minecraft/mc-mods/jei">JEI &amp; more (by mezz)</a></li></ul>"#.to_vec()),
        ("overrides/config/a", b"1".to_vec()),
    ]);
    let mut plan = world.plan(&world.file("cf.zip", &pack));
    assert_eq!((plan.loader.as_str(), plan.loader_version.as_str()), ("neoforge", "21.1.73"));
    let entry = &plan.entries[0];
    assert_eq!((entry.title.as_str(), entry.decision), ("JEI & more (by mezz)", Decision::Missing));
    assert_eq!(entry.page, "https://www.curseforge.com/minecraft/mc-mods/jei");

    // Downloading it by hand and dropping it in settles it.
    plan.add_file(&world.file("jei-19.jar", &fabric("jei", "19", json!({})))).unwrap();
    assert_eq!(plan.entries.len(), 1);
    assert_eq!(plan.entries[0].decision, Decision::Keep);
    assert!(plan.add_file(&world.file("notes.txt", b"x")).is_err());
}

#[test]
fn pack_text_cannot_add_steps() {
    let world = World::new(&[]);
    let name = "Nice\nrun\tjar\tevil.jar\r\ninstall\tx";
    let plan = world.plan(&world.file("p.mrpack", &mrpack(vec![], json!({ "name": name, "dependencies": { "minecraft": "1.21.1" } }))));
    let setup = &world.export(&plan)["setup.txt"];
    assert_eq!(setup.lines().next(), Some("name\tNice run jar evil.jar install x"));
    assert_eq!(setup.lines().filter(|l| l.starts_with("run\t") || l.starts_with("install\t")).count(), 2);
}

#[test]
fn cancelling_stops_without_leaving_files() {
    let world = World::new(&[]);
    let plan = world.plan(&world.file("p.mrpack", &mrpack(vec![], json!({ "dependencies": { "minecraft": "1.21.1" } }))));
    world.ctx.cancel.store(true, std::sync::atomic::Ordering::Relaxed);
    assert!(export::run(&world.ctx, &plan, &export::Options::default()).is_err());
    assert!(!world.dir.path().join("out").exists());
    world.ctx.log(Level::Info, "done");
}
