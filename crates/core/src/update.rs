//! Check GitHub for a newer version of the app, and say what changed in this one.

use crate::{versions, Ctx, APP_VERSION, REPO};
use anyhow::Result;
use serde::{Deserialize, Serialize};
use serde_json::Value;

#[derive(Debug, Serialize)]
pub struct Update {
    pub version: String,
    pub page: String,
}

pub fn check(ctx: &Ctx) -> Result<Option<Update>> {
    let data = ctx.http.json(&format!("https://api.github.com/repos/{REPO}/releases?per_page=10"), &[], None)?;
    let releases = data.as_array().into_iter().flatten().filter(|r| r["draft"] == false && r["prerelease"] == false);
    let newest = releases.filter_map(|r| r["tag_name"].as_str()).max_by(|a, b| versions::compare(a, b));
    Ok(newest.filter(|tag| versions::compare(tag, APP_VERSION).is_gt()).map(|tag| Update {
        version: tag.trim_start_matches('v').into(),
        page: format!("https://github.com/{REPO}/releases/tag/{tag}"),
    }))
}

/// What changed in one version, from data/whats-new.json. Lists that are not there stay empty.
#[derive(Debug, Default, Deserialize, Serialize)]
#[serde(default, deny_unknown_fields)]
pub struct Release {
    pub version: String,
    pub major: Vec<String>,
    pub new: Vec<String>,
    pub fixes: Vec<String>,
}

pub fn whats_new(version: &str) -> Option<Release> {
    let mut file: Value = serde_json::from_str(include_str!("../../../data/whats-new.json")).expect("data/whats-new.json");
    let releases: Vec<Release> = serde_json::from_value(file["releases"].take()).expect("data/whats-new.json");
    releases.into_iter().find(|r| r.version == version)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn this_version_has_notes() {
        let notes = whats_new(APP_VERSION).unwrap_or_else(|| panic!("Add {APP_VERSION} to data/whats-new.json"));
        assert!(notes.major.len() + notes.new.len() + notes.fixes.len() > 0);
        assert!(whats_new("0.0.1").is_none());
    }
}
