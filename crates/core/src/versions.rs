//! Live Minecraft and loader versions. Nothing is listed in code: new releases
//! show up as soon as the official sources list them.

use crate::http::Hashes;
use crate::loaders::{Loader, Source};
use crate::Ctx;
use anyhow::{anyhow, bail, Context, Result};
use serde::Serialize;
use serde_json::Value;
use std::cmp::Ordering;
use std::sync::atomic::Ordering::Relaxed;
use std::time::Duration;

const MOJANG: &str = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json";

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct LoaderVersion {
    /// What packs call it, such as "47.4.0".
    pub version: String,
    /// What the maven calls it, such as "1.20.1-47.4.0".
    pub full: String,
    pub stable: bool,
}

pub struct Server {
    pub java: u64,
    pub url: String,
    pub hashes: Hashes,
}

fn max_age(ctx: &Ctx) -> Duration {
    Duration::from_secs(if ctx.settings.on("refresh_versions") { 24 * 3600 } else { u64::MAX / 4 })
}

/// Compare versions the way people read them: 1.10 is newer than 1.9, and 2.0 is newer than 2.0-beta.
pub fn compare(a: &str, b: &str) -> Ordering {
    fn parts(text: &str) -> Vec<(u8, u64, String)> {
        let mut parts: Vec<(u8, u64, String)> = Vec::new();
        let mut rest = text.split('+').next().unwrap_or("").trim_start_matches('v');
        while !rest.is_empty() {
            let digits = rest.starts_with(|c: char| c.is_ascii_digit());
            let end = rest.find(|c: char| c.is_ascii_digit() != digits).unwrap_or(rest.len());
            let (part, next) = rest.split_at(end);
            rest = next;
            if digits {
                parts.push((2, part.parse().unwrap_or(u64::MAX), String::new()));
            } else {
                let word = part.trim_matches(['.', '-', '_']).to_lowercase();
                if !word.is_empty() {
                    parts.push((0, 0, word)); // words (beta, rc) come before the end of a version
                }
            }
        }
        parts
    }
    let (mut a, mut b) = (parts(a), parts(b));
    let length = a.len().max(b.len());
    a.resize(length, (1, 0, String::new()));
    b.resize(length, (1, 0, String::new()));
    a.cmp(&b)
}

/// Released Minecraft versions, newest first.
pub fn minecraft(ctx: &Ctx) -> Result<Vec<String>> {
    let data = ctx.http.cached_json(MOJANG, max_age(ctx)).context("Could not get the list of Minecraft versions")?;
    let versions = data["versions"].as_array().into_iter().flatten();
    Ok(versions.filter(|v| v["type"] == "release").filter_map(|v| v["id"].as_str()).map(Into::into).collect())
}

/// Java version and server file, straight from Mojang's data for that version.
pub fn server(ctx: &Ctx, minecraft: &str) -> Result<Server> {
    let find = |age| -> Result<Option<String>> {
        let data = ctx.http.cached_json(MOJANG, age)?;
        let found = data["versions"].as_array().into_iter().flatten().find(|v| v["id"] == minecraft);
        Ok(found.and_then(|v| v["url"].as_str()).map(Into::into))
    };
    // A version we have not heard of may be newer than the saved list.
    let url = match find(max_age(ctx))? {
        Some(url) => url,
        None => find(Duration::ZERO)?.ok_or_else(|| anyhow!("Mojang does not list a Minecraft version called \"{minecraft}\"."))?,
    };
    let data = ctx.http.cached_json(&url, Duration::from_secs(u64::MAX / 4))?;
    let server = &data["downloads"]["server"];
    Ok(Server {
        // Mojang leaves this out of a few very old versions, which all use Java 8.
        java: data["javaVersion"]["majorVersion"].as_u64().unwrap_or(8),
        url: server["url"].as_str().ok_or_else(|| anyhow!("Mojang has no server for Minecraft {minecraft}."))?.into(),
        hashes: Hashes { sha1: server["sha1"].as_str().unwrap_or("").into(), ..Default::default() },
    })
}

/// Versions in a maven-metadata.xml, in the order listed.
pub fn maven(ctx: &Ctx, base: &str) -> Result<Vec<String>> {
    let xml = ctx.http.cached_text(&format!("{base}/maven-metadata.xml"), max_age(ctx))?;
    Ok(xml.split("<version>").skip(1).filter_map(|p| p.split("</version>").next()).map(|v| v.trim().into()).collect())
}

/// NeoForge drops the "1." from old Minecraft versions: 1.21.1 -> "21.1.", 26.4 -> "26.4.0.".
fn neoforge_prefix(minecraft: &str) -> String {
    let (base, length) = minecraft.strip_prefix("1.").map_or((minecraft, 3), |rest| (rest, 2));
    let mut parts: Vec<&str> = base.split('.').collect();
    parts.resize(length.max(parts.len()), "0");
    parts.join(".") + "."
}

/// Forge repeats the Minecraft version, sometimes at both ends: 1.7.10-10.13.4.1614-1.7.10.
fn forge_version(full: &str, minecraft: &str) -> Option<String> {
    let rest = full.strip_prefix(minecraft)?.strip_prefix('-')?;
    Some(rest.split('-').next().unwrap_or(rest).into())
}

/// Every version of a loader for one Minecraft version, newest first.
pub fn loader(ctx: &Ctx, loader: &Loader, minecraft: &str) -> Result<Vec<LoaderVersion>> {
    let mut found: Vec<LoaderVersion> = match &loader.versions {
        Source::Meta { url } => {
            let data = ctx.http.cached_json(&url.replace("{mc}", minecraft), max_age(ctx))?;
            let versions = data.as_array().into_iter().flatten().filter_map(|v| v["loader"]["version"].as_str());
            versions.map(|v| LoaderVersion { version: v.into(), full: v.into(), stable: !v.contains('-') }).collect()
        }
        Source::Neoforge { url } => match loader.legacy.as_ref().filter(|l| l.mc == minecraft) {
            Some(legacy) => forge_list(maven(ctx, &legacy.url)?, minecraft, &Value::Null),
            None => {
                let prefix = neoforge_prefix(minecraft);
                let versions = maven(ctx, url)?.into_iter().filter(|v| v.starts_with(&prefix));
                versions.map(|v| LoaderVersion { stable: !v.contains('-'), version: v.clone(), full: v }).collect()
            }
        },
        Source::Forge { url } => {
            let promotions = match &loader.promotions {
                Some(url) => ctx.http.cached_json(url, max_age(ctx)).unwrap_or_default(),
                None => Value::Null,
            };
            forge_list(maven(ctx, url)?, minecraft, &promotions["promos"][format!("{minecraft}-recommended")])
        }
    };
    found.sort_by(|a, b| compare(&b.version, &a.version));
    Ok(found)
}

fn forge_list(all: Vec<String>, minecraft: &str, recommended: &Value) -> Vec<LoaderVersion> {
    all.into_iter()
        .filter_map(|full| {
            let version = forge_version(&full, minecraft)?;
            let stable = recommended.as_str().is_none_or(|r| r == version);
            Some(LoaderVersion { version, full, stable })
        })
        .collect()
}

/// The exact version a pack asks for, or the best one when it does not ask.
pub fn pick(ctx: &Ctx, def: &Loader, minecraft: &str, wanted: &str) -> Result<LoaderVersion> {
    let choose = |list: &[LoaderVersion]| match wanted {
        "" => list.iter().find(|v| v.stable).or(list.first()).cloned(),
        _ => list.iter().find(|v| v.version == wanted || v.full == wanted).cloned(),
    };
    let list = loader(ctx, def, minecraft)?;
    if let Some(found) = choose(&list) {
        return Ok(found);
    }
    // It may have been released since the list was saved.
    if !ctx.http.refresh.swap(true, Relaxed) {
        let fresh = loader(ctx, def, minecraft);
        ctx.http.refresh.store(false, Relaxed);
        if let Some(found) = choose(&fresh?) {
            return Ok(found);
        }
    }
    match wanted {
        "" => bail!("{} has no version for Minecraft {minecraft} yet.", def.name),
        _ => bail!("{} {wanted} for Minecraft {minecraft} is not available from {} any more.", def.name, def.name),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn versions_compare_like_people_read_them() {
        for (older, newer) in [("1.9", "1.10"), ("1.0", "v1.1"), ("2.0-beta.3", "2.0"), ("2.0-beta.9", "2.0-beta.10"), ("2.0", "2.0.1"), ("21.1.9", "26.4.0.1")] {
            assert_eq!(compare(older, newer), Ordering::Less, "{older} < {newer}");
        }
        assert_eq!(compare("1.0+mc1.20", "1.0+mc1.21"), Ordering::Equal);
    }

    #[test]
    fn neoforge_numbers_follow_minecraft() {
        for (mc, prefix) in [("1.21.1", "21.1."), ("1.21", "21.0."), ("26.4.1", "26.4.1."), ("26.4", "26.4.0.")] {
            assert_eq!(neoforge_prefix(mc), prefix);
        }
    }

    #[test]
    fn forge_numbers_are_found_in_every_style() {
        assert_eq!(forge_version("1.7.10-10.13.4.1614-1.7.10", "1.7.10").as_deref(), Some("10.13.4.1614"));
        assert_eq!(forge_version("1.20.1-47.4.0", "1.20.1").as_deref(), Some("47.4.0"));
        assert_eq!(forge_version("1.20.1-47.4.0", "1.20"), None);
    }
}
