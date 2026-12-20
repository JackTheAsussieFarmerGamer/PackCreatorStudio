// Settings controls, made from data/settings.json.
import { api, type Definition, type Start, type Value } from './api';
import { h, type Child } from './dom';

export function field(start: Start, d: Definition, change: (value: Value) => Promise<void>): HTMLElement {
  const id = `setting-${d.key}`;
  const value = start.settings[d.key];
  const help = d.help ? h('p', { class: 'help', id: `${id}-help` }, d.help) : null;
  const problem = h('p', { class: 'problem', 'aria-live': 'polite' });
  const save = async (next: Value) => {
    try {
      await change(next);
      problem.textContent = '';
    } catch (error) {
      problem.textContent = String(error);
    }
  };
  const common = { id, name: d.key, 'aria-describedby': help ? `${id}-help` : undefined };

  if (d.type === 'bool') {
    return h('div', { class: 'field' },
      h('label', { class: 'check' },
        h('input', { ...common, type: 'checkbox', checked: value === true, onchange: (e: Event) => save((e.target as HTMLInputElement).checked) }),
        h('span', {}, d.label)),
      help, problem);
  }

  let control: Child;
  if (d.type === 'choice' || d.type === 'preset') {
    const options = d.type === 'preset' ? Object.entries(start.presets).map(([key, p]) => [key, p.name]) : Object.entries(d.options);
    control = h('select', { ...common, onchange: (e: Event) => save((e.target as HTMLSelectElement).value) },
      ...options.map(([key, name]) => h('option', { value: key, selected: key === value }, name)));
  } else if (d.type === 'number') {
    control = h('input', { ...common, type: 'number', value: String(value), min: String(d.min), max: String(d.max), step: String(d.step ?? 1),
      onchange: (e: Event) => {
        const input = e.target as HTMLInputElement;
        const next = Math.round(input.valueAsNumber);
        if (Number.isNaN(next) || next < d.min! || next > d.max!) problem.textContent = `Enter a number from ${d.min} to ${d.max}.`;
        else void save(next);
      } });
  } else {
    const input = h('input', { ...common, type: d.type === 'secret' ? 'password' : 'text', value: String(value), spellcheck: false, autocomplete: 'off',
      placeholder: d.key === 'output_folder' ? start.downloads : undefined,
      onchange: (e: Event) => save((e.target as HTMLInputElement).value.trim()) });
    control = input;
    if (d.type === 'folder') {
      control = h('div', { class: 'row' }, input, h('button', { onclick: async () => {
        const [path] = await api.pick('folder');
        if (path) { input.value = path; await save(path); }
      } }, 'Browse…'));
    } else if (d.type === 'secret') {
      const toggle = h('button', { 'aria-pressed': 'false', onclick: () => {
        const hidden = input.type === 'password';
        input.type = hidden ? 'text' : 'password';
        toggle.textContent = hidden ? 'Hide' : 'Show';
        toggle.setAttribute('aria-pressed', String(hidden));
      } }, 'Show');
      control = h('div', { class: 'row' }, input, toggle);
    }
  }
  return h('div', { class: 'field' }, h('label', { htmlFor: id }, d.label), control, help, problem);
}

export function group(start: Start, name: string, change: (key: string, value: Value) => Promise<void>, ...extra: Child[]): HTMLElement {
  return h('section', { class: 'group' }, h('h2', {}, name),
    h('div', { class: 'fields' }, ...start.definitions.filter((d) => d.group === name).map((d) => field(start, d, (value) => change(d.key, value)))),
    ...extra);
}
