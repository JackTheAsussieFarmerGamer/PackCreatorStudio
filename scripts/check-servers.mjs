#!/usr/bin/env node
// Proves that exported files really start. For each loader and Minecraft version it exports a
// small pack, puts server.jar alone in an empty folder, runs it the way a hosting panel does,
// and waits for Minecraft to say "Done". Then it starts it again, which must not set up anything.
//
//   node scripts/check-servers.mjs [--cli path] [--jobs 2] [--java path] [--latest] [--only fabric:1.21.1,forge:1.7.10]
//   node scripts/check-servers.mjs --pack some.mrpack [--flags '--remove some-mod']
//
// Needs any Java. Running this accepts the Minecraft EULA (https://aka.ms/MinecraftEULA) for the test servers.
import { execFileSync, spawn } from 'node:child_process';
import { copyFileSync, cpSync, existsSync, mkdirSync, mkdtempSync, readdirSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { createInterface } from 'node:readline';

const option = (name, fallback) => {
  const at = process.argv.indexOf(`--${name}`);
  return at < 0 ? fallback : process.argv[at + 1];
};
const cli = resolve(option('cli', 'target/release/packstudio'));
const jobs = Number(option('jobs', 2));
const java = option('java', 'java');
const memory = option('memory', '1536');
const home = resolve(option('home', join(tmpdir(), 'packstudio-check')));
const env = { ...process.env, PACKSTUDIO_HOME: home };
mkdirSync(home, { recursive: true });

const about = (minecraft) =>
  JSON.parse(execFileSync(cli, ['versions', '--json', ...(minecraft ? [minecraft] : [])], { env, stdio: ['ignore', 'pipe', 'inherit'] }));

const pack = option('pack');
const latest = pack ? '' : about().minecraft;
const versions = process.argv.includes('--latest') ? [latest] : ['1.7.10', '1.12.2', '1.16.5', '1.20.1', '1.21.1', latest];
const wanted = pack ? [pack] : option('only')?.split(',') ?? versions.flatMap((minecraft) =>
  Object.entries(about(minecraft).loaders).filter(([, version]) => version).map(([loader]) => `${loader}:${minecraft}`));

const run = (program, args, options = {}) => new Promise((done, fail) => {
  const child = spawn(program, args, { env, stdio: ['ignore', 'ignore', 'pipe'], ...options });
  let text = '';
  child.stderr.on('data', (data) => { text += data; });
  child.on('close', (code) => (code ? fail(new Error(text.slice(-1500))) : done()));
});

// Resolves with the log when the server came up. Rejects when it exits first or takes too long.
const start = (cwd) => new Promise((done, fail) => {
  const child = spawn(java, ['-Xms128M', `-Xmx${memory}M`, '-jar', 'server.jar', 'nogui'], { cwd, stdio: 'pipe', detached: true });
  const lines = [];
  let up = false;
  const stop = () => { try { process.kill(-child.pid, 'SIGKILL'); } catch { /* already gone */ } };
  const timer = setTimeout(stop, 10 * 60_000);
  const read = (line) => {
    lines.push(line);
    if (!up && /Done \([\d.,]+ ?s\)!/.test(line)) {
      up = true;
      child.stdin.write('stop\n');
    }
  };
  createInterface({ input: child.stdout }).on('line', read);
  createInterface({ input: child.stderr }).on('line', read);
  child.stdin.on('error', () => {});
  child.on('close', () => {
    clearTimeout(timer);
    stop();
    if (up) return done(lines);
    const errors = lines.filter((l) => /error|exception|requires|caused by/i.test(l)).slice(0, 12);
    fail(new Error([...errors, '...', ...lines.slice(-20)].join('\n')));
  });
});

let port = 25600;
async function check(name) {
  const work = mkdtempSync(join(tmpdir(), 'packstudio-server-'));
  const began = Date.now();
  try {
    let source = pack;
    const flags = option('flags')?.split(' ') ?? [];
    if (!pack) {
      const [loader, minecraft] = name.split(':');
      source = join(work, 'pack');
      mkdirSync(join(source, 'config'), { recursive: true });
      writeFileSync(join(source, 'config', 'test.txt'), 'hello');
      writeFileSync(join(source, 'server.properties'), `server-port=${port++}\nlevel-type=${minecraft === latest ? 'minecraft\\:flat' : 'FLAT'}\nonline-mode=false\n`);
      flags.push('--minecraft', minecraft, '--loader', loader);
    }
    const jar = join(work, 'export', 'server.jar');
    await run(cli, ['convert', source, '-o', jar, '--accept-eula', '--build-report', 'off', ...flags]);
    const server = join(work, 'server');
    // Copies of Java are kept between checks. A real server downloads its own.
    const kept = join(home, 'java');
    const own = join(server, '.packstudio', 'java');
    mkdirSync(join(server, '.packstudio'), { recursive: true });
    if (existsSync(kept)) cpSync(kept, own, { recursive: true, verbatimSymlinks: true });
    copyFileSync(jar, join(server, 'server.jar'));
    await start(server);
    const first = Math.round((Date.now() - began) / 1000);
    if (!pack && !existsSync(join(server, 'config', 'test.txt'))) throw new Error('The pack\'s files were not unpacked.');
    const again = (await start(server)).filter((l) => /Setting up|Getting/.test(l) && l.includes('Pack Creator Studio'));
    if (again.length) throw new Error(`The second start set things up again: ${again[0]}`);
    for (const version of existsSync(own) ? readdirSync(own) : []) {
      mkdirSync(kept, { recursive: true });
      if (!existsSync(join(kept, version))) try { renameSync(join(own, version), join(kept, version)); } catch { /* another check kept it first */ }
    }
    console.log(`ok    ${name}  ${first}s`);
    return true;
  } catch (error) {
    console.log(`FAIL  ${name}\n${error.message.replace(/^/gm, '      ')}`);
    return false;
  } finally {
    rmSync(work, { recursive: true, force: true });
  }
}

const queue = [...wanted];
let failed = 0;
await Promise.all(Array.from({ length: jobs }, async () => {
  while (queue.length) if (!await check(queue.shift())) failed++;
}));
console.log(`${wanted.length - failed} of ${wanted.length} started.`);
process.exit(failed ? 1 : 0);
