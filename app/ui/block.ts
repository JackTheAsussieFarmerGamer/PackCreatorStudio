// The grass block: the logo, and the animation that builds it.
import { svg } from './dom';

const GRASS = ['#7cc96a', '#57a348', '#468a3a'];
const DIRT = ['#9a7150', '#8a6242', '#6d4c33'];
const W = 20; // half the width of a small cube
const H = 11; // half the height of its top face
const D = 23; // how tall its sides are

/** One small cube of the 3x3x3 block, at a grid position. */
function cube(x: number, y: number, z: number): SVGElement {
  const cx = 70 + (x - y) * W;
  const cy = 60 + (x + y) * H - z * D;
  const [top, left, right] = z === 2 ? GRASS : DIRT;
  const face = (fill: string, points: number[][]) => svg('polygon', { fill, points: points.map((p) => p.join(',')).join(' ') });
  const group = svg('g', {},
    face(top, [[cx, cy - H], [cx + W, cy], [cx, cy + H], [cx - W, cy]]),
    face(left, [[cx - W, cy], [cx, cy + H], [cx, cy + H + D], [cx - W, cy + D]]),
    face(right, [[cx + W, cy], [cx, cy + H], [cx, cy + H + D], [cx + W, cy + D]]));
  // Uneven grass hanging over the dirt, two pixels wide like the game's.
  if (z === 1) {
    if (y === 2) group.append(face(GRASS[1], [[cx - W, cy], [cx - W / 2, cy + H / 2], [cx - W / 2, cy + H / 2 + 8], [cx - W, cy + 8]]));
    if (x === 2) group.append(face(GRASS[2], [[cx + W, cy], [cx + W / 2, cy + H / 2], [cx + W / 2, cy + H / 2 + 8], [cx + W, cy + 8]]));
  }
  return group;
}

export function block(): { image: SVGElement; cubes: SVGElement[] } {
  const cubes: SVGElement[] = [];
  // Back to front and bottom to top, so nearer cubes cover the ones behind.
  for (let z = 0; z < 3; z++) for (let x = 0; x < 3; x++) for (let y = 0; y < 3; y++) cubes.push(cube(x, y, z));
  return { image: svg('svg', { viewBox: '8 0 124 142', 'aria-hidden': 'true' }, ...cubes), cubes };
}
