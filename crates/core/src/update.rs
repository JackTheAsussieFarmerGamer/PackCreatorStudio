//! Check GitHub for a newer version of the app, and say what changed in this one.

use crate::{versions, Ctx, APP_VERSION, REPO};
use anyhow::Result;
use serde::Serialize;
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

/// The notes for one version, from data/whats-new.json.
pub fn whats_new(version: &str) -> Vec<String> {
    let file: Value = serde_json::from_str(include_str!("../../../data/whats-new.json")).expect("data/whats-new.json");
    let release = file["releases"].as_array().into_iter().flatten().find(|r| r["version"] == version);
    let changes = release.and_then(|r| r["changes"].as_array());
    changes.into_iter().flatten().filter_map(|c| c.as_str()).map(String::from).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn this_version_has_notes() {
        assert!(!whats_new(APP_VERSION).is_empty(), "Add {APP_VERSION} to data/whats-new.json");
        assert!(whats_new("0.0.1").is_empty());
    }
}
