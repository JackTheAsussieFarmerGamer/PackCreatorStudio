//! Check GitHub for a newer version of the app.

use crate::{versions, Ctx, APP_VERSION, REPO};
use anyhow::Result;
use serde::Serialize;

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
