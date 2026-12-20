//! Settings. The full list, with defaults and wording, is in data/settings.json.

use crate::paths;
use anyhow::{anyhow, bail, Context, Result};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};
use std::path::{Path, PathBuf};
use std::sync::LazyLock;

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct Definition {
    pub key: String,
    pub group: String,
    pub label: String,
    pub help: String,
    #[serde(rename = "type")]
    pub kind: String,
    #[serde(default)]
    pub options: Map<String, Value>,
    pub min: Option<i64>,
    pub max: Option<i64>,
    pub step: Option<i64>,
    pub default: Value,
}

pub static DEFINITIONS: LazyLock<Vec<Definition>> = LazyLock::new(|| {
    let mut file: Value = serde_json::from_str(include_str!("../../../data/settings.json")).expect("data/settings.json");
    serde_json::from_value(file["settings"].take()).expect("data/settings.json")
});

#[derive(Clone, Debug)]
pub struct Settings {
    values: Map<String, Value>,
}

impl Default for Settings {
    fn default() -> Self {
        Settings { values: DEFINITIONS.iter().map(|d| (d.key.clone(), d.default.clone())).collect() }
    }
}

impl Settings {
    pub fn file() -> PathBuf {
        paths::config_dir().join("settings.json")
    }

    /// Read the saved settings. Anything missing or invalid keeps its default.
    pub fn load() -> Self {
        let mut settings = Settings::default();
        if let Ok(text) = std::fs::read_to_string(Self::file()) {
            let _ = settings.merge_text(&text);
        }
        settings
    }

    pub fn save(&self) -> Result<()> {
        write_private(&Self::file(), &serde_json::to_string_pretty(&self.values)?)
    }

    /// Take values from JSON text. Returns the ones that were not usable.
    pub fn merge_text(&mut self, text: &str) -> Result<Vec<String>> {
        let values: Map<String, Value> = serde_json::from_str(text).context("This is not a settings file.")?;
        Ok(values.into_iter().filter_map(|(k, v)| self.set(&k, v).err().map(|e| e.to_string())).collect())
    }

    /// Export for sharing. The CurseForge key and "already seen" markers stay behind.
    pub fn to_text(&self, include_key: bool) -> String {
        let shared: Map<String, Value> = DEFINITIONS
            .iter()
            .filter(|d| d.group != "Internal" && (include_key || d.kind != "secret"))
            .map(|d| (d.key.clone(), self.values[&d.key].clone()))
            .collect();
        serde_json::to_string_pretty(&shared).unwrap_or_default()
    }

    pub fn set(&mut self, key: &str, value: Value) -> Result<()> {
        let d = DEFINITIONS.iter().find(|d| d.key == key).ok_or_else(|| anyhow!("There is no setting called {key}."))?;
        let valid = match d.kind.as_str() {
            "bool" => value.is_boolean(),
            "number" => value.as_i64().is_some_and(|n| d.min.is_none_or(|m| n >= m) && d.max.is_none_or(|m| n <= m)),
            "choice" => value.as_str().is_some_and(|s| d.options.contains_key(s)),
            _ => value.is_string(),
        };
        if !valid {
            bail!("{value} is not a valid value for {key}.");
        }
        self.values.insert(key.into(), value);
        Ok(())
    }

    /// Set from command-line text, turning it into the right type first.
    pub fn set_text(&mut self, key: &str, text: &str) -> Result<()> {
        let kind = DEFINITIONS.iter().find(|d| d.key == key).map(|d| d.kind.as_str());
        let value = match (kind, text.to_lowercase().as_str()) {
            (Some("bool"), "true" | "on" | "yes") => Value::Bool(true),
            (Some("bool"), "false" | "off" | "no") => Value::Bool(false),
            (Some("number"), n) => n.parse::<i64>().map_or(Value::Null, Value::from),
            _ => Value::from(text),
        };
        self.set(key, value).map_err(|_| anyhow!("\"{text}\" is not a valid value for {key}."))
    }

    pub fn on(&self, key: &str) -> bool {
        self.values[key].as_bool().unwrap_or(false)
    }

    pub fn text(&self, key: &str) -> &str {
        self.values[key].as_str().unwrap_or("")
    }

    pub fn number(&self, key: &str) -> i64 {
        self.values[key].as_i64().unwrap_or(0)
    }

    pub fn values(&self) -> &Map<String, Value> {
        &self.values
    }

    pub fn cache_dir(&self) -> PathBuf {
        absolute(self.text("cache_folder")).map_or_else(paths::cache_dir, |p| p.join("PackCreatorStudio-cache"))
    }

    pub fn output_dir(&self) -> PathBuf {
        absolute(self.text("output_folder")).unwrap_or_else(paths::downloads_dir)
    }

    /// The environment variable wins, so CI never has to write the key to disk.
    pub fn curseforge_key(&self) -> Option<String> {
        let key = std::env::var("CURSEFORGE_API_KEY").unwrap_or_else(|_| self.text("curseforge_key").into());
        Some(key.trim().to_string()).filter(|k| !k.is_empty())
    }
}

/// A path copied from another system ("C:\..." on Linux) is ignored.
fn absolute(text: &str) -> Option<PathBuf> {
    Some(PathBuf::from(text.trim())).filter(|p| p.is_absolute())
}

/// The file may hold an API key, so only this user may read it.
fn write_private(path: &Path, text: &str) -> Result<()> {
    paths::write_atomic(path, text.as_bytes()).with_context(|| format!("Could not save {}", path.display()))?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(path, std::fs::Permissions::from_mode(0o600))?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn defaults_are_valid() {
        let mut settings = Settings::default();
        for d in DEFINITIONS.iter() {
            settings.set(&d.key, d.default.clone()).unwrap();
        }
    }

    #[test]
    fn bad_values_keep_the_default() {
        let mut settings = Settings::default();
        let problems = settings
            .merge_text(r#"{"download_workers": 500, "client_mods": "explode", "nonsense": 1, "build_report": false}"#)
            .unwrap();
        assert_eq!(problems.len(), 3);
        assert_eq!(settings.number("download_workers"), 8);
        assert!(!settings.on("build_report"));
        assert!(settings.merge_text("[]").is_err());
    }

    #[test]
    fn exports_leave_the_key_out() {
        let mut settings = Settings::default();
        settings.set("curseforge_key", json!("secret")).unwrap();
        assert!(!settings.to_text(false).contains("secret"));
        assert!(settings.to_text(true).contains("secret"));
        assert!(!settings.to_text(true).contains("seen_intro"));
    }

    #[test]
    fn reads_command_line_text() {
        let mut settings = Settings::default();
        settings.set_text("build_report", "off").unwrap();
        settings.set_text("download_workers", "4").unwrap();
        assert!(!settings.on("build_report"));
        assert_eq!(settings.number("download_workers"), 4);
        assert!(settings.set_text("download_workers", "lots").is_err());
    }
}
