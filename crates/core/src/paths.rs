//! Where things live on Windows, Linux and macOS.

use std::env;
use std::path::{Path, PathBuf};

const DIR: &str = "PackCreatorStudio";

pub fn home() -> PathBuf {
    let name = if cfg!(windows) { "USERPROFILE" } else { "HOME" };
    env::var_os(name).map(PathBuf::from).unwrap_or_else(env::temp_dir)
}

fn from_env(name: &str, fallback: &[&str]) -> PathBuf {
    match env::var_os(name).map(PathBuf::from).filter(|p| p.is_absolute()) {
        Some(path) => path,
        None => fallback.iter().fold(home(), |path, part| path.join(part)),
    }
}

/// Settings live here. PACKSTUDIO_HOME moves both folders, for tests and portable use.
pub fn config_dir() -> PathBuf {
    if let Some(path) = env::var_os("PACKSTUDIO_HOME") {
        return PathBuf::from(path).join("config");
    }
    if cfg!(windows) {
        from_env("APPDATA", &["AppData", "Roaming"]).join(DIR)
    } else if cfg!(target_os = "macos") {
        home().join("Library/Application Support").join(DIR)
    } else {
        from_env("XDG_CONFIG_HOME", &[".config"]).join(DIR)
    }
}

pub fn cache_dir() -> PathBuf {
    if let Some(path) = env::var_os("PACKSTUDIO_HOME") {
        return PathBuf::from(path).join("cache");
    }
    if cfg!(windows) {
        from_env("LOCALAPPDATA", &["AppData", "Local"]).join(DIR).join("cache")
    } else if cfg!(target_os = "macos") {
        home().join("Library/Caches").join(DIR)
    } else {
        from_env("XDG_CACHE_HOME", &[".cache"]).join(DIR)
    }
}

/// The user's Downloads folder, which people can move or which may be translated.
pub fn downloads_dir() -> PathBuf {
    #[cfg(target_os = "linux")]
    {
        let config = from_env("XDG_CONFIG_HOME", &[".config"]);
        // In a Flatpak, XDG_CONFIG_HOME is the app's own; the real file is in the home folder.
        for file in [config.join("user-dirs.dirs"), home().join(".config/user-dirs.dirs")] {
            if let Some(path) = std::fs::read_to_string(file).ok().and_then(|text| xdg_download(&text)) {
                return path;
            }
        }
    }
    #[cfg(windows)]
    if let Some(path) = windows_downloads() {
        return path;
    }
    home().join("Downloads")
}

#[cfg(any(target_os = "linux", test))]
fn xdg_download(text: &str) -> Option<PathBuf> {
    let line = text.lines().find_map(|l| l.trim().strip_prefix("XDG_DOWNLOAD_DIR="))?;
    let value = line.trim().trim_matches('"');
    Some(match value.strip_prefix("$HOME") {
        Some(rest) => home().join(rest.trim_start_matches('/')),
        None => PathBuf::from(value),
    })
}

/// Windows keeps a moved Downloads folder in the registry under this id.
#[cfg(windows)]
fn windows_downloads() -> Option<PathBuf> {
    use std::os::windows::process::CommandExt;
    let output = std::process::Command::new("reg")
        .args(["query", r"HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"])
        .args(["/v", "{374DE290-123F-4565-9164-39C4925E467B}"])
        .creation_flags(0x0800_0000) // no console window
        .output()
        .ok()?;
    let text = String::from_utf8_lossy(&output.stdout).into_owned();
    let value = text.split("REG_EXPAND_SZ").nth(1)?.trim().replace("%USERPROFILE%", &home().to_string_lossy());
    Some(PathBuf::from(value)).filter(|p| p.is_dir())
}

/// A file name that is safe on every system, whatever the pack called itself.
pub fn safe_name(name: &str) -> String {
    let clean: String = crate::one_line(name)
        .chars()
        .map(|c| match c {
            '<' | '>' | ':' | '"' | '/' | '\\' | '|' | '?' | '*' => ' ',
            c => c,
        })
        .collect();
    let mut clean = clean.split_whitespace().collect::<Vec<_>>().join("-");
    if clean.len() > 120 {
        let cut = (0..=120).rev().find(|i| clean.is_char_boundary(*i)).unwrap_or(0);
        clean.truncate(cut);
    }
    let clean = clean.trim_matches(['.', '-']).to_string();
    // Windows reserves these names in every folder, whatever follows the dot.
    let stem = clean.split('.').next().unwrap_or("").to_lowercase();
    let numbered = |p: &str| stem.strip_prefix(p).is_some_and(|n| n.len() == 1 && n.as_bytes()[0].is_ascii_digit());
    if ["con", "prn", "aux", "nul"].contains(&stem.as_str()) || numbered("com") || numbered("lpt") {
        return format!("pack-{clean}");
    }
    if clean.is_empty() { "server-pack".into() } else { clean }
}

/// Tidy a path from inside a pack. None means it tries to leave the pack folder.
pub fn safe_member(name: &str) -> Option<String> {
    let name = name.replace('\\', "/");
    if name.starts_with('/') || name.as_bytes().get(1) == Some(&b':') || name.contains('\0') {
        return None;
    }
    let parts: Vec<&str> = name.split('/').filter(|p| !p.is_empty() && *p != ".").collect();
    (!parts.is_empty() && !parts.contains(&"..")).then(|| parts.join("/"))
}

/// Write through a temporary file, so a crash never leaves half a file behind.
pub fn write_atomic(path: &Path, bytes: &[u8]) -> std::io::Result<()> {
    let parent = path.parent().unwrap_or(Path::new("."));
    std::fs::create_dir_all(parent)?;
    let mut file = tempfile::NamedTempFile::new_in(parent)?;
    std::io::Write::write_all(&mut file, bytes)?;
    file.persist(path).map_err(|e| e.error)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn names_are_safe_everywhere() {
        assert_eq!(safe_name("All the Mods: 9/10"), "All-the-Mods-9-10");
        assert_eq!(safe_name("CON"), "pack-CON");
        assert_eq!(safe_name("com1.zip"), "pack-com1.zip");
        assert_eq!(safe_name(" .. "), "server-pack");
        assert_eq!(safe_name("concrete"), "concrete");
    }

    #[test]
    fn members_cannot_escape() {
        for bad in ["../x", "a/../../x", "/etc/passwd", "C:/x", "\\\\server\\x", "..\\x", ""] {
            assert_eq!(safe_member(bad), None, "{bad}");
        }
        assert_eq!(safe_member("mods\\a.jar").as_deref(), Some("mods/a.jar"));
        assert_eq!(safe_member("./config//a.toml").as_deref(), Some("config/a.toml"));
    }

    #[test]
    fn reads_the_xdg_downloads_folder() {
        assert_eq!(xdg_download("XDG_DOWNLOAD_DIR=\"$HOME/Téléchargements\""), Some(home().join("Téléchargements")));
        assert_eq!(xdg_download("XDG_DOWNLOAD_DIR=\"/data/dl\""), Some(PathBuf::from("/data/dl")));
    }
}
