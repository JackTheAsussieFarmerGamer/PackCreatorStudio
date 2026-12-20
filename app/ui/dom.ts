// A few helpers instead of a framework. `h` builds an element:
//   h('button', { class: 'primary', onclick: save }, 'Save')
export type Child = Node | string | false | null | undefined;

export function h<K extends keyof HTMLElementTagNameMap>(
  tag: K, props: Record<string, unknown> = {}, ...children: Child[]
): HTMLElementTagNameMap[K] {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith('on')) element.addEventListener(name.slice(2), value as EventListener);
    else if (name in element && name !== 'list' && !name.includes('-')) (element as Record<string, unknown>)[name] = value;
    else element.setAttribute(name === 'class' ? 'class' : name, value === true ? '' : String(value));
  }
  element.append(...children.filter((c): c is Node | string => c !== false && c !== null && c !== undefined));
  return element;
}

const SVG = 'http://www.w3.org/2000/svg';

export function svg(tag: string, props: Record<string, string | number> = {}, ...children: Node[]): SVGElement {
  const element = document.createElementNS(SVG, tag);
  for (const [name, value] of Object.entries(props)) element.setAttribute(name, String(value));
  element.append(...children);
  return element;
}

// One set of icons, all drawn with the same 2px square-cornered line.
const ICONS: Record<string, string> = {
  settings: 'M4 7h9M17 7h3M4 17h3M11 17h9M13 4v6h4V4zM7 14v6h4v-6z',
  help: 'M4 4h16v16H4zM9 9V8h6v4h-3v2M12 16.5v1',
  link: 'M14 4h6v6M20 4l-9 9M10 5H4v15h15v-6',
  file: 'M6 3h8l5 5v13H6zM14 3v5h5',
  folder: 'M3 6h7l2 3h9v11H3z',
  check: 'M4 12l6 6L20 6',
};

export function icon(name: keyof typeof ICONS): SVGElement {
  return svg('svg', { viewBox: '0 0 24 24', width: 18, height: 18, class: 'icon', 'aria-hidden': 'true' }, svg('path', { d: ICONS[name] }));
}

export function size(bytes: number): string {
  const unit = bytes >= 1e9 ? ['gigabyte', 1e9] as const : bytes >= 1e6 ? ['megabyte', 1e6] as const : ['kilobyte', 1e3] as const;
  return new Intl.NumberFormat('en', { style: 'unit', unit: unit[0], maximumFractionDigits: bytes >= 1e9 ? 1 : 0 }).format(bytes / unit[1]);
}

export const plural = (count: number, one: string, many = `${one}s`) => `${new Intl.NumberFormat('en').format(count)} ${count === 1 ? one : many}`;
