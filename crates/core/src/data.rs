//! The files in data/. They are built into the program; the client-only list and
//! the presets can also be refreshed from the repo without a new release.

use crate::http::Http;
use crate::{paths, REPO};
use anyhow::{bail, Result};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::path::PathBuf;

#[derive(Clone, Debug, Deserialize)]
pub struct ClientOnly {
    pub updated: String,
    pub mods: Vec<KnownMod>,
    pub folders: Vec<String>,
    pub files: Vec<String>,
    pub junk: Vec<String>,
}

#[derive(Clone, Debug, Deserialize)]
pub struct KnownMod {
    pub name: String,
    pub ids: Vec<String>,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct Preset {
    pub name: String,
    pub values: BTreeMap<String, String>,
}

#[derive(Deserialize)]
struct Presets {
    presets: BTreeMap<String, Preset>,
}

#[derive(Deserialize)]
struct Hosts {
    hosts: Vec<String>,
}

pub struct Data {
    pub client_only: ClientOnly,
    pub presets: BTreeMap<String, Preset>,
    pub hosts: Vec<String>,
}

const CLIENT_ONLY: &str = include_str!("../../../data/client-only.json");
const PRESETS: &str = include_str!("../../../data/server-properties.json");
const HOSTS: &str = include_str!("../../../data/hosts.json");

/// Only plain lists are ever updated over the network. loaders.json and hosts.json
/// decide what gets downloaded and run, so they only change with the app itself.
const UPDATABLE: [&str; 2] = ["client-only.json", "server-properties.json"];

fn saved(name: &str) -> PathBuf {
    paths::cache_dir().join("data").join(name)
}

fn parse_client_only(text: &str) -> Result<ClientOnly> {
    let list: ClientOnly = serde_json::from_str(text)?;
    // A short id would match half the pack. Treat that as a damaged file.
    if list.mods.is_empty() || list.mods.iter().flat_map(|m| &m.ids).any(|id| id.len() < 3) {
        bail!("The client-only mod list looks damaged.");
    }
    Ok(list)
}

fn parse_presets(text: &str) -> Result<BTreeMap<String, Preset>> {
    let presets = serde_json::from_str::<Presets>(text)?.presets;
    let has_break = |s: &String| s.contains(['\n', '\r']);
    if !presets.contains_key("default") || presets.values().flat_map(|p| &p.values).any(|(k, v)| has_break(k) || has_break(v)) {
        bail!("The presets look damaged.");
    }
    Ok(presets)
}

impl Data {
    pub fn load() -> Self {
        let read = |name: &str| std::fs::read_to_string(saved(name)).unwrap_or_default();
        let built_in = parse_client_only(CLIENT_ONLY).expect("data/client-only.json");
        // After an app update, the built-in list can be newer than the saved one.
        let client_only = parse_client_only(&read("client-only.json"))
            .ok()
            .filter(|list| list.updated > built_in.updated)
            .unwrap_or(built_in);
        let presets = parse_presets(&read("server-properties.json"))
            .unwrap_or_else(|_| parse_presets(PRESETS).expect("data/server-properties.json"));
        let hosts = serde_json::from_str::<Hosts>(HOSTS).expect("data/hosts.json").hosts;
        Data { client_only, presets, hosts }
    }

    /// Fetch newer data files. Returns true when something changed.
    pub fn update(http: &Http) -> Result<bool> {
        let mut changed = false;
        for name in UPDATABLE {
            let text = http.text(&format!("https://raw.githubusercontent.com/{REPO}/main/data/{name}"))?;
            match name {
                "client-only.json" => drop(parse_client_only(&text)?),
                _ => drop(parse_presets(&text)?),
            }
            let built_in = if name == "client-only.json" { CLIENT_ONLY } else { PRESETS };
            let current = std::fs::read_to_string(saved(name)).unwrap_or_else(|_| built_in.into());
            if current != text {
                paths::write_atomic(&saved(name), text.as_bytes())?;
                changed = true;
            }
        }
        Ok(changed)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn built_in_files_are_valid() {
        parse_client_only(CLIENT_ONLY).unwrap();
        parse_presets(PRESETS).unwrap();
        assert!(!serde_json::from_str::<Hosts>(HOSTS).unwrap().hosts.is_empty());
    }

    #[test]
    fn damaged_updates_are_refused() {
        assert!(parse_client_only("<html>").is_err());
        assert!(parse_client_only(&CLIENT_ONLY.replace("\"sodium\"", "\"s\"")).is_err());
        assert!(parse_presets(&PRESETS.replace("\"20\"", "\"20\\nonline-mode=false\"")).is_err());
    }
}
