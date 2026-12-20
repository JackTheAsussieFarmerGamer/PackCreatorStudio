//! The command line. Flags for every setting are made from data/settings.json.

use anyhow::{bail, Context, Result};
use clap::{value_parser, Arg, ArgAction, ArgMatches, Command};
use packstudio_core::{data::Data, export, java, loaders, pack, plan, settings, update, versions, Ctx, Event, Level};
use serde_json::json;
use std::io::{stderr, stdin, stdout, IsTerminal, Write};
use std::path::PathBuf;
use std::sync::atomic::Ordering;

fn command() -> Command {
    let flag = |name: &'static str, help: &'static str| Arg::new(name).long(name).action(ArgAction::SetTrue).help(help);
    let pack = || Arg::new("pack").required(true).value_parser(value_parser!(PathBuf)).help("A .mrpack, a CurseForge .zip, or a pack folder");
    Command::new("packstudio")
        .version(packstudio_core::APP_VERSION)
        .about("Turn a Minecraft modpack into a server pack")
        .subcommand_required(true)
        .arg_required_else_help(true)
        .subcommand(with_settings(
            Command::new("convert")
                .about("Make a server zip from a modpack")
                .arg(pack())
                .arg(Arg::new("output").short('o').long("output").value_parser(value_parser!(PathBuf)).help("Folder or .zip to save to [default: Downloads]"))
                .arg(flag("accept-eula", "You have read and accept https://aka.ms/MinecraftEULA"))
                .arg(flag("allow-java-download", "Download a private copy of Java if it is needed"))
                .arg(flag("force", "Replace the zip if it already exists"))
                .arg(Arg::new("keep").long("keep").action(ArgAction::Append).value_name("MOD").help("Keep a mod, by name or file name. Can be repeated"))
                .arg(Arg::new("remove").long("remove").action(ArgAction::Append).value_name("MOD").help("Remove a mod, by name or file name. Can be repeated"))
                .arg(Arg::new("add").long("add").action(ArgAction::Append).value_name("JAR").value_parser(value_parser!(PathBuf)).help("Add a mod you downloaded by hand. Can be repeated"))
                .arg(flag("accept-matches", "Use the Modrinth matches found for CurseForge mods"))
                .arg(Arg::new("minecraft").long("minecraft").value_name("VERSION").help("Use this Minecraft version instead of the pack's"))
                .arg(Arg::new("loader").long("loader").value_name("NAME").help("fabric, quilt, forge or neoforge"))
                .arg(Arg::new("loader-version").long("loader-version").value_name("VERSION").help("Use this loader version")),
        ))
        .subcommand(with_settings(Command::new("preview").about("Show which mods would be kept, without making anything").arg(pack())))
        .subcommand(
            Command::new("versions")
                .about("List the newest loader versions for a Minecraft version")
                .arg(Arg::new("minecraft").help("[default: the newest]"))
                .arg(flag("refresh", "Fetch the lists again"))
                .arg(flag("json", "Print JSON")),
        )
        .subcommand(Command::new("update").about("Update the client-only mod list, and check for a new version"))
}

fn with_settings(mut command: Command) -> Command {
    command = command
        .arg(Arg::new("config").long("config").value_name("FILE").value_parser(value_parser!(PathBuf)).help("Use this settings file instead of the saved settings"))
        .arg(Arg::new("json").long("json").action(ArgAction::SetTrue).help("Print progress and results as JSON, one per line"));
    for d in settings::DEFINITIONS.iter().filter(|d| !["Internal", "Appearance", "Updates"].contains(&d.group.as_str())) {
        let values = match d.kind.as_str() {
            "bool" => "on|off".to_string(),
            "choice" => d.options.keys().cloned().collect::<Vec<_>>().join("|"),
            kind => kind.to_uppercase(),
        };
        let mut help = d.label.clone();
        if d.kind == "secret" {
            help += ". Safer in the CURSEFORGE_API_KEY variable";
        }
        command = command.arg(Arg::new(d.key.clone()).long(d.key.replace('_', "-")).value_name(values).help(help).help_heading("Settings"));
    }
    command
}

fn load_settings(args: &ArgMatches) -> Result<settings::Settings> {
    let mut found = match args.get_one::<PathBuf>("config") {
        Some(path) => {
            let mut fresh = settings::Settings::default();
            let text = std::fs::read_to_string(path).with_context(|| format!("Could not read {}", path.display()))?;
            if let Some(problem) = fresh.merge_text(&text)?.first() {
                bail!("{}: {problem}", path.display());
            }
            fresh
        }
        None => settings::Settings::load(),
    };
    for d in settings::DEFINITIONS.iter() {
        if let Ok(Some(value)) = args.try_get_one::<String>(&d.key) {
            found.set_text(&d.key, value)?;
        }
    }
    Ok(found)
}

fn context(settings: settings::Settings, as_json: bool) -> Ctx {
    let live = stderr().is_terminal();
    let ctx = Ctx::new(settings, move |event| {
        if as_json {
            println!("{}", serde_json::to_string(&event).unwrap_or_default());
            return;
        }
        let clear = if live { "\r\x1b[K" } else { "" };
        match event {
            Event::Stage { text } => eprintln!("{clear}{text}"),
            Event::Progress { done, total, text } if live => {
                let _ = write!(stderr(), "{clear}  {text} {done}/{total}");
                if done == total {
                    eprintln!();
                }
            }
            Event::Progress { .. } => {}
            Event::Log { level, text } => {
                let mark = match level {
                    Level::Warn => "Warning: ",
                    Level::Error => "Problem: ",
                    _ => "",
                };
                eprintln!("{clear}{mark}{text}");
            }
        }
    });
    let cancel = ctx.cancel.clone();
    let _ = ctrlc::set_handler(move || {
        if cancel.swap(true, Ordering::Relaxed) {
            std::process::exit(130); // pressed twice
        }
    });
    ctx
}

fn welcome() {
    let mut settings = settings::Settings::load();
    if settings.on("cli_welcomed") || !stdout().is_terminal() || !stderr().is_terminal() {
        return;
    }
    eprintln!("Welcome to Pack Creator Studio");
    eprintln!("Made by Jack The Aussie Farmer Gamer, https://github.com/JackTheAsussieFarmerGamer\n");
    let _ = settings.set("cli_welcomed", json!(true)).and_then(|()| settings.save());
}

fn build_plan(ctx: &Ctx, args: &ArgMatches) -> Result<plan::Plan> {
    let path = args.get_one::<PathBuf>("pack").expect("required");
    ctx.stage(format!("Reading {}", path.display()));
    plan::make(ctx, &pack::open(path)?)
}

/// Find a mod by its name or file name.
fn find(plan: &plan::Plan, wanted: &str) -> Result<String> {
    let simple = |s: &str| s.to_lowercase().replace(['_', ' '], "-");
    let wanted = simple(wanted);
    let exact: Vec<_> = plan.entries.iter().filter(|e| simple(&e.title) == wanted || simple(e.file_name()) == wanted).collect();
    let found = if exact.is_empty() { plan.entries.iter().filter(|e| simple(e.file_name()).starts_with(&wanted)).collect() } else { exact };
    match found.as_slice() {
        [one] => Ok(one.id.clone()),
        [] => bail!("There is no mod called \"{wanted}\" in this pack."),
        many => bail!("\"{wanted}\" matches several mods: {}", many.iter().map(|e| e.file_name()).collect::<Vec<_>>().join(", ")),
    }
}

fn convert(args: &ArgMatches) -> Result<()> {
    let as_json = args.get_flag("json");
    let ctx = context(load_settings(args)?, as_json);
    let mut plan = build_plan(&ctx, args)?;
    for file in args.get_many::<PathBuf>("add").into_iter().flatten() {
        plan.add_file(file)?;
    }
    if args.get_flag("accept-matches") {
        let offered: Vec<String> = plan.entries.iter().filter(|e| e.suggestion.is_some() && e.decision == plan::Decision::Missing).map(|e| e.id.clone()).collect();
        offered.iter().try_for_each(|id| plan.accept(id))?;
    }
    for (name, keep) in [("keep", true), ("remove", false)] {
        for wanted in args.get_many::<String>(name).into_iter().flatten() {
            let id = find(&plan, wanted)?;
            plan.choose(&id, keep)?;
        }
    }
    if let Some(version) = args.get_one::<String>("minecraft") {
        plan.minecraft = version.clone();
    }
    if let Some(loader) = args.get_one::<String>("loader") {
        plan.loader = loaders::get(&loader.to_lowercase())?.id.clone();
        plan.loader_version.clear();
    }
    if let Some(version) = args.get_one::<String>("loader-version") {
        plan.loader_version = version.clone();
    }
    plan.notes.iter().for_each(|note| ctx.log(Level::Info, note.clone()));

    let options = export::Options {
        accept_eula: args.get_flag("accept-eula"),
        replace: args.get_flag("force"),
        allow_java: args.get_flag("allow-java-download") || may_download_java(&ctx, &plan)?,
        output: args.get_one::<PathBuf>("output").cloned(),
    };
    let done = export::run(&ctx, &plan, &options)?;
    if as_json {
        println!("{}", json!({ "type": "done", "result": done }));
    } else {
        println!("{}", done.zip.display());
        eprintln!("{} mods included, {} left out. The server needs Java {}.", done.mods, done.removed, done.java);
        if !done.missing.is_empty() {
            eprintln!("Add these yourself: {}. Links are in SERVER_README.md.", done.missing.join(", "));
        }
    }
    Ok(())
}

fn may_download_java(ctx: &Ctx, plan: &plan::Plan) -> Result<bool> {
    match ctx.settings.text("java_download") {
        "always" => return Ok(true),
        "never" => return Ok(false),
        _ if ctx.settings.text("install_mode") == "first_boot" || plan.loader.is_empty() || plan.minecraft.is_empty() => return Ok(false),
        _ => {}
    }
    let need = java::need(ctx, loaders::get(&plan.loader)?.java(ctx, &plan.minecraft)?);
    if need.found {
        return Ok(false);
    }
    if !stdin().is_terminal() || !stderr().is_terminal() {
        bail!("Installing the loader needs Java {}. Add --allow-java-download, or use --install-mode first_boot.", need.version);
    }
    eprint!("Installing the loader needs Java {}. Download a private copy ({} MB)? [y/N] ", need.version, need.size >> 20);
    let mut answer = String::new();
    stdin().read_line(&mut answer)?;
    Ok(answer.trim().to_lowercase().starts_with('y'))
}

fn preview(args: &ArgMatches) -> Result<()> {
    let as_json = args.get_flag("json");
    let ctx = context(load_settings(args)?, as_json);
    let plan = build_plan(&ctx, args)?;
    if as_json {
        println!("{}", json!({ "type": "plan", "plan": plan }));
        return Ok(());
    }
    println!("{} {}\nMinecraft {}, {} {}", plan.name, plan.version, plan.minecraft, plan.loader, plan.loader_version);
    for (decision, title) in [(plan::Decision::Keep, "Keep"), (plan::Decision::Remove, "Remove"), (plan::Decision::Missing, "Needs you")] {
        let group: Vec<_> = plan.entries.iter().filter(|e| e.decision == decision).collect();
        if !group.is_empty() {
            println!("\n{title} ({})", group.len());
            group.iter().for_each(|e| println!("  {:<40} {}", e.title, e.reason));
        }
    }
    plan.notes.iter().for_each(|note| println!("\n{note}"));
    Ok(())
}

fn list_versions(args: &ArgMatches) -> Result<()> {
    let ctx = context(settings::Settings::load(), false);
    ctx.http.refresh.store(args.get_flag("refresh"), Ordering::Relaxed);
    let minecraft = match args.get_one::<String>("minecraft") {
        Some(version) => version.clone(),
        None => versions::minecraft(&ctx)?.first().context("Mojang's list is empty.")?.clone(),
    };
    let java = versions::server(&ctx, &minecraft)?.java;
    let mut found = serde_json::Map::new();
    for loader in loaders::all() {
        let version = versions::pick(&ctx, loader, &minecraft, "").ok().map(|v| v.version);
        found.insert(loader.id.clone(), json!(version));
    }
    if args.get_flag("json") {
        println!("{}", json!({ "minecraft": minecraft, "java": java, "loaders": found }));
    } else {
        println!("Minecraft {minecraft}, Java {java}");
        found.iter().for_each(|(id, v)| println!("  {id:<10} {}", v.as_str().unwrap_or("not available")));
    }
    Ok(())
}

fn update() -> Result<()> {
    let ctx = context(settings::Settings::load(), false);
    println!("{}", if Data::update(&ctx.http)? { "The mod list was updated." } else { "The mod list is up to date." });
    match update::check(&ctx)? {
        Some(new) => println!("Version {} is out: {}", new.version, new.page),
        None => println!("This is the newest version."),
    }
    Ok(())
}

fn main() {
    let args = command().get_matches();
    welcome();
    let (name, sub) = args.subcommand().expect("required");
    let result = match name {
        "convert" => convert(sub),
        "preview" => preview(sub),
        "versions" => list_versions(sub),
        _ => update(),
    };
    if let Err(error) = result {
        if sub.try_get_one::<bool>("json").ok().flatten() == Some(&true) {
            println!("{}", json!({ "type": "error", "text": format!("{error:#}") }));
        }
        eprintln!("\nError: {error:#}");
        std::process::exit(1);
    }
}
