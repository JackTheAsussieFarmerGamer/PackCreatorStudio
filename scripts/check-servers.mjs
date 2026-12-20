#!/usr/bin/env node
// Proves that exported zips really start. For each loader and Minecraft version it
// exports a small pack, unpacks it into an empty folder, runs the server the way a
// hosting panel does, and waits for Minecraft to say "Done".
//
//   node scripts/check-servers.mjs [--cli path] [--jobs 2] [--latest] [--only fabric:1.21.1,forge:1.7.10:first_boot]
//
// Running this accepts the Minecraft EULA (https://aka.ms/MinecraftEULA) for the test servers.
import { execFileSync, spawn } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { createInterface } from 'node:readline';

const option = (name, fallback) => {
  const at = process.argv.indexOf(`--${name}`);
  return at < 0 ? fallback : process.argv[at + 1];
};
const cli = resolve(option('cli', 'target/release/packstudio'));
const jobs = Number(option('jobs', 2));
const home = resolve(option('home', join(tmpdir(), 'packstudio-check')));
const env = { ...process.env, PACKSTUDIO_HOME: home };
mkdirSync(home, { recursive: true });

const about = (minecraft) =>
  JSON.parse(execFileSync(cli, ['versions', '--json', ...(minecraft ? [minecraft] : [])], { env, stdio: ['ignore', 'pipe', 'inherit'] }));

const latest = about().minecraft;
const versions = process.argv.includes('--latest') ? [latest] : ['1.7.10', '1.12.2', '1.16.5', '1.20.1', '1.21.1', latest];
const wanted = option('only')?.split(',') ?? versions.flatMap((minecraft) =>
  Object.entries(about(minecraft).loaders).filter(([, version]) => version).map(([loader]) => `${loader}:${minecraft}`));

const findJava = (folder) => {
  for (const entry of readdirSync(folder, { withFileTypes: true, recursive: true })) {
    if (entry.isFile() && entry.name === 'java' && entry.parentPath.endsWith('/bin')) return join(entry.parentPath, entry.name);
  }
  throw new Error('Java was not downloaded');
};

const run = (program, args, options = {}) => new Promise((done, fail) => {
  const child = spawn(program, args, { env, stdio: ['ignore', 'ignore', 'pipe'], ...options });
  let text = '';
  child.stderr.on('data', (data) => { text += data; });
  child.on('close', (code) => (code ? fail(new Error(text.slice(-1500))) : done()));
});

// Resolves when the server is up. Rejects when it exits first or takes too long.
const start = (program, args, cwd) => new Promise((done, fail) => {
  const child = spawn(program, args, { cwd, stdio: 'pipe', detached: true });
  const last = [];
  let up = false;
  const stop = () => { try { process.kill(-child.pid, 'SIGKILL'); } catch { /* already gone */ } };
  const timer = setTimeout(stop, 8 * 60_000);
  const read = (line) => {
    last.push(line);
    if (last.length > 30) last.shift();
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
    if (up) done(); else fail(new Error(last.join('\n')));
  });
});

let port = 25600;
async function check(name) {
  const [loader, minecraft, mode = 'export'] = name.split(':');
  const work = mkdtempSync(join(tmpdir(), 'packstudio-server-'));
  const began = Date.now();
  try {
    const pack = join(work, 'pack');
    mkdirSync(join(pack, 'config'), { recursive: true });
    writeFileSync(join(pack, 'config', 'test.txt'), 'hello');
    writeFileSync(join(pack, 'server.properties'), `server-port=${port++}\nlevel-type=${minecraft === latest ? 'minecraft\\:flat' : 'FLAT'}\nonline-mode=false\n`);
    const zip = join(work, 'server.zip');
    await run(cli, ['convert', pack, '-o', zip, '--minecraft', minecraft, '--loader', loader, '--install-mode', mode,
      '--accept-eula', '--allow-java-download', '--memory-mb', '1536', '--build-report', 'off']);
    const server = join(work, 'server');
    execFileSync('unzip', ['-q', zip, '-d', server]);
    const { java } = about(minecraft);
    let folder = join(home, 'cache', 'java', String(java));
    if (!existsSync(folder)) {
      // First-boot exports never need Java themselves, so borrow the copy another check downloaded.
      await run(cli, ['convert', pack, '-o', join(work, 'java.zip'), '--minecraft', minecraft, '--loader', 'forge', '--allow-java-download', '--build-report', 'off']);
      folder = join(home, 'cache', 'java', String(java));
    }
    const program = findJava(folder);
    // Where server.jar cannot install the loader by itself, the start script has to.
    if (existsSync(join(server, 'server.jar'))) await start(program, ['-Xms128M', '-Xmx1536M', '-jar', 'server.jar', 'nogui'], server);
    else await start('bash', ['-c', `sed -i 's#^JAVA=.*#JAVA="${program}"#' start.sh && exec ./start.sh`], server);
    console.log(`ok    ${name}  ${Math.round((Date.now() - began) / 1000)}s`);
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
