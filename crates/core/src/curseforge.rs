//! Turn CurseForge's numbers into files. Needs the user's own API key.

use crate::http::{Hashes, Http};
use crate::pack::CurseRef;
use anyhow::{Context, Result};
use serde_json::{json, Value};
use std::collections::HashMap;

const API: &str = "https://api.curseforge.com/v1";

#[derive(Clone, Debug)]
pub struct CurseFile {
    pub title: String,
    pub slug: String,
    pub file_name: String,
    /// The folder this kind of project belongs in.
    pub folder: &'static str,
    /// None when the author does not allow downloads outside CurseForge.
    pub url: Option<String>,
    pub page: String,
    pub hashes: Hashes,
    pub size: u64,
}

pub fn file_page(project: u64, file: u64) -> String {
    format!("https://www.curseforge.com/projects/{project}/files/{file}")
}

fn post(http: &Http, key: &str, path: &str, name: &str, ids: &[u64]) -> Result<HashMap<u64, Value>> {
    let mut found = HashMap::new();
    for batch in ids.chunks(500) {
        let answer = http
            .json(&format!("{API}{path}"), &[("x-api-key", key)], Some(&json!({ name: batch })))
            .context("CurseForge refused the request. Check your API key in the settings.")?;
        for item in answer["data"].as_array().into_iter().flatten() {
            found.insert(item["id"].as_u64().unwrap_or(0), item.clone());
        }
    }
    Ok(found)
}

pub fn resolve(http: &Http, key: &str, refs: &[CurseRef]) -> Result<HashMap<u64, CurseFile>> {
    let files = post(http, key, "/mods/files", "fileIds", &refs.iter().map(|r| r.file).collect::<Vec<_>>())?;
    let mods = post(http, key, "/mods", "modIds", &refs.iter().map(|r| r.project).collect::<Vec<_>>())?;
    Ok(refs
        .iter()
        .filter_map(|r| Some((r.file, describe(r, files.get(&r.file)?, mods.get(&r.project).unwrap_or(&Value::Null)))))
        .collect())
}

fn describe(r: &CurseRef, file: &Value, project: &Value) -> CurseFile {
    let text = |v: &Value| v.as_str().unwrap_or("").to_string();
    let sha1 = file["hashes"].as_array().into_iter().flatten().find(|h| h["algo"] == 1);
    let blocked = project["allowModDistribution"] == false;
    let site = text(&project["links"]["websiteUrl"]);
    CurseFile {
        title: text(&project["name"]),
        slug: text(&project["slug"]),
        file_name: text(&file["fileName"]),
        folder: match project["classId"].as_u64() {
            Some(12) => "resourcepacks",
            Some(6552) => "shaderpacks",
            Some(6945) => "datapacks",
            _ => "mods",
        },
        url: file["downloadUrl"].as_str().filter(|u| !u.is_empty() && !blocked).map(|u| u.replace(' ', "%20")),
        page: if site.starts_with("https://www.curseforge.com/") { format!("{site}/files/{}", r.file) } else { file_page(r.project, r.file) },
        hashes: Hashes { sha1: sha1.map(|h| text(&h["value"])).unwrap_or_default(), ..Default::default() },
        size: file["fileLength"].as_u64().unwrap_or(0),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn blocked_mods_get_a_link_and_no_download() {
        let r = CurseRef { project: 1, file: 22, required: true };
        let file = json!({ "id": 22, "fileName": "a b.jar", "downloadUrl": "https://edge.forgecdn.net/a b.jar",
            "hashes": [{ "algo": 2, "value": "md5" }, { "algo": 1, "value": "abc" }] });
        let mut project = json!({ "name": "A", "slug": "a", "classId": 6, "allowModDistribution": true,
            "links": { "websiteUrl": "https://www.curseforge.com/minecraft/mc-mods/a" } });
        let open = describe(&r, &file, &project);
        assert_eq!(open.url.as_deref(), Some("https://edge.forgecdn.net/a%20b.jar"));
        assert_eq!(open.hashes.sha1, "abc");
        project["allowModDistribution"] = json!(false);
        let blocked = describe(&r, &file, &project);
        assert_eq!(blocked.url, None);
        assert_eq!(blocked.page, "https://www.curseforge.com/minecraft/mc-mods/a/files/22");
    }
}
