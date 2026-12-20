//! Ask Modrinth what it knows about a mod.

use crate::http::{Hashes, Http};
use anyhow::{anyhow, Result};
use serde_json::{json, Value};
use std::collections::HashMap;

const API: &str = "https://api.modrinth.com/v2";

#[derive(Clone, Debug)]
pub struct Project {
    pub slug: String,
    pub title: String,
    pub client_only: bool,
}

#[derive(Clone, Debug)]
pub struct Match {
    pub project: Project,
    pub file_name: String,
    pub urls: Vec<String>,
    pub hashes: Hashes,
    pub size: u64,
}

fn text(value: &Value) -> String {
    value.as_str().unwrap_or("").to_string()
}

/// Percent-encode a query value.
fn encode(text: &str) -> String {
    text.bytes()
        .map(|b| if b.is_ascii_alphanumeric() || b"-_.".contains(&b) { (b as char).to_string() } else { format!("%{b:02X}") })
        .collect()
}

fn project(data: &Value) -> Project {
    Project { slug: text(&data["slug"]), title: text(&data["title"]), client_only: data["server_side"] == "unsupported" }
}

fn file_of(version: &Value, project: Project) -> Option<Match> {
    let files = version["files"].as_array()?;
    let file = files.iter().find(|f| f["primary"] == true).or(files.first())?;
    Some(Match {
        project,
        file_name: text(&file["filename"]),
        urls: vec![text(&file["url"])],
        hashes: Hashes { sha1: text(&file["hashes"]["sha1"]), sha512: text(&file["hashes"]["sha512"]), ..Default::default() },
        size: file["size"].as_u64().unwrap_or(0),
    })
}

/// Look files up by SHA-1. Files Modrinth does not know are simply absent.
pub fn by_hash(http: &Http, hashes: &[String]) -> Result<HashMap<String, Match>> {
    let mut versions: Vec<(String, Value)> = Vec::new();
    for batch in hashes.chunks(400) {
        let body = json!({ "hashes": batch, "algorithm": "sha1" });
        if let Value::Object(found) = http.json(&format!("{API}/version_files"), &[], Some(&body))? {
            versions.extend(found);
        }
    }
    let mut ids: Vec<String> = versions.iter().map(|(_, v)| text(&v["project_id"])).collect();
    ids.sort();
    ids.dedup();
    let mut projects = HashMap::new();
    for batch in ids.chunks(100) {
        let url = format!("{API}/projects?ids={}", encode(&serde_json::to_string(batch)?));
        for data in http.json(&url, &[], None)?.as_array().into_iter().flatten() {
            projects.insert(text(&data["id"]), project(data));
        }
    }
    Ok(versions
        .into_iter()
        .filter_map(|(hash, version)| {
            let found = file_of(&version, projects.get(version["project_id"].as_str()?)?.clone())?;
            Some((hash, found))
        })
        .collect())
}

/// The newest file of a project for this Minecraft version and loader.
pub fn newest(http: &Http, slug: &str, minecraft: &str, loader: &str) -> Result<Match> {
    let slug = encode(slug);
    let data = http.json(&format!("{API}/project/{slug}"), &[], None)?;
    let query = |v: &str| encode(&format!("[\"{v}\"]"));
    let url = format!("{API}/project/{slug}/version?game_versions={}&loaders={}", query(minecraft), query(loader));
    let versions = http.json(&url, &[], None)?;
    file_of(&versions[0], project(&data)).ok_or_else(|| anyhow!("Modrinth has no file for {minecraft}"))
}
