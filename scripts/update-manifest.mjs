#!/usr/bin/env node
// Writes latest.json, which installed apps read to update themselves.
// Does nothing when the release was not signed.  node scripts/update-manifest.mjs out v3.0.0
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

const [folder, tag] = process.argv.slice(2);
const names = {
  'linux-x86_64': 'PackCreatorStudio-linux.AppImage',
  'windows-x86_64': 'PackCreatorStudio-windows-setup.exe',
  'darwin-aarch64': 'PackCreatorStudio-macos.app.tar.gz',
};
const platforms = {};
for (const [platform, name] of Object.entries(names)) {
  const signature = join(folder, `${name}.sig`);
  if (!existsSync(signature)) continue;
  platforms[platform] = {
    signature: readFileSync(signature, 'utf8').trim(),
    url: `https://github.com/JackTheAsussieFarmerGamer/PackCreatorStudio/releases/download/${tag}/${name}`,
  };
}
if (Object.keys(platforms).length) {
  writeFileSync(join(folder, 'latest.json'), JSON.stringify({ version: tag.replace(/^v/, ''), platforms }, null, 2));
} else {
  console.log('Not signed, so there is no latest.json. Apps will link to the download page.');
}
