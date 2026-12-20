//! Install a mod loader. What differs between loaders is in data/loaders.json.
//!
//! Every installation ends with a `server.jar` that plain `java -jar server.jar`
//! can run, because that is what generic Java hosting panels do.

use crate::http::Hashes;
use crate::versions::{self, LoaderVersion};
use crate::{java, Ctx, Level};
use anyhow::{anyhow, bail, Context, Result};
use serde::Deserialize;
use std::fs;
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::LazyLock;
use tempfile::TempDir;

#[derive(Clone, Debug, Deserialize)]
pub struct Loader {
    pub id: String,
    pub name: String,
    pub pack_keys: Vec<String>,
    pub versions: Source,
    /// NeoForge's first versions, for one Minecraft version, are published somewhere else.
    pub legacy: Option<Legacy>,
    pub promotions: Option<String>,
    /// Set when the installer is separate from the loader (Fabric and Quilt).
    pub installer: Option<Installer>,
    pub install_args: Vec<String>,
    /// The oldest Java the installer runs on, when that is newer than old Minecraft versions need.
    #[serde(default)]
    pub installer_java: u64,
    /// The jar that starts the server, and the file that tells it where Minecraft is.
    pub launcher: Option<Launcher>,
    /// A jar that downloads everything on first start.
    pub first_boot_jar: Option<String>,
    /// A jar that stands in for the run scripts newer Forge versions use.
    pub starter_jar: Option<String>,
    pub starter_since: Option<String>,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(tag = "type", rename_all = "lowercase")]
pub enum Source {
    Meta { url: String },
    Neoforge { url: String },
    Forge { url: String },
}

#[derive(Clone, Debug, Deserialize)]
pub struct Legacy {
    pub mc: String,
    pub url: String,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Installer {
    pub maven: String,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Launcher {
    pub jar: String,
    pub properties: String,
}

#[derive(Deserialize)]
struct File {
    loaders: Vec<Loader>,
}

static LOADERS: LazyLock<Vec<Loader>> = LazyLock::new(|| {
    serde_json::from_str::<File>(include_str!("../../../data/loaders.json")).expect("data/loaders.json").loaders
});

pub fn all() -> &'static [Loader] {
    &LOADERS
}

pub fn get(id: &str) -> Result<&'static Loader> {
    all().iter().find(|l| l.id == id).ok_or_else(|| anyhow!("There is no loader called \"{id}\"."))
}

/// Renamed so that `server.jar` can be the loader.
const MINECRAFT_JAR: &str = "minecraft_server.jar";

/// Files to add to the server, and what the start scripts must do first.
pub struct Installed {
    pub folder: TempDir,
    pub setup: Option<Setup>,
}

/// Commands for the start scripts when the loader is installed on first start
/// and nothing can do that from inside `server.jar`.
pub struct Setup {
    pub installer: String,
    pub args: Vec<String>,
    pub launcher: Option<String>,
}

impl Loader {
    fn uses_starter(&self, minecraft: &str) -> bool {
        self.starter_since.as_ref().is_some_and(|since| versions::compare(minecraft, since).is_ge())
    }

    /// Can the server set itself up with nothing but `java -jar server.jar`?
    pub fn first_boot_is_automatic(&self, minecraft: &str) -> bool {
        self.first_boot_jar.is_some() || self.uses_starter(minecraft)
    }

    fn installer(&self, ctx: &Ctx, minecraft: &str, version: &LoaderVersion) -> Result<(String, String)> {
        let (base, full) = match (&self.installer, &self.versions) {
            (Some(installer), _) => (installer.maven.as_str(), self.installer_version(ctx)?),
            (None, Source::Forge { url } | Source::Neoforge { url } | Source::Meta { url }) => {
                let legacy = self.legacy.as_ref().filter(|l| l.mc == minecraft);
                (legacy.map_or(url.as_str(), |l| l.url.as_str()), version.full.clone())
            }
        };
        let artifact = base.rsplit('/').next().unwrap_or("installer");
        let ending = if self.installer.is_some() { "" } else { "-installer" };
        let name = format!("{artifact}-{full}{ending}.jar");
        Ok((format!("{base}/{full}/{name}"), name))
    }

    /// The Java version that runs the installer. The server itself uses the one Minecraft asks for.
    pub fn java(&self, ctx: &Ctx, minecraft: &str) -> Result<u64> {
        Ok(versions::server(ctx, minecraft)?.java.max(self.installer_java))
    }

    fn installer_version(&self, ctx: &Ctx) -> Result<String> {
        let installer = self.installer.as_ref().ok_or_else(|| anyhow!("{} has no separate installer.", self.name))?;
        let mut found = versions::maven(ctx, &installer.maven)?;
        found.retain(|v| !v.contains('-'));
        found.sort_by(|a, b| versions::compare(a, b));
        found.pop().ok_or_else(|| anyhow!("Could not find the {} installer.", self.name))
    }

    fn args(&self, minecraft: &str, version: &LoaderVersion) -> Vec<String> {
        let fill = |a: &String| a.replace("{mc}", minecraft).replace("{loader}", &version.version);
        self.install_args.iter().map(fill).collect()
    }
}

/// Download a loader's jar, checked against the checksum its maven publishes.
fn fetch(ctx: &Ctx, url: &str, to: &Path) -> Result<()> {
    let sha1 = if url.contains("maven.") { ctx.http.text(&format!("{url}.sha1")).unwrap_or_default() } else { String::new() };
    let sha1 = sha1.split_whitespace().next().filter(|h| h.len() == 40).unwrap_or("").to_string();
    let file = ctx.http.download(&[url.into()], &Hashes { sha1, ..Default::default() }, &ctx.cancel)?;
    fs::copy(file, to)?;
    Ok(())
}

/// Plain Minecraft, for packs that only hold datapacks or configs.
pub fn vanilla(ctx: &Ctx, minecraft: &str) -> Result<Installed> {
    let server = versions::server(ctx, minecraft)?;
    let folder = tempfile::tempdir()?;
    let jar = ctx.http.download(&[server.url], &server.hashes, &ctx.cancel)?;
    fs::copy(jar, folder.path().join("server.jar"))?;
    Ok(Installed { folder, setup: None })
}

/// Put together the files that let the server install its own loader.
pub fn first_boot(ctx: &Ctx, loader: &Loader, minecraft: &str, version: &LoaderVersion) -> Result<Installed> {
    let folder = tempfile::tempdir()?;
    let server_jar = folder.path().join("server.jar");
    if let Some(url) = &loader.first_boot_jar {
        let url = url.replace("{mc}", minecraft).replace("{loader}", &version.version);
        fetch(ctx, &url.replace("{installer}", &loader.installer_version(ctx)?), &server_jar)?;
        return Ok(Installed { folder, setup: None });
    }
    let server_java = versions::server(ctx, minecraft)?.java;
    if !loader.uses_starter(minecraft) && loader.java(ctx, minecraft)? > server_java {
        bail!(
            "{} cannot install itself on a Minecraft {minecraft} server, because its installer needs Java {} and the server needs Java {server_java}. Set \"Install the loader\" to \"Now, inside the zip\".",
            loader.name, loader.installer_java
        );
    }
    let (url, name) = loader.installer(ctx, minecraft, version)?;
    fetch(ctx, &url, &folder.path().join(&name))?;
    if loader.uses_starter(minecraft) {
        // The starter jar runs any "-installer.jar" it finds next to it.
        fetch(ctx, loader.starter_jar.as_deref().unwrap_or_default(), &server_jar)?;
        return Ok(Installed { folder, setup: None });
    }
    if let Some(launcher) = &loader.launcher {
        fs::write(folder.path().join(&launcher.properties), format!("serverJar={MINECRAFT_JAR}\n"))?;
    }
    let setup = Setup {
        installer: name,
        args: loader.args(minecraft, version),
        launcher: loader.launcher.as_ref().map(|l| l.jar.clone()),
    };
    Ok(Installed { folder, setup: Some(setup) })
}

/// Run the loader's own installer now.
pub fn install(ctx: &Ctx, loader: &Loader, minecraft: &str, version: &LoaderVersion, allow_java: bool) -> Result<Installed> {
    let java = java::get(ctx, loader.java(ctx, minecraft)?, allow_java)?;
    ctx.stage(format!("Installing {} {}", loader.name, version.version));
    let folder = tempfile::tempdir()?;
    let dir = folder.path();
    let (url, name) = loader.installer(ctx, minecraft, version)?;
    let tools = tempfile::tempdir()?;
    let installer = tools.path().join(&name);
    fetch(ctx, &url, &installer).with_context(|| format!("Could not download the {} installer", loader.name))?;
    run(ctx, &java, &installer, &loader.args(minecraft, version), dir).with_context(|| {
        format!("The {} installer for Minecraft {minecraft} did not work. You can export with \"When the server first starts\" instead, or check for an app update", loader.name)
    })?;

    let server_jar = dir.join("server.jar");
    if let Some(launcher) = &loader.launcher {
        fs::rename(&server_jar, dir.join(MINECRAFT_JAR)).context("The installer did not download Minecraft")?;
        fs::rename(dir.join(&launcher.jar), &server_jar).context("The installer did not create the launcher")?;
        fs::write(dir.join(&launcher.properties), format!("serverJar={MINECRAFT_JAR}\n"))?;
    } else if dir.join("run.sh").is_file() {
        fetch(ctx, loader.starter_jar.as_deref().unwrap_or_default(), &server_jar)?;
    } else {
        fs::rename(loader_jar(dir)?, &server_jar)?;
    }
    for entry in fs::read_dir(dir)?.flatten() {
        let name = entry.file_name().to_string_lossy().to_lowercase();
        if name.ends_with(".log") || name.ends_with("-installer.jar") {
            let _ = fs::remove_file(entry.path());
        }
    }
    Ok(Installed { folder, setup: None })
}

/// Older Forge leaves one runnable jar next to Minecraft's.
fn loader_jar(dir: &Path) -> Result<PathBuf> {
    let names = fs::read_dir(dir)?.flatten().map(|e| e.path());
    names
        .filter(|p| p.extension().is_some_and(|e| e == "jar"))
        .find(|p| p.file_name().is_some_and(|n| n.to_string_lossy().to_lowercase().contains("forge")))
        .ok_or_else(|| anyhow!("The installer finished, but did not leave a server to start."))
}

fn run(ctx: &Ctx, java: &Path, installer: &Path, args: &[String], dir: &Path) -> Result<()> {
    // Both streams go to one file. Reading two pipes from one thread can lock up.
    let output = tempfile::NamedTempFile::new()?;
    let mut child = java::command(java)
        .arg("-jar")
        .arg(installer)
        .args(args)
        .current_dir(dir)
        .env_remove("JAVA_TOOL_OPTIONS")
        .stdin(Stdio::null())
        .stdout(output.reopen()?)
        .stderr(output.reopen()?)
        .spawn()
        .context("Could not start Java")?;
    let status = loop {
        if let Some(status) = child.try_wait()? {
            break status;
        }
        if let Err(cancelled) = ctx.check_cancel() {
            let _ = child.kill();
            let _ = child.wait();
            return Err(cancelled);
        }
        std::thread::sleep(std::time::Duration::from_millis(100));
    };
    let lines: Vec<String> = BufReader::new(output.reopen()?).lines().map_while(Result::ok).collect();
    if !status.success() {
        for line in lines.iter().rev().take(15).rev() {
            ctx.log(Level::Info, line.clone());
        }
        bail!("{}", lines.iter().rev().find(|l| !l.trim().is_empty()).map_or("It stopped without saying why.", |l| l.trim()));
    }
    Ok(())
}
