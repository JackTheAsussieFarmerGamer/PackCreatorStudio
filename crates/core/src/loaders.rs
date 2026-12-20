//! Mod loaders. What differs between them is in data/loaders.json.
//!
//! Nothing is installed here. This works out which installer the server has to run.

use crate::versions::{self, LoaderVersion};
use crate::Ctx;
use anyhow::{anyhow, Context, Result};
use serde::Deserialize;
use std::sync::LazyLock;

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
    /// The jar that starts the server. Forge's differs between versions, so it has none.
    pub starts: Option<String>,
    /// The file that tells that jar where Minecraft is.
    pub properties: Option<String>,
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

/// What server.jar has to do to install a loader. See starter/packstudio/Starter.java.
pub struct Install {
    /// "install" and "run" lines for its setup.txt.
    pub lines: [Vec<String>; 2],
    /// A small file to put next to it.
    pub file: Option<(String, String)>,
}

fn line(parts: &[&str]) -> Vec<String> {
    parts.iter().map(|p| (*p).into()).collect()
}

/// Plain Minecraft, for packs that only hold datapacks or configs.
pub fn vanilla(minecraft: &str, server: &versions::Server) -> Install {
    let hash = format!("sha1:{}", server.hashes.sha1);
    Install {
        lines: [line(&["install", &format!("Minecraft {minecraft}"), "", &server.url, &hash]), line(&["run", "jar", "minecraft_server.jar"])],
        file: None,
    }
}

impl Loader {
    pub fn install(&self, ctx: &Ctx, minecraft: &str, server_java: u64, version: &LoaderVersion) -> Result<Install> {
        let url = self.installer(ctx, minecraft, version)?;
        // Checked here, so a version that cannot be installed is found out now and not on the server.
        let sha1 = ctx.http.cached_text(&format!("{url}.sha1"), std::time::Duration::from_secs(u64::MAX / 4)).with_context(|| format!("Could not find the {} installer", self.name))?;
        let sha1 = sha1.split_whitespace().next().filter(|h| h.len() == 40).ok_or_else(|| anyhow!("The {} installer has no checksum.", self.name))?;
        let java = server_java.max(self.installer_java).to_string();
        let mut install = line(&["install", &format!("{} {} for Minecraft {minecraft}", self.name, version.version), &java, &url, &format!("sha1:{sha1}")]);
        install.extend(self.install_args.iter().map(|a| a.replace("{mc}", minecraft).replace("{loader}", &version.version)));
        let run = match &self.starts {
            Some(jar) => line(&["run", "jar", jar]),
            None => line(&["run", "forge", &version.full]),
        };
        // Fabric and Quilt both download Minecraft as server.jar, so theirs goes in a folder of its own.
        let file = self.properties.as_ref().map(|name| (name.clone(), "serverJar=loader/server.jar\n".to_string()));
        Ok(Install { lines: [install, run], file })
    }

    fn installer(&self, ctx: &Ctx, minecraft: &str, version: &LoaderVersion) -> Result<String> {
        let (base, full) = match (&self.installer, &self.versions) {
            (Some(installer), _) => (installer.maven.as_str(), self.installer_version(ctx, installer)?),
            (None, Source::Forge { url } | Source::Neoforge { url } | Source::Meta { url }) => {
                let legacy = self.legacy.as_ref().filter(|l| l.mc == minecraft);
                (legacy.map_or(url.as_str(), |l| l.url.as_str()), version.full.clone())
            }
        };
        let artifact = base.rsplit('/').next().unwrap_or("installer");
        let ending = if self.installer.is_some() { "" } else { "-installer" };
        Ok(format!("{base}/{full}/{artifact}-{full}{ending}.jar"))
    }

    fn installer_version(&self, ctx: &Ctx, installer: &Installer) -> Result<String> {
        let mut found = versions::maven(ctx, &installer.maven)?;
        found.retain(|v| !v.contains('-'));
        found.sort_by(|a, b| versions::compare(a, b));
        found.pop().ok_or_else(|| anyhow!("Could not find the {} installer.", self.name))
    }
}
