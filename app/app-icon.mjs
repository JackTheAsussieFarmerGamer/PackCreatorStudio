// Draws the app icon from the same block as the interface: node app-icon.mjs > app-icon.svg
const W = 20, H = 11, D = 23, GRASS = ['#7cc96a', '#57a348', '#468a3a'], DIRT = ['#9a7150', '#8a6242', '#6d4c33'];
let out = '';
for (let z = 0; z < 3; z++) for (let x = 0; x < 3; x++) for (let y = 0; y < 3; y++) {
  const cx = 70 + (x - y) * W, cy = 60 + (x + y) * H - z * D, [top, left, right] = z === 2 ? GRASS : DIRT;
  const face = (fill, pts) => { out += `<polygon fill="${fill}" points="${pts.map((p) => p.join(',')).join(' ')}"/>`; };
  face(top, [[cx, cy - H], [cx + W, cy], [cx, cy + H], [cx - W, cy]]);
  face(left, [[cx - W, cy], [cx, cy + H], [cx, cy + H + D], [cx - W, cy + D]]);
  face(right, [[cx + W, cy], [cx, cy + H], [cx, cy + H + D], [cx + W, cy + D]]);
  if (z === 1 && y === 2) face(GRASS[1], [[cx - W, cy], [cx - W / 2, cy + H / 2], [cx - W / 2, cy + H / 2 + 8], [cx - W, cy + 8]]);
  if (z === 1 && x === 2) face(GRASS[2], [[cx + W, cy], [cx + W / 2, cy + H / 2], [cx + W / 2, cy + H / 2 + 8], [cx + W, cy + 8]]);
}
console.log(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="-1 0 142 142" width="1024" height="1024">${out}</svg>`);
