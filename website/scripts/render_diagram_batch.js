#!/usr/bin/env node
/** Batch-render root abstract SVGs to PNGs for the OG card redesign. */
const fs = require('fs');
const path = require('path');
const sharp = require('sharp');

const [, , manifestPath, outDir] = process.argv;
if (!manifestPath || !outDir) {
  console.error('usage: node render_diagram_batch.js <manifest.json> <out-dir>');
  process.exit(2);
}
const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
fs.mkdirSync(outDir, { recursive: true });

(async () => {
  const entries = Object.entries(manifest);
  const CONCURRENCY = 8;
  let cursor = 0;
  async function worker() {
    while (cursor < entries.length) {
      const [slug, svg] = entries[cursor++];
      await sharp(svg, { density: 180 })
        .resize(860, 484, { fit: 'fill', background: '#ffffff' })
        .png()
        .toFile(path.join(outDir, slug + '.png'));
    }
  }
  await Promise.all(Array.from({ length: Math.min(CONCURRENCY, entries.length) }, worker));
  console.log('rendered', entries.length, 'graphics ->', outDir);
})().catch(e => { console.error('FAIL', e); process.exit(1); });
