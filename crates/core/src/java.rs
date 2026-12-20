//! Find a Java of the right version, or download a private copy.

use crate::http::Hashes;
use crate::Ctx;
use anyhow::{anyhow, bail, Context, Result};
use serde::Serialize;
use serde_json::Value;
use std::env;
use std::fs::{self, File};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

const API: &str = "https://api.adoptium.net/v3";
const EXE: &str = if cfg!(windows) { "java.exe" } else { "java" };

#[derive(Debug, Serialize)]
pub struct Need {
    pub version: u64,
    pub found: bool,
    pub size: u64,
}

/// A command that never opens a console window on Windows.
pub fn command(program: &Path) -> Command {
    #[allow(unused_mut)]
    let mut command = Command::new(program);
    #[cfg(windows)]
    std::os::windows::process::CommandExt::creation_flags(&mut command, 0x0800_0000);
    command
}

fn version_of(java: &Path) -> Option<u64> {
    let output = command(java).arg("-version").stdin(Stdio::null()).output().ok()?;
    let text = String::from_utf8_lossy(&output.stderr).into_owned();
    // version "1.8.0_402" or version "21.0.2"
    let number = text.split('"').nth(1)?;
    number.strip_prefix("1.").unwrap_or(number).split(['.', '-', '_']).next()?.parse().ok()
}

fn find_in(folder: &Path, depth: u8) -> Option<PathBuf> {
    let java = folder.join("bin").join(EXE);
    if java.is_file() {
        return Some(java);
    }
    let folders = fs::read_dir(folder).ok()?.flatten().map(|e| e.path()).filter(|p| depth > 0 && p.is_dir());
    folders.into_iter().find_map(|p| find_in(&p, depth - 1))
}

fn private(ctx: &Ctx, version: u64) -> PathBuf {
    ctx.http.cache.join("java").join(version.to_string())
}

pub fn find(ctx: &Ctx, version: u64) -> Option<PathBuf> {
    let mut places = vec![];
    places.extend(find_in(&private(ctx, version), 4));
    places.extend(env::var_os("JAVA_HOME").map(|home| PathBuf::from(home).join("bin").join(EXE)));
    places.extend(env::split_paths(&env::var_os("PATH").unwrap_or_default()).map(|p| p.join(EXE)));
    for folder in ["/usr/lib/jvm", "/Library/Java/JavaVirtualMachines", r"C:\Program Files\Java", r"C:\Program Files\Eclipse Adoptium"] {
        places.extend(fs::read_dir(folder).into_iter().flatten().flatten().filter_map(|e| find_in(&e.path(), 2)));
    }
    places.into_iter().filter(|p| p.is_file()).find(|p| version_of(p) == Some(version))
}

/// The download for this computer. Some versions only exist for other chips or not at
/// all, so this moves on to the next version that does exist.
fn package(ctx: &Ctx, version: u64) -> Result<(u64, Value)> {
    let os = match env::consts::OS {
        "macos" => "mac",
        other => other,
    };
    let mut chips = vec![if env::consts::ARCH == "aarch64" { "aarch64" } else { "x64" }];
    if os == "mac" && chips[0] == "aarch64" {
        chips.push("x64"); // runs through Rosetta; there is no Java 8 for Apple chips
    }
    let week = std::time::Duration::from_secs(7 * 24 * 3600);
    for candidate in version..version + 3 {
        for chip in &chips {
            let url = format!("{API}/assets/latest/{candidate}/hotspot?image_type=jre&os={os}&architecture={chip}");
            let found = ctx.http.cached_json(&url, week).unwrap_or_default()[0]["binary"]["package"].clone();
            if found["link"].is_string() {
                return Ok((candidate, found));
            }
        }
    }
    bail!("Could not find a Java {version} download for this computer. Install Java {version}, or choose to install the loader when the server first starts.")
}

/// What has to happen before a loader can be installed.
pub fn need(ctx: &Ctx, version: u64) -> Need {
    let found = find(ctx, version).is_some();
    let size = if found { 0 } else { package(ctx, version).ok().and_then(|(_, p)| p["size"].as_u64()).unwrap_or(0) };
    Need { version, found, size }
}

pub fn get(ctx: &Ctx, version: u64, allowed: bool) -> Result<PathBuf> {
    if let Some(java) = find(ctx, version) {
        return Ok(java);
    }
    if !allowed {
        bail!("Installing the loader needs Java {version}, and it is not on this computer.");
    }
    let (actual, package) = package(ctx, version)?;
    if let Some(java) = find(ctx, actual) {
        return Ok(java);
    }
    let link = package["link"].as_str().unwrap_or_default().to_string();
    ctx.stage(format!("Downloading Java {actual}"));
    let hashes = Hashes { sha256: package["checksum"].as_str().unwrap_or("").into(), ..Default::default() };
    if hashes.sha256.is_empty() {
        bail!("The Java download has no checksum, so it was not used.");
    }
    let megabytes = package["size"].as_u64().unwrap_or(0).div_ceil(1_000_000) as usize;
    let last = std::cell::Cell::new(0);
    let progress = |bytes: usize| {
        let now = bytes / 1_000_000;
        if now > last.replace(now) {
            ctx.progress(now, megabytes.max(now), "Megabytes:");
        }
    };
    let archive = ctx.http.download_with(std::slice::from_ref(&link), &hashes, &ctx.cancel, &progress).context("Could not download Java")?;

    let target = private(ctx, actual);
    let parent = target.parent().unwrap();
    fs::create_dir_all(parent)?;
    let work = tempfile::tempdir_in(parent)?;
    if link.ends_with(".zip") {
        zip::ZipArchive::new(File::open(&archive)?)?.extract(work.path())?;
    } else {
        tar::Archive::new(flate2::read::GzDecoder::new(File::open(&archive)?)).unpack(work.path())?;
    }
    // Another export may have finished the same download first, and be using it.
    if let Some(java) = find_in(&target, 4) {
        return Ok(java);
    }
    let _ = fs::remove_dir_all(&target);
    fs::rename(work.keep(), &target)?;
    let _ = fs::remove_file(archive); // unpacked now, so do not keep it twice
    find_in(&target, 4).ok_or_else(|| anyhow!("The Java download was not what was expected."))
}
