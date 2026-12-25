// The conductor: native scroll moves the camera down the machine, and every word on the page is a real element pinned to a part of it.
// The page starts it with boot(host) and gets back what it may ask of it: go, at, relayout, repaint, act.
import {THREE, makeStage, lerp, clamp, ease, spring} from './core.js';
import {buildMachine, IDS, TINT, XW} from './parts.js';

const html = document.documentElement, $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const fine = matchMedia('(hover: hover) and (pointer: fine)').matches;
const FOV = 26, TAN = Math.tan(FOV * Math.PI / 360), DEG = Math.PI / 180, ZP = 0.85;   // ZP: the plane the front plates sit on
const FRAME = {tall: [2.72, 4.16], wide: [7.0, 4.3]};
const V = {w: 1, lvh: 1, svh: 1, head: 54, wide: false, u: 100, dist: 10, cy: 0, foot: 0, pan: 0};
const U_MIN = 96, U_RIDE = 112;   // pixels to a unit of the machine: below the first its words are too small to read, and the machine is shown at the second instead
const S = {c: 0, target: 0, t: 0, hold: 0, holdAt: -1, cur: -1, folded: false, px: spring(0, 60, 14), py: spring(0, 60, 14)};
let host, bar, notice, reduced = false, stage, camera, M, T = [], raf = 0, dead = false;
// Safari on an iPhone gives its own bars the page's colour, but it looks again only when something fixed at that edge comes or goes, and on the outer screen of a
// foldable its bar stands at the side.  So while the colour changes a sliver at the right edge comes and goes; it has the colour of what is behind it and only darkens.
const IOS = /iP(hone|ad|od)/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1); let edge = null, edgeBg = '', edgeAt = 0;

// ── the viewport: what is always visible (svh), what the canvas covers (lvh), and how many pixels one unit of the machine is ──
const probe = document.createElement('div'); probe.style.cssText = 'position:fixed;left:0;top:0;width:1px;visibility:hidden;pointer-events:none'; document.body.appendChild(probe);
const vh = unit => { probe.style.height = '100' + unit; return probe.offsetHeight || innerHeight; };
function measure() {
  V.w = html.clientWidth; V.lvh = vh('lvh'); V.svh = vh('svh'); V.head = bar.offsetHeight; V.foot = notice && !notice.hidden && !notice.classList.contains('mini') && V.w < 900 ? notice.offsetHeight : 0;
  const availH = Math.max(200, V.svh - V.head - V.foot - 6);
  V.wide = V.w >= 780 && V.w / availH >= 1.3; html.dataset.layout = V.wide ? 'wide' : 'tall';
  const [fw, fh] = FRAME[V.wide ? 'wide' : 'tall'];
  stage.renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2)); stage.renderer.setSize(V.w, V.lvh, false);
  camera.aspect = V.w / V.lvh; camera.updateProjectionMatrix();
  // A screen too short to show a whole cabinet at a size its words can be read at (a phone held sideways): the machine keeps that size, and the page rides down each cabinet before it goes on to the next (V.pan pixels of it).
  const dzW = fw / (2 * TAN * camera.aspect), dzFit = Math.max(fh / (2 * TAN * availH / V.lvh), dzW), dz = V.lvh / (2 * TAN * dzFit) < U_MIN ? Math.max(V.lvh / (2 * TAN * U_RIDE), dzW) : dzFit;
  V.dist = dz + ZP; V.u = V.lvh / (2 * TAN * dz); V.pan = fh * V.u - availH > 8 ? Math.round(fh * V.u - availH) : 0; V.cy = (V.lvh / 2 - (V.head + 3 + fh * V.u / 2)) / V.u;   // the cabinet sits right under the header; a taller screen shows the sign of the next one below
  html.style.setProperty('--u', V.u.toFixed(3) + 'px');
  if (V.wide) camera.setViewOffset(V.w, V.lvh, XW * V.lvh / (2 * TAN * V.dist), 0, V.w, V.lvh); else camera.clearViewOffset();   // a shift lens: the machine stays square to the camera and only slides to the left of the picture
  M.layout(V.wide); sizeLabels(); fitAll();
  for (const f of feeds) { f.extra = Math.round(Math.max(0, f.el.scrollHeight - f.box.clientHeight)); if (f.extra <= 4) f.extra = 0; }
  for (const sec of $$('.ch')) { const f = feeds.find(x => x.sec === sec), more = V.pan + (f ? f.extra : 0); sec.style.height = more ? 'calc(100svh + ' + more + 'px)' : ''; }   // a section is as much longer as there is to ride through in it
  T = $$('.ch').map(s => s.offsetTop); T.push(html.scrollHeight);
}

// ── labels: an element with data-at sits on the plate of that name ──
const labels = [], feeds = [], v3 = new THREE.Vector3();
function bindLabels() { for (const sec of $$('.ch')) { const mod = sec.dataset.ch, i = mod === 'base' ? IDS.length : IDS.indexOf(mod); for (const el of $$('[data-at]', sec)) labels.push({el, mod, i, key: el.dataset.at, off: true}); for (const el of $$('[data-feed]', sec)) feeds.push({el, box: el.closest('.lb'), sec, i, extra: 0}); } }
function sizeLabels() { M.root.updateMatrixWorld(true); for (const l of labels) { const k = l.mod + '.' + l.key; const wa = V.wide && M.A[k + '@wide']; l.a = wa || M.A[k]; l.far = !!wa; l.deep = !wa && !!l.a && (l.a.show !== undefined || l.a.o.getWorldPosition(v3).z < 0.7); l.op = ''; l.el.style.opacity = ''; if (!l.a) { l.el.style.display = 'none'; continue; } l.a.el = l.el; l.el.style.display = ''; l.el.style.width = (l.a.w * V.u).toFixed(2) + 'px'; l.el.style.height = (l.a.h * V.u).toFixed(2) + 'px'; } }
// words that must fit their plate in any language: the largest size up to data-fit (in units of the machine) at which they do.
// Plates that are read as a pair (data-fit-group) take the smaller of their sizes, so two buttons side by side never differ.
function fitOne(el) { const W0 = el.clientWidth, H0 = el.clientHeight; if (!W0 || !H0) return 0; const tx = el.querySelector('.tx') || el, max = parseFloat(el.dataset.fit) || 0.27, cs = getComputedStyle(el), tall = el.classList.contains('more');
  const W = W0 - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight), H = H0 - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom); let lo = tall ? max * 0.8 : 0.06, hi = max, got = max;
  // the box's sizes come back as whole pixels (the plate's rounded down, the words' rounded): a line that fills its plate may read up to 1.5 px wider than the plate
  const fits = v => { el.style.fontSize = (v * V.u).toFixed(2) + 'px'; return tall ? tx.scrollHeight <= tx.clientHeight + 1 : tx.offsetWidth <= W + 1.5 && tx.offsetHeight <= H + 1.5 && tx.scrollWidth <= tx.clientWidth + 1; };   // the last: a line that is cut short where it ends (a question in the list) has not fitted
  if (!fits(hi)) { for (let n = 0; n < 7; n++) { const mid = (lo + hi) / 2; if (fits(mid)) lo = mid; else hi = mid; } fits(lo); got = lo; }
  return got; }
// The paper card is cut to the shortest of its lengths on which its words stay at nine tenths of their size or more: a language that says more gets more paper, not smaller print.
function sizeCard(l) { const c = M.cards[l.mod], el = l.el, tx = el.querySelector('.tx'), max = parseFloat(el.dataset.fit); if (!c || !tx) return;
  el.style.width = (l.a.w * V.u).toFixed(2) + 'px'; el.style.height = 'auto'; tx.style.height = 'auto'; el.style.fontSize = (max * 0.9 * V.u).toFixed(2) + 'px';
  const need = tx.offsetHeight / V.u; tx.style.height = ''; let n = 0; while (n < c.lengths.length - 1 && need > c.lengths[n]) n++;
  c.cut(n); el.style.height = (l.a.h * V.u).toFixed(2) + 'px'; }
const isCard = l => !!l.a && l.a.show !== undefined;
function fitAll() { const groups = {}; for (const l of labels) if (isCard(l)) sizeCard(l);
  for (const el of $$('[data-fit]')) { const got = fitOne(el); if (!got) continue; const g = el.dataset.fitGroup; if (g) (groups[g] || (groups[g] = [])).push([el, got]); }
  for (const g in groups) { const v = Math.min(...groups[g].map(x => x[1])); for (const [el] of groups[g]) el.style.fontSize = (v * V.u).toFixed(2) + 'px'; } }
function quad(W, H, p) {   // the matrix that lays a W x H box on four points of the screen
  const x0 = p[0], y0 = p[1], x1 = p[2], y1 = p[3], x2 = p[4], y2 = p[5], x3 = p[6], y3 = p[7];
  const dx1 = x1 - x2, dx2 = x3 - x2, dx3 = x0 - x1 + x2 - x3, dy1 = y1 - y2, dy2 = y3 - y2, dy3 = y0 - y1 + y2 - y3, det = dx1 * dy2 - dx2 * dy1;
  let g = 0, h = 0; if (Math.abs(det) > 1e-9) { g = (dx3 * dy2 - dx2 * dy3) / det; h = (dx1 * dy3 - dx3 * dy1) / det; }
  const m = [(x1 - x0 + g * x1) / W, (y1 - y0 + g * y1) / W, 0, g / W, (x3 - x0 + h * x3) / H, (y3 - y0 + h * y3) / H, 0, h / H, 0, 0, 1, 0, x0, y0, 0, 1];
  return 'matrix3d(' + m.map(n => n.toFixed(9)).join(',') + ')'; }
const P8 = new Float64Array(8);
function placeLabels() {
  for (const l of labels) { const a = l.a; if (!a) continue;
    const d = Math.abs(S.c - l.i), o = l.far ? (d < 0.12 ? 1 : d > 0.5 ? 0 : 1 - (d - 0.12) / 0.38) : l.deep ? (d < 0.4 ? 1 : d > 0.7 ? 0 : 1 - (d - 0.4) / 0.3) : 1;   // wall text belongs to one chapter; words deep in a bay are hidden from the next cabinet's angle
    let live = d < 1.35 && o > 0.004 && (a.show === undefined || a.show > 0.003);
    if (live) { for (let k = 0; k < 4; k++) { v3.set((k === 0 || k === 3 ? -0.5 : 0.5) * a.w, (k < 2 ? 0.5 : -0.5) * a.h, 0).applyMatrix4(a.o.matrixWorld).project(camera); if (v3.z > 1 || v3.z < -1) live = false; P8[k * 2] = (v3.x + 1) / 2 * V.w; P8[k * 2 + 1] = (1 - v3.y) / 2 * V.lvh; } }
    if (!live) { if (!l.off) { l.el.style.visibility = 'hidden'; l.off = true; } continue; }
    l.el.style.transform = quad(a.w * V.u, a.h * V.u, P8);
    if (a.show !== undefined) { l.el.style.setProperty('--show', a.show.toFixed(3)); const up = a.show > 0.999; if (up !== l.up) { l.up = up; l.el.classList.toggle('up', up); } }   // risen: the paper stops being a layer of its own (Safari draws a seam under one)
    if (l.far || l.deep) { const s = o > 0.995 ? '' : o.toFixed(2); if (s !== l.op) { l.op = s; l.el.style.opacity = s; } }
    if (l.off) { l.el.style.visibility = 'visible'; l.off = false; } } }


// ── scroll → where on the machine we are ──
function readScroll() { const y = scrollY, n = T.length - 1; let i = 0; while (i < n - 1 && y >= T[i + 1]) i++;
  const len = T[i + 1] - T[i], hold = Math.max(0, len - V.svh), into = y - T[i];
  S.target = Math.min(IDS.length, i + clamp((into - hold) / Math.max(1, len - hold))); S.holdAt = hold > 4 ? i : -1; S.hold = hold > 4 ? clamp(into / hold) : 0; S.holdPx = hold; S.sec = i; }
const lin = v => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }, gam = v => Math.round(255 * clamp(v <= 0.0031308 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - 0.055));
function lch(h) { const r = lin(parseInt(h.slice(1, 3), 16)), g = lin(parseInt(h.slice(3, 5), 16)), b = lin(parseInt(h.slice(5, 7), 16));
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b), m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b), s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  const A = 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s, B = 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s; return [0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s, Math.hypot(A, B), Math.atan2(B, A)]; }
function mix(a, b, k) {   // two colours mixed along the colour wheel (OKLCH), so the page never passes through grey on its way from one candy colour to the next
  let dh = b[2] - a[2]; if (dh > Math.PI) dh -= 2 * Math.PI; if (dh < -Math.PI) dh += 2 * Math.PI; const L = lerp(a[0], b[0], k), C = lerp(a[1], b[1], k), H = a[2] + dh * k, A = C * Math.cos(H), B = C * Math.sin(H);
  const l = (L + 0.3963377774 * A + 0.2158037573 * B) ** 3, m = (L - 0.1055613458 * A - 0.0638541728 * B) ** 3, s = (L - 0.0894841775 * A - 1.291485548 * B) ** 3;
  return 'rgb(' + [4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s, -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s].map(gam).join(',') + ')'; }
const TINTS = IDS.map(id => lch(TINT[id])).concat([lch(TINT.base)]); let lastBg = '';
function place() {
  const n = TINTS.length, i = clamp(Math.floor(S.c), 0, n - 2), f = clamp(S.c - i), k = ease(f), a = M.pose(i, V.wide), b = M.pose(i + 1, V.wide);
  const ride = j => V.pan ? (S.sec > j ? 1 : S.sec === j ? (S.holdAt === j ? S.hold : 1) : 0) * V.pan / V.u : 0;   // on a short screen: how far down cabinet j the page has ridden
  const x = 0, y = lerp(a.y - ride(i), b.y - ride(i + 1), k) - V.cy;
  const sw = reduced ? 0 : Math.sin(Math.PI * f) ** 2, D = V.dist + sw * (V.wide ? 0.7 : 1.1);   // between two cabinets the camera steps back and swings round the corner of the tower
  const yaw = (V.wide ? 7 * DEG : 0) + (i % 2 ? -1 : 1) * sw * (V.wide ? 3.5 : 7.5) * DEG + (fine ? S.px.v * (V.wide ? 0.075 : 0.035) : 0), pitch = 0.05 - (fine ? S.py.v * 0.035 : 0);
  camera.position.set(x + Math.sin(yaw) * D, y + Math.sin(pitch) * D, Math.cos(yaw) * Math.cos(pitch) * D); camera.lookAt(x, y, 0);
  stage.sun.position.set(-3.4, y + 5.6, 7.6); stage.sun.target.position.set(0.5, y, 0); M.wall.position.set(x, y, M.wall.position.z);
  const bg = mix(TINTS[i], TINTS[i + 1], f);
  if (bg !== lastBg) { lastBg = bg; html.style.setProperty('--bg', bg); const m = $('meta[name="theme-color"]'); if (m) m.content = bg; }
  M.cull(S.c);
}
function frame(now) {
  if (dead) return;
  const dt = Math.min(0.05, (now - S.t) / 1000 || 0.016); S.t = now; readScroll();
  S.c = reduced ? S.target : S.c + (S.target - S.c) * (1 - Math.exp(-dt * 11)); if (Math.abs(S.target - S.c) < 0.0004) S.c = S.target;
  // on a phone the cookie notice takes room from the machine: past the first cabinet it folds to a chip, and the machine grows back
  if (!S.folded && S.c > 0.5 && V.w < 900 && !notice.hidden) { S.folded = true; notice.classList.add('mini'); measure(); }
  S.px.step(dt); S.py.step(dt); const cur = Math.round(S.c); if (cur !== S.cur) { S.cur = cur; html.dataset.at = IDS[cur] || 'base'; M.enter(cur); if (cur < IDS.length) host.onChapter(cur, IDS[cur]); }
  for (const id in M.cards) { const c = M.cards[id]; if (c.open.t && Math.abs(S.c - c.i) > 0.3) setMore(id, false); }   // a card left behind folds away
  for (const f of M.ticks) f(dt, now, S);
  for (const f of feeds) if (f.extra) { const p = clamp((scrollY - T[f.i]) / (f.extra + V.pan)), s = 'translate3d(0,' + (-p * f.extra).toFixed(1) + 'px,0)'; if (s !== f.s) { f.s = s; f.el.style.transform = s; } }
  place(); stage.renderer.render(stage.scene, camera); placeLabels();
  if (edge && now - edgeAt > 140) { if (lastBg !== edgeBg) { edgeBg = lastBg; edgeAt = now; edge.hidden = !edge.hidden; } else if (!edge.hidden) { edgeAt = now; edge.hidden = true; } }   // it never stays: gone, the bar takes the page's own colour
  raf = document.hidden ? 0 : requestAnimationFrame(frame);
}

// ── input: every control is a real element; the part under it only follows ──
function wire() {
  const labelOf = el => { const e = el.closest && el.closest('[data-at]'); return e ? labels.find(l => l.el === e) : null; };
  // the part that gives way under a press: the plate of the label, or (two links sharing one plate) the button under the link
  const partOf = (l, el) => { if (l.key !== 'cta') return l.a; const b = el.closest('.btn'); return b ? M.A[l.mod + (b.classList.contains('primary') ? '.b1' : '.b2')] : null; };
  addEventListener('pointerdown', e => { const l = labelOf(e.target), a = l && l.a && partOf(l, e.target); if (!a) return; a.press = 1; if (a.onDrag) { l.drag = {x: e.clientX, moved: false}; l.el.setPointerCapture && l.el.setPointerCapture(e.pointerId); a.onDrag(0, 'start'); } S.pressed = {l, a}; }, {passive: true});
  addEventListener('pointermove', e => { if (fine) { S.px.t = (e.clientX / V.w - 0.5) * 2; S.py.t = (e.clientY / V.lvh - 0.5) * 2; } const hl = e.pointerType !== 'touch' && labelOf(e.target); if (hl && hl.a && hl.a.onMove) { const r = hl.el.getBoundingClientRect(); hl.a.onMove((e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height); S.moved = hl; } else if (S.moved) { S.moved.a.onLeave && S.moved.a.onLeave(); S.moved = null; }
    const p = S.pressed; if (p && p.l.drag) { const dx = e.clientX - p.l.drag.x; if (Math.abs(dx) > 6) p.l.drag.moved = true; p.a.onDrag(dx / V.u, 'move'); } }, {passive: true});
  const up = () => { const p = S.pressed; if (!p) return; p.a.press = 0; if (p.l.drag) { p.a.onDrag(0, 'end', p.l.drag.moved); p.l.moved = p.l.drag.moved; p.l.drag = null; } S.pressed = null; };
  addEventListener('pointerup', up); addEventListener('pointercancel', up);
  document.addEventListener('click', e => { const l = labelOf(e.target); if (!l || !l.a) return; if (l.moved) { l.moved = false; e.preventDefault(); return; } const act = e.target.closest('[data-act]');
    if (act && act.dataset.act === 'more') { setMore(l.mod, act.getAttribute('aria-expanded') !== 'true'); return; }
    if (l.a.onClick) l.a.onClick(e.target.closest('[data-v]') || l.el, e); });
  document.addEventListener('input', e => { const l = labelOf(e.target); if (l && l.a && l.a.onInput) l.a.onInput(e.target.value, e.target); });
  const hover = v => e => { const l = labelOf(e.target), a = l && l.a && partOf(l, e.target); if (a) a.hover = v; };
  document.addEventListener('pointerover', hover(1)); document.addEventListener('pointerout', hover(0));
  document.addEventListener('focusin', e => { const sec = e.target.closest && e.target.closest('.ch'); if (!sec) return; const i = sec.dataset.ch === 'base' ? IDS.length : IDS.indexOf(sec.dataset.ch); if (i < 0) return; if (Math.abs(S.target - i) > 0.4) { scrollTo({top: T[i], behavior: reduced ? 'instant' : 'smooth'}); return; }
    if (!V.pan) return; const r = e.target.getBoundingClientRect(), lo = V.head + 8, hi = V.svh - V.foot - 8, d = r.bottom > hi ? r.bottom - hi : r.top < lo ? r.top - lo : 0;   // on a short screen the control may be on the part of the cabinet that is out of sight
    if (d) scrollTo({top: clamp(scrollY + d, T[i], T[i + 1] - V.svh), behavior: reduced ? 'instant' : 'smooth'}); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') for (const id of IDS) setMore(id, false); });
  addEventListener('resize', measure); if (window.visualViewport) visualViewport.addEventListener('resize', () => { if (Math.abs(vh('svh') - V.svh) > 1 || html.clientWidth !== V.w) measure(); });
  if (document.fonts && document.fonts.addEventListener) document.fonts.addEventListener('loadingdone', () => { if (!dead) fitAll(); });   // a face that arrives late (Japanese) changes what fits
  document.addEventListener('visibilitychange', () => { if (!document.hidden && !raf && !dead) { S.t = performance.now(); raf = requestAnimationFrame(frame); } });
}
function setMore(mod, open) { const c = M.cards[mod]; if (!c) return; open = !!open && !V.wide;   // on a wide screen the same words stand on the wall: no paper rises
  if (open) { const l = labels.find(x => x.mod === mod && isCard(x)); if (l) { sizeCard(l); fitOne(l.el); } }   // what the card says may have changed since it was last measured (another question)
  c.open.t = open ? 1 : 0; const sec = document.getElementById(mod); if (!sec) return; sec.classList.toggle('more-open', open);
  for (const b of $$('[data-act="more"]', sec)) b.setAttribute('aria-expanded', open ? 'true' : 'false'); }
// the machine could not be built, or was lost: the page goes on as the plain document it is without it
function flat() { dead = true; cancelAnimationFrame(raf); clearTimeout(window.__tmGiveUp); delete html.dataset.layout; delete html.dataset.at; html.style.removeProperty('--u'); html.style.removeProperty('--bg'); notice.classList.remove('mini');
  for (const el of $$('.lb, .ch, [data-fit], [data-feed]')) el.removeAttribute('style'); host.onFlat(); return null; }

export async function boot(h) {
  host = h; bar = host.bar; notice = host.notice; reduced = host.reduced;
  await host.fonts();   // the words are measured to fit their plates, so their faces come first
  bindLabels();
  try {
    stage = makeStage(host.canvas); camera = stage.camera; camera.fov = FOV;
    M = await buildMachine(stage, {t: host.t, reduced, pet: host.pet, more: setMore, onPet: a => host.onPet(a), onPick: n => host.onPetPick(n),
      el: k => { const [mod, key] = k.split('.'); const l = labels.find(x => x.mod === mod && x.key === key); return l ? l.el : null; }});
  } catch (err) { try { console.error(err); } catch (e) {} return flat(); }
  if (!html.classList.contains('tm')) return flat();   // it took so long that the page already became the plain document: leave it so
  clearTimeout(window.__tmGiveUp); wire(); measure(); M.onLang(); fitAll();
  if (IOS) { edge = document.createElement('i'); edge.className = 'edge'; edge.hidden = true; edge.setAttribute('aria-hidden', 'true'); document.body.appendChild(edge); }
  const go = (id, instant) => { const i = id === 'base' ? IDS.length : IDS.indexOf(id); if (i < 0 || dead) return false; scrollTo({top: T[i], behavior: instant || reduced ? 'instant' : 'smooth'}); if (instant) { readScroll(); S.c = S.target; } return true; };
  const at = () => ({i: S.cur, id: IDS[S.cur] || 'base'});
  const relayout = () => { if (!dead) measure(); };
  const repaint = () => { if (!dead) { M.onLang(); measure(); } };
  const act = name => { if (!dead && M.acts[name]) M.acts[name](); };
  readScroll(); S.c = S.target;
  host.canvas.addEventListener('webglcontextlost', e => { e.preventDefault(); flat(); });
  if (/[?&]debug=1/.test(location.search)) window.__m = {S, V, M, get T() { return T; }, IDS, stage, set: c => { scrollTo({top: T[Math.floor(c)] + (c % 1) * V.svh, behavior: 'instant'}); readScroll(); S.c = S.target; }, more: setMore, measure};
  S.t = performance.now(); raf = requestAnimationFrame(frame);
  requestAnimationFrame(() => requestAnimationFrame(() => { if (!dead) host.onReady(); }));
  return {go, at, relayout, repaint, act};
}
