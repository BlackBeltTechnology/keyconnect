// Packs PNG files into one .ico (PNG-compressed entries, supported since Windows Vista and by every browser).
// Usage: node ico.mjs <out.ico> <16.png> <32.png> <48.png> ...
import { readFileSync, writeFileSync } from "node:fs";

const [out, ...pngs] = process.argv.slice(2);
const images = pngs.map((p) => readFileSync(p));
const header = Buffer.alloc(6);
header.writeUInt16LE(0, 0); // reserved
header.writeUInt16LE(1, 2); // type: icon
header.writeUInt16LE(images.length, 4);
let offset = 6 + 16 * images.length;
const entries = images.map((png) => {
  const width = png.readUInt32BE(16); // IHDR
  const height = png.readUInt32BE(20);
  const e = Buffer.alloc(16);
  e.writeUInt8(width >= 256 ? 0 : width, 0);
  e.writeUInt8(height >= 256 ? 0 : height, 1);
  e.writeUInt16LE(1, 4); // colour planes
  e.writeUInt16LE(32, 6); // bits per pixel
  e.writeUInt32LE(png.length, 8);
  e.writeUInt32LE(offset, 12);
  offset += png.length;
  return e;
});
writeFileSync(out, Buffer.concat([header, ...entries, ...images]));
