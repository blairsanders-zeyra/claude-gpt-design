// Render design files and save what they look like.
//
// Two ways to run it:
//
// 1. By hand, for Claude checking GPT's work (files are opened straight from disk):
//      node shot.mjs <file.html|.svg> [more ...]
//    Writes <folder of the file>/shots/<name>-desktop.png and -phone.png.
//
// 2. From gpt_design.py's render service, for GPT looking at its own drafts:
//      node shot.mjs --base http://127.0.0.1:<port> --out <job>/shots <relative path> [more ...]
//    The page is loaded from the job's own little web server, and the browser is shut off from
//    everything else: no files on disk, no other local ports, no other hosts on the network.
//    Only that server and Google Fonts can be reached. GPT writes these pages, and GPT must
//    never be able to see anything outside its job folder through a screenshot.
//
// Desktop is 1440 wide, tablet 768, phone 390, full page. A long page is also cut into parts at
// each width (<name>-<width>-part-N.png) so the detail survives being looked at.
import { createRequire } from 'node:module';
import path from 'node:path';
import fs from 'node:fs';
import os from 'node:os';

const require = createRequire(path.join(os.homedir(), '.local/share/gpt-design/node_modules/'));
const { chromium } = require('playwright');

const args = process.argv.slice(2);
let base = null;
let outDir = null;
const files = [];
for (let i = 0; i < args.length; i++) {
  if (args[i] === '--base') base = args[++i].replace(/\/+$/, '');
  else if (args[i] === '--out') outDir = args[++i];
  else files.push(args[i]);
}
if (!files.length || (base && !outDir)) {
  console.error('usage: shot.mjs <file> [more ...]   or   shot.mjs --base <url> --out <dir> <relative path> [more ...]');
  process.exit(2);
}

const FONT_HOSTS = ['fonts.googleapis.com', 'fonts.gstatic.com'];
const sizes = [
  { name: 'desktop', width: 1440, height: 900, scale: 1 },
  { name: 'tablet', width: 768, height: 1024, scale: 1 },
  { name: 'phone', width: 390, height: 844, scale: 2 },
];

const launch = {};
let allowed = null;
if (base) {
  const u = new URL(base);
  allowed = (url) => {
    let t;
    try { t = new URL(url); } catch { return false; }
    if (t.protocol === 'data:' || t.protocol === 'blob:' || t.protocol === 'about:') return true;
    if (t.protocol === 'http:' && t.hostname === u.hostname && t.port === u.port) return true;
    return t.protocol === 'https:' && FONT_HOSTS.includes(t.hostname);
  };
  // Second wall, below the page: every request that isn't to the job's server or Google Fonts
  // is sent to a proxy that doesn't exist. <-loopback> removes Chrome's free pass for localhost.
  launch.args = [
    '--proxy-server=http://127.0.0.1:9',
    `--proxy-bypass-list=<-loopback>;${u.hostname}:${u.port};${FONT_HOSTS.join(';')}`,
  ];
}

const browser = await chromium.launch(launch);
let failed = 0;
for (const file of files) {
  let url, dir, stem;
  if (base) {
    const rel = file.replace(/^\/+/, '');
    url = base + '/' + rel.split('/').map(encodeURIComponent).join('/');
    dir = outDir;
    stem = rel.replace(/\.[^./]+$/, '').replace(/[\/\\]+/g, '-');
  } else {
    const full = path.resolve(file);
    if (!fs.existsSync(full)) {
      console.error('missing: ' + full);
      failed++;
      continue;
    }
    url = 'file://' + full;
    dir = path.join(path.dirname(full), 'shots');
    stem = path.basename(full).replace(/\.[^.]+$/, '');
  }
  fs.mkdirSync(dir, { recursive: true });
  for (const s of sizes) {
    const context = await browser.newContext({
      viewport: { width: s.width, height: s.height },
      deviceScaleFactor: s.scale,
      serviceWorkers: 'block',
    });
    const notes = [];
    if (allowed) {
      await context.route('**/*', (route) => {
        const target = route.request().url();
        if (allowed(target)) return route.continue();
        notes.push('blocked ' + target.slice(0, 120));
        return route.abort();
      });
    }
    const page = await context.newPage();
    page.on('pageerror', (e) => notes.push('page error: ' + String(e).slice(0, 200)));
    // A bare .svg document can hang Chrome's screenshot, so an SVG is shown inside a plain page.
    // (Text in it falls back to a system font: an SVG shown as an image can't load web fonts.)
    const bareSvg = base && /\.svg$/i.test(file);
    const resp = bareSvg
      ? await page.setContent(`<!doctype html><body style="margin:0;background:#fffef9"><img id="i" src="${url}" style="display:block;max-width:100%"></body>`,
          { waitUntil: 'networkidle', timeout: 60000 })
          .then(() => page.evaluate(() => document.getElementById('i').naturalWidth > 0))
          .then((ok) => ({ ok: () => ok, status: () => (ok ? 200 : 404) }))
          .catch((e) => { notes.push('could not load: ' + String(e).slice(0, 160)); return null; })
      : await page.goto(url, { waitUntil: 'networkidle', timeout: 30000 }).catch((e) => {
          notes.push('could not load: ' + String(e).slice(0, 160));
          return null;
        });
    if (base && (!resp || !resp.ok())) {
      console.log(`${file} (${s.name}): NOT RENDERED` + (resp ? ` (server said ${resp.status()})` : '') +
        (notes.length ? '  [' + notes.join(' | ') + ']' : ''));
      failed++;
      await context.close();
      continue;
    }
    await page.waitForTimeout(700);
    const out = path.join(dir, `${stem}-${s.name}.png`);
    // A drawing with thousands of pen strokes can take longer than the default 30 seconds.
    const shot = await page.screenshot({ path: out, fullPage: true, timeout: 90000 }).catch((e) => e);
    if (shot instanceof Error) {
      console.log(`${file} (${s.name}): NOT RENDERED (the screenshot took too long: ${String(shot).slice(0, 80)})`);
      failed++;
      await context.close();
      continue;
    }
    const dims = await page.evaluate(() => ({
      over: document.documentElement.scrollWidth - window.innerWidth,
      height: document.documentElement.scrollHeight,
    }));
    const extra = [];
    // A long page is also cut into parts, at every width, so its detail survives being looked at.
    const partH = { desktop: 1500, tablet: 1400, phone: 1300 }[s.name];
    if (dims.height > partH * 1.6) {
      let n = 0;
      for (let y = 0; y < dims.height; y += partH) {
        const part = path.join(dir, `${stem}-${s.name}-part-${++n}.png`);
        await page.screenshot({
          path: part, fullPage: true, timeout: 90000,
          clip: { x: 0, y, width: s.width, height: Math.min(partH, dims.height - y) },
        }).catch(() => {});
      }
      extra.push(`${n} parts of ${partH}px: ${stem}-${s.name}-part-1.png to -${n}.png`);
    }
    if (dims.over > 2) extra.push(`sideways scroll: ${dims.over}px too wide`);
    console.log(out + `  (${s.width} wide, ${dims.height} tall)` +
      (extra.length ? '  (' + extra.join('; ') + ')' : '') +
      (notes.length ? '  [' + [...new Set(notes)].join(' | ') + ']' : ''));
    await context.close();
  }
}
await browser.close();
process.exit(failed ? 1 : 0);
