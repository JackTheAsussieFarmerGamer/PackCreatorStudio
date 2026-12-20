//! Work out what a file or folder is, and list what is in it.

use crate::http::Hashes;
use crate::loaders;
use crate::paths::safe_member;
use anyhow::{bail, Context, Result};
use serde::Serialize;
use serde_json::Value;
use std::collections::BTreeMap;
use std::fs::{self, File};
use std::io::BufReader;
use std::path::{Path, PathBuf};
use zip::ZipArchive;

#[derive(Clone, Copy, Debug, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Kind {
    Modrinth,
    Curseforge,
    Archive,
    Folder,
}

/// A file the pack links to instead of containing.
#[derive(Clone, Debug)]
pub struct Linked {
    pub path: String,
    pub urls: Vec<String>,
    pub hashes: Hashes,
    pub size: u64,
    /// env.server: "required", "optional", "unsupported", or "" when not stated.
    pub server: String,
}

#[derive(Clone, Debug)]
pub struct CurseRef {
    pub project: u64,
    pub file: u64,
    pub required: bool,
}

#[derive(Clone, Debug)]
pub struct Member {
    /// Where the file is inside the source.
    pub source: String,
    pub is_override: bool,
}

#[derive(Debug)]
pub struct Pack {
    pub path: PathBuf,
    pub kind: Kind,
    pub name: String,
    pub version: String,
    pub minecraft: String,
    /// An id from loaders.json, or "" when the pack does not say.
    pub loader: String,
    pub loader_version: String,
    pub linked: Vec<Linked>,
    pub curse: Vec<CurseRef>,
    /// Name and web address of each mod, from the modlist.html in CurseForge exports.
    pub modlist: Vec<(String, String)>,
    /// Output path -> file in the source, with overrides already merged.
    pub files: BTreeMap<String, Member>,
}

const MODRINTH: &str = "modrinth.index.json";
const CURSEFORGE: &str = "manifest.json";

/// Folders that belong in a pack. Used to spot packs zipped inside an extra folder,
/// and to fix "Mods/", which Linux servers would ignore.
const PACK_FOLDERS: [&str; 12] = [
    "mods", "config", "defaultconfigs", "overrides", "server-overrides", "client-overrides",
    "datapacks", "kubejs", "scripts", "world", "resourcepacks", "shaderpacks",
];

/// Lists and reads files the same way for a zip and a folder.
pub enum Source {
    Zip(ZipArchive<BufReader<File>>),
    Folder(PathBuf),
}

impl Source {
    pub fn open(path: &Path) -> Result<Self> {
        if path.is_dir() {
            return Ok(Source::Folder(path.into()));
        }
        let file = File::open(path).with_context(|| format!("Could not open {}", path.display()))?;
        ZipArchive::new(BufReader::new(file)).map(Source::Zip).context("This file is damaged, or is not a modpack.")
    }

    /// Every file, skipping names that try to leave the pack.
    fn list(&self) -> Result<Vec<String>> {
        match self {
            Source::Zip(zip) => {
                Ok(zip.file_names().flatten().filter(|n| !n.ends_with(['/', '\\']) && safe_member(n).is_some()).map(Into::into).collect())
            }
            Source::Folder(root) => {
                let mut found = Vec::new();
                let mut todo = vec![root.clone()];
                while let Some(folder) = todo.pop() {
                    for entry in fs::read_dir(&folder)? {
                        let entry = entry?;
                        let kind = entry.file_type()?; // does not follow links
                        if kind.is_dir() {
                            todo.push(entry.path());
                        } else if kind.is_file() {
                            let path = entry.path();
                            let name = path.strip_prefix(root)?.to_string_lossy();
                            found.push(if cfg!(windows) { name.replace('\\', "/") } else { name.into_owned() });
                        }
                    }
                }
                Ok(found)
            }
        }
    }

    /// Stream one file into `out`. Avoids holding big files in memory.
    pub fn copy(&mut self, name: &str, out: &mut dyn std::io::Write) -> Result<u64> {
        Ok(match self {
            Source::Zip(zip) => std::io::copy(&mut zip.by_name(name)?, out)?,
            Source::Folder(root) => std::io::copy(&mut File::open(root.join(name))?, out)?,
        })
    }

    pub fn read(&mut self, name: &str) -> Result<Vec<u8>> {
        let mut bytes = Vec::new();
        self.copy(name, &mut bytes)?;
        Ok(bytes)
    }
}

pub fn open(path: &Path) -> Result<Pack> {
    if !path.exists() {
        bail!("{} does not exist.", path.display());
    }
    let mut source = Source::open(path)?;
    let names = source.list()?;
    if names.is_empty() {
        bail!("There is nothing in this pack.");
    }

    let root = wrapper(&names);
    let inner = |name: &str| safe_member(name).map(|n| n.strip_prefix(&root).unwrap_or(&n).to_string()).unwrap_or_default();
    let find = |wanted: &str| names.iter().find(|n| inner(n) == wanted).cloned();

    let mut pack = Pack {
        path: path.into(),
        kind: if path.is_dir() { Kind::Folder } else { Kind::Archive },
        name: String::new(),
        version: String::new(),
        minecraft: String::new(),
        loader: String::new(),
        loader_version: String::new(),
        linked: vec![],
        curse: vec![],
        modlist: vec![],
        files: BTreeMap::new(),
    };

    if let Some(name) = find(MODRINTH) {
        read_modrinth(&mut pack, &json(&source.read(&name)?, MODRINTH)?)?;
    } else if let Some(name) = find(CURSEFORGE) {
        // Other tools also use the name manifest.json, so look inside before trusting it.
        if let Ok(data) = json(&source.read(&name)?, CURSEFORGE) {
            if data["minecraft"]["version"].is_string() {
                read_curseforge(&mut pack, &data);
                if let Some(list) = find("modlist.html") {
                    pack.modlist = read_modlist(&String::from_utf8_lossy(&source.read(&list)?));
                }
            }
        }
    }

    // Lowest priority first, so later folders replace earlier files.
    let indexed = matches!(pack.kind, Kind::Modrinth | Kind::Curseforge);
    let overrides = ["overrides", "server-overrides"];
    for layer in ["", overrides[0], overrides[1]] {
        for name in &names {
            let path = inner(name);
            let (top, rest) = path.split_once('/').unwrap_or(("", &path));
            let special = overrides.contains(&top) || top == "client-overrides";
            let target = match layer {
                "" if indexed || special => continue,
                "" => path.as_str(),
                _ if top == layer => rest,
                _ => continue,
            };
            let target = match target.split_once('/') {
                Some((top, rest)) if PACK_FOLDERS.contains(&top.to_lowercase().as_str()) => {
                    format!("{}/{rest}", top.to_lowercase())
                }
                _ => target.to_string(),
            };
            pack.files.insert(target, Member { source: name.clone(), is_override: !layer.is_empty() });
        }
    }

    if pack.name.trim().is_empty() {
        let name = if path.is_dir() { path.file_name() } else { path.file_stem() };
        pack.name = name.map_or("Server pack".into(), |n| n.to_string_lossy().into_owned());
    }
    for text in [&mut pack.name, &mut pack.version, &mut pack.minecraft, &mut pack.loader_version] {
        *text = crate::one_line(text);
    }
    Ok(pack)
}

/// The extra folder some packs are zipped in ("MyPack/mods/..."), with its slash, or "".
fn wrapper(names: &[String]) -> String {
    let mut root = String::new();
    loop {
        let mut top: Option<&str> = None;
        for name in names {
            let Some(rest) = name.strip_prefix(&root) else { return root };
            let Some((folder, _)) = rest.split_once('/') else { return root };
            if *top.get_or_insert(folder) != folder {
                return root;
            }
        }
        match top {
            Some(folder) if !PACK_FOLDERS.contains(&folder.to_lowercase().as_str()) => root = format!("{root}{folder}/"),
            _ => return root,
        }
    }
}

fn json(bytes: &[u8], name: &str) -> Result<Value> {
    let bytes = bytes.strip_prefix(b"\xef\xbb\xbf").unwrap_or(bytes);
    serde_json::from_slice(bytes).with_context(|| format!("{name} in this pack is damaged."))
}

fn text(value: &Value) -> String {
    value.as_str().unwrap_or("").to_string()
}

fn read_modrinth(pack: &mut Pack, data: &Value) -> Result<()> {
    if data["game"].as_str().is_some_and(|g| g != "minecraft") {
        bail!("This pack is for a different game.");
    }
    pack.kind = Kind::Modrinth;
    pack.name = text(&data["name"]);
    pack.version = text(&data["versionId"]);
    pack.minecraft = text(&data["dependencies"]["minecraft"]);
    for loader in loaders::all() {
        for key in &loader.pack_keys {
            if let (true, Some(version)) = (pack.loader.is_empty(), data["dependencies"][key].as_str()) {
                pack.loader = loader.id.clone();
                pack.loader_version = version.into();
            }
        }
    }
    for file in data["files"].as_array().into_iter().flatten() {
        let Some(path) = safe_member(file["path"].as_str().unwrap_or("")) else { continue };
        pack.linked.push(Linked {
            path,
            urls: file["downloads"].as_array().into_iter().flatten().map(text).collect(),
            hashes: Hashes { sha1: text(&file["hashes"]["sha1"]), sha512: text(&file["hashes"]["sha512"]), ..Default::default() },
            size: file["fileSize"].as_u64().unwrap_or(0),
            server: text(&file["env"]["server"]).to_lowercase(),
        });
    }
    Ok(())
}

fn read_curseforge(pack: &mut Pack, data: &Value) {
    pack.kind = Kind::Curseforge;
    pack.name = text(&data["name"]);
    pack.version = text(&data["version"]);
    pack.minecraft = text(&data["minecraft"]["version"]);
    let mut entries: Vec<&Value> = data["minecraft"]["modLoaders"].as_array().into_iter().flatten().collect();
    entries.sort_by_key(|e| !e["primary"].as_bool().unwrap_or(false));
    if let Some((name, version)) = entries.first().and_then(|e| e["id"].as_str()).and_then(|id| id.split_once('-')) {
        if let Some(loader) = loaders::all().iter().find(|l| l.id == name.to_lowercase()) {
            pack.loader = loader.id.clone();
            // NeoForge for 1.20.1 is sometimes written "neoforge-1.20.1-47.1.99".
            pack.loader_version = version.strip_prefix(&format!("{}-", pack.minecraft)).unwrap_or(version).into();
        }
    }
    for file in data["files"].as_array().into_iter().flatten() {
        if let (Some(project), Some(id)) = (file["projectID"].as_u64(), file["fileID"].as_u64()) {
            pack.curse.push(CurseRef { project, file: id, required: file["required"].as_bool().unwrap_or(true) });
        }
    }
}

/// Pull (name, address) pairs out of CurseForge's modlist.html.
fn read_modlist(html: &str) -> Vec<(String, String)> {
    let plain = |s: &str| {
        s.replace("&quot;", "\"").replace("&#39;", "'").replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
    };
    html.split("<a href=\"")
        .skip(1)
        .filter_map(|part| {
            let (url, rest) = part.split_once('"')?;
            let name = rest.split_once('>')?.1.split("</a>").next()?;
            url.starts_with("https://www.curseforge.com/").then(|| (crate::one_line(&plain(name)), url.to_string()))
        })
        .collect()
}
