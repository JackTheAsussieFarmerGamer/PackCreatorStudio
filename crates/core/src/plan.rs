//! Decide what happens to every mod, and say why. The user can change any of it.

use crate::http::{hash_file, Hashes};
use crate::jar::{self, Meta};
use crate::pack::{Kind, Pack, Source};
use crate::{curseforge, loaders, modrinth, Ctx, Level};
use anyhow::{bail, Result};
use serde::Serialize;
use std::collections::HashMap;
use std::io::{Cursor, Seek, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Mutex;

#[derive(Clone, Copy, Debug, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Decision {
    Keep,
    Remove,
    /// Wanted, but the app cannot download it.
    Missing,
}

/// A possible replacement on Modrinth. The user has to confirm it is the right mod.
#[derive(Clone, Debug, Serialize)]
pub struct Suggestion {
    pub title: String,
    pub file_name: String,
    pub page: String,
    #[serde(skip)]
    found: modrinth::Match,
}

#[derive(Clone, Debug, Serialize)]
pub struct Entry {
    pub id: String,
    pub title: String,
    /// Where the file goes on the server.
    pub path: String,
    pub decision: Decision,
    pub reason: String,
    /// True when this looks client-only, whatever was decided.
    pub client_only: bool,
    pub by_user: bool,
    pub page: String,
    pub size: u64,
    pub suggestion: Option<Suggestion>,
    #[serde(skip)]
    pub urls: Vec<String>,
    #[serde(skip)]
    pub hashes: Hashes,
    /// Set when the file is inside the pack.
    #[serde(skip)]
    pub member: Option<String>,
    /// Set when the user supplied the file.
    #[serde(skip)]
    pub local: Option<PathBuf>,
    /// Other names for this mod, for matching against the community list.
    #[serde(skip)]
    ids: Vec<String>,
    #[serde(skip)]
    optional: bool,
    #[serde(skip)]
    accepted: bool,
}

#[derive(Debug, Serialize)]
pub struct Plan {
    pub name: String,
    pub version: String,
    pub kind: Kind,
    pub minecraft: String,
    pub loader: String,
    pub loader_version: String,
    /// What the pack itself states, so the app can lock those fields.
    pub stated_minecraft: bool,
    pub stated_loader: bool,
    pub entries: Vec<Entry>,
    pub notes: Vec<String>,
    /// Everything else from the pack: output path -> file in the source.
    #[serde(skip)]
    pub files: Vec<(String, String)>,
    #[serde(skip)]
    pub source: PathBuf,
}

impl Entry {
    fn new(id: String, path: String) -> Self {
        let file = path.rsplit('/').next().unwrap_or(&path).to_string();
        Entry {
            id, title: file, path, decision: Decision::Keep, reason: String::new(), client_only: false, by_user: false,
            page: String::new(), size: 0, suggestion: None, urls: vec![], hashes: Hashes::default(), member: None,
            local: None, ids: vec![], optional: false, accepted: false,
        }
    }

    pub fn file_name(&self) -> &str {
        self.path.rsplit('/').next().unwrap_or(&self.path)
    }

    fn is_mod(&self) -> bool {
        is_mod(&self.path)
    }

    fn available(&self) -> bool {
        self.member.is_some() || self.local.is_some() || !self.urls.is_empty()
    }

    fn mark_client(&mut self, reason: &str) {
        if !self.client_only {
            self.client_only = true;
            self.reason = reason.into();
        }
    }
}

fn is_mod(path: &str) -> bool {
    path.starts_with("mods/") && path.to_lowercase().ends_with(".jar")
}

/// Run `work` on every item, several at a time. Stops early when cancelled.
pub fn parallel<T: Sync, R: Send>(ctx: &Ctx, items: &[T], text: &str, work: impl Fn(&T) -> R + Sync) -> Result<Vec<R>> {
    let (next, done) = (AtomicUsize::new(0), AtomicUsize::new(0));
    let results: Mutex<Vec<Option<R>>> = Mutex::new(items.iter().map(|_| None).collect());
    std::thread::scope(|scope| {
        for _ in 0..(ctx.settings.number("download_workers") as usize).min(items.len()) {
            scope.spawn(|| {
                while let Some((index, item)) = Some(next.fetch_add(1, Ordering::Relaxed)).and_then(|i| Some((i, items.get(i)?))) {
                    if ctx.check_cancel().is_err() {
                        return;
                    }
                    let result = work(item);
                    results.lock().unwrap()[index] = Some(result);
                    ctx.progress(done.fetch_add(1, Ordering::Relaxed) + 1, items.len(), text);
                }
            });
        }
    });
    ctx.check_cancel()?;
    Ok(results.into_inner().unwrap().into_iter().flatten().collect())
}

pub fn make(ctx: &Ctx, pack: &Pack) -> Result<Plan> {
    let list = &ctx.data.client_only;
    let has = |names: &[String], name: &str| names.iter().any(|n| n.eq_ignore_ascii_case(name));
    let mut notes = vec![];
    let mut entries = vec![];
    let mut files = vec![];
    let mut removed_files = 0;

    // Files inside the pack. Mods get their own entry; the rest are sorted by folder.
    for (path, member) in &pack.files {
        if member.is_override && !ctx.settings.on("apply_overrides") {
            continue;
        }
        let (top, nested) = path.split_once('/').map_or((path.as_str(), false), |(top, _)| (top, true));
        if path.split('/').any(|part| has(&list.junk, part)) {
            continue;
        }
        if is_mod(path) {
            let mut entry = Entry::new(path.clone(), path.clone());
            entry.member = Some(member.source.clone());
            entries.push(entry);
        } else if ctx.settings.on("client_files") && (if nested { has(&list.folders, top) } else { has(&list.files, top) }) {
            removed_files += 1;
        } else {
            files.push((path.clone(), member.source.clone()));
        }
    }
    if removed_files > 0 {
        let files = if removed_files == 1 { "file" } else { "files" };
        notes.push(format!("Left out {removed_files} client-only {files}, such as resource packs or player options."));
    }
    // Bundled mods that are also linked would otherwise be listed twice.
    let linked: Vec<&str> = pack.linked.iter().map(|l| l.path.as_str()).collect();
    entries.retain(|e| !linked.contains(&e.path.as_str()));

    for file in &pack.linked {
        let mut entry = Entry::new(file.path.clone(), file.path.clone());
        entry.urls = file.urls.iter().filter(|u| ctx.http.allowed(u)).cloned().collect();
        entry.hashes = file.hashes.clone();
        entry.size = file.size;
        entry.optional = file.server == "optional";
        entry.page = file.urls.first().cloned().unwrap_or_default();
        if file.server == "unsupported" {
            entry.mark_client("The pack says servers do not need it");
        }
        entries.push(entry);
    }
    if !pack.curse.is_empty() {
        add_curseforge(ctx, pack, &mut entries, &mut notes)?;
    }

    ctx.stage("Checking which mods a server needs");
    let metas = inspect_bundled(pack, &mut entries)?;
    ask_modrinth(ctx, &mut entries, &mut notes);
    for entry in entries.iter_mut().filter(|e| e.is_mod() && !e.client_only) {
        if let Some(name) = on_list(ctx, entry) {
            entry.mark_client(&format!("{name} is on the community client-only list"));
        }
    }
    inspect_unknown(ctx, &mut entries)?;

    for entry in &mut entries {
        let folder = entry.path.split('/').next().unwrap_or("");
        if !entry.is_mod() && ctx.settings.on("client_files") && has(&list.folders, folder) {
            entry.client_only = true;
            entry.reason = "Servers do not use this kind of file".into();
        }
        decide(ctx, entry);
    }
    entries.sort_by_key(|e| e.title.to_lowercase());

    let mut plan = Plan {
        name: pack.name.clone(),
        version: pack.version.clone(),
        kind: pack.kind,
        minecraft: pack.minecraft.clone(),
        loader: pack.loader.clone(),
        loader_version: pack.loader_version.clone(),
        stated_minecraft: !pack.minecraft.is_empty(),
        stated_loader: !pack.loader.is_empty(),
        entries,
        notes,
        files,
        source: pack.path.clone(),
    };
    if plan.minecraft.is_empty() {
        plan.minecraft = ctx.settings.text("fallback_version").into();
    }
    if plan.loader.is_empty() {
        plan.loader = guess_loader(&metas).unwrap_or_else(|| ctx.settings.text("fallback_loader").into());
    }
    if pack.files.keys().any(|p| p.starts_with("plugins/")) {
        plan.notes.push("This pack has plugins. Paper and Purpur are not installed by this app, so add those yourself.".into());
    }
    Ok(plan)
}

/// Turn what is known about a mod into a decision.
fn decide(ctx: &Ctx, entry: &mut Entry) {
    let mode = ctx.settings.text("client_mods");
    let remove = entry.client_only && (mode == "remove" || !entry.is_mod());
    entry.decision = if remove {
        Decision::Remove
    } else if entry.optional && !ctx.settings.on("include_optional") {
        entry.reason = "Optional, and optional mods are turned off".into();
        Decision::Remove
    } else if !entry.available() {
        if entry.reason.is_empty() {
            entry.reason = "The pack gives no address this app can download from".into();
        }
        Decision::Missing
    } else if entry.member.is_none() && !ctx.settings.on("download_mods") {
        entry.reason = "Downloading mods is turned off".into();
        Decision::Missing
    } else {
        if !entry.client_only && entry.reason.is_empty() {
            entry.reason = if entry.optional { "Optional on servers" } else { "Nothing says it is client-only" }.into();
        }
        Decision::Keep
    };
}

fn add_curseforge(ctx: &Ctx, pack: &Pack, entries: &mut Vec<Entry>, notes: &mut Vec<String>) -> Result<()> {
    if let Some(key) = ctx.settings.curseforge_key() {
        ctx.stage("Finding mods on CurseForge");
        let found = curseforge::resolve(&ctx.http, &key, &pack.curse)?;
        for r in &pack.curse {
            let id = format!("curseforge:{}:{}", r.project, r.file);
            let Some(file) = found.get(&r.file).filter(|f| !f.file_name.is_empty()) else {
                let mut entry = Entry::new(id, "mods/".into());
                entry.title = format!("CurseForge project {}", r.project);
                entry.page = curseforge::file_page(r.project, r.file);
                entry.reason = "CurseForge no longer lists this file".into();
                entries.push(entry);
                continue;
            };
            let name = crate::paths::safe_member(&file.file_name).unwrap_or_default().replace('/', "_");
            let mut entry = Entry::new(id, format!("{}/{name}", file.folder));
            entry.title = crate::one_line(&file.title);
            entry.page = file.page.clone();
            entry.hashes = file.hashes.clone();
            entry.size = file.size;
            entry.optional = !r.required;
            entry.ids = vec![file.slug.clone()];
            match &file.url {
                Some(url) => entry.urls.push(url.clone()),
                None => entry.reason = "Its author only allows downloads from the CurseForge website".into(),
            }
            entries.push(entry);
        }
        return Ok(());
    }

    notes.push("CurseForge packs only list mod numbers. Add a free CurseForge API key in the settings to download them, or confirm the Modrinth matches and add the rest by hand.".into());
    if pack.modlist.len() != pack.curse.len() {
        for r in &pack.curse {
            let mut entry = Entry::new(format!("curseforge:{}:{}", r.project, r.file), "mods/".into());
            entry.title = format!("CurseForge project {}", r.project);
            entry.page = curseforge::file_page(r.project, r.file);
            entry.reason = "Needs a CurseForge API key, or a download by hand".into();
            entry.optional = !r.required;
            entries.push(entry);
        }
        return Ok(());
    }

    // The pack names its mods, so look for the same ones on Modrinth.
    ctx.stage("Looking for these mods on Modrinth");
    let found = parallel(ctx, &pack.modlist, "Searching Modrinth", |(name, url)| {
        let slug = url.trim_end_matches('/').rsplit('/').next().unwrap_or("").to_string();
        let mut entry = Entry::new(format!("curseforge:{slug}"), "mods/".into());
        entry.title = name.clone();
        entry.page = url.clone();
        entry.reason = "Needs a CurseForge API key, or a download by hand".into();
        entry.ids = vec![slug.clone()];
        if let Ok(found) = modrinth::newest(&ctx.http, &slug, &pack.minecraft, &pack.loader) {
            entry.reason = "Modrinth has a mod with the same name. Check it is the right one".into();
            if found.project.client_only {
                entry.mark_client("Modrinth lists it as client-only");
            }
            entry.suggestion = Some(Suggestion {
                title: found.project.title.clone(),
                file_name: found.file_name.clone(),
                page: format!("https://modrinth.com/mod/{}", found.project.slug),
                found,
            });
        }
        entry
    })?;
    entries.extend(found);
    Ok(())
}

/// Read the mods that are inside the pack itself.
fn inspect_bundled(pack: &Pack, entries: &mut [Entry]) -> Result<Vec<Meta>> {
    let mut source = Source::open(&pack.path)?;
    let mut metas = vec![];
    for entry in entries.iter_mut() {
        let Some(member) = entry.member.clone() else { continue };
        let mut file = tempfile::NamedTempFile::new()?;
        entry.size = source.copy(&member, &mut file)?;
        file.flush()?;
        entry.hashes.sha1 = hash_file(file.path(), "sha1")?;
        file.rewind()?;
        let meta = jar::inspect(file.reopen()?);
        describe(entry, &meta);
        metas.push(meta);
    }
    Ok(metas)
}

fn describe(entry: &mut Entry, meta: &Meta) {
    if !meta.name.is_empty() {
        entry.title = crate::one_line(&meta.name);
    }
    if !meta.id.is_empty() {
        entry.ids.push(meta.id.clone());
    }
    if meta.client_only {
        entry.mark_client("The mod itself says it is client-only");
    }
}

fn ask_modrinth(ctx: &Ctx, entries: &mut [Entry], notes: &mut Vec<String>) {
    let hashes: Vec<String> = entries.iter().filter(|e| e.is_mod()).map(|e| e.hashes.sha1.clone()).filter(|h| !h.is_empty()).collect();
    if hashes.is_empty() {
        return;
    }
    let found: HashMap<String, modrinth::Match> = match modrinth::by_hash(&ctx.http, &hashes) {
        Ok(found) => found,
        Err(error) => {
            ctx.log(Level::Warn, format!("Could not ask Modrinth about these mods: {error}"));
            notes.push("Modrinth could not be reached, so some client-only mods may have been missed.".into());
            return;
        }
    };
    for entry in entries {
        let Some(m) = found.get(&entry.hashes.sha1) else { continue };
        entry.title = crate::one_line(&m.project.title);
        entry.page = format!("https://modrinth.com/mod/{}", m.project.slug);
        entry.ids.push(m.project.slug.clone());
        if m.project.client_only {
            entry.mark_client("Modrinth lists it as client-only");
        }
        // A mod blocked on CurseForge can still be offered by its author on Modrinth.
        if entry.urls.is_empty() && entry.member.is_none() {
            entry.urls = m.urls.clone();
            entry.reason.clear();
        }
    }
}

/// Is this mod on the community list? Returns the name it is listed under.
fn on_list<'a>(ctx: &'a Ctx, entry: &Entry) -> Option<&'a str> {
    let simple = |s: &str| s.to_lowercase().replace(['_', ' ', '+'], "-");
    let file = simple(entry.file_name());
    ctx.data.client_only.mods.iter().find(|known| {
        known.ids.iter().any(|id| {
            let id = simple(id);
            // "iris-1.8.jar" and "iris-fabric-1.8.jar" match "iris"; "irisflw.jar" must not.
            // With other words after the id it could be an add-on that servers need.
            let rest = file.strip_prefix(&id).map(|r| {
                ["-fabric", "-forge", "-neoforge", "-quilt", "-mc"].iter().find_map(|l| r.strip_prefix(l)).unwrap_or(r)
            });
            let starts = rest.is_some_and(|r| r.trim_start_matches(['-', 'v', '.']).starts_with(|c: char| c.is_ascii_digit()));
            entry.ids.iter().any(|other| simple(other) == id) || starts
        })
    }).map(|known| known.name.as_str())
}

/// Nobody could tell us about these, so download them and look inside.
fn inspect_unknown(ctx: &Ctx, entries: &mut [Entry]) -> Result<()> {
    if !ctx.settings.on("download_mods") {
        return Ok(());
    }
    let wanted = |e: &Entry| e.is_mod() && !e.client_only && e.member.is_none() && !e.urls.is_empty() && !e.page.starts_with("https://modrinth.com/mod/");
    let unknown: Vec<(usize, Entry)> = entries.iter().enumerate().filter(|(_, e)| wanted(e)).map(|(i, e)| (i, e.clone())).collect();
    let found = parallel(ctx, &unknown, "Looking inside mods", |(index, entry)| {
        let file = ctx.http.download(&entry.urls, &entry.hashes, &ctx.cancel).ok()?;
        Some((*index, jar::inspect(std::fs::File::open(file).ok()?)))
    })?;
    for (index, meta) in found.into_iter().flatten() {
        describe(&mut entries[index], &meta);
    }
    Ok(())
}

fn guess_loader(metas: &[Meta]) -> Option<String> {
    let count = |id: &str| metas.iter().filter(|m| m.loader == id).count();
    loaders::all().iter().map(|l| (count(&l.id), l.id.clone())).filter(|(n, _)| *n > 0).max_by_key(|(n, _)| *n).map(|(_, id)| id)
}

impl Plan {
    fn entry(&mut self, id: &str) -> Result<&mut Entry> {
        match self.entries.iter_mut().find(|e| e.id == id) {
            Some(entry) => Ok(entry),
            None => bail!("That mod is not in this pack."),
        }
    }

    /// The user's choice always wins.
    pub fn choose(&mut self, id: &str, keep: bool) -> Result<()> {
        let entry = self.entry(id)?;
        entry.by_user = true;
        entry.reason = if keep { "You chose to keep it" } else { "You chose to remove it" }.into();
        entry.decision = match (keep, entry.available()) {
            (false, _) => Decision::Remove,
            (true, true) => Decision::Keep,
            (true, false) => Decision::Missing,
        };
        Ok(())
    }

    /// Carry the user's choices over from an older plan, after a setting changed.
    pub fn keep_choices(&mut self, old: &Plan) {
        for entry in old.entries.iter().filter(|e| e.by_user) {
            let _ = match &entry.local {
                Some(file) => self.add_file(file).map(drop),
                None if entry.accepted => self.accept(&entry.id),
                None => Ok(()),
            };
            let _ = self.choose(&entry.id, entry.decision != Decision::Remove);
        }
        if !old.stated_minecraft {
            self.minecraft = old.minecraft.clone();
        }
        if old.loader != self.loader || !old.stated_loader {
            self.loader = old.loader.clone();
            self.loader_version = old.loader_version.clone();
        }
    }

    /// Use the Modrinth match that was offered.
    pub fn accept(&mut self, id: &str) -> Result<()> {
        let entry = self.entry(id)?;
        let Some(suggestion) = entry.suggestion.take() else { bail!("There is no match to accept.") };
        let name = crate::paths::safe_member(&suggestion.file_name).unwrap_or_default().replace('/', "_");
        entry.path = format!("mods/{name}");
        entry.urls = suggestion.found.urls;
        entry.hashes = suggestion.found.hashes;
        entry.size = suggestion.found.size;
        self.choose(id, true)?;
        let entry = self.entry(id)?;
        entry.reason = "You confirmed the Modrinth match".into();
        entry.accepted = true;
        Ok(())
    }

    /// Add a file the user downloaded by hand. Returns the name of the mod it was matched to.
    pub fn add_file(&mut self, file: &Path) -> Result<String> {
        let name = file.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
        if !name.to_lowercase().ends_with(".jar") {
            bail!("{name} is not a mod. Mods end in .jar.");
        }
        let sha1 = hash_file(file, "sha1")?;
        let meta = jar::inspect(std::fs::File::open(file)?);
        let simple = |s: &str| s.to_lowercase().chars().filter(char::is_ascii_alphanumeric).collect::<String>();
        let missing = |e: &&mut Entry| e.decision == Decision::Missing;
        let same = |e: &Entry| {
            (!e.hashes.sha1.is_empty() && e.hashes.sha1.eq_ignore_ascii_case(&sha1))
                || e.file_name().eq_ignore_ascii_case(&name)
                || (!meta.id.is_empty() && e.ids.iter().any(|i| simple(i) == simple(&meta.id)))
                || (!meta.name.is_empty() && simple(&e.title) == simple(&meta.name))
        };
        let title = if meta.name.is_empty() { name.clone() } else { crate::one_line(&meta.name) };
        if let Some(entry) = self.entries.iter_mut().filter(missing).find(|e| same(e)) {
            if !entry.hashes.sha1.is_empty() && !entry.hashes.sha1.eq_ignore_ascii_case(&sha1) {
                bail!("{name} is not the version this pack needs. Open the link next to {} for the right one.", entry.title);
            }
            entry.local = Some(file.into());
            entry.suggestion = None;
            entry.path = format!("mods/{name}");
            entry.decision = Decision::Keep;
            entry.by_user = true;
            entry.reason = "You added the file".into();
            return Ok(entry.title.clone());
        }
        let mut entry = Entry::new(format!("added:{name}"), format!("mods/{name}"));
        entry.title = title.clone();
        entry.local = Some(file.into());
        entry.by_user = true;
        entry.reason = "You added the file".into();
        entry.hashes.sha1 = sha1;
        self.entries.retain(|e| e.id != entry.id);
        self.entries.push(entry);
        Ok(title)
    }
}

/// Read a jar already in memory. Handy for tests and other tools.
pub fn inspect_bytes(bytes: Vec<u8>) -> Meta {
    jar::inspect(Cursor::new(bytes))
}
