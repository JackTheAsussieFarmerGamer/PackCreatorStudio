//! Pack Creator Studio's engine. The app and the CLI are both thin layers over this.
//!
//! The steps, in order:
//!   1. `pack::open`      read the pack and work out what it is
//!   2. `plan::make`      find every mod and decide whether a server needs it
//!   3. `export::run`     check the mods and write one server.jar, which sets up the rest on the server

pub mod curseforge;
pub mod data;
pub mod export;
pub mod http;
pub mod jar;
pub mod loaders;
pub mod modrinth;
pub mod pack;
pub mod paths;
pub mod plan;
pub mod settings;
pub mod update;
pub mod versions;

use serde::Serialize;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;

pub use anyhow::{Error, Result};

pub const APP_VERSION: &str = env!("CARGO_PKG_VERSION");
pub const REPO: &str = "JackTheAsussieFarmerGamer/PackCreatorStudio";

#[derive(Clone, Debug, Serialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum Event {
    Stage { text: String },
    Progress { done: usize, total: usize, text: String },
    Log { level: Level, text: String },
}

#[derive(Clone, Copy, Debug, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Level {
    Info,
    Good,
    Warn,
    Error,
}

/// Everything a step needs: settings, data files, network, and somewhere to report to.
pub struct Ctx {
    pub settings: settings::Settings,
    pub data: data::Data,
    pub http: http::Http,
    pub report: Box<dyn Fn(Event) + Send + Sync>,
    pub cancel: Arc<AtomicBool>,
}

impl Ctx {
    pub fn new(settings: settings::Settings, report: impl Fn(Event) + Send + Sync + 'static) -> Self {
        let data = data::Data::load();
        let http = http::Http::new(data.hosts.clone(), settings.cache_dir());
        Ctx { settings, data, http, report: Box::new(report), cancel: Arc::default() }
    }

    pub fn stage(&self, text: impl Into<String>) {
        (self.report)(Event::Stage { text: text.into() });
    }

    pub fn log(&self, level: Level, text: impl Into<String>) {
        (self.report)(Event::Log { level, text: text.into() });
    }

    pub fn progress(&self, done: usize, total: usize, text: impl Into<String>) {
        (self.report)(Event::Progress { done, total, text: text.into() });
    }

    pub fn check_cancel(&self) -> Result<()> {
        if self.cancel.load(Ordering::Relaxed) {
            anyhow::bail!("Cancelled.");
        }
        Ok(())
    }
}

/// Flatten text that came from a pack before it goes into a script or a file.
///
/// Pack names are untrusted: a line break in one would otherwise end the comment
/// in start.sh and run whatever follows it.
pub fn one_line(text: &str) -> String {
    let clean: String = text.chars().map(|c| if c.is_control() { ' ' } else { c }).collect();
    clean.split_whitespace().collect::<Vec<_>>().join(" ")
}
