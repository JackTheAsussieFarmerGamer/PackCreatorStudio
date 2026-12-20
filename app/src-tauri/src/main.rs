// No extra console window on Windows.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

//! The desktop app. Each command here is a thin wrapper around packstudio-core;
//! the interface in app/ui calls them by name.

use packstudio_core::data::Data;
use packstudio_core::plan::Plan;
use packstudio_core::settings::{Settings, DEFINITIONS};
use packstudio_core::{export, http, java, loaders, pack, plan, update, versions, Ctx, APP_VERSION, REPO};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use tauri::{AppHandle, Emitter, State};
use tauri_plugin_dialog::DialogExt;
use tauri_plugin_opener::OpenerExt;
use tauri_plugin_updater::UpdaterExt;

#[derive(Default)]
struct App {
    settings: Mutex<Settings>,
    plan: Mutex<Option<Plan>>,
    cancel: Mutex<Arc<AtomicBool>>,
    /// Files this app made. Nothing else can be opened from the window.
    made: Mutex<Vec<PathBuf>>,
}

type Answer<T = Value> = Result<T, String>;

fn explain(error: packstudio_core::Error) -> String {
    format!("{error:#}")
}

/// Public key for checking app updates. Builds without one only link to the download page.
const UPDATE_KEY: Option<&str> = option_env!("PACKSTUDIO_UPDATE_PUBKEY");

/// Can this copy replace itself? Packages from a package manager cannot.
fn self_updating() -> bool {
    UPDATE_KEY.is_some_and(|k| !k.is_empty())
        && (cfg!(any(windows, target_os = "macos")) || std::env::var_os("APPIMAGE").is_some())
        && !is_portable()
}

/// The Windows installer leaves an uninstaller next to the program.
fn is_portable() -> bool {
    cfg!(windows) && !std::env::current_exe().is_ok_and(|p| p.with_file_name("uninstall.exe").is_file())
}

impl App {
    fn ctx(&self, app: &AppHandle) -> Ctx {
        let app = app.clone();
        Ctx::new(self.settings.lock().unwrap().clone(), move |event| drop(app.emit("progress", event)))
    }

    /// A context the Cancel button can stop.
    fn job(&self, app: &AppHandle) -> Ctx {
        let ctx = self.ctx(app);
        *self.cancel.lock().unwrap() = ctx.cancel.clone();
        ctx
    }

    fn with_plan<T>(&self, work: impl FnOnce(&mut Plan) -> packstudio_core::Result<T>) -> Answer<T> {
        let mut plan = self.plan.lock().unwrap();
        work(plan.as_mut().ok_or("Choose a pack first.")?).map_err(explain)
    }

    fn plan_json(&self) -> Value {
        json!(*self.plan.lock().unwrap())
    }
}

#[tauri::command]
fn start(state: State<App>) -> Value {
    json!({
        "version": APP_VERSION,
        "repo": format!("https://github.com/{REPO}"),
        "settings": state.settings.lock().unwrap().values(),
        "definitions": *DEFINITIONS,
        "presets": Data::load().presets,
        "loaders": loaders::all().iter().map(|l| json!({ "id": l.id, "name": l.name })).collect::<Vec<_>>(),
        "downloads": packstudio_core::paths::downloads_dir(),
        // "Open with" hands the pack over as the first argument.
        "openWith": std::env::args_os().nth(1).map(PathBuf::from).filter(|p| p.exists()),
        "keyFromEnvironment": std::env::var("CURSEFORGE_API_KEY").is_ok(),
    })
}

#[tauri::command]
fn set_setting(state: State<App>, key: String, value: Value) -> Answer {
    let mut settings = state.settings.lock().unwrap();
    settings.set(&key, value).and_then(|()| settings.save()).map_err(explain)?;
    Ok(json!(settings.values()))
}

#[tauri::command]
fn reset_settings(state: State<App>) -> Answer {
    let mut settings = state.settings.lock().unwrap();
    let mut fresh = Settings::default();
    // Resetting should not replay the intro or throw away a key that is hard to get back.
    for key in ["seen_intro", "cli_welcomed", "curseforge_key"] {
        let _ = fresh.set(key, settings.values()[key].clone());
    }
    fresh.save().map_err(explain)?;
    *settings = fresh;
    Ok(json!(settings.values()))
}

#[tauri::command(async)]
fn export_settings(app: AppHandle, state: State<App>, include_key: bool) -> Answer<bool> {
    let text = state.settings.lock().unwrap().to_text(include_key);
    let picked = app.dialog().file().set_file_name("pack-creator-studio-settings.json").add_filter("Settings", &["json"]).blocking_save_file();
    let Some(path) = picked.and_then(|p| p.into_path().ok()) else { return Ok(false) };
    std::fs::write(&path, text).map_err(|e| format!("Could not save {}: {e}", path.display()))?;
    Ok(true)
}

#[tauri::command(async)]
fn import_settings(app: AppHandle, state: State<App>) -> Answer {
    let picked = app.dialog().file().add_filter("Settings", &["json"]).blocking_pick_file();
    let Some(path) = picked.and_then(|p| p.into_path().ok()) else { return Ok(Value::Null) };
    let text = std::fs::read_to_string(&path).map_err(|e| format!("Could not read {}: {e}", path.display()))?;
    let mut settings = state.settings.lock().unwrap();
    let mut merged = settings.clone();
    let skipped = merged.merge_text(&text).map_err(explain)?;
    merged.save().map_err(explain)?;
    *settings = merged;
    Ok(json!({ "settings": settings.values(), "skipped": skipped }))
}

#[tauri::command(async)]
fn pick(app: AppHandle, kind: String) -> Vec<String> {
    let dialog = app.dialog().file();
    let picked = match kind.as_str() {
        "pack" => dialog.add_filter("Modpacks", &["mrpack", "zip"]).blocking_pick_file().into_iter().collect(),
        "mods" => dialog.add_filter("Mods", &["jar"]).blocking_pick_files().unwrap_or_default(),
        _ => dialog.blocking_pick_folder().into_iter().collect::<Vec<_>>(),
    };
    picked.into_iter().filter_map(|p| p.into_path().ok()).map(|p| p.to_string_lossy().into_owned()).collect()
}

#[tauri::command(async)]
fn open_pack(app: AppHandle, state: State<App>, path: String) -> Answer {
    let ctx = state.job(&app);
    ctx.stage("Reading the pack");
    let made = pack::open(Path::new(&path)).and_then(|pack| plan::make(&ctx, &pack)).map_err(explain)?;
    *state.plan.lock().unwrap() = Some(made);
    Ok(state.plan_json())
}

/// Work the plan out again after a setting changed, keeping what the user chose.
#[tauri::command(async)]
fn replan(app: AppHandle, state: State<App>) -> Answer {
    let Some(source) = state.plan.lock().unwrap().as_ref().map(|p| p.source.clone()) else { return Ok(Value::Null) };
    let ctx = state.job(&app);
    let mut made = pack::open(&source).and_then(|pack| plan::make(&ctx, &pack)).map_err(explain)?;
    let mut current = state.plan.lock().unwrap();
    if let Some(old) = current.as_ref() {
        made.keep_choices(old);
    }
    *current = Some(made);
    Ok(json!(*current))
}

#[tauri::command]
fn choose(state: State<App>, id: String, keep: bool) -> Answer {
    state.with_plan(|plan| plan.choose(&id, keep))?;
    Ok(state.plan_json())
}

#[tauri::command]
fn accept(state: State<App>, ids: Vec<String>) -> Answer {
    state.with_plan(|plan| ids.iter().try_for_each(|id| plan.accept(id)))?;
    Ok(state.plan_json())
}

#[tauri::command(async)]
fn add_files(state: State<App>, paths: Vec<PathBuf>) -> Answer {
    let (mut added, mut problems) = (vec![], vec![]);
    state.with_plan(|plan| {
        for path in &paths {
            match plan.add_file(path) {
                Ok(title) => added.push(title),
                Err(error) => problems.push(explain(error)),
            }
        }
        Ok(())
    })?;
    Ok(json!({ "plan": state.plan_json(), "added": added, "problems": problems }))
}

#[tauri::command]
fn set_target(state: State<App>, minecraft: String, loader: String, loader_version: String) -> Answer {
    state.with_plan(|plan| {
        if !loader.is_empty() {
            loaders::get(&loader)?;
        }
        (plan.minecraft, plan.loader, plan.loader_version) = (minecraft, loader, loader_version);
        Ok(())
    })?;
    Ok(state.plan_json())
}

#[tauri::command(async)]
fn minecraft_versions(app: AppHandle, state: State<App>) -> Answer<Vec<String>> {
    versions::minecraft(&state.ctx(&app)).map_err(explain)
}

#[tauri::command(async)]
fn loader_versions(app: AppHandle, state: State<App>, loader: String, minecraft: String) -> Answer<Vec<versions::LoaderVersion>> {
    let def = loaders::get(&loader).map_err(explain)?;
    versions::loader(&state.ctx(&app), def, &minecraft).map_err(explain)
}

/// What the export screen has to ask about first.
#[tauri::command(async)]
fn prepare(app: AppHandle, state: State<App>) -> Answer {
    let ctx = state.ctx(&app);
    let (path, minecraft, loader) = state.with_plan(|plan| Ok((export::output_path(&ctx, plan, None), plan.minecraft.clone(), plan.loader.clone())))?;
    let installs = ctx.settings.text("install_mode") == "export" && !loader.is_empty() && !minecraft.is_empty();
    let need = if installs {
        Some(java::need(&ctx, loaders::get(&loader).and_then(|l| l.java(&ctx, &minecraft)).map_err(explain)?))
    } else {
        None
    };
    Ok(json!({ "exists": path.exists() && ctx.settings.on("ask_replace"), "path": path, "java": need }))
}

#[tauri::command(async)]
fn export_pack(app: AppHandle, state: State<App>, accept_eula: bool, replace: bool, allow_java: bool) -> Answer<export::Done> {
    let ctx = state.job(&app);
    let allow_java = allow_java || ctx.settings.text("java_download") == "always";
    // Taken out while working, so the rest of the app never waits for the lock.
    let plan = state.plan.lock().unwrap().take().ok_or("Choose a pack first.")?;
    let options = export::Options { accept_eula, replace, allow_java, output: None };
    let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| export::run(&ctx, &plan, &options)));
    *state.plan.lock().unwrap() = Some(plan);
    let done = result
        .map_err(|_| "Something unexpected went wrong. Please check for an app update, or report it on GitHub.".to_string())?
        .map_err(explain)?;
    let mut made = state.made.lock().unwrap();
    made.push(done.zip.clone());
    made.extend(done.report.clone());
    made.extend(done.folder.clone());
    Ok(done)
}

#[tauri::command]
fn cancel(state: State<App>) {
    state.cancel.lock().unwrap().store(true, Ordering::Relaxed);
}

#[tauri::command(async)]
fn refresh_versions(app: AppHandle, state: State<App>) -> Answer<String> {
    let ctx = state.ctx(&app);
    ctx.http.refresh.store(true, Ordering::Relaxed);
    ctx.http.text("https://piston-meta.mojang.com/mc/game/version_manifest_v2.json").map_err(explain)?;
    let newest = versions::minecraft(&ctx).map_err(explain)?.first().cloned().unwrap_or_default();
    // Loader lists are fetched again the next time they are needed.
    let _ = std::fs::read_dir(ctx.http.cache.join("lists")).map(|files| {
        files.flatten().filter(|f| f.metadata().is_ok_and(|m| m.len() < 5 << 20)).for_each(|f| {
            let _ = std::fs::File::options().append(true).open(f.path()).and_then(|file| file.set_modified(std::time::UNIX_EPOCH));
        })
    });
    Ok(newest)
}

#[tauri::command(async)]
fn update_data(app: AppHandle, state: State<App>) -> Answer<bool> {
    Data::update(&state.ctx(&app).http).map_err(explain)
}

#[tauri::command(async)]
fn check_update(app: AppHandle, state: State<App>) -> Answer {
    let found = update::check(&state.ctx(&app)).map_err(explain)?;
    Ok(json!(found.map(|u| json!({ "version": u.version, "page": u.page, "oneClick": self_updating() }))))
}

#[tauri::command]
async fn install_update(app: AppHandle) -> Answer<()> {
    let failed = |e: &dyn std::fmt::Display| format!("The update could not be installed: {e}");
    let key = UPDATE_KEY.ok_or("This copy cannot update itself.")?;
    let address = format!("https://github.com/{REPO}/releases/latest/download/latest.json");
    let updater = app
        .updater_builder()
        .pubkey(key)
        .endpoints(vec![address.parse().map_err(|e| failed(&e))?])
        .and_then(|b| b.build())
        .map_err(|e| failed(&e))?;
    let update = updater.check().await.map_err(|e| failed(&e))?.ok_or("This is already the newest version.")?;
    update.download_and_install(|_, _| {}, || {}).await.map_err(|e| failed(&e))?;
    app.restart();
}

#[tauri::command]
fn open_link(app: AppHandle, url: String) -> Answer<()> {
    if !url.starts_with("https://") {
        return Err("Only web links can be opened.".into());
    }
    app.opener().open_url(url, None::<&str>).map_err(|e| e.to_string())
}

#[tauri::command(async)]
fn show_file(app: AppHandle, state: State<App>, path: PathBuf) -> Answer<()> {
    if !state.made.lock().unwrap().contains(&path) {
        return Err("That file was not made here.".into());
    }
    let folder = path.parent().unwrap_or(&path).to_string_lossy().into_owned();
    app.opener().reveal_item_in_dir(&path).or_else(|_| app.opener().open_path(folder, None::<&str>)).map_err(|e| format!("Could not open the folder: {e}"))
}

fn folder_size(folder: &Path) -> u64 {
    let entries = std::fs::read_dir(folder).into_iter().flatten().flatten();
    entries.map(|e| match e.file_type() {
        Ok(kind) if kind.is_dir() => folder_size(&e.path()),
        _ => e.metadata().map_or(0, |m| m.len()),
    }).sum()
}

/// The parts of the cache that can be downloaded again.
fn cache_parts(http: &http::Http) -> [PathBuf; 2] {
    [http.cache.join("files"), http.cache.join("java")]
}

#[tauri::command(async)]
fn cache_info(app: AppHandle, state: State<App>) -> Value {
    let ctx = state.ctx(&app);
    json!({ "size": cache_parts(&ctx.http).iter().map(|p| folder_size(p)).sum::<u64>(), "path": ctx.http.cache })
}

#[tauri::command(async)]
fn clear_cache(app: AppHandle, state: State<App>) -> Answer<()> {
    if state.plan.try_lock().is_err() {
        return Err("Wait for the current job to finish first.".into());
    }
    for folder in cache_parts(&state.ctx(&app).http).iter().filter(|p| p.exists()) {
        std::fs::remove_dir_all(folder).map_err(|e| format!("Could not delete everything: {e}"))?;
    }
    Ok(())
}

fn main() {
    // Some graphics drivers show an empty window with WebKit's faster renderer.
    #[cfg(target_os = "linux")]
    if std::env::var_os("WEBKIT_DISABLE_DMABUF_RENDERER").is_none() {
        std::env::set_var("WEBKIT_DISABLE_DMABUF_RENDERER", "1");
    }
    let state = App { settings: Mutex::new(Settings::load()), ..Default::default() };
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .manage(state)
        .invoke_handler(tauri::generate_handler![
            start, set_setting, reset_settings, export_settings, import_settings, pick, open_pack, replan, choose, accept,
            add_files, set_target, minecraft_versions, loader_versions, prepare, export_pack, cancel, refresh_versions,
            update_data, check_update, install_update, open_link, show_file, cache_info, clear_cache
        ])
        .run(tauri::generate_context!())
        .expect("the window could not be opened");
}
