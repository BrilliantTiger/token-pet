// The page's 3D world: one desk in one room, one camera, one cat. The page scrolls as any page does; where it has got to
// decides where on the desk the cat is and how the camera sees it. Each part of the page has a "slot" element, and the camera
// is set so what the part is about lands in that element on screen, so the layout (phones, folded and unfolded screens, two
// halves of a hinge) is decided by CSS and the world follows. On a narrow screen the canvas is a strip pinned over the page
// instead, and the picture is framed in that strip.
import * as THREE from 'three';
import {DEG, clamp, lerp, damp, sstep, ease, Tweens, INK, ink, qualityFor, repaint, arrivals} from './world/kit.js';
import {Post} from './world/post.js';
import {Cat} from './world/cat.js';
import {Rings} from './world/rings.js';
import {Room, KEYBOARD} from './world/room.js';
import {Props, PAD, PUCK, BOX} from './world/props.js';

const SIZE = 1.45;   // the cat is a toy about a hand high (the desk is 2.1 m wide, 1 unit = 10 cm)
// Where the cat stands for each part of the page: at [x, z] on the desk, face: which way it faces there (0 is out into the
// room), via: the corners it turns on its way there from the part before, hops: where on that way it jumps, up onto a thing
// or down off it [from, to: of the way; how high]. ahead: how far the camera looks on toward the place it is going to, of what
// is left of the way, once it is past the middle (something happens there before it arrives).
export const MARKS = {
  hero:      {at: [1.45, 2.3], face: -0.22},
  providers: {at: [PAD.x, PAD.z - 1.0], face: 0.15, via: [[1.3, 1.5], [-0.6, 0.62], [-1.25, -0.05]], hops: [[0.1, 0.22, 0.36], [0.61, 0.74, 0.3]]},   // over the keyboard on its way
  usage:     {at: [PUCK.x, PUCK.z], face: 0, via: [[-4.3, 0.45]], hops: [[0.61, 0.76, 0.3]]},
  reset:     {at: [-7.6, -1.3], face: 0.62, hops: [[0.34, 0.5, 0.26]]},
  alerts:    {at: [1.9, -0.35], face: -2.7, ask: -0.75, via: [[-4.6, -0.3], [-1.0, -0.3]], hops: [[0.36, 0.46, 0.2]], watch: true},   // a skip onto the mat, on the longest way there is
  connect:   {at: [4.7, 0.35], face: 0.3},   // behind the switches' near end and half turned to them: it looks at them and at the reader in turn without wringing its neck
  pets:      {at: [5.45, -0.3], face: -0.4},
  walk:      {at: [KEYBOARD.x, KEYBOARD.z], face: 0.25, via: [[3.2, 0.35], [2.0, 0.95]], hops: [[0.57, 0.7, 0.36]]},
  releases:  {at: [2.55, -0.95], face: -0.05, via: [[1.6, 0.1]], hops: [[0.29, 0.44, 0.3]]},
  download:  {at: [BOX.x, BOX.z], face: -0.3, via: [[4.6, 0.1], [4.85, 2.3], [6.9, 2.8]], hops: [[0.82, 0.985, 1.3]], ahead: 0.55},
};
// How the camera sees each part. az, el: degrees round and above what it looks at; look, lift: what it looks at, from the
// cat's feet; frame: world height that fills the slot; wide: world width that has to fit across it; k, range: how fast things
// soften away from the sharp plane and how deep that plane is; deep: how far from the cat toward the screen the sharp plane
// lies; rings: how the gauges are arranged; labels: the gauges carry their names; night, lamp: the light; m: what differs when the
// world is the strip.
// Only the first part's words lie on the room itself (every other part's are on a sheet of the page), and for them alone:
// wash: how much the side the words are on is lifted toward the page; full, from: how far across the picture, counted from the words'
// side, that stays whole and where it is gone (0.2 and 0.6 if not given); edge: how much further it runs out by the picture's own edge;
// corner: how much more of it at the foot of that side; calm: by night, how much of what glows behind the words is taken down with it.
// sit: how far down its slot the cat stands (the camera rises or sinks to put it there); low: how much of the room's own night light is taken away.
export const SHOTS = {
  hero:      {az: -15, el: 10.5, fov: 29, frame: 5.95, wide: 6.05, lift: 2.02, look: [-0.67, 0, -2.75], k: 0.015, range: 3.2, deep: 0.5, wash: 0.2, full: 0.16, from: 0.4, calm: 0.85, t: {el: 17, frame: 6.5, lift: 2.15, look: [-1.1, 0, -2.75], wide: 6.5, wash: 0.45, full: 0.24, from: 0.5, calm: 0.98},
              m: {az: -10, el: 8, frame: 3.4, wide: 3.5, lift: 1.3, look: [-0.75, 0, -1.4], k: 0.03, range: 1.2, deep: 0.15}},
  providers: {az: 24, el: 27, fov: 26, frame: 2.35, wide: 3.25, lift: 0.56, look: [0.35, 0, 0.55], k: 0.04, range: 0.8, m: {frame: 2.5, wide: 3.3, look: [0.8, 0, 0.45], bubble: 'none'}},   // in the strip the pill has a line for each AI: that says it
  usage:     {az: 26, el: 46, fov: 28, frame: 2.85, wide: 3.25, lift: 0.38, look: [0.22, 0, 0.35], k: 0.02, range: 1.4, rings: 'dial', labels: true, lamp: 0.35, t: {az: 27, el: 52, frame: 3.15, wide: 3.35, look: [0.26, 0, 0.66]}, m: {az: 22, el: 68, frame: 4.2, wide: 4.4, look: [0.25, 0, -0.62], bubble: 'over'}},
  reset:     {az: 17, el: 14.5, fov: 28, frame: 2.4, wide: 3.7, lift: 0.72, sit: 0.97, low: 1, look: [-1.18, 0, -0.42], night: 1, lamp: 1, tall: 4.1, k: 0.036, range: 0.9, lw: {az: 36, look: [-1.3, 0, -0.42]}, uw: {az: 44, look: [-1.45, 0, -0.42]}, m: {frame: 2.5, wide: 3.6, bubble: 'none'}},
  alerts:    {az: -16, el: 8, fov: 25, frame: 5.3, wide: 5.6, lift: 2.55, look: [-1.46, 0, -2.2], k: 0.024, range: 1.6, deep: 0.85, lamp: 0.15, bubble: 'side', t: {look: [-2.0, 0, -2.2], wide: 6.2}, m: {frame: 4.1, wide: 6.15, lift: 2.5, look: [-1.34, 0, -2.1]}},
  connect:   {az: -24, el: 22, fov: 27, frame: 2.5, wide: 3.8, lift: 0.62, look: [0.7, 0, 0.65], k: 0.038, range: 0.9, t: {wide: 4.0, look: [1.0, 0, 0.65]}, uw: {frame: 2.35, wide: 3.65, look: [0.88, 0, 0.42]}, m: {az: -14, el: 21, frame: 2.6, wide: 3.75, lift: 0.56, look: [1.0, 0, 0.6]}},   // from the left, so what is behind the words is the bare end of the desk and the wall, the cat stands behind the switches' near end, and the shelf with its five stands is behind them both
  pets:      {az: -22, el: 17, fov: 24, frame: 3.4, wide: 6.2, lift: 1.3, look: [0.35, 0, -0.42], k: 0.036, range: 1.0, t: {az: -27, look: [1.9, 0, -0.15], wide: 5.6}, m: {az: -14, el: 18, frame: 2.8, wide: 4.9, lift: 1.26, look: [2.0, 0, -0.2], bubble: 'none'}},   // in the strip the five fill the picture, and a line over the cat would stand before them
  walk:      {az: 24, el: 21, fov: 27, frame: 4.05, wide: 4.55, lift: 1.45, look: [0.95, 0, -1.15], deep: 0.45, k: 0.018, range: 2.4, t: {look: [1.35, 0, -1.35], wide: 5.3}, m: {az: 14, el: 16, fov: 31, frame: 2.4, wide: 3.6, lift: 0.6, look: [0, 0, -0.1], deep: 0, k: 0.04, range: 0.8}},   // the screen and the desk in one picture: the pet on the screen walks its lower edge while the cat walks the keyboard
  releases:  {az: -15, el: 13, fov: 26, frame: 2.6, wide: 3.6, lift: 1.15, look: [0.7, 0, -0.9], k: 0.03, range: 1.0, bubble: 'over', m: {az: -30, el: 30, frame: 2.45, wide: 3.35, lift: 0.82, look: [1.15, 0, -0.55], bubble: 'none'}},   // (in the strip the slip's head stands clear of the header)
  download:  {az: -14, el: 18, fov: 28, frame: 2.3, wide: 3.25, lift: 0.82, look: [0.25, 0, 0.25], k: 0.075, range: 0.7, m: {el: 17, frame: 2.5, lift: 0.75}},
};
export const DEV = {world: null, open: null};   // for looking at the world from a console while it is being made
const EDGE = [0.06, 0.94];   // of the way from one part to the next: a moment of rest at each end
// While a part is held and the page goes on scrolling under it, the camera goes this far round what it looks at (degrees from the hold's beginning to its end), this far down, and this much nearer.
const HOLD = {az: 5, el: -1.6, dist: -0.035};
// The opening is the room's: it is seen from wall to wall, and then the first words are laid over it. len: how long the camera takes to come in (seconds);
// words: when their ground starts to come in, ground: by when it lies there; slide: from when to when the picture goes from the middle of the window to
// its slot; hello: when the cat, which was watching the screen, has turned round and waves
// turn: when the cat leaves the screen and turns round. az, el, back: where the camera starts from, of its place at the first part (degrees round the desk and above it, and
// how much farther off): it comes in round the desk, so what is near goes by what is far, and the room is a room and not a picture being moved across the window
// by the first screen the pet on the screen does not stand still either: every few seconds it strolls to another place along the
// screen's lower edge and back, the way the app's pet wanders a desktop (these are the places, in the screen's own measure: both
// are on the open desktop, since the pet and its pill are dark and the windows are too)
const STROLL = [2.42, -1.9], AWAY = -2.25;
const OPEN = {len: 2.8, wash: 0.7, words: 1.0, ground: 1.4, slide: [0.15, 1.65], hello: 1.5, turn: 1.0, az: -22, el: 8, back: 0.34}, openEase = k => 1 - Math.pow(1 - k, 2.4);   // (quick at first, under the fade, and slow into its place)
DEV.open = OPEN;
// Past the last part the page goes on (questions, a word of thanks, the foot). The picture does not leave with its part: it
// stays, low on the side away from the words, and the camera comes round for a last look at the cat in its box.
// w, h: the most of the window it takes; span: half the width of what must stay clear of the words (the box with its flaps
// out), in the units of the shot's `wide`. The rest are the shot's own keys.
const OUTRO = {cy: 0.66, w: 0.4, h: 0.6, span: 1.3, shot: {az: -6, el: 10, fov: 28, frame: 2.5, wide: 3.2, lift: 0.8, k: 0.03, range: 0.9, wash: 0.94, full: 0.54, from: 0.68, calm: 0.85}};
const LIFT = {wash: 1, full: 1, from: 1, calm: 1};   // what of it the picture already takes while the questions are read, before the part has let go
const _v = new THREE.Vector3(), _v2 = new THREE.Vector3(), _v3 = new THREE.Vector3(), _v4 = new THREE.Vector3(), _v5 = new THREE.Vector3(), _v6 = new THREE.Vector3(), _T = new THREE.Vector3(), _P = new THREE.Vector3(), _page = new THREE.Color(), _floor = new THREE.Color(), _kp = new THREE.Vector3(), _lk = new THREE.Vector3();

// the way from one mark to the next, as corners; along() gives the point a share of the way along it and the heading there
function route(a, b){ const pts = [a.at, ...(b.via || []), b.at], len = [0]; for (let i = 1; i < pts.length; i++) len.push(len[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]));
  return {pts, len, total: len[len.length - 1], hops: (b.hops || []).map(h => ({a: h[0], b: h[1], h: h[2], y0: 0, y1: 0}))}; }
function along(R, e, out){ const d = clamp(e, 0, 1) * R.total; let i = 1; while (i < R.len.length - 1 && R.len[i] < d) i++;
  const a = R.pts[i - 1], b = R.pts[i], k = (d - R.len[i - 1]) / Math.max(1e-6, R.len[i] - R.len[i - 1]); out.x = lerp(a[0], b[0], k); out.z = lerp(a[1], b[1], k); out.heading = Math.atan2(b[0] - a[0], b[1] - a[1]); return out; }

class World {
  constructor(canvas, o){
    this.canvas = canvas; this.o = o; this.reduced = !!o.reducedMotion; this.q = qualityFor(); this.alive = true;
    this.onArrive = () => { this.dirty = true; }; arrivals.add(this.onArrive);   // a still world is drawn again when something fetched arrives
    const r = this.renderer = new THREE.WebGLRenderer({canvas, antialias: false, alpha: false, depth: false, stencil: false, powerPreference: 'high-performance'});
    if (!r.capabilities.isWebGL2) throw new Error('webgl2');
    r.outputColorSpace = THREE.SRGBColorSpace; r.toneMapping = THREE.NoToneMapping; r.shadowMap.enabled = true; r.shadowMap.type = THREE.PCFSoftShadowMap; r.setClearColor(INK.day.bg, 1);
    this.scene = new THREE.Scene(); this.camera = new THREE.PerspectiveCamera(28, 1, 0.3, 160);
    this.tweens = new Tweens(); this.clock = new THREE.Clock(); this.t = 0;
    this.room = new Room(r, this.q, {base: o.sprites, meta: o.meta});
    this.cat = new Cat({tweens: this.tweens, reduced: this.reduced}); this.cat.root.scale.setScalar(SIZE);
    this.rings = new Rings(); this.rings.group.scale.setScalar(0.8); this.rings.setMode('off');
    this.props = new Props({room: this.room, base: o.sprites, tweens: this.tweens, reduced: this.reduced});
    this.scene.add(this.room.group, this.props.group, this.cat.root, this.rings.group);
    // at night the cat's trim is a light of its own, and what it stands by takes a little of it
    this.catGlow = new THREE.PointLight(0x79E3C2, 0, 3.4, 2); this.scene.add(this.catGlow);
    this.scene.background = this.room.bg; this.scene.environment = this.room.env.texture;
    this.post = new Post(r, this.q); document.documentElement.classList.toggle('world-plain', !this.post.lens);   // (no lens: nothing softens what is under a sheet of the page, and the sheets are left less clear)
    this.dark = !!o.dark; this.themeNight = this.dark ? 1 : 0; this.night = this.themeNight; this.lamp = 1; this.tone = null; this._wl = [0.2, 0.6, 0, 0, 0, 0, -1, 2]; this._wr = [0.8, 0.4, 0, 0, 0, 0, -1, 2]; this._bd = [2, -1, 2, -1]; this.tailK = 0; this.askK = 0; this.faq = null; this.bye = false; this.maxY = 1; this.footR = 0; this.wts = {};
    this.slots = []; this.spans = []; this.exact = 0; this.smooth = 0; this.active = -1; this.dirty = true; this.at = {x: 0, z: 0, heading: 0};
    this.pointer = new THREE.Vector2(); this.par = new THREE.Vector2(); this.fine = matchMedia('(hover: hover) and (pointer: fine)').matches;
    this.rect = {cx: 0, cy: 0, w: 1, h: 1}; this.cx0 = 0; this.cy0 = 0;
    this.intro = this.reduced ? 1 : 0; this.introL = this.intro; this.opened = false; this.wordsOut = !!o.open; this.fade = this.reduced ? 0 : 1; this.started = false;
    this.term = {i: -1, w: 0}; this.roam = {on: true, x: 0, dir: 1, pause: 0.2}; this.petScale = 1; this.burn = 0; this.wantBurn = false; this.petKey = 'cat'; this.glanced = false; this.glanceT = 0;
    this.ray = new THREE.Raycaster(); this.dpr = 1; this.slow = 0; this.quick = 0; this.frames = 0; this.steps = 0; this.backAfter = 300; this.grace = 0; this.glow = this.q.bloom; this.blink = 0;
    this.W = 1; this.H = 1; this.strip = false; this.hud = 60; this.resize();
    this.on = (t, ev, fn, opt) => { t.addEventListener(ev, fn, opt); this.off.push(() => t.removeEventListener(ev, fn, opt)); }; this.off = [];
    this.on(window, 'scroll', () => { this.read(); }, {passive: true});
    this.on(window, 'resize', () => { this.resize(); this.measure(); this.read(); }, {passive: true});
    this.on(window, 'pointermove', e => { if (e.pointerType === 'touch') return; const x = e.clientX - this.cx0, y = e.clientY - this.cy0;
      this.pointer.set(clamp(x / this.W, 0, 1) * 2 - 1, -(clamp(y / this.H, 0, 1) * 2 - 1)); this.px = x; this.py = y; this.ptrT = this.t; this.hoverAt = e.target; this.overWords = !!(e.target && e.target.closest && e.target.closest('.copy')); this.overPet = !!(e.target && e.target.closest && e.target.closest('#petHit')); if (this.reduced && this.fine && this.started && this.hoverCheck()) this.dirty = true; }, {passive: true});
    this.on(document.documentElement, 'pointerleave', () => { this.px = null; if (this.props && this.props.hover){ this.props.hover = null; this.dirty = true; } document.documentElement.classList.remove('world-press'); });
    this.on(window, 'click', e => this.click(e));
    this.on(document, 'visibilitychange', () => { this.clock.getDelta(); this.dirty = true; this.grace = 40; });
    this.on(canvas, 'webglcontextlost', e => { e.preventDefault(); this.fail(); });
    // a typeface that arrives after the first drawing: what is drawn on canvas (numerals, terminal lines, labels) is drawn again in it
    if (document.fonts && document.fonts.addEventListener) this.on(document.fonts, 'loadingdone', () => { clearTimeout(this.fontT);
      this.fontT = setTimeout(() => { if (this.alive){ repaint(); this.dirty = true; } }, 200); });
    const hit = o.overlay && o.overlay.hit;
    if (hit){ let down = null;   // a sideways drag on the cat turns it round on the spot (and its gauges with it); let go, it swings back
      this.on(hit, 'pointerdown', e => { down = {x: e.clientX}; });
      this.on(window, 'pointermove', e => { if (!down) return; const dx = e.clientX - down.x; down.x = e.clientX; this.rings.nudge(dx * 0.035); this.cat.twist(dx * 0.014); this.dirty = true; }, {passive: true});
      const up = () => { if (down){ this.cat.letGo(); this.dirty = true; } down = null; }; this.on(window, 'pointerup', up); this.on(window, 'pointercancel', up); }
    if (typeof ResizeObserver !== 'undefined'){ this.ro = new ResizeObserver(() => { this.resize(); this.measure(); this.read(); }); this.ro.observe(document.body); this.ro.observe(canvas); }
    this.loop = this.loop.bind(this); DEV.world = this;
    if (o.pet && o.pet !== 'cat') this.setPet(o.pet);
    Promise.resolve().then(() => this.ready());   // once the page has told the world its parts
  }
  fail(){ if (!this.alive) return; const f = this.o.onError; this.destroy(); if (f) f(); }
  ready(){ if (!this.alive || this.started) return; this.started = true; this.resize(); this.measure(); this.read(); this.smooth = this.exact;
    // every material is built now, while the page is still opening, and not as each thing first comes into view
    try { const r = this.renderer; if (typeof r.compileAsync === 'function'){ r.setRenderTarget(this.post.scene); r.compileAsync(this.scene, this.camera).catch(() => {}); r.setRenderTarget(null); } } catch (e) {}
    this.raf = requestAnimationFrame(this.loop);
    // the opening: the cat is watching the screen; the camera comes in, it turns round and says hello
    if (!this.reduced){ this.tweens.add(OPEN.len, k => { this.introL = k; this.intro = openEase(k); }, ease.lin); this.tweens.add(0.6, k => { this.fade = 1 - k; }, ease.out3);
      this.tweens.add(OPEN.hello, () => {}, ease.lin, () => { if (!this.alive) return; if (this.exact < 0.3) this.cat.hello(); if (this.o.onHello) this.o.onHello(); }); }
  }
  words(){ if (this.opened) return; this.opened = true; if (this.o.onOpen) this.o.onOpen(); }   // the page may bring its first words out
  openNow(){ if (this.rush == null) this.rush = this.introL; this.opened = true; this.dirty = true; }   // the page has brought them out without waiting (a slow machine): their ground comes at once
  first(){ if (this.shown) return; this.shown = true; if (this.o.onReady) this.o.onReady(); }   // the first frame is on screen (or there is nothing to draw)
  // how sharp this window is drawn: the screen's own ratio, what the device is good for, a budget of pixels, less what the governor took
  dprFor(w, h){ const cap = clamp(Math.min(devicePixelRatio || 1, this.q.dpr, Math.sqrt(this.q.pixels / Math.max(1, w * h))), 0.75, 3), floor = Math.min(cap, 1);
    this.drops = Math.ceil((cap - floor) / 0.25 - 1e-6); return Math.max(floor, cap - 0.25 * Math.min(this.steps, this.drops)); }
  resize(){
    const c = this.canvas, w = c.clientWidth || innerWidth, h = c.clientHeight || innerHeight; this.dpr = this.dprFor(w, h);
    this.strip = getComputedStyle(c).position !== 'fixed';   // on a narrow screen the canvas is a strip pinned over the page
    this.hud = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--hud')) || 60;
    if (w === this.W && h === this.H && this.sized === this.dpr) return; this.W = w; this.H = h; this.sized = this.dpr;
    this.renderer.setPixelRatio(1); this.renderer.setSize(Math.round(w * this.dpr), Math.round(h * this.dpr), false);
    this.post.setSize(Math.round(w * this.dpr), Math.round(h * this.dpr)); this.camera.aspect = w / h; this.dirty = true; this.fitShots();
  }
  // between a phone's strip and a full desktop the words fill their column: a shot may say how it gives them room (t), and that is
  // blended in as the window narrows
  // lw: a window that is low and wide but not large (a laptop's, with the browser's bars) shows more of the desk to the sides while its words take as much of its width: what a part changes there
  // uw: a window more than twice as wide as it is high, of any size (an ultrawide screen): the words' column is a smaller part of it and stands further in, over more of the desk
  fitShots(){ const k = clamp((1280 - this.W) / 260, 0, 1), asp = this.W / Math.max(1, this.H), kw = clamp((asp - 1.6) / 0.65, 0, 1) * clamp((1700 - this.W) / 300, 0, 1), ku = this.strip ? 0 : clamp((asp - 1.95) / 0.35, 0, 1); if (this.props) this.props.narrow = k;
    const low = this.strip && this.H - this.hud < 200;   // a strip this low (a short, narrow window; a page zoomed to 200%) has room for the picture only
    for (const s of this.slots || []){ const ph = s.pill ? s.pill.offsetHeight : 0; s.foot = ph ? Math.max(56, ph + 26) : low ? 20 : 56;   // in the strip, the room kept under the cat for the pill that goes there
      const t = k ? s.shot.t : null, lw = kw ? s.shot.lw : null, uw = ku ? s.shot.uw : null; if (!t && !lw && !uw){ s.shotN = s.shot; continue; }
      const n = Object.assign({}, s.shot), lay = (o, k) => { for (const key in o){ const a = n[key], b = o[key]; n[key] = Array.isArray(b) ? b.map((v, i) => lerp(a ? a[i] : v, v, k)) : lerp(a == null ? b : a, b, k); } };
      if (t) lay(t, k); if (lw) lay(lw, kw); if (uw) lay(uw, ku); s.shotN = n; } }
  // ── the conductor: where the page has scrolled to, as "part 2.35" ──
  setSlots(list){ let before = null;
    this.slots = list.filter(s => s.el && SHOTS[s.key] && MARKS[s.key]).map(s => { const mark = MARKS[s.key], R = before ? route(before, mark) : null; before = mark;
      if (R) for (const h of R.hops){ const p = {}; along(R, h.a, p); h.y0 = this.room.ground(p.x, p.z); along(R, h.b, p); h.y1 = this.room.ground(p.x, p.z); }
      return Object.assign({}, s, {shot: SHOTS[s.key], shotM: Object.assign({}, SHOTS[s.key], SHOTS[s.key].m), mark, route: R, section: s.el.closest('section') || s.el, words: (s.el.closest('section') || s.el).querySelector('.copy'), pillOn: null}); });
    this.petsAt = this.slots.findIndex(s => s.key === 'pets'); this.fitShots(); this.measure(); this.read(); this.smooth = this.exact; this.dirty = true; }
  // Each part of the page holds its place while it fills the part of the screen the words are read in (all of it, or what is
  // left under the strip), however tall it is; the walk to the next place happens as one part hands over to the next.
  measure(){
    const H = innerHeight, max = Math.max(1, document.documentElement.scrollHeight - H), top = this.strip ? Math.min(H * 0.7, this.canvas.clientHeight) : 0, V = H - top, ref = this.strip ? top + Math.min(V * 0.3, 150) : top + V / 2, g = this.strip ? Math.min(V * 0.16, 90) : V * 0.38;
    // (under the strip a part is read from where its heading lands, near the top of what is left, not from the middle: a short part on a tall screen would have gone by before its picture came)
    { const fh = this.strip ? null : document.querySelector('footer h2'); this.footR = fh ? fh.getBoundingClientRect().right : 0; this.faq = this.strip ? null : document.querySelector('.faqhead'); }   // how far the page's last words reach, and where its questions begin
    this.fold = !this.strip && matchMedia('(horizontal-viewport-segments: 2)').matches;   // a screen folded down the middle: the words have one half to themselves, and the wash under them is full across it
    this.maxY = max; for (const s of this.slots){ s.stage = s.stage || s.el.closest('.stagecol') || s.el; const cs = this.strip ? null : getComputedStyle(s.stage); s.stick = cs ? parseFloat(cs.top) || 0 : 0; s.held = !!cs && cs.position === 'sticky'; }   // where each part's picture is held while its words go by
    this.spans = this.slots.map(s => { const r = s.section.getBoundingClientRect(), mid = r.top + scrollY + r.height / 2 - ref, half = Math.max(0, r.height / 2 - g);
      return [clamp(mid - half, 0, max), clamp(mid + half, 0, max)]; });
    // how far down the page each part's words end
    for (const s of this.slots) s.wEnd = this.strip || !s.words ? null : s.words.getBoundingClientRect().bottom + scrollY;
    this.findSheets();
    // a part much taller than the window (the list of releases) is held until its last lines have come up to the middle of the window, which is where the last lines of any other part are when it is left: the camera does not set off while they are still being read
    for (let i = 0; i < this.spans.length - 1; i++){ const s = this.slots[i], p = this.spans[i]; s.tall = s.wEnd != null && s.section.offsetHeight > V * 1.35; if (s.tall) p[1] = clamp(Math.max(p[1], Math.min(s.wEnd - V * 0.5, this.spans[i + 1][0] - V * 0.3)), 0, max); }
    if (this.spans.length) this.spans[0][0] = 0;
    for (let i = 1; i < this.spans.length; i++){ const p = this.spans[i - 1], c = this.spans[i]; c[0] = Math.max(c[0], p[1] + 1); c[1] = Math.max(c[1], c[0]); }
    // the words of each part, line by line and where they lie in it, so that the cat's line can keep off them
    const rg = document.createRange();
    for (const s of this.slots){ s.lines = []; if (this.strip || !s.words) continue; const o = s.section.getBoundingClientRect().top, tw = document.createTreeWalker(s.words, NodeFilter.SHOW_TEXT);
      for (let n = tw.nextNode(); n; n = tw.nextNode()){ if (!n.nodeValue.trim()) continue; rg.selectNodeContents(n); for (const r of rg.getClientRects()) if (r.width > 3 && r.height > 3) s.lines.push([r.left, r.top - o, r.right, r.bottom - o]); } }
  }
  read(){
    const S = this.spans, y = scrollY, n = S.length; let p = Math.max(0, n - 1);
    // (while a part is held the page still scrolls, and the camera goes a little way round what it looks at with it: lean says how far through that hold the page is,
    // from -0.5 to 0.5, less where the hold is short; between two parts it goes from the one's end to the other's beginning)
    const amp = i => clamp((S[i][1] - S[i][0]) / 420, 0, 1) * 0.5; let lean = n ? amp(n - 1) : 0;
    for (let i = 0; i < n; i++) if (y <= S[i][1]){ const held = i === 0 || y >= S[i][0], k = held ? 0 : (y - S[i - 1][1]) / Math.max(1, S[i][0] - S[i - 1][1]); p = held ? i : i - 1 + k;
      lean = held ? (clamp((y - S[i][0]) / Math.max(1, S[i][1] - S[i][0]), 0, 1) * 2 - 1) * amp(i) : lerp(amp(i - 1), -amp(i), k); break; }
    this.exact = p; this.lean = lean; this.dirty = true;
    const idx = Math.round(p); if (idx !== this.active && this.slots[idx]){ this.active = idx; if (this.o.onChapter) this.o.onChapter(this.slots[idx].key); }
  }
  progress(){ return this.slots.length > 1 ? this.exact / (this.slots.length - 1) : 0; }
  // ── what the page asks for ──
  setTheme(dark){ this.dark = !!dark; this.dirty = true; }
  // the page has cut to another part behind its own dip: the world is simply there, with no walk and no blink
  snap(){ this.measure(); this.read(); this.smooth = this.exact; this.cutTail = true; if (this.blinkTw){ this.tweens.cancel(this.blinkTw); this.blinkTw = null; } this.blink = 0; this.dirty = true; }
  // The cat is the guide whichever pet is chosen: the choice is the pet on the screen, as in the app, and its stand-up steps forward.
  setPet(key){ if (key === this.petKey) return; this.petKey = key; this.props.choose(key); this.room.setScreenPet(key); this.cat.poke(); if (this.slots && this.slots[this.active] && this.slots[this.active].key === 'pets') this.cat.hello(); this.dirty = true; }
  play(name){ if (name === 'waving') this.cat.hello(); else if (name === 'jumping') this.cat.jump(); }
  jump(){ this.cat.jump(); }
  // the cat has something to ask the reader (the line with a button on it), or no longer: where its place has a way of standing for that, it turns to them
  setAsk(on){ this.asking = !!on; this.dirty = true; }
  poke(){ this.cat.poke(); }
  setMood(name){ this.cat.setRest(name); }
  setRings(v){ this.rings.set(v); this.dirty = true; }
  setBurn(on){ if (on && !this.wantBurn && (this.wts.usage || 0) > 0.5) this.props.alarm(); this.wantBurn = !!on; }
  wake(){ this.measure(); this.read(); this.dirty = true; }
  goTo(){ this.dirty = true; }
  setProviders(s){ this.props.setProviders(s); this.dirty = true; }
  pressKey(k){ this.props.pressKey(k); this.dirty = true; }
  arrive(key){ this.props.arrive(key); }   // what each thing does is the desk's (props.js); the gauges fill as they are reached (below)
  setCountdown(text, zero, left){ this.cdLeft = left; this.props.setCountdown(text, zero, left); this.dirty = true; }
  resetNow(){ const p = this.cat.root.position; this.cat.jump(0.8); this.props.pulse(p, 0x3BE0A6); this.props.burst(p, this.room.ground(p.x, p.z));
    if (!this.reduced){ if (this.lampTw) this.tweens.cancel(this.lampTw); this.lampTw = this.tweens.add(0.5, k => { this.lampUp = k; }, ease.out3, () => { this.lampTw = this.tweens.add(2.4, () => {}, ease.lin, () => { this.lampTw = this.tweens.add(1.4, k => { this.lampUp = 1 - k; }, ease.inOut); }); }); } }
  setTerms(list){ this.props.setTerms(list); this.dirty = true; }
  focusTerm(i){ if (this.reduced || i < 0) return; this.term.i = i; if (this.termTw) this.tweens.cancel(this.termTw);
    this.termTw = this.tweens.add(0.95, k => { this.term.w = k; }, ease.inOut, () => { this.termTw = this.tweens.add(2.6, () => {}, ease.lin, () => { this.termTw = this.tweens.add(0.85, k => { this.term.w = 1 - k; }, ease.inOut, () => { this.term.i = -1; }); }); }); }
  setAI(s){ this.props.setAI(s); this.dirty = true; }
  setVersion(tag, date){ this.props.setVersion(tag, date); this.dirty = true; }
  setSlip(tag, date){ this.props.slip(tag, date); this.dirty = true; }   // the release being read: the printer prints that one
  setRoam(on){ this.roam.on = !!on; }
  // a download row under the pointer or in focus is the box's too: its flaps lift and its label lights, as when the box itself is pointed at; a row taken shakes them and gets a wave
  offerBox(on){ this.props.boxAsk = !!on; this.dirty = true; }
  // a control of the page under the pointer or in focus is its thing on the desk as well: that thing answers as it does to the pointer itself, and the cat looks at it
  preview(kind, key){ this.props.uiHover = kind ? {kind, key, i: key} : null; this.dirty = true; }
  takeBox(){ this.props.tap('box'); this.cat.hello(); this.dirty = true; }
  boxDown(){ return this.props.boxDrop > 0.98; }   // the box has landed: what is said about it waits for that
  setPetScale(k){ this.petScale = clamp(k, 0.5, 1.8); this.dirty = true; }
  // ── a press on something in the world (a key, a session's window, a pet's stand-up) ──
  pick(x, y){ if (x < 0 || y < 0 || x > this.W || y > this.H) return null; this.ray.setFromCamera(_v2.set(x / this.W * 2 - 1, -(y / this.H * 2 - 1), 0.5), this.camera);
    // The switches answer only in the part that is about them, and not while one of them is being set up. The clock, the printer and
    // the box answer only in theirs too, and anywhere else a press goes through them to what is behind.
    const w = this.wts, P = this.props;
    for (const h of this.ray.intersectObjects(P.pickable, false)){ const o = h.object, p = o.visible && o.parent ? o.userData.pick : null; if (!p) return null;
      const k = p.kind, mine = k === 'clock' ? (w.reset || 0) > 0.6 : k === 'printer' ? (w.releases || 0) > 0.6 : k === 'box' ? (w.download || 0) > 0.6 && P.boxDrop > 0.98 : null;
      if (mine === null) return k === 'link' && (!((w.connect || 0) > 0.5) || P.linkBusy) ? null : p;
      if (mine) return p; }
    return null; }
  click(e){ if (!this.started || e.defaultPrevented || (e.target.closest && e.target.closest('a,button,input,select,textarea,label,summary,[role="button"],[data-ui]'))) return;
    const p = this.pick(e.clientX - this.cx0, e.clientY - this.cy0); if (!p) return; const on = this.o.on || {};
    if (p.kind === 'provider'){ if (on.provider) on.provider(p.key); }
    else if (p.kind === 'term'){ if (on.term) on.term(p.i); }
    else if (p.kind === 'pet'){ if (on.pet) on.pet(p.key); }
    else if (p.kind === 'link'){ this.props.hold(p.key); if (on.link) on.link(p.key); }
    else if (p.kind === 'clock' || p.kind === 'printer' || p.kind === 'box'){ this.props.tap(p.kind); if (p.kind === 'box') this.cat.jump(0.36); if (on[p.kind]) on[p.kind](); } }
  // ── one frame ──
  loop(){
    if (!this.alive) return; this.raf = requestAnimationFrame(this.loop);
    if (document.hidden) return;
    const raw = this.clock.getDelta(), dt = Math.min(raw, 1 / 30); this.raw = raw; const busy = this.tweens.list.length > 0 || Math.abs(this.smooth - this.exact) > 1e-4;
    if (this.reduced && !this.dirty && !busy) return;
    const n = this.slots.length; if (!n) return;
    this.syncSheets();   // (before anything is written to the page in this frame)
    const cr = this.canvas.getBoundingClientRect(); this.cx0 = cr.left; this.cy0 = cr.top;
    if (cr.bottom < -40 || cr.top > innerHeight + 40){ if (!this.away){ this.away = true; this.hideOverlay(); this.dropFloor(); } this.words(); this.first(); return; }   // the strip has scrolled out with the page
    this.away = false; this.dirty = false; this.t += this.reduced ? 0 : dt; this.tweens.update(dt);
    // a jump across the page (a link to a part far away, a dragged scrollbar) is a cut: the world lands just short of the place, behind a blink of the page's own colour
    if (!this.reduced && Math.abs(this.exact - this.smooth) > 1.5){ this.smooth = this.exact - Math.sign(this.exact - this.smooth) * 0.5; this.cutTail = true;
      if (this.blinkTw) this.tweens.cancel(this.blinkTw); this.blink = 1; this.blinkTw = this.tweens.add(0.6, k => { this.blink = 1 - k; }, ease.inOut); }
    const prev = this.smooth; this.smooth = this.reduced ? this.exact : damp(this.smooth, this.exact, 4.6, dt); if (Math.abs(this.smooth - this.exact) < 1e-4) this.smooth = this.exact;
    const i = clamp(Math.floor(this.smooth), 0, n - 1), j = Math.min(n - 1, i + 1), f = j === i ? 0 : this.smooth - i, e = sstep(EDGE[0], EDGE[1], f);
    const A = this.slots[i], B = this.slots[j], a = this.strip ? A.shotM : A.shotN, b = this.strip ? B.shotM : B.shotN, mix0 = (k, d) => lerp(a[k] == null ? d : a[k], b[k] == null ? d : b[k], e);
    // the opening: how far the first words' ground has come in over the room. It is there at once where the page shows its words already, where the page is
    // not at its top, and as soon as it is moved; the page is told when it starts to come, for that is when its words do (a capture may hold the moment: introAt)
    if (this.introAt != null){ this.introL = clamp(this.introAt / OPEN.len, 0, 1); this.intro = openEase(this.introL); }
    const moved = Math.max(sstep(0.012, 0.1, this.smooth), this.rush == null ? 0 : sstep(0, 0.1, this.introL - this.rush + 1e-4)), held = !(this.reduced || this.wordsOut), op = held ? Math.max(sstep(OPEN.wash / OPEN.len, OPEN.ground / OPEN.len, this.introL), moved) : 1;
    const slide = held ? Math.max(sstep(OPEN.slide[0] / OPEN.len, OPEN.slide[1] / OPEN.len, this.introL), moved) : 1;
    if (!held || moved > 0 || this.introL >= OPEN.words / OPEN.len || (this.strip && this.introL > 0.14)) this.words();   // (under the strip the words are not over the room, and do not wait for it)
    // after the last part: how far the page has pushed that part's picture out of its place, of the way to the page's end
    let push = 0, tail = 0, asked = 0; if (!this.strip && this.smooth > n - 1.02){ const L = this.slots[n - 1]; push = Math.max(0, L.stick - L.stage.getBoundingClientRect().top); const room = this.maxY - (scrollY - push); tail = room > 200 ? clamp(push / room, 0, 1) : 0;
      if (this.faq) asked = clamp((this.H * 0.96 - this.faq.getBoundingClientRect().top) / (this.H * 0.36), 0, 1); }   // the questions under the last part's words run wider than those words did
    { const cutT = this.cutTail; this.cutTail = false;   // (a cut to another part does not wait for the last part's picture to come back from the page's end: it is where the page is at once)
      this.tailK = this.reduced ? (tail > 0.45 ? 1 : 0) : cutT ? tail : damp(this.tailK, tail, 7, dt); this.askK = this.reduced || cutT ? asked : damp(this.askK, asked, 9, dt); }
    const tk = this.tailK > 0.001 ? this.tailK : 0, qk = this.askK > 0.001 ? sstep(0, 1, this.askK) : 0, O = tk || qk ? OUTRO.shot : null, ok = sstep(0.08, 0.92, tk), mix = O ? (k, d) => O[k] == null ? mix0(k, d) : lerp(mix0(k, d), O[k], LIFT[k] ? Math.max(ok, qk) : ok) : mix0;
    // the light: the theme's, or the hour a part asks for (the page goes through an evening and comes out the other side)
    this.themeNight = damp(this.themeNight, this.dark ? 1 : 0, 3.2, dt); if (Math.abs(this.themeNight - (this.dark ? 1 : 0)) < 0.012) this.themeNight = this.dark ? 1 : 0;
    this.night = Math.max(this.themeNight, lerp(a.night || 0, b.night || 0, sstep(0.25, 0.75, e))); this.lamp = mix('lamp', 1) + (this.lampUp || 0) * 0.6;
    // The page blends in linear light, so half way to night it is still pale. The page's type turns light only where light type
    // reads better on it than dark type does, about four fifths of the way, and turns back a little before that.
    // (0.62: measured where dark words and light words read equally over the darkening room; the words change sides there)
    const tone = this.night > (this.tone ? 0.56 : 0.62); if (tone !== this.tone){ this.tone = tone; if (this.o.onTone) this.o.onTone(tone); }
    // On a narrow screen the page shows below the strip, and the strip's foot runs out into it. Between day and night the page
    // takes the same colour frame by frame, so there is one ground under both.
    const page = ink(_page, 'bg', this.night), floor = this.strip && this.night > 0.002 && this.night < 0.998 ? '#' + ink(_floor, 'bg', this.night).getHexString() : '';
    if (floor !== this.floorCss){ this.floorCss = floor; if (this.o.onFloor) this.o.onFloor(floor); }
    // the cat: between two places it walks, and only while the page is actually moving
    const cat = this.cat, room = this.room, pos = cat.root.position, w = {}, at = this.at;
    this.slots.forEach((s, k) => { w[s.key] = clamp(1 - Math.abs(this.smooth - k), 0, 1); }); this.wts = w;
    // once, as a part is reached, its thing shows that it is live; it is ready to again when the page has moved on from it
    if (this.started && !this.reduced && this.intro > 0.9) for (const s of this.slots){ const v = w[s.key]; if (v > 0.92 && !s.came){ s.came = true; this.arrive(s.key); } else if (v < 0.3) s.came = false; }
    const R = j === i ? null : B.route; if (R) along(R, e, at); else { at.x = A.mark.at[0]; at.z = A.mark.at[1]; at.heading = A.mark.face; }
    const speed = (this.smooth - prev) / Math.max(dt, 1e-3), moving = !this.reduced && e > 0.02 && e < 0.98 && Math.abs(speed) > 0.03;
    const ww = w.walk || 0, walking = ww > 0.86 && this.roam.on && !this.reduced && !moving, ro = this.roam;
    if (walking){ let want = null;   // a pointer that moves over the desk (not over the words) is something to go and see: it walks to where the pointer is, along its own walk, and stops a little way off; left alone it goes back to its stroll
      if (this.fine && this.px != null && (!this.overUi || this.overPet) && !this.overWords && this.t - (this.ptrT == null ? -9 : this.ptrT) < 2.6){ this.ray.setFromCamera(this.pointer, this.camera); const o = this.ray.ray.origin, d = this.ray.ray.direction, s = d.y < -0.01 ? (KEYBOARD.top - o.y) / d.y : -1; if (s > 0) want = clamp(o.x + d.x * s - at.x, -4, 4); }
      if (want != null){ const goal = clamp(want - Math.sign(want - ro.x) * 0.5, -1.15, 1.15), gap = goal - ro.x, go = Math.abs(gap) > (ro.still ? 0.3 : 0.05); ro.chase = true; ro.want = want;
        if (go){ ro.still = false; ro.dir = Math.sign(gap); ro.x += ro.dir * Math.min(Math.abs(gap), dt * 1.15); ro.pause = 0; } else { if (!ro.still && this.t - (ro.hiT == null ? -9 : ro.hiT) > 4.5){ ro.hiT = this.t; this.cat.hello(); } ro.still = true; ro.pause = Math.max(ro.pause, 0.3); } }
      else { if (ro.chase){ ro.chase = ro.still = false; ro.pause = Math.max(ro.pause, 0.6); } if (ro.pause > 0) ro.pause -= dt; else { ro.x += ro.dir * dt * 0.8; if (Math.abs(ro.x) > 1.15){ ro.x = Math.sign(ro.x) * 1.15; ro.dir *= -1; ro.pause = 1.3; } } } }
    else if (!(ww > 0.5)) ro.x = damp(ro.x, 0, 4, dt);
    if (!walking) ro.chase = ro.still = false;
    const roamX = ro.x * sstep(0.5, 0.9, ww), px = at.x + roamX, pz = at.z; let base = room.ground(px, pz), py = base, air = 0;   // it strolls; the camera stays with the desk
    const H = R ? R.hops.find(h => e > h.a && e < h.b) : null;
    if (H){ const k = (e - H.a) / (H.b - H.a); base = lerp(H.y0, H.y1, k); py = base + H.h * 4 * k * (1 - k); air = Math.sin(k * Math.PI) * clamp(H.h / 1.2, 0.3, 1); }   // a small hop is a small gesture
    const went = Math.hypot(px - pos.x, pz - pos.z) / Math.max(dt, 1e-3), size = SIZE * lerp(1, this.petScale, sstep(0.5, 0.9, ww));
    pos.set(px, py, pz); cat.root.scale.setScalar(size); cat.airExt = air;
    const opening = this.introL < OPEN.turn / OPEN.len && this.exact < 0.3;
    this.stood = moving ? 0 : (this.stood || 0) + dt;
    if (moving && air < 0.05) cat.go(clamp(went * 0.42, 0.35, 3.2), speed > 0 ? at.heading : at.heading + Math.PI, went);
    else if (walking && ro.pause <= 0) cat.go(ro.chase ? 1.2 : 0.85, ro.dir > 0 ? Math.PI / 2 : -Math.PI / 2);
    else { cat.go(0); if (opening) cat.face(Math.PI - 0.45); else if (!moving && (e < 0.03 || e > 0.97)){ const mk = (e < 0.5 ? A : B).mark; cat.face(this.asking && mk.ask != null ? mk.ask : mk.face); }
      else if (R && air < 0.05 && this.stood > 0.45) cat.face(Math.atan2(this.camera.position.x - px, this.camera.position.z - pz)); }   // left standing half way, it turns to the reader and waits
    // keys go down under its feet, and under the pointer where that is over the keyboard
    const kp = this.keyPts || (this.keyPts = []); kp.length = 0;
    if (air < 0.05 && Math.abs(px - KEYBOARD.x) < KEYBOARD.w / 2 + 0.25 && Math.abs(pz - KEYBOARD.z) < KEYBOARD.d / 2 + 0.25){ const sx = Math.cos(cat.facing) * 0.085 * size, sz = -Math.sin(cat.facing) * 0.085 * size, one = Math.sin(cat.phase) > 0 ? 1 : -1;
      if (cat.gait > 0.3) kp.push(_v.set(px + sx * one, py, pz + sz * one)); else kp.push(_v.set(px + sx, py, pz + sz), _v2.set(px - sx, py, pz - sz)); }
    if (!this.reduced && this.fine && this.px != null && !this.overUi){ this.ray.setFromCamera(this.pointer, this.camera); const o = this.ray.ray.origin, d = this.ray.ray.direction, s = d.y < -0.01 ? (KEYBOARD.top - o.y) / d.y : -1;
      if (s > 0){ _kp.copy(d).multiplyScalar(s).add(o); if (Math.abs(_kp.x - KEYBOARD.x) < KEYBOARD.w / 2 && Math.abs(_kp.z - KEYBOARD.z) < KEYBOARD.d / 2) kp.push(_kp); } }
    if (kp.length){ room.pressKeys(kp, dt); this.keysBusy = true; } else if (this.keysBusy) this.keysBusy = room.pressKeys([], dt);
    // the dark under its feet stays on the ground when it jumps
    this.leap = py - base; const U = room.under, up = clamp((py - base) / 1.3, 0, 1); U.position.set(px, base + 0.008, pz); U.rotation.z = cat.facing; U.scale.setScalar(size * (1 - 0.3 * up)); U.material.uniforms.uA.value = 0.5 * (1 - up);
    // the slot the picture should land in on screen, between the two parts' slots; in the strip, the strip itself
    const full = {left: cr.left + this.W * 0.05, top: cr.top + (this.strip ? this.hud + 2 : this.H * 0.12), width: this.W * 0.9, height: Math.max(80, this.strip ? this.H - this.hud - lerp(A.foot || 56, B.foot || 56, e) : this.H * 0.76)};
    // (a slot rides the page: it lies under the place it is held at while its part is still coming up, and over it once the part's end has
    // pushed it on, and a picture that rode with it would stand with its feet under the window's foot just as its part is arrived at. The
    // picture counts from the place the slot is held at, whichever way the page is going: it is the camera that moves, not the page)
    const rect = s => { if (this.strip) return full; const r = s.el.getBoundingClientRect(); if (!(r.width > 2 && r.height > 2)) return full;
      return s.held ? {left: r.left, top: s.stick + r.top - s.stage.getBoundingClientRect().top, width: r.width, height: r.height} : r; };
    const fa = rect(A), fb = j === i ? fa : rect(B), Rc = this.rect, cross = sstep(0.26, 0.74, e);
    // where the two slots are on opposite sides of the page, the crossing happens in the middle of the way
    Rc.cx = lerp(fa.left + fa.width / 2, fb.left + fb.width / 2, cross) - cr.left; Rc.cy = lerp(fa.top + fa.height / 2, fb.top + fb.height / 2, e) - cr.top;
    Rc.w = lerp(fa.width, fb.width, e); Rc.h = lerp(fa.height, fb.height, e);
    if (slide < 1) Rc.cx = lerp(this.W / 2, Rc.cx, slide);   // (in the opening the picture is in the middle of the window, and goes to its slot as the words come)
    // while the world is still catching up with the page, the slots it measures may be far off screen: it stays in view
    const late = sstep(0.3, 0.8, Math.abs(this.exact - this.smooth));
    if (late > 0){ Rc.cx = lerp(Rc.cx, clamp(Rc.cx, this.W * 0.22, this.W * 0.78), late); Rc.cy = lerp(Rc.cy, clamp(Rc.cy, this.H * 0.3, this.H * 0.7), late); }
    // (the picture keeps its place while the last part is pushed away under it, and from there goes to its last place)
    if (push > 0 && !this.slots[n - 1].held) Rc.cy += push;
    if (tk){ const k = sstep(0, 0.55, tk), part = OUTRO.span / OUTRO.shot.wide, room = this.W - 20 - (this.footR ? this.footR - cr.left + 28 : this.W * 0.62), half = clamp(room / 2, this.W * 0.09, this.W * OUTRO.w * part);   // beside the last words, as large as the room there allows
      Rc.cx = lerp(Rc.cx, this.W - 20 - half, k); Rc.cy = lerp(Rc.cy, this.H * OUTRO.cy, k); Rc.w = lerp(Rc.w, half / part, k); Rc.h = lerp(Rc.h, this.H * OUTRO.h, k); }
    // the camera
    const cam = this.camera, fov = mix('fov', 28), frame = mix('frame', 3.3), wide = mix('wide', frame * 0.86), tanH = Math.tan(fov * DEG / 2);
    if (this.fine && !this.reduced){ this.par.x = damp(this.par.x, this.pointer.x, 3, dt); this.par.y = damp(this.par.y, this.pointer.y, 3, dt); }
    const introK = 1 - this.intro;
    // it is never quite still: it leans with the page while a part is held (HOLD), and breathes a little by itself
    this.leanS = this.reduced ? 0 : damp(this.leanS || 0, this.lean || 0, 4.2, dt); const ls = this.leanS * this.intro, br = this.reduced ? 0 : this.intro;
    const az = (mix('az', 0) + this.par.x * 1.8 + introK * OPEN.az + ls * HOLD.az + Math.sin(this.t * 0.23) * 0.22 * br) * DEG, el = (mix('el', 10) - this.par.y * 1.1 + introK * OPEN.el + ls * HOLD.el + Math.sin(this.t * 0.31 + 1.3) * 0.1 * br) * DEG;
    let dist = Math.max(frame * this.H / (Rc.h * 2 * tanH), wide * this.H / (Rc.w * 2 * tanH)) * (1 + introK * OPEN.back) * (1 + ls * HOLD.dist);
    const la = a.look || [0, 0, 0], lb = b.look || [0, 0, 0];
    const T = _T.set(at.x + lerp(la[0], lb[0], e), base + mix('lift', 0.7), pz + lerp(la[2], lb[2], e));
    if (j !== i && B.mark.ahead){ const ah = B.mark.ahead * (this.strip ? 0.76 : 1) * sstep(this.strip ? 0.62 : 0.55, 0.82, e); T.x += (B.mark.at[0] - at.x) * ah; T.z += (B.mark.at[1] - at.z) * ah; }
    // where a part says how far down its slot the cat stands, the place the camera looks at goes up or down until it stands there: in a
    // short window as in a tall one, what is over it (a lamp) has the room above it, and what lies on the desk in front is left under the picture
    if (!this.strip){ const sk = lerp(a.sit == null ? 0 : 1, b.sit == null ? 0 : 1, e);
      if (sk > 0){ const sit = lerp(a.sit == null ? b.sit : a.sit, b.sit == null ? a.sit : b.sit, e), want = Math.min((sit - 0.5) * Rc.h, Rc.w * 0.7, this.H - 96 - Rc.cy), fwd = (T.x - at.x) * Math.sin(az) + (T.z - pz) * Math.cos(az); let y = T.y;
        // and where it says how much stands over the cat there (tall: a lamp), a low window is seen from further back, until that has its room under the header
        const tall = mix('tall', 0), over = Rc.cy + want - this.hud - 12; if (tall > 0 && over > 40) dist = Math.max(dist, tall * this.H / (2 * tanH * over));
        for (let n = 0; n < 2; n++){ const hh = base - y, dh = Math.max(1, dist + fwd * Math.cos(el) - hh * Math.sin(el)), pu = this.H / (2 * tanH * dh); y += (want + (fwd * Math.sin(el) + hh * Math.cos(el)) * pu) / (pu * Math.cos(el)); }
        T.y = lerp(T.y, y, sk); } }
    if (this.strip && py - base > 0.4) T.y += (py - base - 0.4) * 0.7;   // the strip is low: it goes up with a high jump, so the cat's head stays in it
    // its line stands over its head, under the header: the picture sits low enough to leave two lines' room there. In the strip that is
    // every part's; in a window it is the low ones' (a laptop's, with the browser's bars), where the cat stands high in its picture
    { const over = s => s.bubble === undefined ? 1 : 0, hk = lerp(over(a), over(b), e);
      if (hk > 0){ const fwd = (T.x - at.x) * Math.sin(az) + (T.z - pz) * Math.cos(az), hh = 1.05 * size - (T.y - base), dh = Math.max(1, dist + fwd * Math.cos(el) - hh * Math.sin(el)), pu = this.H / (2 * tanH * dh);
        const short = this.hud + (this.strip ? 90 : 92) - (Rc.cy - (fwd * Math.sin(el) + hh * Math.cos(el)) * pu); if (short > 0) T.y += hk * short / (pu * Math.cos(el)); } }
    // and where its line goes over the thing it stands on, the place it goes to sits under the header with room for the line: two
    // lines' room in the strip, one in a window, which is low enough for this to matter only when it is short
    { const ovk = lerp(a.bubble === 'over' ? 1 : 0, b.bubble === 'over' ? 1 : 0, e), up = ovk > 0 ? this.props.over((a.bubble === 'over' ? A : B).key, _v5) : null;
      if (up){ const fwd = (T.x - up.x) * Math.sin(az) + (T.z - up.z) * Math.cos(az), hh = up.y - T.y, dh = Math.max(1, dist + fwd * Math.cos(el) - hh * Math.sin(el)), pu = this.H / (2 * tanH * dh);
        const short = this.hud + (this.strip ? 94 : 68) - (Rc.cy - (fwd * Math.sin(el) + hh * Math.cos(el)) * pu); if (short > 0){ const d = ovk * short / pu; T.x -= Math.sin(az) * Math.sin(el) * d; T.y += Math.cos(el) * d; T.z -= Math.cos(az) * Math.sin(el) * d; } } }
    // a leap higher than the cat is (into the box) would take its head out over the header and out of the window: the camera goes up with it, as far as its
    // ears need to stay under the header, and comes down with it as it lands
    let rise = 0; if (!this.strip && py - base > 0.02){ const fwd = (T.x - at.x) * Math.sin(az) + (T.z - pz) * Math.cos(az), hh = py + 1.2 * size - T.y, dh = Math.max(1, dist + fwd * Math.cos(el) - hh * Math.sin(el)), pu = this.H / (2 * tanH * dh);
      const short = this.hud + 12 - (Rc.cy - (fwd * Math.sin(el) + hh * Math.cos(el)) * pu), r = 40, up = short <= -r ? 0 : short >= r ? short : (short + r) * (short + r) / (4 * r); if (up > 0) rise = up / (pu * Math.cos(el)); }
    // (it does so over a moment of its own: a leap scrolled through quickly is over in a fifth of a second, and a camera tied to it would be thrown up and back)
    this.rise = this.reduced ? rise : damp(this.rise || 0, rise, rise > (this.rise || 0) ? 13 : 5.5, dt); T.y += this.rise;
    const P = _P.set(T.x + Math.sin(az) * Math.cos(el) * dist, T.y + Math.sin(el) * dist, T.z + Math.cos(az) * Math.cos(el) * dist);
    if (this.term.w > 0 && this.term.i >= 0){   // a session's window comes forward (props.js), and the camera leans in a little, level with it: the screen fills its
      const k = this.term.w * 0.13, tp = this.props.termWorld(this.term.i, _v2), nrm = this.props.termNormal(_v4); tp.x = T.x;   // slot already, so it does not go sideways, where the words are
      P.lerp(_v5.copy(tp).addScaledVector(nrm, 4.0 * this.H / (Rc.w * 2 * tanH)), k); T.lerp(tp, k); }
    const ox = (Rc.cx - this.W / 2) / (this.W / 2), oy = -(Rc.cy - this.H / 2) / (this.H / 2);
    cam.fov = fov; cam.position.copy(P); cam.lookAt(T); cam.updateProjectionMatrix();
    cam.projectionMatrix.elements[8] = -ox; cam.projectionMatrix.elements[9] = -oy; cam.projectionMatrixInverse.copy(cam.projectionMatrix).invert();
    cam.updateMatrixWorld();
    // what it looks at: the reader, mostly, and now and then what this part of the page is about (where it is watching the
    // screen, the other way round)
    const here = e < 0.5 ? A : B, turn = (this.t % 8) > 5.5, calls = this.asking && here.mark.ask != null, there = !calls && ((here.mark.watch ? !turn : turn) || this.t < this.props.attendT);   // (while it has something to ask the reader it has turned round to them, and keeps its eyes on them)
    const spot = opening ? room.screen.getWorldPosition(_v4) : !moving && !walking && there && this.intro > 0.9 ? this.props.spot(here.key, _v4) : null;
    const hs = !moving && !walking && this.intro > 0.9 ? this.props.hoverSpot(_v4) : null;   // and at once at what the pointer is over, if that can be pressed
    const gl = !hs && this.t < this.glanceT ? room.screenPet.getWorldPosition(_lk) : null;
    cat.lookAt(hs || gl || spot || (walking && ro.chase ? _lk.set(at.x + ro.want, py + 0.7, pz + 2.4) : P)); cat.lean.set(this.fine ? this.par.x : 0, this.fine ? this.par.y : 0); cat.night = this.night; cat.brace = here.key === 'reset' && !moving ? (this.cdLeft === 1 ? 1 : this.cdLeft === 2 ? 0.35 : 0) : 0;
    this.burn = damp(this.burn, this.wantBurn ? 1 : 0, 5, dt); cat.burn = this.burn; if (tk > 0.86 && !this.bye){ this.bye = true; cat.hello(); } else if (tk < 0.5) this.bye = false;   // a wave as the page ends
    cat.update(dt, cam);
    // everything else follows
    // the pets' drawings are fetched once the first picture is up (their shelf is in the picture the page opens on), one after another so that none holds a frame
    if (!this.stands && (this.smooth > this.petsAt - 2.5 || (!(navigator.connection || {}).saveData && (this.reduced || this.clock.elapsedTime > 0.4)))){ this.stands = true; this.props.loadStands(this.renderer); }
    room.walk.on = ww > 0.86 && this.roam.on && !this.reduced; room.walk.k = lerp(1, this.petScale, sstep(0.5, 0.9, ww));
    // where the page reads the release notes the camera stands by the screen's near corner, and the pet on the screen would stand right
    // over the cat at the printer, a second cat in one picture: it has strolled to the screen's far side (on a wide page that is behind
    // the words). On the first screen it strolls there and back by itself, every twelve seconds: the screen is the app's, and it is alive
    // (and in the strip, where the switches are read: the picture is cut just over the screen's foot there, and the pet would hang out from under the header)
    { const hm = (w.releases || 0) > (this.strip ? 0.5 : 0.45) || this.strip && (w.connect || 0) > 0.45 ? AWAY : !this.reduced && (w.hero || 0) > 0.9 && this.intro >= 1 ? STROLL[Math.floor((this.t + 7) / 12) % STROLL.length] : 2.42;
      if (hm < 0 && room.walk.home !== hm && !this.glanced && (w.hero || 0) > 0.9){ this.glanced = true; this.glanceT = this.t + 1.3; }   // the first time it sets off the cat looks over at it, once: so does the reader
      room.walk.home = hm; room.walk.snap = this.reduced; }
    room.update(this.t, this.night, this.lamp, dt, w.download || 0, mix('low', 0)); this.scene.environmentIntensity = room.envIntensity;
    const shot = e < 0.5 ? a : b;
    this.rings.group.position.set(px, base, pz); this.rings.setMode(shot.rings || 'off'); { const v = w.usage || 0; this.rings.live = this.reduced || (v > 0.62 ? true : v < 0.4 ? false : this.rings.live); } this.rings.update(dt, this.t, this.night, Math.atan2(cam.position.x - px, cam.position.z - pz), this.reduced);
    // the box comes down ahead of the cat, in the last stretch of its way there, and lands as it gets ready to jump. Going back it stays where it landed
    // until the picture has left it behind: a box does not fall upward
    { const dn = B.key === 'download' ? (j === i ? 1 : clamp((e - 0.68) / 0.2, 0, 1)) : 0; if (dn >= 1) this.boxLanded = true; else if (B.key !== 'download' || e < 0.45) this.boxLanded = false; this.props.boxDrop = this.boxLanded ? 1 : dn; }
    this.props.update(dt, this.t, w, this.night);
    { const gl = this.catGlow; gl.visible = this.night > 0.02;   // the glow of its trim, a little in front of it: on the desk and on its own front, and not a lamp under its chin
      if (gl.visible){ gl.position.set(px + Math.sin(cat.facing) * 0.55, py + 0.42 * size, pz + Math.cos(cat.facing) * 0.55); gl.color.copy(cat.mats.mint.color); gl.intensity = this.night * 0.5 * (1 - 0.4 * (w.download || 0)); } }
    this.overlay(moving || air > 0.05, !!shot.labels && (e < 0.15 || e > 0.85), tk > 0.2 ? 'none' : shot.bubble, e < 0.5 ? i : j);
    // the lens: sharp at the cat, or part of the way to the screen where the screen is what the part is about
    cam.getWorldDirection(_v5); const dCat = cat.anchor(_v6, 'mid').sub(P).dot(_v5), dScr = room.screen.getWorldPosition(_v3).sub(P).dot(_v5);
    let focus = lerp(dCat, dScr, mix('deep', 0)); focus = lerp(dScr, focus, sstep(0.25, 0.9, this.intro));
    if (this.term.w > 0 && this.term.i >= 0) focus = lerp(focus, this.props.termWorld(this.term.i, _v3).sub(P).dot(_v5), this.term.w);
    // where a part's words lie on the room itself (the first part's do; every other part has a sheet for them), that side of the picture is lifted a little toward the page's colour, so the type keeps its contrast over it
    const side = (r, S) => this.strip || r === full || S.sheets ? 0 : (r.left + r.width / 2 - cr.left > this.W / 2 ? -1 : 1), sa = side(fa, A), sb = side(fb, B), WL = this._wl, WR = this._wr, dim = lerp(1, 0.85, this.night);   // less by night, when the page is dark already and the wood should keep its warmth
    const lay = (s, sh, k, both = 0) => { if (!s) return; const o = s < 0 ? WL : WR, v = (key, d) => sh ? (sh[key] == null ? d : sh[key]) : mix(key, d), f0 = Math.max(clamp(v('full', 0.2), 0.02, 0.9), this.fold ? 0.4 : 0), f = lerp(f0, Math.min(f0, 0.34), both), x = lerp(Math.max(v('from', 0.6), f0 + 0.05), Math.min(Math.max(v('from', 0.6), f0 + 0.05), 0.52), both);   // both: the other side is lifted too, and then each keeps to its own half, so the middle of the picture stays clear
      o[0] = s < 0 ? f : 1 - f; o[1] = s < 0 ? x : 1 - x; o[2] = Math.max(v('wash', 0.45), this.fold ? v('fw', 0) : 0) * dim * k; o[3] = v('edge', 0) * k; o[4] = v('calm', 0) * this.night * k; o[5] = v('corner', 0) * k; };
    WL[2] = WL[3] = WL[4] = WL[5] = 0; WR[2] = WR[3] = WR[4] = WR[5] = 0;
    // The words of a part are gone before the camera sets off for the next, and the next part's are there when it has arrived: between the two the picture is the room alone, and their ground goes and comes with them.
    // (with motion reduced nothing travels, the words stay, and each ground is laid under the other's as before)
    // The words do not leave while their last lines are still in the middle of the window: a part taller than the window (the list of releases) is read to its end first (keep).
    { const cut = !this.reduced, wEnd = cut && this.slots[i].tall ? this.slots[i].wEnd : null, keep = wEnd == null ? 0 : sstep(0.18, 0.42, (wEnd - scrollY) / this.H), out = cut ? Math.max(1 - sstep(0.08, 0.42, e), keep) : 1 - sstep(0.35, 0.88, e), inn = cut ? sstep(0.64, 0.94, e) : sstep(0.12, 0.65, e);
      if (sa === sb) lay(sa, null, cut && j !== i ? Math.max(out, inn) : 1); else { lay(sa, a, out, sb ? inn : 0); lay(sb, b, inn, sa ? out : 0); }
      this.fadeCopy(i, j, cut && !this.strip && j !== i, out, inn); }
    // in the opening that ground is drawn over the room from its own edge of the window
    if (op < 1){ const ext = lerp(0.55, 1, sstep(0, 1, op)), al = sstep(0, 0.6, op); WL[0] *= ext; WL[1] *= ext; WR[0] = 1 - (1 - WR[0]) * ext; WR[1] = 1 - (1 - WR[1]) * ext;
      for (let n = 2; n < 6; n++){ WL[n] *= al; WR[n] *= al; } }
    // and that ground goes with the words: it reaches from where they begin to where they end, so the picture is clear again where they have gone by and where they
    // have not come yet. Words at rest have it from the top of the picture to its foot, as before; at the page's end the words are not a part's, and it is whole
    { const bd = this._bd, H = this.H, whole = this.strip ? 1 : Math.max(ok, qk); bd[0] = bd[2] = 2; bd[1] = bd[3] = -1;
      const put = (s, S) => { if (!s) return; const n = s < 0 ? 0 : 2, c = S.copy === undefined ? (S.copy = S.el.closest('.ch') ? S.el.closest('.ch').querySelector('.copy') : null) : S.copy; if (!c){ bd[n] = -1; bd[n + 1] = 2; return; }
        const r = c.getBoundingClientRect(), t = (r.top - cr.top) / H, b = (r.bottom - cr.top) / H; bd[n] = Math.min(bd[n], 1 - b - lerp(0.12, 0.45, sstep(0.3, 0.6, b))); bd[n + 1] = Math.max(bd[n + 1], 1 - t + lerp(0.45, 0.12, sstep(0.3, 0.6, t))); };
      put(sa, A); if (j !== i) put(sb, B);
      for (let n = 0; n < 4; n += 2){ const o = n ? WR : WL, none = bd[n] > bd[n + 1]; o[6] = none ? -1 : lerp(bd[n], -1, whole); o[7] = none ? 2 : lerp(bd[n + 1], 2, whole); } }
    this.frostNow();   // what lies under a sheet of the page is softened, as much as that sheet is there
    this.post.render(this.scene, cam, {bloom: this.glow ? lerp(0.3, 0.52, this.night) : 0, knee: lerp(1.15, 0.95, this.night), vignette: lerp(0.1, 0.3, this.night), grain: this.reduced ? 0 : 0.02, time: this.t,
      fade: Math.max(this.fade, this.blink), fadeColor: page, dof: {focus: Math.max(0.5, focus), range: mix('range', 0.8), k: mix('k', 0.03)}, washL: WL, washR: WR, foot: this.strip ? 1 : 0, frost: this.frost, frostW: this.W, frostH: this.H});
    this.govern(dt); this.first();
  }
  // the page's own pieces that follow the world: the button over the cat, its bubble, the app's pill under it, the gauge labels
  // say: where the cat's line goes when not over its head ('side': beside it), or 'none' where the strip has no room for it
  overlay(moving, labels, say, nk){
    const ov = this.o.overlay; if (!ov) return;
    if (this.strip && this.H - this.hud < 200) say = 'none';   // nor for the cat's line, in a strip that low
    const cam = this.camera, cat = this.cat, X = this.cx0, Y = this.cy0;
    const toScreen = v => { v.project(cam); return [(v.x + 1) / 2 * this.W, (1 - v.y) / 2 * this.H, v.z < 1]; };
    const [mx, my, front] = toScreen(cat.anchor(_v, 'mid')), [hx, hy] = toScreen(cat.anchor(_v2, 'head')), [fx, fy] = toScreen(cat.anchor(_v4, 'feet'));
    const tall = Math.max(24, Math.hypot(fx - hx, fy - hy)), half = tall * 0.3;
    const seen = front && cat.root.visible && mx > -60 && mx < this.W + 60 && my > -60 && my < this.H + 60 && Y + my > -40 && Y + my < innerHeight + 40;
    if (ov.hit){ const bw = half * 2.3, bh = tall * 0.9;   // not its feet: what stands in front of them (a key) is pressed there, not the cat
      ov.hit.style.visibility = seen ? 'visible' : 'hidden'; ov.hit.style.width = bw.toFixed(1) + 'px'; ov.hit.style.height = bh.toFixed(1) + 'px';
      ov.hit.style.transform = 'translate3d(' + (X + mx - bw / 2).toFixed(1) + 'px,' + (Y + my - bh * 0.56).toFixed(1) + 'px,0)'; }
    if (ov.bubble){ const inEl = ov.bubble.firstElementChild, bw = inEl.offsetWidth || 240, bh = inEl.offsetHeight || 40, hb = bw / 2 + 12, cx = X + mx;
      // beside the cat where something stands behind its head ('side'): on the side that leaves the words alone, as wide as that
      // side allows, and over its head after all where neither side has the room. It takes more room to move there than to stay.
      let side = 0, room = 0; if (this.bubFor !== nk){ this.bubFor = nk; this.bubSide = 0; }
      if (say === 'side'){ const cp = this.slots[nk] && this.slots[nk].words, r = cp ? cp.getBoundingClientRect() : null, has = !!r && r.width > 2;
        const right = (has && r.left > cx ? r.left - 14 : innerWidth - 26) - (cx + half + 20), left = cx - half - 20 - (has && r.right < cx ? r.right + 14 : 26), kept = this.bubSide > 0 ? right : this.bubSide < 0 ? left : 0;
        const mk = this.slots[nk] && this.slots[nk].mark, me = cam.matrixWorld.elements, first = mk && mk.ask != null && Math.sin(mk.ask) * me[0] + Math.cos(mk.ask) * me[2] < 0 ? -1 : 1;   // (where it turns to ask, its line is on the side it has turned to, if there is room there)
        if (kept >= 150){ side = this.bubSide; room = kept; } else if ((first > 0 ? right : left) >= 180){ side = first; room = first > 0 ? right : left; } else if ((first > 0 ? left : right) >= 180){ side = -first; room = first > 0 ? left : right; } }
      if (side !== this.bubSide || Math.abs(room - (this.bubRoom || 0)) > 3){ this.bubSide = side; this.bubRoom = room; ov.bubble.style.setProperty('--room', side ? Math.floor(room) + 'px' : '999px'); }
      const up = say === 'over' && this.slots[nk] ? this.props.over(this.slots[nk].key, _v5) : null, us = up ? toScreen(up) : null;   // from above, its line goes over the thing it stands on
      let bx = side ? cx + side * (half + 6) : clamp(X + (us ? us[0] : hx), hb, Math.max(hb, innerWidth - hb));
      const by0 = side ? clamp(Y + hy + (my - hy) * (this.strip ? 1.25 : 0.7), this.hud + 10 + bh / 2, Math.max(this.hud + 10 + bh / 2, (this.strip ? Y + this.H : innerHeight) - 10 - bh / 2)) : Math.max(Y + (us ? us[1] : hy) - 10, this.hud + bh + 22);
      const sl = this.slots[nk]; let lo = -1e9, hi = 1e9, by = by0;
      if (!side && sl && sl.lines && sl.lines.length){ const o = sl.section.getBoundingClientRect().top, t0 = by - bh - 22 - o, t1 = by - 6 - o;   // over its head, but never over the words: it moves along, past the lines level with it
        for (const L of sl.lines) if (L[3] > t0 && L[1] < t1){ if (L[0] + L[2] < cx * 2) lo = Math.max(lo, L[2] + 14 + bw / 2); else hi = Math.min(hi, L[0] - 14 - bw / 2); }
        if (lo <= hi) bx = clamp(clamp(bx, lo, hi), hb, Math.max(hb, innerWidth - hb)); }
      // nor over what the part has put there to be read (the slip out of the printer): it stops short of that thing's edge, and where the words leave it no room to, it goes above
      const kp = !side && sl ? this.props.clear(sl.key, _v6) : null;
      if (kp){ const ks = toScreen(kp), edge = X + ks[0] - 12 - bw / 2; if (bx > edge && by > Y + ks[1] - 4){ if (edge >= lo && edge >= hb && X + hx - edge <= hb - 30) bx = edge; else { by = Math.max(Y + ks[1] - 6, this.hud + bh + 22); if (by > Y + ks[1] - 4) bx = Math.min(bx, Math.max(edge, X + hx - hb + 30, lo, hb)); } } }   // (and where a low window leaves no room above either, as far aside as its tail still reaches the cat)
      ov.bubble.classList.toggle('side', side !== 0); ov.bubble.classList.toggle('l', side < 0); ov.bubble.style.setProperty('--x', bx.toFixed(1) + 'px'); ov.bubble.style.setProperty('--y', by.toFixed(1) + 'px');
      ov.bubble.style.setProperty('--tail', clamp(X + hx - bx, -hb + 30, hb - 30).toFixed(1) + 'px'); ov.bubble.classList.toggle('away', !seen || say === 'none' || this.leap > 0.5); }   // (nor does it speak in the middle of a leap as high as itself)
    const placed = [];
    if (ov.labels) ov.labels.forEach((el, k) => { if (!el) return; const show = seen && labels && !moving && this.rings.shown(k);
      el.classList.toggle('on', !!show); if (!show) return; let [x, y] = toScreen(this.rings.end(k, _v)); const hw = half * 0.92, hh = tall * 0.56;
      const inside = Math.abs(x - mx) < hw + 8 && Math.abs(y - my) < hh, left = x < mx;   // an end that falls on the cat: the label steps aside
      if (inside) x = left ? mx - hw - 8 : mx + hw + 8;
      for (let n = 0; n < 3; n++) for (const p of placed) if (p.left === left && Math.abs(p.x - x) < 130 && Math.abs(p.y - y) < 27) y = p.y + (y >= p.y ? 27 : -27);   // two ends close together: stack the labels
      placed.push({x, y, left}); el.dataset.side = left ? 'l' : 'r';
      el.style.transform = 'translate3d(' + (X + x).toFixed(1) + 'px,' + (Y + y).toFixed(1) + 'px,0)'; });
    for (let k = 0; k < this.slots.length; k++){ const sl = this.slots[k], el = sl.pill; if (!el) continue;
      const on = seen && !moving && k === this.active && Math.abs(this.smooth - k) < 0.1 && this.term.w < 0.2 && this.intro > 0.8;
      if (on !== sl.pillOn){ sl.pillOn = on; el.classList.toggle('on', on); }
      if (on){ let ax = fx, ay = fy; const u = this.props.under(sl.key, _v5); if (u){ const s = toScreen(u); ax = s[0]; ay = s[1]; }   // under what the part is about, where that is not the cat
        const pw = el.offsetWidth; let lo = !this.strip && innerWidth > 1020 ? 52 : 8, hi = Math.max(lo, innerWidth - pw - 8);   // clear of the ladder at the left edge
        if (this.fold){ const mid = innerWidth / 2; if (X + ax > mid) lo = Math.max(lo, Math.min(mid + 18, hi)); else hi = Math.max(lo, Math.min(hi, mid - 18 - pw)); }   // and on a folded screen, of the fold: it keeps to the half it is in
        const x = clamp(X + ax - pw / 2, lo, hi);
        let y = Math.min(Y + ay + (sl.key === 'pets' ? -el.offsetHeight / 2 : this.strip ? 8 : 16), Y + this.H - el.offsetHeight - 8); if (sl.hint === undefined) sl.hint = el.querySelector('.hint');   // it never hangs out of the picture (a strip, a short window)
        if (sl.hint){ const tight = y + el.offsetHeight + sl.hint.offsetHeight + 14 > innerHeight; if (tight !== sl.tight){ sl.tight = tight; el.classList.toggle('tight', tight); } }   // the line under the pill is dropped where it would run off the screen
        el.style.transform = 'translate3d(' + x.toFixed(1) + 'px,' + y.toFixed(1) + 'px,0)';
        if (sl.cap === undefined) sl.cap = el.parentNode ? el.parentNode.querySelector('.example') : null;
        // an example's caption goes under the pill it is about, where the window has the room; in a low one beside it, on the picture's side, in what room
        // there is; and with room at neither, its first words alone over the pill's corner (never under the pill itself, where the fallback place at the
        // foot of the column would have it)
        if (sl.cap){ const c = sl.cap, ph = el.offsetHeight, cy = y + ph + 8, by = !this.strip && cy + c.offsetHeight + 8 < innerHeight, R = this.rect;
          const roomR = by || this.strip ? 0 : Math.min(innerWidth - 12, X + R.cx + R.w / 2) - (x + pw + 10), roomL = by || this.strip ? 0 : x - 10 - Math.max(lo, X + R.cx - R.w / 2);
          const st = this.strip ? 0 : by ? 1 : roomR >= 170 ? 2 : roomL >= 170 ? 3 : 4;
          if (st !== (sl.capBy | 0)){ sl.capBy = st; c.classList.toggle('by', st > 0); c.classList.toggle('tab', st === 4); c.style.maxWidth = c.style.textAlign = ''; if (!st) c.style.transform = ''; }
          if (st === 1) c.style.transform = 'translate3d(' + (x + (pw - c.offsetWidth) / 2).toFixed(1) + 'px,' + cy.toFixed(1) + 'px,0)';
          else if (st === 4) c.style.transform = 'translate3d(' + x.toFixed(1) + 'px,' + (y - c.offsetHeight - 6).toFixed(1) + 'px,0)';
          else if (st){ c.style.maxWidth = Math.floor(st === 2 ? roomR : roomL) + 'px'; c.style.textAlign = st === 2 ? 'left' : 'right';
            c.style.transform = 'translate3d(' + (st === 2 ? x + pw + 10 : x - 10 - c.offsetWidth).toFixed(1) + 'px,' + (y + ph - c.offsetHeight).toFixed(1) + 'px,0)'; } } }
      else if (this.strip && sl.capBy){ sl.capBy = 0; sl.cap.classList.remove('by', 'tab'); sl.cap.style.transform = sl.cap.style.maxWidth = sl.cap.style.textAlign = ''; } }
    const rest = !moving && Math.abs(this.smooth - this.active) < 0.06; if (rest !== this.rest){ this.rest = rest; document.documentElement.classList.toggle('world-rest', rest); }
    // a hand over what can be pressed in the world
    if (this.fine && this.px != null && (this.frames & 3) === 0) this.hoverCheck();
  }
  // what the pointer is over, if it can be pressed: the hand, and the thing itself answers. True when that has changed.
  hoverCheck(){ const over = this.hoverAt && this.hoverAt.closest && this.hoverAt.closest('a,button,input,select,label,summary,[role="button"],[data-ui]');
    this.overUi = !!over; this.props.petOver = !!(over && over.id === 'petHit'); const hit = over || this.px == null ? null : this.pick(this.px, this.py), changed = hit !== (this.props.hover || null); document.documentElement.classList.toggle('world-press', !!hit); this.props.hover = hit; return changed; }
  dropFloor(){ if (this.floorCss && this.o.onFloor){ this.floorCss = ''; this.o.onFloor(''); } }   // the page goes back to its own background
  hideOverlay(){ const ov = this.o.overlay || {}; if (ov.hit) ov.hit.style.visibility = 'hidden'; if (ov.bubble) ov.bubble.classList.add('away');
    for (const el of ov.labels || []) if (el) el.classList.remove('on'); for (const s of this.slots) if (s.pill){ s.pill.classList.remove('on'); s.pillOn = false; } }
  // Frames that run long cost sharpness first, a quarter at a time, and the glow last. A long run of quick frames gives one
  // step back, and each time that turns out too much it waits twice as long before trying again.
  govern(dt){
    this.frames++;
    if (this.frames < 150 || this.grace > 0){ if (this.grace > 0) this.grace--; this.slow = 0; return; }   // opening, and coming back to the tab, are not this device's pace
    this.pace = this.pace ? this.pace + (Math.min(this.raw, 0.25) - this.pace) * 0.05 : this.raw; if (this.steady) return;
    this.slow = dt > 1 / 40 ? this.slow + 1 : Math.max(0, this.slow - 0.5); this.quick = dt < 1 / 50 ? this.quick + 1 : 0;
    if (this.slow > 45){ this.slow = 0; if (this.steps === 0) this.paceAt = this.pace;
      // Steps that bought nothing: the pace is not the picture's doing (a screen or a power mode that draws thirty a second).
      // The picture gets its quality back and is left alone.
      if (this.steps >= Math.min(2, this.drops + 1) && this.pace > this.paceAt * 0.88){ this.steady = true; this.steps = 0; this.quality(); return; }
      if (this.steps <= this.drops){ this.quick = 0; this.steps++; if (this.stepped) this.backAfter = Math.min(this.backAfter * 2, 4800); this.stepped = false; this.quality(); } }
    else if (this.steps > 0 && this.quick > this.backAfter){ this.quick = 0; this.slow = 0; this.steps--; this.stepped = true; this.quality(); }
  }
  quality(){ this.resize(); this.glow = this.q.bloom && this.steps <= this.drops; this.dirty = true; }
  // how much of a part's words is there: all of them at rest, none while the camera is between two parts
  // The sheet of the page a part's words are on: it stands before the room, which is whole and sharp all round it (the first part has none: its few large words lie on the wall itself).
  // What lies under a sheet is softened as frosted glass would soften it, so the room stays behind the words and does not show through them as a ghost.
  // Each: where it is on the page, how round its corners are.
  findSheets(){ for (const s of this.slots){ const el = this.strip || !s.words || s.section.classList.contains('hero') ? null : s.words;
      s.sheets = el ? [{el, r: [0, 0, 0, 0], rad: parseFloat(getComputedStyle(el).borderTopLeftRadius) || 16}] : null; if (s.sheets) for (const o of s.sheets) this.readSheet(o); } }
  readSheet(o){ const r = o.el.getBoundingClientRect(), sy = scrollY; o.r[0] = r.left; o.r[1] = r.top + sy; o.r[2] = r.right; o.r[3] = r.bottom + sy; }
  // those in or near the window are read again in every frame: a sheet comes up into its place as its part is first come to
  syncSheets(){ const sy = scrollY, H = this.H; for (const s of this.slots) if (s.sheets) for (const o of s.sheets) if (o.r[3] - sy > -80 && o.r[1] - sy < H + 80) this.readSheet(o); }
  frostNow(){ const FR = this.frost || (this.frost = [[0, 0, 0, 0, 0, 16], [0, 0, 0, 0, 0, 16]]), sy = scrollY, W = this.W, H = this.H; FR[0][4] = FR[1][4] = 0; if (this.strip) return; let n = 0;
    for (const s of this.slots){ const amt = s.sheets ? (s.fadeV === undefined ? 1 : s.fadeV) : 0; if (amt <= 0.01) continue;
      for (const o of s.sheets){ const y0 = o.r[1] - sy, y1 = o.r[3] - sy; if (n > 1 || y1 < 0 || y0 > H) continue; const f = FR[n++]; f[0] = o.r[0] / W; f[1] = 1 - y1 / H; f[2] = o.r[2] / W; f[3] = 1 - y0 / H; f[4] = amt; f[5] = o.rad; } } }
  fadeCopy(i, j, on, out, inn){ for (let n = 0; n < this.slots.length; n++){ const S = this.slots[n], v = !on ? 1 : n === i ? out : n === j ? inn : 1; if (S.fadeV === v || (S.fadeV === undefined && v === 1)) continue; S.fadeV = v;
      const ch = S.copy === undefined ? S.el.closest('.ch') : null, c = S.copy === undefined ? (S.copy = ch ? ch.querySelector('.copy') : null) : S.copy; if (!c) continue;
      if (v > 0.998){ c.style.removeProperty('--fade'); delete c.dataset.away; } else { c.style.setProperty('--fade', v.toFixed(3)); if (v < 0.3) c.dataset.away = ''; else delete c.dataset.away; } } }
  destroy(){
    if (!this.alive) return; this.alive = false; cancelAnimationFrame(this.raf); arrivals.delete(this.onArrive); this.dropFloor(); for (const f of this.off) f(); if (this.ro) this.ro.disconnect(); if (DEV.world === this) DEV.world = null;
    // nothing the world placed stays where it left it: the page lays these out itself from here
    const ov = this.o.overlay || {}; document.documentElement.classList.remove('world-press', 'world-rest', 'world-plain'); for (const S of this.slots || []) if (S.copy){ S.copy.style.removeProperty('--fade'); delete S.copy.dataset.away; }
    for (const el of [ov.hit, ov.bubble, ...(ov.labels || []), ...this.slots.map(s => s.pill)]) if (el){ el.removeAttribute('style'); el.classList.remove('on', 'away', 'side', 'tight'); }
    this.cat.dispose(); this.rings.dispose(); this.props.dispose(); this.room.dispose(); this.post.dispose();
    this.scene.traverse(o => { if (o.geometry) o.geometry.dispose(); const ms = o.material ? (Array.isArray(o.material) ? o.material : [o.material]) : []; for (const m of ms){ for (const k in m){ const v = m[k]; if (v && v.isTexture) v.dispose(); } m.dispose(); } });
    this.renderer.dispose();
  }
}

// The page calls this once. It answers with the world, or null when this device cannot draw it (the page then shows flat pets).
export function createStage(canvas, options){
  try { return new World(canvas, options || {}); } catch (e) { console.warn('[world]', e); return null; }
}
