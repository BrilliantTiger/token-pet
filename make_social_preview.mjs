#!/usr/bin/env node
// Builds docs/assets/social-preview-space.jpg, the site's 1200 x 630 sharing image (TOK-133).
//
// The image is the site's own first screen: the real 3D room, drawn by a browser — the headline standing on the floor and
// the pet on its plinth inside the three usage rings — with the name, the providers and one line set beside it in the
// site's own typefaces. Nothing in it is drawn by hand, so it can follow the page:
//
//     node make_social_preview.mjs            # writes docs/assets/social-preview-space.jpg
//
// It serves docs/ on a local port, opens the page in headless Chrome at 1200 x 630 (drawn at twice that and scaled
// down), takes the controls away with the style sheet below, and saves what the browser shows.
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
const OUT = join(DOCS, 'assets', 'social-preview-space.jpg');
const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const W = 1200, H = 630;
const TAGLINE = 'Free & open source \u00b7 macOS & Windows';
const WORKS = [['m-claude', 'Claude Code'], ['m-openai', 'Codex'], ['m-gemini', 'Gemini']];

// What turns the first screen into a card. Every control goes, and so do the words under the headline: at the size of a
// thumbnail only the name, the headline and the pet can be read. The room lays its headline out above the piece of the
// page that stands under it; with that piece gone the headline comes down to the middle of the card by itself. The
// providers and one line are set where that piece stood. The page is opened with ?debug=1, which is what lets this
// script reach the room (window.__space).
const CARD_CSS = `
.hud > :not(.brand), .dial, .bubble, .rlab, .notice, [data-pc=hero-copy], [data-pc=hero-pill], .foot { display:none !important }
.hud { background:none !important; border:0 !important; -webkit-backdrop-filter:none !important; backdrop-filter:none !important }
.hud .brand { position:fixed !important; left:66px; top:56px; gap:15px !important; font-size:31px !important }
.hud .brand i { width:25px !important; height:25px !important; border-width:4px !important }
#card { position:fixed; left:66px; top:0; width:700px; height:${H}px; z-index:60; color:#f2f4ee; pointer-events:none }
#card .works { position:absolute; left:0; top:458px; display:flex; gap:28px; margin:0; font:600 25px/1 var(--sans) }
#card .works span { display:inline-flex; align-items:center; gap:11px }
#card .works svg { width:26px; height:26px }
#card .says { position:absolute; left:0; top:522px; margin:0; font:500 19px/1 var(--mono); letter-spacing:.03em; color:#b7bcb5; white-space:nowrap }
`;

// Runs in the page: the providers' marks are the page's own symbols, the headline is the one the room has built.
const LAY_OUT = `(async () => {
  const css = document.createElement('style'); css.textContent = ${JSON.stringify(CARD_CSS)}; document.head.appendChild(css);
  const card = document.createElement('div'); card.id = 'card';
  const works = document.createElement('p'); works.className = 'works';
  for (const [mark, name] of ${JSON.stringify(WORKS)}) { const s = document.createElement('span');
    s.innerHTML = '<svg aria-hidden="true"><use href="#' + mark + '"/></svg>'; s.append(name); works.appendChild(s); }
  const tag = document.createElement('p'); tag.className = 'says'; tag.textContent = ${JSON.stringify(TAGLINE)};
  card.append(works, tag); document.body.appendChild(card);
  window.dispatchEvent(new Event('resize'));          // the room reads its pieces again and stands the headline where there is room now
  await document.fonts.ready;
  // the floor's mirror image of the headline would lie under the card's own words: the headline is told it hangs in the air
  const lift = setInterval(() => { for (const g of window.__space.types.values()) g.userData.afloat = true; }, 60);
  await new Promise(go => setTimeout(go, 3500));      // the headline is built again and comes up
  clearInterval(lift);
  return document.getElementById('h-top').textContent.replace(/\s+/g, ' ').trim();
})()`;

const ROOM_UP = `new Promise(go => { const t0 = Date.now(), look = () => { const c = document.documentElement.classList;
  if (c.contains('space') && c.contains('ready') && c.contains('opened')) go(true); else if (Date.now() - t0 > 30000) go(false); else setTimeout(look, 100); }; look(); })`;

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
  await send('Emulation.setEmulatedMedia', {features: [{name: 'prefers-reduced-motion', value: 'no-preference'}]});
  // English and no first-visit notice, whatever this computer is set to
  await send('Page.addScriptToEvaluateOnNewDocument', {source: "try { localStorage.setItem('claudepet-lang', 'en'); localStorage.setItem('claudepet-notice', 'seen'); } catch (e) {}"});
  await send('Page.navigate', {url: `http://127.0.0.1:${server.address().port}/?debug=1`});
  await sleep(500);
  if (!await run(ROOM_UP)) throw new Error('the 3D room did not start (WebGL, or the network for three.js) \u2014 the card is a picture of it');
  await sleep(2600);                                   // the opening: the camera comes to rest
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
