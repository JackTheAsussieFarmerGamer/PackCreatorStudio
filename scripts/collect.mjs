#!/usr/bin/env node
// Copies the finished downloads to out/ under names that stay the same in every
// release, so the links in the README keep working.  node scripts/collect.mjs linux
import { copyFileSync, existsSync, mkdirSync, readdirSync } from 'node:fs';
import { join } from 'node:path';

const system = process.argv[2];
const target = join(process.env.CARGO_TARGET_DIR ?? 'target', 'release');
const bundle = join(target, 'bundle');
const only = (folder, ending) => {
  const found = readdirSync(join(bundle, folder)).filter((f) => f.endsWith(ending));
  if (found.length !== 1) throw new Error(`Expected one ${ending} in ${folder}, found ${found.length}`);
  return join(bundle, folder, found[0]);
};
const files = {
  linux: () => ({
    'PackCreatorStudio-linux.AppImage': only('appimage', '.AppImage'),
    'PackCreatorStudio-linux.deb': only('deb', '.deb'),
    'PackCreatorStudio-linux.rpm': only('rpm', '.rpm'),
    'packstudio-cli-linux': join(target, 'packstudio'),
  }),
  windows: () => ({
    'PackCreatorStudio-windows-setup.exe': only('nsis', '.exe'),
    'PackCreatorStudio-windows-portable.exe': join(target, 'pack-creator-studio.exe'),
    'packstudio-cli-windows.exe': join(target, 'packstudio.exe'),
  }),
  macos: () => ({
    'PackCreatorStudio-macos.dmg': only('dmg', '.dmg'),
    ...(existsSync(join(bundle, 'macos', 'Pack Creator Studio.app.tar.gz')) && { 'PackCreatorStudio-macos.app.tar.gz': only('macos', '.app.tar.gz') }),
    'packstudio-cli-macos': join(target, 'packstudio'),
  }),
}[system]();

mkdirSync('out', { recursive: true });
for (const [name, from] of Object.entries(files)) {
  copyFileSync(from, join('out', name));
  if (existsSync(`${from}.sig`)) copyFileSync(`${from}.sig`, join('out', `${name}.sig`));
  console.log(name);
}
