// The first-run welcome, and the optional tour after it.
import { api } from './api';
import { block } from './block';
import { h } from './dom';

const CREDIT = 'https://github.com/JackTheAsussieFarmerGamer';

/** Plays once, about four and a half seconds. Any click or key skips it. */
export function playIntro(): Promise<void> {
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const { image, cubes } = block();
  const title = h('h1', {}, 'Welcome to Pack Creator Studio');
  const credit = h('p', {}, 'Made by ', h('a', { href: CREDIT, onclick: (event: Event) => {
    event.preventDefault();
    event.stopPropagation();
    void api.openLink(CREDIT);
  } }, 'Jack The Aussie Farmer Gamer'));
  const overlay = h('div', { class: 'intro', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Welcome' },
    h('div', { class: 'intro-block' }, image), title, credit, h('button', { class: 'quiet' }, 'Skip'));
  document.body.append(overlay);
  document.getElementById('app')!.inert = true;
  overlay.querySelector('button')!.focus({ preventScroll: true });

  const ease = 'cubic-bezier(0.2, 0.9, 0.25, 1)';
  const appear = (element: Element, delay: number) =>
    element.animate([{ opacity: 0, transform: calm ? 'none' : 'translateY(14px)' }, { opacity: 1, transform: 'none' }],
      { duration: 600, delay: calm ? 0 : delay, easing: ease, fill: 'backwards' });
  if (!calm) {
    cubes.forEach((cube, index) => {
      cube.animate([{ transform: 'translateY(-150px)', opacity: 0 }, { opacity: 1, offset: 0.35 }, { transform: 'none', opacity: 1 }],
        { duration: 520, delay: 150 + index * 62, easing: 'cubic-bezier(0.3, 0, 0.35, 1)', fill: 'backwards' });
    });
    // The whole block settles once the last cube lands.
    image.animate([{ transform: 'none' }, { transform: 'scale(1.04, 0.94)' }, { transform: 'none' }], { duration: 320, delay: 2300, easing: 'ease-out' });
  }
  appear(title, 2250);
  appear(credit, 2750);

  return new Promise((finish) => {
    let ended = false;
    const end = () => {
      if (ended) return;
      ended = true;
      clearTimeout(timer);
      removeEventListener('keydown', key, true);
      const leave = overlay.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 220, easing: 'ease-out', fill: 'forwards' });
      const remove = () => {
        overlay.remove();
        document.getElementById('app')!.inert = false;
        finish();
      };
      leave.onfinish = remove;
    };
    // Tab and Enter still reach the credit link; every other key skips.
    const key = (event: KeyboardEvent) => {
      const onLink = document.activeElement instanceof HTMLAnchorElement && event.key === 'Enter';
      if (event.key === 'Tab' || event.key === 'Shift' || onLink) return;
      event.preventDefault();
      event.stopPropagation();
      end();
    };
    const timer = setTimeout(end, calm ? 3000 : 4800);
    overlay.addEventListener('click', end);
    addEventListener('keydown', key, true);
  });
}

const TOUR: { page: string; title: string; text: string }[] = [
  { page: 'pack', title: 'Drop in a pack', text: 'Drag in a Modrinth .mrpack or a CurseForge .zip. The name, Minecraft version and loader fill themselves in.' },
  { page: 'mods', title: 'Review the mods', text: 'Mods that only work on a player’s computer are removed, and each one says why. Change any you disagree with.' },
  { page: 'options', title: 'Check the settings', text: 'Choose where files get saved and which mods are left out. The defaults are fine for most packs.' },
  { page: 'export', title: 'Export server.jar', text: 'One button makes a single file and saves it to your Downloads folder.' },
  { page: 'export', title: 'Upload it and press start', text: 'Put server.jar in an empty server folder. When it starts, it downloads the mods and the loader by itself.' },
];

/** Shows each screen in turn. Nothing has to be followed. */
export function playTour(show: (page: string) => void): Promise<void> {
  return new Promise((finish) => {
    let step = 0;
    const card = h('section', { class: 'tour', role: 'dialog', 'aria-label': 'Walkthrough' });
    const end = () => {
      card.remove();
      removeEventListener('keydown', key);
      show('pack');
      finish();
    };
    const key = (event: KeyboardEvent) => { if (event.key === 'Escape') end(); };
    const draw = () => {
      const { page, title, text } = TOUR[step];
      const last = step === TOUR.length - 1;
      show(page);
      const next = h('button', { class: 'primary', onclick: () => { if (last) end(); else { step++; draw(); } } }, last ? 'Start' : 'Next');
      card.replaceChildren(
        h('h2', { 'aria-live': 'polite' }, title),
        h('p', {}, text),
        step === 0 ? h('p', { class: 'muted' }, 'This is just the usual way to use the app. You can skip it and do things in your own order.') : '',
        h('div', { class: 'row' },
          h('button', { class: 'quiet', onclick: end }, 'Skip'),
          h('span', { class: 'grow muted' }, `${step + 1} of ${TOUR.length}`),
          h('button', { disabled: step === 0, onclick: () => { step--; draw(); } }, 'Back'),
          next));
      next.focus({ preventScroll: true });
    };
    addEventListener('keydown', key);
    document.body.append(card);
    draw();
  });
}
