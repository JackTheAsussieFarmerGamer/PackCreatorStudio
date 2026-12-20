//! Read what a mod says about itself.

use serde_json::Value;
use std::collections::BTreeSet;
use std::io::{Cursor, Read, Seek};
use zip::ZipArchive;

#[derive(Clone, Debug, Default)]
pub struct Meta {
    pub id: String,
    pub name: String,
    pub version: String,
    /// "fabric", "quilt", "neoforge", "forge", or "" when unknown.
    pub loader: String,
    pub client_only: bool,
    /// Every mod id this jar supplies, including mods packed inside it.
    pub provides: BTreeSet<String>,
    /// Mods a server needs before this one will load.
    pub requires: BTreeSet<String>,
}

/// Names that loaders and Minecraft itself supply.
const BUILT_IN: [&str; 12] = [
    "minecraft", "java", "fabricloader", "fabric-loader", "quilt_loader", "quilt_base", "forge", "neoforge",
    "fml", "mixinextras", "javafml", "fabric",
];

/// Never fails: a jar that cannot be read simply has nothing to say.
pub fn inspect(jar: impl Read + Seek) -> Meta {
    read(jar, 0).unwrap_or_default()
}

fn read(jar: impl Read + Seek, depth: u8) -> Option<Meta> {
    let mut zip = ZipArchive::new(jar).ok()?;
    let mut load = |name: &str| -> Option<Vec<u8>> {
        let mut bytes = Vec::new();
        zip.by_name(name).ok()?.take(8 << 20).read_to_end(&mut bytes).ok()?;
        Some(bytes)
    };

    // A jar can support several loaders at once, so collect from all of them.
    let mut meta = Meta::default();
    if let Some(data) = load("META-INF/neoforge.mods.toml") {
        toml_mod(&mut meta, &data, "neoforge");
    }
    if let Some(data) = load("META-INF/mods.toml") {
        toml_mod(&mut meta, &data, "forge");
    }
    if let Some(data) = load("fabric.mod.json").and_then(|d| loose_json(&d)) {
        fabric(&mut meta, &data);
    }
    if let Some(data) = load("quilt.mod.json").and_then(|d| loose_json(&d)) {
        quilt(&mut meta, &data);
    }
    if let (true, Some(data)) = (meta.id.is_empty(), load("mcmod.info").and_then(|d| loose_json(&d))) {
        let info = data.get("modList").unwrap_or(&data)[0].clone();
        describe(&mut meta, "forge", &info["modid"], &info["name"], &info["version"]);
    }

    if depth < 3 {
        let nested: Vec<String> = zip
            .file_names()
            .flatten()
            .filter(|n| n.ends_with(".jar") && (n.starts_with("META-INF/jars/") || n.starts_with("META-INF/jarjar/")))
            .map(Into::into)
            .collect();
        for name in nested {
            let mut bytes = Vec::new();
            if zip.by_name(&name).ok().and_then(|f| f.take(200 << 20).read_to_end(&mut bytes).ok()).is_some() {
                if let Some(inner) = read(Cursor::new(bytes), depth + 1) {
                    meta.provides.extend(inner.provides);
                }
            }
        }
    }
    for id in BUILT_IN {
        meta.requires.remove(id);
    }
    let provided = meta.provides.clone();
    meta.requires.retain(|id| !provided.contains(id));
    Some(meta)
}

/// Some mods ship JSON with raw line breaks inside text, which strict parsers refuse.
fn loose_json(bytes: &[u8]) -> Option<Value> {
    let text = String::from_utf8_lossy(bytes);
    let text = text.trim_start_matches('\u{feff}');
    serde_json::from_str(text).or_else(|_| serde_json::from_str(&text.replace(['\n', '\r', '\t'], " "))).ok()
}

fn describe(meta: &mut Meta, loader: &str, id: &Value, name: &Value, version: &Value) {
    let get = |v: &Value| v.as_str().unwrap_or("").to_string();
    if meta.id.is_empty() {
        meta.id = get(id);
        meta.name = get(name);
        meta.version = get(version);
        meta.loader = loader.into();
    }
    if let Some(id) = id.as_str() {
        meta.provides.insert(id.into());
    }
}

fn fabric(meta: &mut Meta, data: &Value) {
    describe(meta, "fabric", &data["id"], &data["name"], &data["version"]);
    meta.client_only |= data["environment"] == "client";
    meta.provides.extend(data["provides"].as_array().into_iter().flatten().filter_map(|v| v.as_str()).map(Into::into));
    if meta.loader == "fabric" {
        meta.requires.extend(data["depends"].as_object().into_iter().flatten().map(|(id, _)| id.clone()));
    }
}

fn quilt(meta: &mut Meta, data: &Value) {
    let loader = &data["quilt_loader"];
    describe(meta, "quilt", &loader["id"], &loader["metadata"]["name"], &loader["version"]);
    meta.client_only |= data["minecraft"]["environment"] == "client";
}

fn toml_mod(meta: &mut Meta, bytes: &[u8], loader: &str) {
    let Ok(data) = toml::from_str::<Value>(&String::from_utf8_lossy(bytes)) else { return };
    let mods: Vec<&Value> = data["mods"].as_array().into_iter().flatten().collect();
    for entry in &mods {
        describe(meta, loader, &entry["modId"], &entry["displayName"], &entry["version"]);
    }
    meta.client_only |= data["clientSideOnly"] == true || mods.iter().any(|m| m["clientSideOnly"] == true);
    for entry in mods.iter().filter_map(|m| m["modId"].as_str()) {
        for need in data["dependencies"][entry].as_array().into_iter().flatten() {
            let required = need["mandatory"] == true || need["type"].as_str().is_some_and(|t| t.eq_ignore_ascii_case("required"));
            let client = need["side"].as_str().is_some_and(|s| s.eq_ignore_ascii_case("client"));
            if let (true, false, Some(id)) = (required, client, need["modId"].as_str()) {
                meta.requires.insert(id.into());
            }
        }
    }
}
