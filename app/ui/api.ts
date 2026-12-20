// The commands in app/src-tauri/src/main.rs, with types.
import { invoke } from '@tauri-apps/api/core';

export type Value = string | number | boolean;
export type Settings = Record<string, Value>;

export interface Definition {
  key: string; group: string; label: string; help: string; default: Value;
  type: 'bool' | 'number' | 'choice' | 'text' | 'folder' | 'secret' | 'preset';
  options: Record<string, string>; min: number | null; max: number | null; step: number | null;
}

export interface Entry {
  id: string; title: string; path: string; decision: 'keep' | 'remove' | 'missing'; reason: string;
  client_only: boolean; by_user: boolean; page: string; size: number;
  suggestion: { title: string; file_name: string; page: string } | null;
}

export interface Plan {
  name: string; version: string; kind: 'modrinth' | 'curseforge' | 'archive' | 'folder';
  minecraft: string; loader: string; loader_version: string; stated_minecraft: boolean; stated_loader: boolean;
  entries: Entry[]; notes: string[];
}

export interface Start {
  version: string; repo: string; settings: Settings; definitions: Definition[]; downloads: string; keyFromEnvironment: boolean;
  openWith: string | null;
  presets: Record<string, { name: string; values: Record<string, string> }>; loaders: { id: string; name: string }[];
}

export interface Done {
  zip: string; size: number; report: string | null; folder: string | null; mods: number; removed: number;
  missing: string[]; warnings: string[]; java: number;
}

export type Progress =
  | { type: 'stage'; text: string }
  | { type: 'progress'; done: number; total: number; text: string }
  | { type: 'log'; level: 'info' | 'good' | 'warn' | 'error'; text: string };

export const api = {
  start: () => invoke<Start>('start'),
  setSetting: (key: string, value: Value) => invoke<Settings>('set_setting', { key, value }),
  resetSettings: () => invoke<Settings>('reset_settings'),
  exportSettings: (includeKey: boolean) => invoke<boolean>('export_settings', { includeKey }),
  importSettings: () => invoke<{ settings: Settings; skipped: string[] } | null>('import_settings'),
  pick: (kind: 'pack' | 'mods' | 'folder') => invoke<string[]>('pick', { kind }),
  openPack: (path: string) => invoke<Plan>('open_pack', { path }),
  replan: () => invoke<Plan | null>('replan'),
  choose: (id: string, keep: boolean) => invoke<Plan>('choose', { id, keep }),
  accept: (ids: string[]) => invoke<Plan>('accept', { ids }),
  addFiles: (paths: string[]) => invoke<{ plan: Plan; added: string[]; problems: string[] }>('add_files', { paths }),
  setTarget: (minecraft: string, loader: string, loaderVersion: string) => invoke<Plan>('set_target', { minecraft, loader, loaderVersion }),
  minecraftVersions: () => invoke<string[]>('minecraft_versions'),
  loaderVersions: (loader: string, minecraft: string) => invoke<{ version: string; stable: boolean }[]>('loader_versions', { loader, minecraft }),
  prepare: () => invoke<{ path: string; exists: boolean; java: { version: number; found: boolean; size: number } | null }>('prepare'),
  exportPack: (acceptEula: boolean, replace: boolean, allowJava: boolean) => invoke<Done>('export_pack', { acceptEula, replace, allowJava }),
  cancel: () => invoke<void>('cancel'),
  refreshVersions: () => invoke<string>('refresh_versions'),
  updateData: () => invoke<boolean>('update_data'),
  checkUpdate: () => invoke<{ version: string; page: string; oneClick: boolean } | null>('check_update'),
  installUpdate: () => invoke<void>('install_update'),
  openLink: (url: string) => invoke<void>('open_link', { url }),
  showFile: (path: string) => invoke<void>('show_file', { path }),
  cacheInfo: () => invoke<{ size: number; path: string }>('cache_info'),
  clearCache: () => invoke<void>('clear_cache'),
};
