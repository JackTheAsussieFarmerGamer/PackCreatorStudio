// Draws the dirt and grass behind the interface: node textures.mjs
// Our own 16 pixel tiles, not the game's. Each pixel is saved 4x4 so it stays sharp.
import { writeFileSync } from 'node:fs';
import { crc32, deflateSync } from 'node:zlib';

const SIZE = 16, SCALE = 4;
let seed = 7;
const random = () => ((seed = (seed * 48271) % 2147483647) / 2147483647);
const pick = (list) => list[Math.floor(random() * list.length)];
const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));

/** `pixel(x, y)` gives a colour, or null for see-through. */
function save(name, height, pixel) {
  const tile = Array.from({ length: height }, (_, y) => Array.from({ length: SIZE }, (_, x) => pixel(x, y)));
  const rows = [];
  for (let y = 0; y < height * SCALE; y++) {
    const row = [0];
    for (let x = 0; x < SIZE * SCALE; x++) {
      const colour = tile[Math.floor(y / SCALE)][Math.floor(x / SCALE)];
      row.push(...(colour ? [...rgb(colour), 255] : [0, 0, 0, 0]));
    }
    rows.push(Buffer.from(row));
  }
  const chunk = (type, data) => {
    const body = Buffer.concat([Buffer.from(type), data]);
    const [length, check] = [Buffer.alloc(4), Buffer.alloc(4)];
    length.writeUInt32BE(data.length);
    check.writeUInt32BE(crc32(body));
    return Buffer.concat([length, body, check]);
  };
  const head = Buffer.alloc(13);
  head.writeUInt32BE(SIZE * SCALE, 0);
  head.writeUInt32BE(height * SCALE, 4);
  head.set([8, 6, 0, 0, 0], 8);
  writeFileSync(new URL(`./ui/textures/${name}.png`, import.meta.url), Buffer.concat([
    Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk('IHDR', head), chunk('IDAT', deflateSync(Buffer.concat(rows), { level: 9 })), chunk('IEND', Buffer.alloc(0))]));
}

const DAY = ['#8f6848', '#8f6848', '#855f41', '#79553a', '#79553a', '#9c7453', '#6b4a32'];
const NIGHT = ['#2c231b', '#2c231b', '#292018', '#251d16', '#251d16', '#31271e', '#201913'];
save('dirt', SIZE, () => pick(DAY));
save('dirt-dark', SIZE, () => pick(NIGHT));
// Grass hanging over whatever is below it, a different length in each column.
const drop = Array.from({ length: SIZE }, () => 2 + Math.floor(random() * 3));
save('grass', 5, (x, y) => (y >= drop[x] ? null : y === drop[x] - 1 ? pick(['#468a3a', '#3f7d34']) : pick(['#57a348', '#62b052', '#7cc96a', '#57a348'])));
