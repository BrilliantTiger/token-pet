#!/usr/bin/env node
// Builds docs/assets/social-preview-room.jpg, the site's 1200 x 630 sharing image (TOK-133).
//
// The image is the site's own first screen: the real 3D desk, drawn by a browser, with the name, the headline and the
// providers set beside it in the site's own typefaces. Nothing in it is drawn by hand, so it can follow the page:
//
//     node make_social_preview.mjs            # writes docs/assets/social-preview-room.jpg
//
// It serves docs/ on a local port, opens the page in headless Chrome at 1200 x 630 (drawn at twice that and scaled
// down), lays the first screen out as a card with the style sheet below, and saves what the browser shows.
//
// Needs Node 22 or later, Google Chrome (set CHROME to its path when it is not in the usual place on macOS), a graphics
// card Chrome can use for WebGL, and the network: the page takes three.js and its typefaces from jsDelivr.
//
// Sharing caches (X, Slack, KakaoTalk ...) keep an image per address. When the picture changes, give the file a new name
// and change the places that name it; tests/test_site_social_preview.py holds them together.
import {spawn} from 'node:child_process';
import {createServer} from 'node:http';
import {mkdtemp, readFile, rm, writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {dirname, extname, join, normalize, sep} from 'node:path';
import {fileURLToPath} from 'node:url';

const ROOT = dirname(fileURLToPath(import.meta.url));
const DOCS = join(ROOT, 'docs');
const OUT = join(DOCS, 'assets', 'social-preview-room.jpg');
const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const W = 1200, H = 630;
const TAGLINE = 'Free & open source \u00b7 macOS & Windows';

// What turns the first screen into a card. Every control goes. The name, the headline and the providers are set large on
// the left, where a small preview can still be read; the desk takes the right and runs off the right and bottom edges. The
// world frames its first scene inside .stagecol, so moving and growing that box is what moves and grows the desk.
// CARD_SHOT is the card's own framing of that scene (the names are world.js's SHOTS): nearer than the page stands, so the
// cat can still be made out at the size of a thumbnail, and with the left of the picture washed out for the words.
const CARD_SHOT = {look: [-1.72, 0, -2.0], wide: 5.9, frame: 5.2, lift: 2.25, wash: 0.9};
const CARD_CSS = `
.hud > :not(.brand), .hud::before, .steps, .copy, .hint, #bubble, .notice { display:none !important }
main > .ch:not(.hero), footer { visibility:hidden !important }
.ch.hero { min-height:${H}px !important }
.hud .brand { position:fixed !important; left:64px; top:64px; height:auto !important; padding:0 !important; border:0 !important;
  background:none !important; -webkit-backdrop-filter:none !important; backdrop-filter:none !important; gap:14px !important;
  font:700 30px/1 var(--font-display) !important; letter-spacing:-.02em !important; color:#18160F !important }
.hud .brand i { width:40px !important; height:40px !important }
.stagecol { position:fixed !important; left:660px; top:36px; width:520px; height:520px; margin:0 !important }
#slot-hero { position:absolute !important; inset:0 !important; width:auto !important; height:auto !important }
#pill-hero .pill { font-size:17px !important; line-height:26px !important; padding:12px 20px !important; border-radius:18px !important }
#pill-hero .pill .row { height:26px !important; gap:9px !important }
#pill-hero .pill .row.sub { display:none !important }
#pill-hero .pill svg, #pill-hero .pill .mark { width:21px !important; height:21px !important }
#card { position:fixed; left:64px; top:0; width:560px; height:${H}px; z-index:30; color:#18160F; pointer-events:none }
#card h1 { position:absolute; left:-3px; top:200px; margin:0; font:700 78px/.94 var(--font-display); letter-spacing:-.045em; white-space:nowrap }
#card h1 span { display:block }
#card .works { position:absolute; left:0; top:478px; display:flex; gap:20px; margin:0; padding:0; border:0;
  font:650 24px/1 var(--font-body); color:#18160F }
#card .works span { display:inline-flex; align-items:center; gap:9px }
#card .works svg { width:25px; height:25px }
#card .tag { position:absolute; left:0; top:536px; margin:0; font:550 21px/1 var(--font-mono); letter-spacing:-.01em; color:#3B372E; white-space:nowrap }
`;

// Runs in the page: the card's words come from the page itself (its headline, its row of providers).
const LAY_OUT = `(async () => {
  const css = document.createElement('style'); css.textContent = ${JSON.stringify(CARD_CSS)}; document.head.appendChild(css);
  const card = document.createElement('div'); card.id = 'card';
  const head = document.createElement('h1');
  for (const line of document.querySelectorAll('#h-hero .ln')){ const s = document.createElement('span'); s.textContent = line.textContent; head.appendChild(s); }
  const works = document.querySelector('.copy .works').cloneNode(true); works.className = 'works'; works.removeAttribute('style');
  const tag = document.createElement('p'); tag.className = 'tag'; tag.textContent = ${JSON.stringify(TAGLINE)};
  card.append(head, works, tag); document.body.appendChild(card);
  const world = await import('/assets/world.js'); delete world.SHOTS.hero.t; Object.assign(world.SHOTS.hero, ${JSON.stringify(CARD_SHOT)}); world.DEV.world.fitShots();
  window.dispatchEvent(new Event('resize'));          // the world reads where its scene now sits
  await document.fonts.ready;
  await new Promise(go => setTimeout(go, 2500));      // and the camera comes to rest there
  return [...head.children].map(s => s.textContent).join(' ');
})()`;

const WORLD_UP = `new Promise(go => { const t0 = Date.now(), look = () => { const c = document.documentElement.classList;
  if (c.contains('world') && c.contains('ready')) go(true); else if (Date.now() - t0 > 30000) go(false); else setTimeout(look, 100); }; look(); })`;

const TYPES = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.json': 'application/json', '.css': 'text/css',
  '.png': 'image/png', '.jpg': 'image/jpeg', '.webp': 'image/webp', '.svg': 'image/svg+xml', '.txt': 'text/plain; charset=utf-8', '.xml': 'application/xml'};
const sleep = ms => new Promise(go => setTimeout(go, ms));

function serveDocs(){                                  // docs/ as the root of a site, the way GitHub Pages serves it
  const server = createServer(async (req, res) => {
    try {
      let path = decodeURIComponent(new URL(req.url, 'http://local').pathname);
      if (path.endsWith('/')) path += 'index.html';
      const file = normalize(join(DOCS, path));
      if (!file.startsWith(DOCS + sep)) throw new Error('outside docs/');
      const body = await readFile(file);
      res.writeHead(200, {'Content-Type': TYPES[extname(file)] || 'application/octet-stream', 'Cache-Control': 'no-store'});
      res.end(body);
    } catch (e) { res.writeHead(404); res.end('not found'); }
  });
  return new Promise(go => server.listen(0, '127.0.0.1', () => go(server)));
}

async function openChrome(profile){
  const chrome = spawn(CHROME, ['--headless=new', '--remote-debugging-port=0', '--user-data-dir=' + profile, '--no-first-run',
    '--no-default-browser-check', '--hide-scrollbars', '--mute-audio', '--disable-extensions', '--enable-gpu', '--ignore-gpu-blocklist',
    ...(process.platform === 'darwin' ? ['--use-angle=metal'] : []), `--window-size=${W},${H}`, 'about:blank'], {stdio: 'ignore'});
  let port = 0;                                        // Chrome writes the port it chose into its profile
  for (let i = 0; i < 100 && !port; i++){ try { port = +(await readFile(join(profile, 'DevToolsActivePort'), 'utf8')).split('\n')[0]; } catch (e) { await sleep(100); } }
  if (!port){ chrome.kill(); throw new Error('Chrome did not start: ' + CHROME); }
  const page = (await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()).find(t => t.type === 'page');
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((go, no) => { ws.onopen = go; ws.onerror = () => no(new Error('no DevTools connection')); });
  let id = 0; const waiting = new Map();
  ws.onmessage = ev => { const m = JSON.parse(ev.data), w = waiting.get(m.id); if (!w) return; waiting.delete(m.id); m.error ? w.no(new Error(m.error.message)) : w.go(m.result); };
  const send = (method, params = {}) => new Promise((go, no) => { waiting.set(++id, {go, no}); ws.send(JSON.stringify({id, method, params})); });
  const run = async expression => { const r = await send('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true});
    if (r.exceptionDetails) throw new Error(String((r.exceptionDetails.exception || {}).description || r.exceptionDetails.text)); return r.result.value; };
  return {chrome, send, run};
}

const profile = await mkdtemp(join(tmpdir(), 'token-pet-card-'));
const server = await serveDocs();
let chrome = null;
try {
  const browser = await openChrome(profile); chrome = browser.chrome;
  const {send, run} = browser;
  await send('Page.enable'); await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride', {width: W, height: H, deviceScaleFactor: 2, mobile: false});
  await send('Emulation.setEmulatedMedia', {features: [{name: 'prefers-color-scheme', value: 'light'}, {name: 'prefers-reduced-motion', value: 'no-preference'}]});
  // English, the light theme, and no first-visit notice, whatever this computer is set to
  await send('Page.addScriptToEvaluateOnNewDocument', {source: "try { localStorage.setItem('claudepet-lang', 'en'); localStorage.setItem('claudepet-theme', 'light'); localStorage.setItem('claudepet-notice', 'seen'); } catch (e) {}"});
  await send('Page.navigate', {url: `http://127.0.0.1:${server.address().port}/`});
  await sleep(500);
  if (!await run(WORLD_UP)) throw new Error('the 3D world did not start (WebGL, or the network for three.js) \u2014 the card is a picture of it');
  const words = await run(LAY_OUT);
  const shot = await send('Page.captureScreenshot', {format: 'jpeg', quality: 92, captureBeyondViewport: false, clip: {x: 0, y: 0, width: W, height: H, scale: 0.5}});
  await writeFile(OUT, Buffer.from(shot.data, 'base64'));
  console.log(`wrote ${OUT} (${W} x ${H}, "${words}")`);
} finally {
  if (chrome) chrome.kill();
  server.close();
  await sleep(300);
  await rm(profile, {recursive: true, force: true}).catch(() => {});
}
