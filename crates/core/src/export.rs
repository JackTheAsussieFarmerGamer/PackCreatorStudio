//! Download everything, install the loader and write the zip.

use crate::jar::{self, Meta};
use crate::loaders::{self, Setup};
use crate::pack::Source;
use crate::paths::safe_name;
use crate::plan::{parallel, Decision, Entry, Plan};
use crate::{one_line, versions, Ctx, Level};
use anyhow::{bail, Context, Result};
use serde::Serialize;
use std::collections::{BTreeMap, HashMap};
use std::fs::{self, File};
use std::io::{BufWriter, Write};
use std::path::{Path, PathBuf};
use zip::write::SimpleFileOptions;
use zip::{CompressionMethod, ZipWriter};

#[derive(Clone, Debug, Default)]
pub struct Options {
    /// Only ever true when the user said so for this export.
    pub accept_eula: bool,
    pub replace: bool,
    pub allow_java: bool,
    /// Overrides the folder and name from the settings.
    pub output: Option<PathBuf>,
}

#[derive(Debug, Serialize)]
pub struct Done {
    pub zip: PathBuf,
    pub size: u64,
    pub report: Option<PathBuf>,
    pub folder: Option<PathBuf>,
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

pub fn output_path(ctx: &Ctx, plan: &Plan, output: Option<&Path>) -> PathBuf {
    if let Some(path) = output.filter(|p| p.extension().is_some_and(|e| e.eq_ignore_ascii_case("zip"))) {
        return path.into();
    }
    let template = ctx.settings.text("zip_name").trim().trim_end_matches(".zip");
    let name = template
        .replace("{pack}", &plan.name)
        .replace("{version}", &plan.version)
        .replace("{mc}", &plan.minecraft)
        .replace("{loader}", &plan.loader);
    let mut name = safe_name(&name);
    while name.contains("--") {
        name = name.replace("--", "-"); // left behind by an empty {version}
    }
    output.map_or_else(|| ctx.settings.output_dir(), Into::into).join(name + ".zip")
}

pub fn run(ctx: &Ctx, plan: &Plan, options: &Options) -> Result<Done> {
    let zip = output_path(ctx, plan, options.output.as_deref());
    if zip.exists() && !options.replace && ctx.settings.on("ask_replace") {
        bail!("{} already exists.", zip.display());
    }
    if plan.minecraft.is_empty() {
        bail!("This pack does not say which Minecraft version it is for. Choose one first.");
    }
    let mut warnings = vec![];
    if !options.accept_eula {
        warnings.push("The Minecraft EULA was not accepted, so the server will stop on its first start. Set eula=true in eula.txt once you have read it.".to_string());
    }
    let java = versions::server(ctx, &plan.minecraft)?.java;

    // Mods
    let keep: Vec<&Entry> = plan.entries.iter().filter(|e| e.decision == Decision::Keep).collect();
    let mut missing: Vec<(&Entry, String)> =
        plan.entries.iter().filter(|e| e.decision == Decision::Missing).map(|e| (e, e.reason.clone())).collect();
    ctx.stage("Getting mods");
    let results = parallel(ctx, &keep, "Getting mods", |entry| match (&entry.local, &entry.member) {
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

    // Later files replace earlier ones: the pack, then mods, the loader, and our own files.
    let mut files: Files = plan.files.iter().map(|(path, member)| (path.clone(), Content::Member(member.clone()))).collect();
    let count = mods.len();
    for (entry, content) in mods {
        files.insert(entry.path.clone(), content);
    }

    let first_boot = ctx.settings.text("install_mode") == "first_boot";
    let mut loader_text = "none (plain Minecraft)".to_string();
    let mut automatic = true;
    let installed = if plan.loader.is_empty() {
        if count > 0 {
            bail!("This pack has mods but does not say which loader they need. Choose one first.");
        }
        loaders::vanilla(ctx, &plan.minecraft)?
    } else {
        let loader = loaders::get(&plan.loader)?;
        let version = versions::pick(ctx, loader, &plan.minecraft, &plan.loader_version)?;
        loader_text = format!("{} {}", loader.name, version.version);
        if first_boot {
            automatic = loader.first_boot_is_automatic(&plan.minecraft);
            loaders::first_boot(ctx, loader, &plan.minecraft, &version)?
        } else {
            loaders::install(ctx, loader, &plan.minecraft, &version, options.allow_java)?
        }
    };
    if !automatic {
        warnings.push(format!("{loader_text} can only install itself through start.sh or start.bat. If your host runs server.jar directly, export again with the loader installed now."));
    }
    add_folder(&mut files, installed.folder.path(), "")?;
    ctx.check_cancel()?;

    // Our own files
    let memory = ctx.settings.number("memory_mb");
    let title = format!("{} - {loader_text}, Minecraft {}", one_line(&plan.name), one_line(&plan.minecraft));
    let eula = if options.accept_eula { "# Accepted by the person who exported this pack.\n" } else { "# Change this to true if you accept the Minecraft EULA.\n" };
    let accepted = options.accept_eula;
    add_text(&mut files, "eula.txt", format!("# https://aka.ms/MinecraftEULA\n{eula}eula={accepted}\n"));
    if ctx.settings.on("start_sh") {
        add_text(&mut files, "start.sh", start_sh(&title, memory, java, installed.setup.as_ref()));
    }
    if ctx.settings.on("start_bat") {
        add_text(&mut files, "start.bat", start_bat(&title, memory, java, installed.setup.as_ref()));
    }
    let existing = match files.get("server.properties") {
        Some(Content::Member(member)) => String::from_utf8_lossy(&source.read(member)?).into_owned(),
        _ => String::new(),
    };
    if let Some(text) = properties(ctx, &existing) {
        add_text(&mut files, "server.properties", text);
    }
    let summary = Summary { plan, title: &title, loader: &loader_text, java, memory, automatic, removed: &removed, missing: &missing, warnings: &warnings };
    if ctx.settings.on("server_readme") {
        add_text(&mut files, "SERVER_README.md", summary.server_readme());
    }

    ctx.stage("Writing the zip");
    write_zip(ctx, &files, &mut source, &zip)?;
    let folder = if ctx.settings.on("keep_folder") { Some(write_folder(&files, &mut source, &zip.with_extension(""))?) } else { None };
    let report = if ctx.settings.on("build_report") {
        let path = zip.with_extension("report.md");
        crate::paths::write_atomic(&path, summary.report(&zip).as_bytes())?;
        Some(path)
    } else {
        None
    };
    for warning in &warnings {
        ctx.log(Level::Warn, warning.clone());
    }
    ctx.log(Level::Good, format!("Saved {}", zip.display()));
    Ok(Done {
        size: zip.metadata()?.len(),
        zip,
        report,
        folder,
        mods: count,
        removed: removed.len(),
        missing: missing.iter().map(|(e, _)| e.title.clone()).collect(),
        warnings,
        java,
    })
}

fn add_text(files: &mut Files, name: &str, text: String) {
    files.insert(name.into(), Content::Bytes(text.into_bytes()));
}

fn add_folder(files: &mut Files, folder: &Path, prefix: &str) -> Result<()> {
    for entry in fs::read_dir(folder)? {
        let entry = entry?;
        let name = format!("{prefix}{}", entry.file_name().to_string_lossy());
        if entry.file_type()?.is_dir() {
            add_folder(files, &entry.path(), &format!("{name}/"))?;
        } else {
            files.insert(name, Content::File(entry.path()));
        }
    }
    Ok(())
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
            Content::Member(member) => jar::inspect(std::io::Cursor::new(source.read(member)?)),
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
            warnings.push(format!("{} may not start: it asks for {}, which is not in the server pack.", entry.title, needs.join(", ")));
        }
    }
    Ok(())
}

/// Fill in server.properties. None when there is nothing to add to the pack's own.
fn properties(ctx: &Ctx, existing: &str) -> Option<String> {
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
    for (key, value) in ctx.data.presets.get(ctx.settings.text("preset")).iter().flat_map(|p| &p.values) {
        set(key, value, false);
    }
    // Typed in by the user, so these win over the pack.
    if !ctx.settings.text("motd").trim().is_empty() {
        set("motd", ctx.settings.text("motd"), true);
    }
    for (setting, key) in [("max_players", "max-players"), ("view_distance", "view-distance")] {
        if ctx.settings.number(setting) > 0 {
            set(key, &ctx.settings.number(setting).to_string(), true);
        }
    }
    (!lines.is_empty()).then(|| lines.join("\n") + "\n")
}

fn start_sh(title: &str, memory: i64, java: u64, setup: Option<&Setup>) -> String {
    let install = setup.map_or(String::new(), |s| {
        let args: Vec<String> = s.args.iter().map(|a| format!("'{}'", a.replace('\'', ""))).collect();
        let finish = match &s.launcher {
            Some(jar) => format!("    mv server.jar minecraft_server.jar && mv '{jar}' server.jar || exit 1\n"),
            None => "    for jar in *forge*.jar; do\n        [ -f \"$jar\" ] && mv \"$jar\" server.jar && break\n    done\n".into(),
        };
        format!(
            "# First start: install the loader.\nif [ -f '{0}' ]; then\n    \"$JAVA\" -jar '{0}' {1} || exit 1\n    rm -f '{0}'\n{finish}fi\n\n",
            s.installer, args.join(" ")
        )
    });
    format!(
        "#!/usr/bin/env bash\n# {title}\n\n# How much memory the server gets, in MB.\nMEMORY={memory}\n\n\
         # Needs Java {java}. Put the full path here if the server uses the wrong one.\nJAVA=java\n\n\
         cd \"$(dirname \"$0\")\" || exit 1\n\n{install}\
         exec \"$JAVA\" -Xms1024M -Xmx\"${{MEMORY}}\"M -jar server.jar nogui\n"
    )
}

fn start_bat(title: &str, memory: i64, java: u64, setup: Option<&Setup>) -> String {
    // These characters mean something to cmd even after REM.
    let title: String = title.chars().filter(|c| !"&|<>^%!\"".contains(*c)).collect();
    let install = setup.map_or(String::new(), |s| {
        let finish = match &s.launcher {
            Some(jar) => format!("ren server.jar minecraft_server.jar\nren \"{jar}\" server.jar\n"),
            None => "for %%f in (*forge*.jar) do if not exist server.jar ren \"%%f\" server.jar\n".into(),
        };
        format!(
            "REM First start: install the loader.\nif not exist \"{0}\" goto start\n\"%JAVA%\" -jar \"{0}\" {1}\n\
             if errorlevel 1 goto end\ndel \"{0}\"\n{finish}\n:start\n",
            s.installer, s.args.join(" ")
        )
    });
    format!(
        "@echo off\nREM {title}\n\nREM How much memory the server gets, in MB.\nset MEMORY={memory}\n\n\
         REM Needs Java {java}. Put the full path here if the server uses the wrong one.\nset JAVA=java\n\n\
         cd /d \"%~dp0\"\n\n{install}\
         \"%JAVA%\" -Xms1024M -Xmx%MEMORY%M -jar server.jar nogui\n\n:end\npause\n"
    )
    .replace('\n', "\r\n")
}

fn write_content(content: &Content, source: &mut Source, out: &mut dyn Write) -> Result<()> {
    match content {
        Content::Bytes(bytes) => out.write_all(bytes)?,
        Content::File(path) => drop(std::io::copy(&mut File::open(path).with_context(|| format!("{} is gone", path.display()))?, out)?),
        Content::Member(member) => drop(source.copy(member, out)?),
    }
    Ok(())
}

fn write_zip(ctx: &Ctx, files: &Files, source: &mut Source, path: &Path) -> Result<()> {
    let folder = path.parent().filter(|p| !p.as_os_str().is_empty()).unwrap_or(Path::new("."));
    fs::create_dir_all(folder).with_context(|| format!("Could not create {}", folder.display()))?;
    // Written under a temporary name, so a failed export never replaces a good zip.
    let temporary = tempfile::Builder::new().prefix(".packstudio-").suffix(".part").tempfile_in(folder)
        .with_context(|| format!("Could not save to {}", folder.display()))?;
    let mut zip = ZipWriter::new(BufWriter::new(temporary));
    for (index, (name, content)) in files.iter().enumerate() {
        ctx.check_cancel()?;
        let lower = name.to_lowercase();
        // Jars are already compressed.
        let method = if [".jar", ".zip", ".png", ".ogg"].iter().any(|e| lower.ends_with(e)) { CompressionMethod::Stored } else { CompressionMethod::Deflated };
        let mode = if lower.ends_with(".sh") { 0o755 } else { 0o644 };
        let big = matches!(content, Content::File(p) if p.metadata().is_ok_and(|m| m.len() > 3 << 30));
        zip.start_file(name.as_str(), SimpleFileOptions::default().compression_method(method).unix_permissions(mode).large_file(big))?;
        write_content(content, source, &mut zip)?;
        if index % 25 == 0 || index + 1 == files.len() {
            ctx.progress(index + 1, files.len(), "Writing the zip");
        }
    }
    let temporary = zip.finish()?.into_inner().map_err(|e| e.into_error())?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(temporary.path(), fs::Permissions::from_mode(0o644))?;
    }
    temporary.persist(path).map_err(|e| e.error).with_context(|| format!("Could not save {}", path.display()))?;
    Ok(())
}

/// Save an unzipped copy. Always a new folder, so nothing is ever deleted to make room.
fn write_folder(files: &Files, source: &mut Source, wanted: &Path) -> Result<PathBuf> {
    let name = wanted.file_name().unwrap_or_default().to_string_lossy().into_owned();
    let folder = (1..).map(|n| if n == 1 { wanted.to_path_buf() } else { wanted.with_file_name(format!("{name}-{n}")) }).find(|p| !p.exists()).unwrap();
    for (name, content) in files {
        let path = folder.join(name);
        fs::create_dir_all(path.parent().unwrap())?;
        write_content(content, source, &mut File::create(&path)?)?;
        #[cfg(unix)]
        if name.ends_with(".sh") {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&path, fs::Permissions::from_mode(0o755))?;
        }
    }
    Ok(folder)
}

struct Summary<'a> {
    plan: &'a Plan,
    title: &'a str,
    loader: &'a str,
    java: u64,
    memory: i64,
    automatic: bool,
    removed: &'a [(String, String)],
    missing: &'a [(&'a Entry, String)],
    warnings: &'a [String],
}

impl Summary<'_> {
    fn lists(&self) -> String {
        // Titles come from mods, so keep them from turning into Markdown.
        let plain = |s: &str| one_line(s).replace(['[', ']', '<', '>', '`', '|', '*'], "");
        let mut text = String::new();
        if !self.missing.is_empty() {
            text += "\n## Mods you still need to add\n\nDownload these and put them in the `mods` folder.\n\n";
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
        text
    }

    fn server_readme(&self) -> String {
        let panel = if self.automatic {
            format!("Choose a generic Java egg with **Java {}**, then set:\n\n\
                 - Server jar file: `server.jar`\n\
                 - Start command, if it asks: `java -Xms128M -Xmx{{{{SERVER_MEMORY}}}}M -jar server.jar nogui`\n", self.java)
        } else {
            "This zip has to be started once with `start.sh` or `start.bat`. For a panel, export it again with the loader installed inside the zip.\n".into()
        };
        format!(
            "# {}\n\n- Minecraft: {}\n- Loader: {}\n- Java: {}\n\n## Start the server\n\n\
             1. Upload everything in this zip to an empty server folder and unpack it there.\n\
             2. Run `start.sh` on Linux or macOS, or `start.bat` on Windows.\n\n\
             The server stops on its first start if `eula.txt` does not say `eula=true`.\n\n\
             To change the memory, edit `MEMORY` at the top of the start script. It is set to {} MB.\n\n\
             ## Pterodactyl and Pelican\n\n{panel}{}\n\
             Made with [Pack Creator Studio](https://github.com/{}).\n",
            one_line(&self.plan.name), one_line(&self.plan.minecraft), self.loader, self.java, self.memory, self.lists(), crate::REPO
        )
    }

    fn report(&self, zip: &Path) -> String {
        let mut text = format!("# {}\n\n- From: `{}`\n- Saved as: `{}`\n{}", self.title, self.plan.source.display(), zip.display(), self.lists());
        text += "\n## In the server pack\n\n";
        for entry in self.plan.entries.iter().filter(|e| e.decision == Decision::Keep) {
            text += &format!("- {} (`{}`): {}\n", one_line(&entry.title), entry.file_name(), entry.reason);
        }
        text
    }
}
