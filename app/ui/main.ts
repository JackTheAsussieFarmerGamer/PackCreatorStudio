import { listen } from '@tauri-apps/api/event';
import { getCurrentWindow } from '@tauri-apps/api/window';
import { api, type Done, type Entry, type Plan, type Progress, type Start, type Value } from './api';
import { block } from './block';
import { h, icon, plural, size, type Child } from './dom';
import { group } from './forms';
import { playIntro, playTour } from './intro';

type Page = 'pack' | 'mods' | 'options' | 'export' | 'settings' | 'help';
const STEPS: [Page, string][] = [['pack', 'Pack'], ['mods', 'Mods'], ['options', 'Settings'], ['export', 'Export']];
const KINDS = { modrinth: 'Modrinth pack', curseforge: 'CurseForge pack', archive: 'Pack archive', folder: 'Pack folder' };

let start: Start;
let plan: Plan | null = null;
let page: Page = 'pack';
let before: Page = 'pack'; // where Settings and Help return to
let busy = '';
let problem = '';
let unlocked = false;
type Filter = 'all' | Entry['decision'];
let filter = 'all' as Filter;
let search = '';
let eula = false;
let ask = false; // waiting for an answer about replacing a file
let ready: Awaited<ReturnType<typeof api.prepare>> | null = null;
let done: Done | null = null;
let log: { level: string; text: string }[] = [];
let modsChanged = false; // a setting changed that the mod list depends on

const app = document.getElementById('app')!;
const main = h('main', { id: 'main', tabIndex: -1 });
const header = h('header');
const footer = h('footer');
const notice = h('div', { class: 'notice', role: 'status', hidden: true });

const link = (url: string, text: string, label?: string) =>
  h('a', { href: url, 'aria-label': label, onclick: (event: Event) => { event.preventDefault(); void api.openLink(url); } }, text, icon('link'));

function tell(text: string, ...actions: Child[]) {
  notice.replaceChildren(h('p', {}, text), ...actions.filter(Boolean) as Node[], h('button', { class: 'quiet', onclick: () => { notice.hidden = true; } }, 'Dismiss'));
  notice.hidden = false;
}

function go(to: Page) {
  if (busy) return;
  if (STEPS.some(([p]) => p === page)) before = page;
  page = to;
  ask = false;
  render();
  main.scrollTop = 0;
}

/** Run something slow. The window stays usable, and Cancel works. */
async function work<T>(text: string, job: () => Promise<T>): Promise<T | undefined> {
  busy = text;
  problem = '';
  progress = { done: 0, total: 0, text };
  render();
  try {
    return await job();
  } catch (error) {
    problem = String(error) === 'Cancelled.' ? '' : String(error);
    return undefined;
  } finally {
    busy = '';
    render();
  }
}

// ---------------------------------------------------------------- frame

function drawHeader() {
  const logo = h('button', { class: 'logo', onclick: () => go('pack'), 'aria-label': 'Pack Creator Studio, go to the first step' }, block().image as unknown as Node, 'Pack Creator Studio');
  const at = STEPS.findIndex(([p]) => p === page);
  header.replaceChildren(logo,
    h('nav', { 'aria-label': 'Steps' }, h('ol', {}, ...STEPS.map(([to, name], index) =>
      h('li', {}, h('button', {
        class: 'step', disabled: !!busy || (index > 0 && !plan), 'aria-current': index === at ? 'step' : undefined, onclick: () => go(to),
      }, h('span', { class: 'number' }, index < at ? icon('check') : String(index + 1)), name))))),
    h('div', { class: 'tools' },
      h('button', { class: 'quiet', disabled: !!busy, 'aria-current': page === 'settings' ? 'page' : undefined, onclick: () => go('settings') }, icon('settings'), 'App settings'),
      h('button', { class: 'quiet', disabled: !!busy, 'aria-current': page === 'help' ? 'page' : undefined, onclick: () => go('help') }, icon('help'), 'Help')));
}

function drawFooter() {
  const at = STEPS.findIndex(([p]) => p === page);
  if (at < 0) {
    footer.replaceChildren(h('button', { onclick: () => go(before) }, 'Back to the pack'));
    return;
  }
  const buttons: Child[] = [at > 0 && h('button', { disabled: !!busy, onclick: () => go(STEPS[at - 1][0]) }, 'Back'), h('span', { class: 'grow' })];
  const missing = plan?.entries.filter((e) => e.decision === 'missing').length ?? 0;
  if (page === 'mods' && missing) buttons.push(h('p', { class: 'muted' }, `${plural(missing, 'mod')} will be left out until you add ${missing === 1 ? 'it' : 'them'}`));
  if (busy) buttons.push(h('button', { onclick: () => { void api.cancel(); } }, 'Cancel'));
  else if (page === 'export') buttons.push(!ask && !done && h('button', { class: 'primary', disabled: !plan, onclick: () => runExport() }, 'Export server.jar'));
  else buttons.push(h('button', { class: 'primary', disabled: !plan || (page === 'pack' && !targetReady()), onclick: () => go(STEPS[at + 1][0]) }, `Next: ${STEPS[at + 1][1]}`));
  footer.replaceChildren(...buttons.filter(Boolean) as Node[]);
}

const targetReady = () => !!plan?.minecraft && (!!plan.loader || !plan.entries.some((e) => e.path.startsWith('mods/')));

/** Redrawing replaces the button that was just used, so put the keyboard focus back on its replacement. */
const describe = (element: Element) => element.id || element.getAttribute('name') || `${element.tagName}${element.textContent}`;
let drawn: Page = page;

function render() {
  const focused = document.activeElement;
  const was = focused && app.contains(focused) && focused !== main ? describe(focused) : '';
  draw();
  if (was && !app.contains(document.activeElement)) {
    const same = page === drawn && [...app.querySelectorAll('button:not(:disabled), input, select, a')].find((e) => describe(e) === was);
    ((same || main) as HTMLElement).focus({ preventScroll: true });
  }
  drawn = page;
}

function draw() {
  drawHeader();
  drawFooter();
  const views: Record<Page, () => Child[]> = { pack: packView, mods: modsView, options: optionsView, export: exportView, settings: settingsView, help: helpView };
  main.replaceChildren(h('div', { class: 'page' }, ...views[page]().filter(Boolean) as Node[]));
}

const error = () => problem && h('div', { class: 'problem box', role: 'alert' }, h('p', {}, problem), h('p', { class: 'help' }, reportLink('Report this on GitHub', problem)));

/** Opens a filled-in issue form. Nothing is sent until the user submits it there. */
function reportLink(text: string, what = '') {
  return h('a', { href: `${start.repo}/issues`, onclick: (event: Event) => {
    event.preventDefault();
    const clean = (words: string) => [[start.home, '~'], [String(start.settings.curseforge_key), '(key)']]
      .reduce((all, [secret, instead]) => secret ? all.replaceAll(secret, instead) : all, words);
    const form = new URLSearchParams({ template: 'problem.yml', version: start.version, system: start.system });
    if (what) form.set('what', clean(what).slice(0, 1000));
    if (what && log.length) form.set('log', clean(log.map((l) => l.text).join('\n')).slice(-2000));
    api.openLink(`${start.repo}/issues/new?${form}`).catch((e) => tell(String(e)));
  } }, text, icon('link'));
}
const heading = (title: string, text?: string) => h('div', { class: 'heading' }, h('h1', {}, title), text ? h('p', { class: 'muted' }, text) : null);

// ---------------------------------------------------------------- progress

const BLOCKS = 24;
let progress = { done: 0, total: 0, text: '' };

function progressView(): HTMLElement {
  const filled = progress.total ? Math.round((progress.done / progress.total) * BLOCKS) : 0;
  return h('div', { class: 'progress', id: 'progress' },
    h('p', { 'aria-live': 'polite' }, busy),
    h('div', { class: `blocks${progress.total ? '' : ' waiting'}`, role: 'progressbar', 'aria-label': busy, 'aria-valuemin': '0',
      'aria-valuemax': String(progress.total || 1), 'aria-valuenow': progress.total ? String(progress.done) : undefined },
      ...Array.from({ length: BLOCKS }, (_, i) => h('span', { class: i < filled ? 'on' : '' }))),
    h('p', { class: 'muted number' }, progress.total ? `${progress.text} ${progress.done} of ${progress.total}` : 'Working…'));
}

const logView = () => (log.length > 0 || busy !== '') && h('details', { class: 'log', open: page === 'export' && !done }, h('summary', {}, 'Log'),
  h('ol', { id: 'log' }, ...log.map(logLine)));
const logLine = (line: { level: string; text: string }) => h('li', { class: line.level }, line.text);

function onProgress(event: Progress) {
  if (event.type === 'progress') progress = event;
  else if (event.type === 'stage') {
    busy = busy && event.text;
    progress = { done: 0, total: 0, text: event.text };
    log.push({ level: 'info', text: event.text });
  } else log.push(event);
  document.getElementById('progress')?.replaceWith(progressView());
  const list = document.getElementById('log');
  if (list && event.type !== 'progress') {
    list.append(logLine(log[log.length - 1]));
    list.scrollTop = list.scrollHeight;
  }
}

// ---------------------------------------------------------------- 1. pack

async function load(path: string) {
  log = [];
  const found = await work('Reading the pack', () => api.openPack(path));
  if (!found) return;
  [plan, done, unlocked, filter, search, eula, modsChanged] = [found, null, false, 'all', '', false, false];
  page = 'pack';
  render();
}

function packView(): Child[] {
  const choose = async (kind: 'pack' | 'folder') => {
    const [path] = await api.pick(kind);
    if (path) await load(path);
  };
  const buttons = h('div', { class: 'row center' },
    h('button', { class: plan ? '' : 'primary', onclick: () => choose('pack') }, icon('file'), plan ? 'Choose another file' : 'Choose a file'),
    h('button', { onclick: () => choose('folder') }, icon('folder'), 'Choose a folder'));
  if (busy) return [heading('Choose a pack'), progressView()];
  if (!plan) {
    return [
      heading('Turn a modpack into a server', 'You get one file. Put it on an empty server, press start, and the server sets itself up.'),
      error(),
      h('div', { class: 'drop' }, h('p', { class: 'big' }, 'Drop your modpack here'), h('p', { class: 'muted' }, 'A Modrinth .mrpack or a CurseForge .zip'), buttons),
    ];
  }
  const count = (d: Entry['decision']) => plan!.entries.filter((e) => e.decision === d).length;
  return [
    heading(plan.name, [KINDS[plan.kind], plan.version && `version ${plan.version}`].filter(Boolean).join(', ')),
    error(),
    h('dl', { class: 'facts' },
      ...([['Mods to keep', count('keep')], ['Left out', count('remove')], ['Need you', count('missing')]] as const)
        .map(([name, value]) => h('div', {}, h('dt', {}, name), h('dd', {}, String(value))))),
    targetView(),
    plan.notes.length > 0 && h('ul', { class: 'notes' }, ...plan.notes.map((n) => h('li', {}, n))),
    h('div', { class: 'drop small' }, h('p', { class: 'muted' }, 'Drop a different pack here to start over'), buttons),
  ];
}

function targetView(): HTMLElement {
  const p = plan!;
  const locked = !unlocked && p.stated_minecraft && p.stated_loader;
  const name = (id: string) => start.loaders.find((l) => l.id === id)?.name ?? 'None';
  if (locked) {
    return h('section', { class: 'target' },
      h('div', {}, h('p', {}, `Minecraft ${p.minecraft} with ${name(p.loader)} ${p.loader_version}`), h('p', { class: 'muted' }, 'Set by the pack. Its mods will not load on anything else.')),
      h('button', { onclick: () => { unlocked = true; render(); } }, 'Change anyway'));
  }
  const set = async (minecraft: string, loader: string, version: string) => {
    try { plan = await api.setTarget(minecraft, loader, version); problem = ''; } catch (e) { problem = String(e); }
    render();
  };
  const minecraft = h('select', { id: 'minecraft', name: 'minecraft', onchange: () => set(minecraft.value, p.loader, '') },
    h('option', { value: p.minecraft }, p.minecraft || 'Choose…'));
  const loader = h('select', { id: 'loader', name: 'loader', onchange: () => set(p.minecraft, loader.value, '') },
    h('option', { value: '', selected: !p.loader }, 'None (plain Minecraft)'), ...start.loaders.map((l) => h('option', { value: l.id, selected: l.id === p.loader }, l.name)));
  const version = h('select', { id: 'loader-version', name: 'loader-version', disabled: !p.loader || !p.minecraft, onchange: () => set(p.minecraft, p.loader, version.value) },
    h('option', { value: p.loader_version }, p.loader_version || 'Best available'));
  const fill = (select: HTMLSelectElement, values: string[], current: string) =>
    select.append(...values.filter((v) => v !== current).map((v) => h('option', { value: v }, v)));
  const failed = (e: unknown) => tell(`Could not load the version list. ${e}`);
  api.minecraftVersions().then((all) => fill(minecraft, all, p.minecraft), failed);
  if (p.loader && p.minecraft) api.loaderVersions(p.loader, p.minecraft).then((all) => fill(version, all.map((v) => v.version), p.loader_version), failed);
  const labelled = (id: string, text: string, control: HTMLElement) => h('div', { class: 'field' }, h('label', { htmlFor: id }, text), control);
  return h('section', { class: 'target open' }, labelled('minecraft', 'Minecraft', minecraft), labelled('loader', 'Loader', loader), labelled('loader-version', 'Loader version', version));
}

// ---------------------------------------------------------------- 2. mods

const FILTERS: [Filter, string][] = [['all', 'All'], ['keep', 'Kept'], ['remove', 'Left out'], ['missing', 'Need you']];

async function addMods(paths: string[]) {
  const result = await work('Adding your files', () => api.addFiles(paths));
  if (!result) return;
  plan = result.plan;
  problem = result.problems.join(' ');
  if (result.added.length) tell(`Added ${result.added.join(', ')}.`);
  render();
}

function modsView(): Child[] {
  if (busy) return [heading('Mods'), progressView()];
  if (!plan) return [heading('Mods', 'Once you choose a pack, its mods show up here with the reason each one is kept or left out.')];
  const count = (f: Filter) => plan!.entries.filter((e) => f === 'all' || e.decision === f).length;
  const list = h('ul', { class: 'mods' });
  const draw = () => {
    const words = search.toLowerCase();
    const shown = plan!.entries.filter((e) => (filter === 'all' || e.decision === filter) && (!words || `${e.title} ${e.path}`.toLowerCase().includes(words)));
    list.replaceChildren(...shown.map(modRow));
    if (!shown.length) list.append(h('li', { class: 'empty muted' }, words ? `No mods match “${search}”.` : 'Nothing here.'));
  };
  draw();
  const offers = plan.entries.filter((e) => e.suggestion && e.decision === 'missing');
  return [
    heading('Mods', 'Tick the ones the server should have.'),
    error(),
    count('missing') > 0 && h('div', { class: 'box row' },
      h('p', { class: 'grow' }, `${plural(count('missing'), 'mod')} could not be downloaded for you. Get ${count('missing') === 1 ? 'it' : 'them'} from the links, then drop the files here.`),
      offers.length > 0 && h('button', { onclick: async () => { plan = await api.accept(offers.map((e) => e.id)); render(); } }, `Use ${plural(offers.length, 'Modrinth match', 'Modrinth matches')}`),
      h('button', { onclick: async () => { const paths = await api.pick('mods'); if (paths.length) await addMods(paths); } }, 'Add files…')),
    h('div', { class: 'row bar' },
      h('div', { class: 'tabs', role: 'group', 'aria-label': 'Show' }, ...FILTERS.map(([key, name]) =>
        h('button', { 'aria-pressed': String(filter === key), onclick: () => { filter = key; render(); } }, `${name} `, h('span', { class: 'count' }, String(count(key)))))),
      h('input', { type: 'search', name: 'search', 'aria-label': 'Search mods', placeholder: 'Search mods…', autocomplete: 'off', spellcheck: false, value: search,
        oninput: (e: Event) => { search = (e.target as HTMLInputElement).value; draw(); } })),
    list,
  ];
}

function modRow(entry: Entry): HTMLElement {
  const file = entry.path.split('/').pop() ?? '';
  const row = h('li', { class: entry.decision });
  const change = async (job: Promise<Plan>) => {
    try {
      plan = await job;
      const fresh = modRow(plan.entries.find((e) => e.id === entry.id)!);
      const had = row.contains(document.activeElement);
      row.replaceWith(fresh);
      if (had) fresh.querySelector('input')?.focus();
      document.querySelectorAll('.tabs .count').forEach((span, i) => {
        span.textContent = String(plan!.entries.filter((e) => i === 0 || e.decision === FILTERS[i][0]).length);
      });
      drawFooter();
    } catch (e) { tell(String(e)); }
  };
  row.append(
    h('label', {},
      h('input', { type: 'checkbox', checked: entry.decision !== 'remove', onchange: (e: Event) => change(api.choose(entry.id, (e.target as HTMLInputElement).checked)) }),
      h('span', { class: 'names' }, h('span', { class: 'title' }, entry.title), file && file !== entry.title ? h('span', { class: 'muted file' }, file) : null)),
    h('span', { class: 'reason' }, entry.decision === 'keep' && entry.client_only && !entry.by_user ? `Client-only, kept by your settings. ${entry.reason}` : entry.reason),
    h('span', { class: 'actions' },
      entry.decision === 'missing' && entry.suggestion ? h('button', { onclick: () => change(api.accept([entry.id])), title: entry.suggestion.file_name }, `Use ${entry.suggestion.title}`) : null,
      entry.page.startsWith('https://') ? link(entry.page, entry.decision === 'missing' ? 'Get it' : 'Page', `Open the page for ${entry.title}`) : null));
  return row;
}

// ---------------------------------------------------------------- 3. settings

async function change(key: string, value: Value) {
  start.settings = await api.setSetting(key, value);
  const d = start.definitions.find((x) => x.key === key)!;
  if (d.group === 'Mods' || key === 'curseforge_key') modsChanged = true;
  if (key === 'theme') applyTheme();
  done = null;
}

/** Mod settings change the list, so work it out again before anyone looks at it. */
async function replanIfNeeded() {
  if (!modsChanged || !plan) return;
  modsChanged = false;
  const fresh = await work('Checking the mods again', () => api.replan());
  if (fresh) plan = fresh;
  render();
}

const optionsView = (): Child[] => busy ? [heading('Settings'), progressView()] : [
  heading('Settings', 'The defaults suit most packs. Your changes are saved for next time.'), error(),
  group(start, 'Mods', change), group(start, 'Export', change),
];

// ---------------------------------------------------------------- 4. export

async function runExport(replace = false) {
  ask = false;
  done = null;
  log = [];
  ready = (await work('Getting ready', () => api.prepare())) ?? null;
  if (!ready) return;
  ask = ready.exists && !replace;
  if (ask) {
    render();
    main.querySelector<HTMLElement>('.ask button')?.focus();
    return;
  }
  const result = await work('Starting', () => api.exportPack(eula, replace));
  if (result) done = result;
  render();
}

function exportView(): Child[] {
  if (!plan) return [heading('Export', 'This is where the finished file gets made.')];
  if (busy) return [heading('Making your server.jar'), progressView(), logView()];
  if (done) return doneView(done);
  const kept = plan.entries.filter((e) => e.decision === 'keep').length;
  const loader = start.loaders.find((l) => l.id === plan!.loader)?.name;
  return [
    heading('Export'),
    error(),
    ask && ready && h('div', { class: 'box ask', role: 'alertdialog', 'aria-label': 'File exists' },
      h('h2', {}, 'Replace the old file?'), h('p', { class: 'path' }, `${ready.path} already exists.`),
      h('div', { class: 'row' }, h('button', { class: 'primary', onclick: () => runExport(true) }, 'Replace it'), h('button', { class: 'quiet', onclick: () => { ask = false; render(); } }, 'Cancel'))),
    h('ul', { class: 'summary' },
      h('li', {}, `${plan.name} for Minecraft ${plan.minecraft}`),
      h('li', {}, loader ? `${loader} ${plan.loader_version}, which the server installs by itself` : 'Plain Minecraft, without a mod loader'),
      h('li', {}, plural(kept, 'mod')),
      h('li', { class: 'path' }, `Saved in ${start.settings.output_folder || start.downloads}`)),
    h('div', { class: 'box' },
      h('label', { class: 'check' },
        h('input', { type: 'checkbox', name: 'eula', checked: eula, onchange: (e: Event) => { eula = (e.target as HTMLInputElement).checked; render(); } }),
        h('span', {}, 'I have read and accept the Minecraft EULA')),
      h('p', { class: 'help' }, link('https://aka.ms/MinecraftEULA', 'Read the EULA')),
      h('p', { class: eula ? 'help' : 'warn' }, eula ? 'The server can start by itself.' : 'Without this, the server stops the first time it starts, until you edit eula.txt.')),
  ];
}

function doneView(d: Done): Child[] {
  return [
    heading('Your server.jar is ready', `${size(d.size)}. The server downloads the ${plural(d.mods, 'mod')} itself.`),
    h('p', { class: 'path box' }, d.file),
    h('div', { class: 'row' },
      h('button', { class: 'primary', onclick: () => api.showFile(d.file).catch((e) => tell(String(e))) }, icon('folder'), 'Show the file'),
      h('button', { onclick: () => { done = null; render(); } }, 'Export again'),
      h('button', { onclick: () => { plan = null; done = null; go('pack'); } }, 'Start another pack')),
    d.missing.length > 0 && h('section', { class: 'box' }, h('h2', {}, 'Add these yourself'), h('p', {}, 'Put them in the mods folder on the server. The links are in READ ME.md, next to the file.'), h('ul', {}, ...d.missing.map((m) => h('li', {}, m)))),
    d.warnings.length > 0 && h('section', { class: 'box' }, h('h2', {}, 'Worth checking'), h('ul', {}, ...d.warnings.map((w) => h('li', {}, w)))),
    uploadGuide(),
    logView(),
  ];
}

const uploadGuide = () => h('section', { class: 'guide' },
  h('h2', {}, 'Put it on a server'),
  h('ol', {},
    h('li', {}, 'Put ', h('code', {}, 'server.jar'), ' in an empty server folder.'),
    h('li', {}, 'Start it. On a hosting panel, press start. On your own computer, run ', h('code', {}, 'java -jar server.jar'), ' in that folder.'),
    h('li', {}, 'Wait a few minutes the first time, while it downloads the mods, the loader and Minecraft.')));

// ---------------------------------------------------------------- app settings

function settingsView(): Child[] {
  const result = h('p', { class: 'muted', 'aria-live': 'polite' });
  const say = (text: string) => { result.textContent = text; };
  // Buttons that cannot be undone ask once more, in place.
  const button = (text: string, job: () => Promise<string | void>, sure = '') => {
    const b = h('button', { onblur: () => { if (sure) b.textContent = text; }, onclick: async () => {
      if (sure && b.textContent !== sure) { b.textContent = sure; return; }
      b.textContent = text;
      b.disabled = true;
      say('Working…');
      try { say((await job()) ?? ''); } catch (e) { say(String(e)); } finally { b.disabled = false; }
    } }, text);
    return b;
  };
  const cache = h('p', { class: 'muted path' }, 'Checking…');
  const measure = () => api.cacheInfo().then((c) => { cache.textContent = `${size(c.size)} of downloads kept in ${c.path}`; });
  void measure();
  const withKey = h('input', { type: 'checkbox', name: 'with-key' });
  return [
    heading('App settings'), error(),
    group(start, 'Appearance', change),
    group(start, 'Downloads', change,
      start.keyFromEnvironment && h('p', { class: 'help' }, 'A key from CURSEFORGE_API_KEY is being used instead of the one above.'),
      h('p', { class: 'help' }, link('https://console.curseforge.com/', 'Get a free CurseForge key')),
      h('div', { class: 'row' }, button('Delete downloads', async () => { await api.clearCache(); await measure(); return 'Deleted.'; }, 'Click again to delete'), cache)),
    group(start, 'Updates', change,
      h('div', { class: 'row' },
        button('Refresh versions', async () => `The newest Minecraft version is ${await api.refreshVersions()}.`),
        button('Update the mod list', async () => ((await api.updateData()) ? 'The mod list was updated.' : 'The mod list is already up to date.')),
        button('Check for an app update', async () => { const u = await api.checkUpdate(); if (u) offerUpdate(u); return u ? `Version ${u.version} is available.` : 'You have the newest version.'; }))),
    h('section', { class: 'group' }, h('h2', {}, 'Your settings'),
      h('div', { class: 'row' },
        button('Save to a file…', async () => ((await api.exportSettings(withKey.checked)) ? 'Saved.' : '')),
        button('Load from a file…', async () => {
          const r = await api.importSettings();
          if (!r) return '';
          start.settings = r.settings; modsChanged = true; applyTheme(); render();
          tell(r.skipped.length ? `Loaded, except: ${r.skipped.join(' ')}` : 'Settings loaded.');
        }),
        button('Reset to defaults', async () => { start.settings = await api.resetSettings(); modsChanged = true; applyTheme(); render(); tell('Settings are back to their defaults. Your CurseForge key was kept.'); }, 'Click again to reset')),
      h('label', { class: 'check' }, withKey, h('span', {}, 'Include my CurseForge key when saving to a file'))),
    h('section', { class: 'group' }, h('h2', {}, 'Welcome'), h('div', { class: 'row' }, h('button', { onclick: () => welcome() }, 'Replay intro and walkthrough'))),
    result,
  ];
}

// ---------------------------------------------------------------- help

const helpView = (): Child[] => [
  heading('Help', `Pack Creator Studio ${start.version}`),
  uploadGuide(),
  h('section', { class: 'guide' }, h('h2', {}, 'CurseForge packs'),
    h('p', {}, 'These packs only list mod numbers, so downloading them needs a free API key from CurseForge. Add yours in the app settings. Some authors only allow downloads from the CurseForge website, so those mods always need to be added by hand.')),
  h('section', { class: 'guide' }, h('h2', {}, 'When a server will not start'),
    h('p', {}, 'Look at the last lines of its log. A client-only mod that slipped through is the usual cause: untick it in the Mods step and export again. If a kept mod asks for one that was left out, tick that one.')),
  h('section', { class: 'guide' }, h('h2', {}, 'About'),
    h('p', {}, 'Made by ', link('https://github.com/JackTheAsussieFarmerGamer', 'Jack The Aussie Farmer Gamer'), '. Free and open source under GPL-3.0.'),
    h('p', {}, link(start.repo, 'Source code'), ' ', reportLink('Report a problem')),
    h('p', {}, 'The pixel font is ', link('https://github.com/scfried/soft-type-jersey', 'Jersey 10'), ', under the SIL Open Font License.'),
    h('p', { class: 'muted' }, 'Not affiliated with Mojang, Microsoft, Modrinth or CurseForge.'),
    h('div', { class: 'row' }, h('button', { onclick: () => whatsNew() }, 'What’s new'), h('button', { onclick: () => welcome() }, 'Replay intro and walkthrough'))),
];

// ---------------------------------------------------------------- starting up

const dark = matchMedia('(prefers-color-scheme: dark)');
function applyTheme() {
  const theme = start.settings.theme === 'system' ? (dark.matches ? 'dark' : 'light') : String(start.settings.theme);
  document.documentElement.dataset.theme = theme;
}

async function welcome() {
  await playIntro();
  await playTour((to) => { page = to as Page; render(); });
  start.settings = await api.setSetting('seen_intro', true);
}

const CHANGES = [['major', 'Major'], ['new', 'New'], ['fixes', 'Small bug fixes']] as const;

/** Pops up once for each version, and again from the Help screen. */
async function whatsNew() {
  start.settings = await api.setSetting('seen_version', start.version);
  const notes = start.whatsNew;
  if (!notes) return;
  const box = h('dialog', { class: 'window', 'aria-labelledby': 'whats-new' },
    h('h1', { id: 'whats-new' }, `What’s new in ${start.version}`),
    h('div', { class: 'changes', tabIndex: 0 }, ...CHANGES.filter(([kind]) => notes[kind].length).map(([kind, name]) =>
      h('section', { class: kind }, h('h2', {}, name), h('ul', { class: 'notes' }, ...notes[kind].map((change) => h('li', {}, change)))))),
    h('div', { class: 'row' },
      h('p', { class: 'grow muted' }, 'Something not working? ', reportLink('Report a problem'), ' so it can be fixed.'),
      h('button', { class: 'primary', autofocus: true, onclick: () => box.close() }, 'Got it')));
  document.body.append(box);
  box.showModal();
  await new Promise((closed) => box.addEventListener('close', closed, { once: true }));
  box.remove();
}

function offerUpdate(u: { version: string; page: string; oneClick: boolean }) {
  tell(`Version ${u.version} is available.`,
    u.oneClick
      ? h('button', { class: 'primary', onclick: () => { tell('Updating. The app will restart.'); api.installUpdate().catch((e) => tell(String(e), link(u.page, 'Download it'))); } }, 'Update now')
      : link(u.page, 'Download it'),
    h('button', { class: 'quiet', onclick: async () => { notice.hidden = true; start.settings = await api.setSetting('dismissed_update', u.version); } }, 'Skip this version'));
}

/** Quiet checks on start and once a day. Being offline is not worth a message. */
async function backgroundChecks() {
  const quiet = async (key: string, job: () => Promise<void>) => { if (start.settings[key]) await job().catch(() => {}); };
  await Promise.all([
    quiet('refresh_versions', async () => { await api.minecraftVersions(); }),
    quiet('update_data', async () => { if (await api.updateData()) tell('The client-only mod list was updated.'); }),
    quiet('update_app', async () => {
      const u = await api.checkUpdate();
      if (u && u.version !== start.settings.dismissed_update) offerUpdate(u);
    }),
  ]);
}

async function dropped(paths: string[]) {
  if (busy || !paths.length || document.querySelector('.intro')) return;
  document.querySelector('dialog')?.close();
  const jars = paths.filter((p) => p.toLowerCase().endsWith('.jar'));
  if (jars.length && plan) { page = 'mods'; await addMods(jars); }
  else if (jars.length) { problem = 'That is a single mod. Drop the whole modpack first.'; go('pack'); }
  else await load(paths[0]);
}

async function run() {
  start = await api.start();
  applyTheme();
  dark.addEventListener('change', applyTheme);
  app.append(h('a', { class: 'skip', href: '#main' }, 'Skip to the content'), header, notice, main, footer);
  // Leaving a settings screen is when the mod list gets worked out again.
  new MutationObserver(() => { if (!busy && page !== 'options' && page !== 'settings') void replanIfNeeded(); }).observe(main, { childList: true });
  render();
  await getCurrentWindow().show();

  await listen<Progress>('progress', (e) => onProgress(e.payload));
  await listen<{ paths: string[] }>('tauri://drag-drop', (e) => { document.body.classList.remove('dropping'); void dropped(e.payload.paths); });
  await listen('tauri://drag-enter', () => document.body.classList.add('dropping'));
  await listen('tauri://drag-leave', () => document.body.classList.remove('dropping'));

  if (!start.settings.seen_intro) await welcome();
  if (start.settings.seen_version !== start.version) await whatsNew();
  if (start.openWith) void load(start.openWith);
  void backgroundChecks();
  setInterval(backgroundChecks, 24 * 60 * 60 * 1000);
}

void run();
