//! Write the server.jar: the starter program, what it has to do, and the pack's own files.
//!
//! Mods with a download address are only listed. The server downloads them itself.

use crate::http::hash_file;
use crate::jar::{self, Meta};
use crate::loaders;
use crate::pack::Source;
use crate::paths::safe_name;
use crate::plan::{parallel, Decision, Entry, Plan};
use crate::{one_line, versions, Ctx, Level};
use anyhow::{bail, Context, Result};
use serde::Serialize;
use std::collections::{BTreeMap, HashMap};
use std::fs::{self, File};
use std::io::{BufWriter, Cursor, Write};
use std::path::{Path, PathBuf};
use zip::write::SimpleFileOptions;
use zip::{CompressionMethod, ZipArchive, ZipWriter};

#[derive(Clone, Debug, Default)]
pub struct Options {
    /// Only ever true when the user said so for this export.
    pub accept_eula: bool,
    pub replace: bool,
    /// Overrides the folder and name from the settings.
    pub output: Option<PathBuf>,
}

#[derive(Debug, Serialize)]
pub struct Done {
    pub file: PathBuf,
    pub size: u64,
    pub notes: Option<PathBuf>,
    pub mods: usize,
    pub removed: usize,
    pub missing: Vec<String>,
    pub warnings: Vec<String>,
    pub java: u64,
}

enum Content {
    Bytes(Vec<u8>),
    File(PathBuf),
    /// A file inside the source pack.
    Member(String),
}

type Files = BTreeMap<String, Content>;

const STARTER: &[u8] = include_bytes!("../../../starter/starter.jar");

/// Each pack gets its own folder, because hosting panels expect the file to be called server.jar.
pub fn output_path(ctx: &Ctx, plan: &Plan, output: Option<&Path>) -> PathBuf {
    if let Some(path) = output.filter(|p| p.extension().is_some_and(|e| e.eq_ignore_ascii_case("jar"))) {
        return path.into();
    }
    let name = ctx.settings.text("folder_name").trim()
        .replace("{pack}", &plan.name)
        .replace("{version}", &plan.version)
        .replace("{mc}", &plan.minecraft)
        .replace("{loader}", &plan.loader);
    let mut name = safe_name(&name);
    while name.contains("--") {
        name = name.replace("--", "-"); // left behind by an empty {version}
    }
    output.map_or_else(|| ctx.settings.output_dir(), Into::into).join(name).join("server.jar")
}

pub fn run(ctx: &Ctx, plan: &Plan, options: &Options) -> Result<Done> {
    let file = output_path(ctx, plan, options.output.as_deref());
    if file.exists() && !options.replace && ctx.settings.on("ask_replace") {
        bail!("{} already exists.", file.display());
    }
    if plan.minecraft.is_empty() {
        bail!("This pack does not say which Minecraft version it is for. Choose one first.");
    }
    let mut warnings = vec![];
    if !options.accept_eula {
        warnings.push("The Minecraft EULA was not accepted, so the server will stop on its first start. Set eula=true in eula.txt once you have read it.".to_string());
    }
    let server = versions::server(ctx, &plan.minecraft)?;

    // Mods
    let keep: Vec<&Entry> = plan.entries.iter().filter(|e| e.decision == Decision::Keep).collect();
    let mut missing: Vec<(&Entry, String)> =
        plan.entries.iter().filter(|e| e.decision == Decision::Missing).map(|e| (e, e.reason.clone())).collect();
    ctx.stage("Checking the mods");
    let results = parallel(ctx, &keep, "Mods checked:", |entry| match (&entry.local, &entry.member) {
        (Some(path), _) => Ok(Content::File(path.clone())),
        (_, Some(member)) => Ok(Content::Member(member.clone())),
        _ => ctx.http.download(&entry.urls, &entry.hashes, &ctx.cancel).map(Content::File),
    })?;
    let mut mods: Vec<(&Entry, Content)> = vec![];
    for (entry, result) in keep.iter().zip(results) {
        match result {
            Ok(content) => mods.push((entry, content)),
            Err(error) => {
                ctx.log(Level::Error, format!("{}: {error:#}", entry.title));
                missing.push((entry, format!("{error:#}")));
            }
        }
    }
    let mut source = Source::open(&plan.source)?;
    let mut removed: Vec<(String, String)> =
        plan.entries.iter().filter(|e| e.decision == Decision::Remove).map(|e| (e.title.clone(), e.reason.clone())).collect();
    check_mods(ctx, &mut source, &mut mods, &mut removed, &mut warnings)?;

    // Later files replace earlier ones: the pack, then mods, then our own.
    let mut files: Files = plan.files.iter().map(|(path, member)| (path.clone(), Content::Member(member.clone()))).collect();
    let mut setup: Vec<Vec<String>> = vec![
        vec!["name".into(), plan.name.clone()],
        vec!["java".into(), server.java.to_string()],
        vec!["eula".into(), options.accept_eula.to_string()],
    ];
    let count = mods.len();
    for (entry, content) in mods {
        match content {
            Content::File(path) if entry.local.is_none() => {
                files.remove(&entry.path);
                let mut line = vec!["mod".into(), entry.path.clone(), format!("sha512:{}", hash_file(&path, "sha512")?)];
                line.extend(entry.urls.iter().cloned());
                setup.push(line);
            }
            content => drop(files.insert(entry.path.clone(), content)),
        }
    }
    setup.extend(missing.iter().map(|(e, _)| vec!["missing".into(), e.title.clone(), e.page.clone()]));

    let mut loader_text = "none (plain Minecraft)".to_string();
    let install = if plan.loader.is_empty() {
        if count > 0 {
            bail!("This pack has mods but does not say which loader they need. Choose one first.");
        }
        loaders::vanilla(&plan.minecraft, &server)
    } else {
        let loader = loaders::get(&plan.loader)?;
        let version = versions::pick(ctx, loader, &plan.minecraft, &plan.loader_version)?;
        loader_text = format!("{} {}", loader.name, version.version);
        loader.install(ctx, &plan.minecraft, server.java, &version)?
    };
    setup.extend(install.lines);
    if let Some((name, text)) = install.file {
        add_text(&mut files, &name, text);
    }

    let note = if options.accept_eula { "Accepted by the person who exported this pack." } else { "Change this to true if you accept the Minecraft EULA." };
    add_text(&mut files, "eula.txt", format!("# https://aka.ms/MinecraftEULA\n# {note}\neula={}\n", options.accept_eula));
    let existing = match files.get("server.properties") {
        Some(Content::Member(member)) => String::from_utf8_lossy(&source.read(member)?).into_owned(),
        _ => String::new(),
    };
    add_text(&mut files, "server.properties", properties(ctx, &existing));

    ctx.stage("Writing server.jar");
    write_jar(ctx, &setup, &files, &mut source, &file)?;
    let notes = if ctx.settings.on("build_report") {
        let path = file.with_file_name("READ ME.md");
        let text = Notes { plan, loader: &loader_text, java: server.java, removed: &removed, missing: &missing, warnings: &warnings }.text();
        crate::paths::write_atomic(&path, text.as_bytes())?;
        Some(path)
    } else {
        None
    };
    for warning in &warnings {
        ctx.log(Level::Warn, warning.clone());
    }
    ctx.log(Level::Good, format!("Saved {}", file.display()));
    Ok(Done {
        size: file.metadata()?.len(),
        file,
        notes,
        mods: count,
        removed: removed.len(),
        missing: missing.iter().map(|(e, _)| e.title.clone()).collect(),
        warnings,
        java: server.java,
    })
}

fn add_text(files: &mut Files, name: &str, text: String) {
    files.insert(name.into(), Content::Bytes(text.into_bytes()));
}

/// Drop duplicates, and warn about mods whose requirements are not in the pack.
fn check_mods(
    ctx: &Ctx, source: &mut Source, mods: &mut Vec<(&Entry, Content)>, removed: &mut Vec<(String, String)>, warnings: &mut Vec<String>,
) -> Result<()> {
    let mut metas: Vec<Meta> = vec![];
    for (entry, content) in mods.iter() {
        metas.push(match content {
            _ if !entry.path.ends_with(".jar") => Meta::default(),
            Content::File(path) => jar::inspect(File::open(path)?),
            Content::Member(member) => jar::inspect(Cursor::new(source.read(member)?)),
            Content::Bytes(_) => Meta::default(),
        });
    }

    if ctx.settings.on("remove_duplicates") {
        let mut best: HashMap<String, usize> = HashMap::new();
        let mut drop: HashMap<usize, usize> = HashMap::new();
        for (index, meta) in metas.iter().enumerate().filter(|(_, m)| !m.id.is_empty()) {
            let Some(&other) = best.get(&meta.id) else {
                best.insert(meta.id.clone(), index);
                continue;
            };
            // Old Forge mods often say "${version}", so fall back to the file name.
            let version = |i: usize| match metas[i].version.as_str() {
                v if v.is_empty() || v.contains('$') => mods[i].0.file_name().to_string(),
                v => v.to_string(),
            };
            let newer = versions::compare(&version(index), &version(other)).is_gt();
            let (keep, lose) = if newer { (index, other) } else { (other, index) };
            // Someone who chose a mod by hand meant it.
            if mods[lose].0.by_user {
                continue;
            }
            best.insert(meta.id.clone(), keep);
            drop.insert(lose, keep);
        }
        for (lose, keep) in &drop {
            removed.push((mods[*lose].0.file_name().into(), format!("Another copy of the same mod is in the pack: {}", mods[*keep].0.file_name())));
        }
        let mut index = 0;
        mods.retain(|_| { index += 1; !drop.contains_key(&(index - 1)) });
        index = 0;
        metas.retain(|_| { index += 1; !drop.contains_key(&(index - 1)) });
    }

    let simple = |s: &String| s.replace('_', "-").to_lowercase();
    let provided: std::collections::HashSet<String> = metas.iter().flat_map(|m| &m.provides).map(simple).collect();
    for ((entry, _), meta) in mods.iter().zip(&metas) {
        let needs: Vec<&str> = meta.requires.iter().filter(|id| !provided.contains(&simple(id))).map(String::as_str).collect();
        if !needs.is_empty() && !meta.client_only {
            warnings.push(format!("{} may not start: it asks for {}, which is not in the pack.", entry.title, needs.join(", ")));
        }
    }
    Ok(())
}

/// Fill in server.properties around what the pack already sets.
fn properties(ctx: &Ctx, existing: &str) -> String {
    let mut lines: Vec<String> = existing.lines().map(Into::into).collect();
    let mut set = |key: &str, value: &str, replace: bool| {
        let line = format!("{key}={}", one_line(value));
        let found = lines.iter_mut().find(|l| !l.trim_start().starts_with('#') && l.split('=').next().is_some_and(|k| k.trim() == key));
        match found {
            Some(old) if replace => *old = line,
            Some(_) => {}
            None => lines.push(line),
        }
    };
    for (key, value) in &ctx.data.properties {
        set(key, value, false);
    }
    if !ctx.settings.text("motd").trim().is_empty() {
        set("motd", ctx.settings.text("motd"), true);
    }
    lines.join("\n") + "\n"
}

fn write_content(content: &Content, source: &mut Source, out: &mut dyn Write) -> Result<()> {
    match content {
        Content::Bytes(bytes) => out.write_all(bytes)?,
        Content::File(path) => drop(std::io::copy(&mut File::open(path).with_context(|| format!("{} is gone", path.display()))?, out)?),
        Content::Member(member) => drop(source.copy(member, out)?),
    }
    Ok(())
}

fn write_jar(ctx: &Ctx, setup: &[Vec<String>], files: &Files, source: &mut Source, path: &Path) -> Result<()> {
    ctx.check_cancel()?;
    let folder = path.parent().filter(|p| !p.as_os_str().is_empty()).unwrap_or(Path::new("."));
    fs::create_dir_all(folder).with_context(|| format!("Could not create {}", folder.display()))?;
    // Written under a temporary name, so a failed export never replaces a good file.
    let temporary = tempfile::Builder::new().prefix(".packstudio-").suffix(".part").tempfile_in(folder)
        .with_context(|| format!("Could not save to {}", folder.display()))?;
    let mut jar = ZipWriter::new(BufWriter::new(temporary));
    let mut starter = ZipArchive::new(Cursor::new(STARTER))?;
    for index in 0..starter.len() {
        jar.raw_copy_file(starter.by_index(index)?)?;
    }
    let options = SimpleFileOptions::default();
    jar.start_file("setup.txt", options)?;
    for line in setup {
        // Names come from the pack. one_line keeps tabs and line breaks in them from adding steps.
        writeln!(jar, "{}", line.iter().map(|part| one_line(part)).collect::<Vec<_>>().join("\t"))?;
    }
    for (index, (name, content)) in files.iter().enumerate() {
        ctx.check_cancel()?;
        let lower = name.to_lowercase();
        let packed = [".jar", ".zip", ".png", ".ogg"].iter().any(|e| lower.ends_with(e));
        let method = if packed { CompressionMethod::Stored } else { CompressionMethod::Deflated };
        jar.start_file(format!("files/{name}"), options.compression_method(method).large_file(packed))?;
        write_content(content, source, &mut jar)?;
        if index % 25 == 0 || index + 1 == files.len() {
            ctx.progress(index + 1, files.len(), "Files written:");
        }
    }
    let temporary = jar.finish()?.into_inner().map_err(|e| e.into_error())?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(temporary.path(), fs::Permissions::from_mode(0o644))?;
    }
    temporary.persist(path).map_err(|e| e.error).with_context(|| format!("Could not save {}", path.display()))?;
    Ok(())
}

/// The notes saved next to server.jar.
struct Notes<'a> {
    plan: &'a Plan,
    loader: &'a str,
    java: u64,
    removed: &'a [(String, String)],
    missing: &'a [(&'a Entry, String)],
    warnings: &'a [String],
}

impl Notes<'_> {
    fn text(&self) -> String {
        // Titles come from mods, so keep them from turning into Markdown.
        let plain = |s: &str| one_line(s).replace(['[', ']', '<', '>', '`', '|', '*'], "");
        let mut text = format!(
            "# {}\n\n- Minecraft: {}\n- Loader: {}\n- Java: {}\n\n## Start the server\n\n\
             1. Put `server.jar` in an empty server folder.\n\
             2. Start it. On a hosting panel, press start. On a computer, run `java -jar server.jar` in that folder.\n\n\
             The first start downloads the mods, the loader and Minecraft, and takes a few minutes. If the server has the\n\
             wrong Java, it also gets its own copy of Java {}.\n\n\
             The server stops on its first start if `eula.txt` does not say `eula=true`.\n\n\
             To update the pack later, replace `server.jar` with a new one. Worlds and changed settings are kept.\n",
            plain(&self.plan.name), plain(&self.plan.minecraft), self.loader, self.java, self.java
        );
        if !self.missing.is_empty() {
            text += "\n## Mods you still need to add\n\nDownload these and put them in the `mods` folder on the server.\n\n";
            for (entry, reason) in self.missing {
                text += &format!("- {}: {}\n", plain(&entry.title), plain(reason));
                if entry.page.starts_with("https://") {
                    text += &format!("  <{}>\n", one_line(&entry.page).replace(['<', '>', ' '], ""));
                }
            }
        }
        if !self.warnings.is_empty() {
            text += "\n## Worth checking\n\n";
            self.warnings.iter().for_each(|w| text += &format!("- {}\n", plain(w)));
        }
        if !self.removed.is_empty() {
            text += "\n## Left out\n\n";
            self.removed.iter().for_each(|(name, reason)| text += &format!("- {}: {}\n", plain(name), plain(reason)));
        }
        text += "\n## Kept\n\n";
        for entry in self.plan.entries.iter().filter(|e| e.decision == Decision::Keep && !self.removed.iter().any(|(n, _)| n == e.file_name())) {
            text += &format!("- {}: {}\n", plain(&entry.title), plain(&entry.reason));
        }
        text + &format!("\nMade with [Pack Creator Studio](https://github.com/{}).\n", crate::REPO)
    }
}
