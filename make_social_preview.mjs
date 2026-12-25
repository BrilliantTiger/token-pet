#!/usr/bin/env node
// Builds docs/assets/social-preview-machine.jpg, the site's 1200 x 630 sharing image (TOK-133).
//
// The image is the site's own first screen: the real toy machine, drawn by a browser — its sign with the headline, the
// pet in the showcase, the two download buttons — with the name, the page's own first paragraph and one line beside it
// on the wall, set by the page's own style sheet. Nothing in it is drawn by hand, so it can follow the page:
//
//     node make_social_preview.mjs            # writes docs/assets/social-preview-machine.jpg
//
// It serves docs/ on a local port, opens the page in headless Chrome at 1200 x 630 (drawn at twice that and scaled
// down), takes the controls away with the style sheet below, and saves what the browser shows.
//
// Needs Node 22 or later, Google Chrome (set CHROME to its path when it is not in the usual place on macOS), a graphics
// card Chrome can use for WebGL, and the network: the page takes three.js and its typeface from jsDelivr.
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
const OUT = join(DOCS, 'assets', 'social-preview-machine.jpg');
const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const W = 1200, H = 630;
const TAGLINE = 'Free & open source \u00b7 macOS & Windows';
// What turns the first screen into a card. Every control goes: the bar, the ladder of chapters, the first-visit notice,
// and the line that names this computer's chip (the card is not about the computer it was made on). In a window this
// wide the machine stands at the left and the page's first paragraph on the wall beside it; the name goes above that
// paragraph and one line takes the place of the small print under it. The page fits the wall's words to their plate by
// itself, so the three of them come out as large as the plate allows.
const CARD_CSS = `
.bar, #steps, .notice, #heroChip { display:none !important }
#top .more.hero .name { display:flex; align-items:center; gap:.22em; margin:0; font-size:1.95em; font-weight:900; letter-spacing:-.045em; line-height:1 }
#top .more.hero .name i { width:.44em; height:.44em; border-radius:50%; background:currentColor }
#top .more.hero .lede { margin-top:.62em !important; font-size:.84em !important }
#top .more.hero .note { margin-top:1.5em !important; font-size:.5em !important; font-weight:700; opacity:.74 !important }
`;

// Runs in the page: the name is the bar's own, the paragraph is the page's.
const LAY_OUT = `(async () => {
  const css = document.createElement('style'); css.textContent = ${JSON.stringify(CARD_CSS)}; document.head.appendChild(css);
  const words = document.querySelector('#top .more.hero .in'), name = document.createElement('p');
  name.className = 'name'; name.append(document.createElement('i'), document.querySelector('.bar .logo').textContent.trim());
  words.insertBefore(name, words.firstChild);
  words.querySelector('.note').textContent = ${JSON.stringify(TAGLINE)};
  window.dispatchEvent(new Event('resize'));          // the machine measures the window again: without the bar it stands taller, and the wall's words are fitted to their plate
  await document.fonts.ready;
  await new Promise(go => setTimeout(go, 2500));      // the pet's hop at the door is over and the camera is at rest
  window.dispatchEvent(new Event('resize'));          // once more, now that every weight of the typeface is in
  await new Promise(go => setTimeout(go, 400));
  return document.getElementById('h-top').innerText.replace(/\\s+/g, ' ').trim();
})()`;

const MACHINE_UP = `new Promise(go => { const t0 = Date.now(), look = () => { const c = document.documentElement.classList;
  if (c.contains('tm') && c.contains('ready')) go(true); else if (c.contains('flat') || Date.now() - t0 > 30000) go(false); else setTimeout(look, 100); }; look(); })`;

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
  await send('Page.navigate', {url: `http://127.0.0.1:${server.address().port}/`});
  await sleep(500);
  if (!await run(MACHINE_UP)) throw new Error('the machine did not start (WebGL, or the network for three.js) \u2014 the card is a picture of it');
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
