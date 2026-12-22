// The page's 3D world: one desk, one camera, one pet. The page scrolls as any page does; where it has got to decides which
// stop on the desk the pet stands at and how the camera sees it. Each part of the page has a "slot" element, and the camera
// is set so the pet lands in that element on screen, so the layout (phones, folded and unfolded screens, two halves of a
// hinge) is decided by CSS and the world follows. On a narrow screen the canvas is a strip pinned over the page instead,
// and the pet is framed in that strip.
import * as THREE from 'three';
import {DEG, clamp, lerp, damp, sstep, ease, Tweens, INK, ink, qualityFor, repaint} from './world/kit.js';
import {Post} from './world/post.js';
import {Pet} from './world/pet.js';
import {Rings} from './world/rings.js';
import {Desk, STATIONS, ORDER} from './world/desk.js';
import {Props} from './world/props.js';
const _floor = new THREE.Color();

// How the camera sees each stop. az, el: degrees round and above the pet; frame: world height that fills the slot; wide: world
// width that has to fit across it; lift: the height it looks at; look: where it looks, from the pet; rings: how the gauges are
// arranged; labels: the gauges carry their names; night/lamp: the light; m: what differs when the world is the strip.
const SHOTS = {
  hero:      {az: -21, el: 12, fov: 27, frame: 3.5, wide: 4.6, lift: 0.82, rings: 'armillary', stand: 0.11, look: [0.3, 0, -0.25], m: {frame: 2.9, look: [0.35, 0, -0.25], lift: 0.85}},
  providers: {az: 20,  el: 18, fov: 28, frame: 3.2, wide: 4.9, lift: 0.6,  rings: 'orbit', look: [1.15, 0, -0.2], m: {frame: 2.6, wide: 7.4, look: [0.9, 0, -0.2]}},
  usage:     {az: -7,  el: 40, fov: 30, frame: 4.2, wide: 4.7, lift: 0.3,  rings: 'dial', labels: true, m: {frame: 3.3}},
  reset:     {az: 9,   el: 5,  fov: 26, frame: 3.8, wide: 5.4, lift: 1.05, rings: 'halo', night: 1, lamp: 0, bubble: 'side', look: [-0.6, 0, 0], m: {frame: 3.35, lift: 0.92, bubble: 'none', look: [-0.25, 0, 0]}},
  alerts:    {az: -22, el: 15, fov: 30, frame: 5.2, wide: 6.6, lift: 1.9,  rings: 'off', bubble: 'side', look: [1.0, 0, -1.1], m: {frame: 5.0, lift: 2.3, bubble: 'head', look: [0.6, 0, -1.0]}},
  connect:   {az: 16,  el: 12, fov: 28, frame: 3.5, wide: 4.9, lift: 0.95, rings: 'off', look: [1.2, 0, -0.1], m: {frame: 2.9, look: [0.75, 0, -0.1]}},
  pets:      {az: 0,   el: 17, fov: 30, frame: 3.9, wide: 4.9, lift: 0.75, rings: 'off', stand: 0.12, look: [0, 0, -0.9], m: {frame: 3.1}},
  walk:      {az: 15,  el: 23, fov: 30, frame: 3.9, wide: 5.6, lift: 0.45, rings: 'off', look: [0.25, 0, -0.9], m: {frame: 3.1}},
  releases:  {az: 19,  el: 15, fov: 28, frame: 3.4, wide: 4.3, lift: 0.6,  rings: 'off', look: [0.55, 0, -0.2], m: {frame: 2.8}},
  download:  {az: 13,  el: 10, fov: 27, frame: 3.3, wide: 4.6, lift: 0.82, rings: 'armillary', stand: 0.11, look: [0.35, 0, -0.3], m: {frame: 2.55, look: [0.2, 0, 0], lift: 0.7}},
};
const EDGE = [0.06, 0.94];   // of the way from one stop to the next: a moment of rest at each end
const _v = new THREE.Vector3(), _v2 = new THREE.Vector3(), _v3 = new THREE.Vector3(), _v4 = new THREE.Vector3(), _v5 = new THREE.Vector3(), _q = new THREE.Quaternion(), _c = new THREE.Color();

class World {
  constructor(canvas, o){
    this.canvas = canvas; this.o = o; this.reduced = !!o.reducedMotion; this.q = qualityFor(); this.alive = true;
    const r = this.renderer = new THREE.WebGLRenderer({canvas, antialias: false, alpha: false, depth: false, stencil: false, powerPreference: 'high-performance'});
    if (!r.capabilities.isWebGL2) throw new Error('webgl2');
    r.outputColorSpace = THREE.SRGBColorSpace; r.toneMapping = THREE.NoToneMapping; r.shadowMap.enabled = true;
    r.shadowMap.type = this.q.tier > 0 ? THREE.VSMShadowMap : THREE.PCFSoftShadowMap; r.setClearColor(INK.day.bg, 1);
    this.scene = new THREE.Scene(); this.camera = new THREE.PerspectiveCamera(28, 1, 0.1, 140);
    this.tweens = new Tweens(); this.clock = new THREE.Clock(); this.t = 0;
    this.desk = new Desk(r, this.q); this.rings = new Rings();
    this.pet = new Pet({base: o.sprites, meta: o.meta, tweens: this.tweens, reduced: this.reduced});
    this.props = new Props({base: o.sprites, tweens: this.tweens, pooled: this.desk.pooled, reduced: this.reduced});
    this.pet.root.add(this.rings.group);
    this.scene.add(this.desk.group, this.props.group, this.pet.root);
    this.scene.background = this.desk.bg; this.scene.fog = this.desk.fog; this.scene.environment = this.desk.env.texture;
    this.post = new Post(r, this.q);
    this.dark = !!o.dark; this.themeNight = this.dark ? 1 : 0; this.night = this.themeNight; this.lamp = 1; this.tone = null;
    this.slots = []; this.spans = []; this.exact = 0; this.smooth = 0; this.active = -1; this.dirty = true;
    this.pointer = new THREE.Vector2(); this.par = new THREE.Vector2(); this.fine = matchMedia('(hover: hover) and (pointer: fine)').matches;
    this.focus = new THREE.Vector3(); this.rect = {cx: 0, cy: 0, w: 1, h: 1}; this.ppu = 100; this.cx0 = 0; this.cy0 = 0;
    this.intro = this.reduced ? 1 : 0; this.fade = this.reduced ? 0 : 1; this.started = false;
    this.term = {i: -1, w: 0}; this.roam = {on: true, x: 0, dir: 1, pause: 0.6}; this.petScale = 1; this.burn = 0; this.wantBurn = false;
    this.ray = new THREE.Raycaster(); this.dpr = 1; this.slow = 0; this.quick = 0; this.frames = 0; this.steps = 0; this.backAfter = 300; this.grace = 0; this.glow = this.q.bloom; this.blink = 0;
    this.W = 1; this.H = 1; this.strip = false; this.hud = 60; this.resize();
    this.on = (t, ev, fn, opt) => { t.addEventListener(ev, fn, opt); this.off.push(() => t.removeEventListener(ev, fn, opt)); }; this.off = [];
    this.on(window, 'scroll', () => { this.read(); }, {passive: true});
    this.on(window, 'resize', () => { this.resize(); this.measure(); this.read(); }, {passive: true});
    this.on(window, 'pointermove', e => { if (e.pointerType === 'touch') return; const x = e.clientX - this.cx0, y = e.clientY - this.cy0;
      this.pointer.set(clamp(x / this.W, 0, 1) * 2 - 1, -(clamp(y / this.H, 0, 1) * 2 - 1)); this.px = x; this.py = y; this.hoverAt = e.target; }, {passive: true});
    this.on(window, 'click', e => this.click(e));
    this.on(document, 'visibilitychange', () => { this.clock.getDelta(); this.dirty = true; this.grace = 40; });
    this.on(canvas, 'webglcontextlost', e => { e.preventDefault(); this.fail(); });
    // a typeface that arrives after the first drawing: what is drawn on canvas (numerals, terminal lines, labels) is drawn again in it
    if (document.fonts && document.fonts.addEventListener) this.on(document.fonts, 'loadingdone', () => { clearTimeout(this.fontT);
      this.fontT = setTimeout(() => { if (this.alive){ repaint(); this.dirty = true; } }, 200); });
    const hit = o.overlay && o.overlay.hit;
    if (hit){ let down = null;   // a sideways drag on the pet spins its rings
      this.on(hit, 'pointerdown', e => { down = {x: e.clientX}; });
      this.on(window, 'pointermove', e => { if (!down) return; const dx = e.clientX - down.x; down.x = e.clientX; this.rings.nudge(dx * 0.035); this.dirty = true; }, {passive: true});
      this.on(window, 'pointerup', () => { down = null; }); this.on(window, 'pointercancel', () => { down = null; }); }
    if (typeof ResizeObserver !== 'undefined'){ this.ro = new ResizeObserver(() => { this.resize(); this.measure(); this.read(); }); this.ro.observe(document.body); this.ro.observe(canvas); }
    this.loop = this.loop.bind(this);
    this.pet.setPet(o.pet || 'cat').then(() => { this.props.choose(this.pet.key, true); this.ready(); }, () => this.fail());
  }
  fail(){ if (!this.alive) return; const f = this.o.onError; this.destroy(); if (f) f(); }
  ready(){ if (!this.alive || this.started) return; this.started = true; this.resize(); this.measure(); this.read(); this.smooth = this.exact;
    // every stop's materials are built now, while the page is still opening, and not as each stop first comes into view
    try { const r = this.renderer; if (typeof r.compileAsync === 'function'){ r.setRenderTarget(this.post.scene); r.compileAsync(this.scene, this.camera).catch(() => {}); r.setRenderTarget(null); } } catch (e) {}
    this.raf = requestAnimationFrame(this.loop);
    if (!this.reduced){ this.tweens.add(1.9, k => { this.intro = k; }, ease.out5); this.tweens.add(0.9, k => { this.fade = 1 - k; }, ease.out3); }
  }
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
    this.post.setSize(Math.round(w * this.dpr), Math.round(h * this.dpr)); this.camera.aspect = w / h; this.dirty = true;
  }
  // ── the conductor: where the page has scrolled to, as "stop 2.35" ──
  setSlots(list){ this.slots = list.filter(s => s.el && SHOTS[s.key]).map(s => Object.assign({}, s, {shot: SHOTS[s.key], shotM: Object.assign({}, SHOTS[s.key], SHOTS[s.key].m),
    at: STATIONS[s.key], pad: ORDER.indexOf(s.key), section: s.el.closest('section') || s.el, words: (s.el.closest('section') || s.el).querySelector('.copy'), pillOn: null}));
    this.petsAt = this.slots.findIndex(s => s.key === 'pets'); this.measure(); this.read(); this.smooth = this.exact; this.dirty = true; }
  // Each part of the page holds its stop while it fills the part of the screen the words are read in (all of it, or what is
  // left under the strip), however tall it is; the journey to the next stop happens as one part hands over to the next.
  measure(){
    const H = innerHeight, max = Math.max(1, document.documentElement.scrollHeight - H), top = this.strip ? Math.min(H * 0.7, this.canvas.clientHeight) : 0, V = H - top, g = V * 0.38;
    this.spans = this.slots.map(s => { const r = s.section.getBoundingClientRect(), mid = r.top + scrollY + r.height / 2 - (top + V / 2), half = Math.max(0, r.height / 2 - g);
      return [clamp(mid - half, 0, max), clamp(mid + half, 0, max)]; });
    if (this.spans.length) this.spans[0][0] = 0;
    for (let i = 1; i < this.spans.length; i++){ const p = this.spans[i - 1], c = this.spans[i]; c[0] = Math.max(c[0], p[1] + 1); c[1] = Math.max(c[1], c[0]); }
  }
  read(){
    const S = this.spans, y = scrollY, n = S.length; let p = Math.max(0, n - 1);
    for (let i = 0; i < n; i++) if (y <= S[i][1]){ p = i === 0 || y >= S[i][0] ? i : i - 1 + (y - S[i - 1][1]) / Math.max(1, S[i][0] - S[i - 1][1]); break; }
    this.exact = p; this.dirty = true;
    const idx = Math.round(p); if (idx !== this.active && this.slots[idx]){ this.active = idx; if (this.o.onChapter) this.o.onChapter(this.slots[idx].key); }
  }
  progress(){ return this.slots.length > 1 ? this.exact / (this.slots.length - 1) : 0; }
  // ── what the page asks for ──
  setTheme(dark){ this.dark = !!dark; this.dirty = true; }
  // the page has cut to another part behind its own dip: the world is simply there, with no journey and no blink
  snap(){ this.measure(); this.read(); this.smooth = this.exact; if (this.blinkTw){ this.tweens.cancel(this.blinkTw); this.blinkTw = null; } this.blink = 0; this.dirty = true; }
  setPet(key){ if (key === this.pet.key) return; this.props.choose(key); this.pet.setPet(key).then(() => { this.pet.poke(); this.dirty = true; }, () => {}); this.dirty = true; }
  play(name){ this.pet.play(name === 'running-right' || name === 'running-left' ? 'running' : name); }
  jump(){ this.pet.jump(); }
  poke(){ this.pet.poke(); }
  setMood(name){ this.pet.setRest(name); }
  setRings(v){ this.rings.set(v); this.dirty = true; }
  setBurn(on){ this.wantBurn = !!on; }
  wake(){ this.measure(); this.read(); this.dirty = true; }
  goTo(){ this.dirty = true; }
  setProviders(s){ this.props.setProviders(s); this.dirty = true; }
  pressKey(k){ this.props.pressKey(k); }
  setCountdown(text, zero){ this.props.setCountdown(text, zero); this.dirty = true; }
  resetNow(){ this.pet.jump(0.8); this.props.pulse(this.pet.root.position, 0x3BE0A6); this.props.burst(this.pet.root.position);
    if (!this.reduced){ if (this.lampTw) this.tweens.cancel(this.lampTw); this.lampTw = this.tweens.add(0.5, k => { this.lampUp = k; }, ease.out3, () => { this.lampTw = this.tweens.add(2.4, () => {}, ease.lin, () => { this.lampTw = this.tweens.add(1.4, k => { this.lampUp = 1 - k; }, ease.inOut); }); }); } }
  setTerms(list){ this.props.setTerms(list); this.dirty = true; }
  focusTerm(i){ if (this.reduced || i < 0) return; this.term.i = i; if (this.termTw) this.tweens.cancel(this.termTw);
    this.termTw = this.tweens.add(0.95, k => { this.term.w = k; }, ease.inOut, () => { this.termTw = this.tweens.add(2.6, () => {}, ease.lin, () => { this.termTw = this.tweens.add(0.85, k => { this.term.w = 1 - k; }, ease.inOut, () => { this.term.i = -1; }); }); }); }
  setAI(s){ this.props.setAI(s); this.dirty = true; }
  setVersion(tag){ this.props.setVersion(tag); this.dirty = true; }
  setRoam(on){ this.roam.on = !!on; }
  setPetScale(k){ this.petScale = clamp(k, 0.5, 1.8); this.dirty = true; }
  // ── a press on something in the world (a key, a terminal, a pet on the turntable) ──
  pick(x, y){ if (x < 0 || y < 0 || x > this.W || y > this.H) return null; this.ray.setFromCamera(_v2.set(x / this.W * 2 - 1, -(y / this.H * 2 - 1), 0.5), this.camera);
    const h = this.ray.intersectObjects(this.props.pickable, false)[0]; return h && h.object.visible && h.object.parent ? h.object.userData.pick : null; }
  click(e){ if (!this.started || e.defaultPrevented || (e.target.closest && e.target.closest('a,button,input,select,textarea,label,summary,[role="button"],[data-ui]'))) return;
    const p = this.pick(e.clientX - this.cx0, e.clientY - this.cy0); if (!p) return; const on = this.o.on || {};
    if (p.kind === 'provider'){ if (on.provider) on.provider(p.key); }
    else if (p.kind === 'term'){ if (on.term) on.term(p.i); }
    else if (p.kind === 'pet'){ if (on.pet) on.pet(p.key); } }
  // ── one frame ──
  loop(){
    if (!this.alive) return; this.raf = requestAnimationFrame(this.loop);
    if (document.hidden) return;
    const raw = this.clock.getDelta(), dt = Math.min(raw, 1 / 30); this.raw = raw; const busy = this.tweens.list.length > 0 || Math.abs(this.smooth - this.exact) > 1e-4;
    if (this.reduced && !this.dirty && !busy) return;
    const n = this.slots.length; if (!n) return;
    const cr = this.canvas.getBoundingClientRect(); this.cx0 = cr.left; this.cy0 = cr.top;
    if (cr.bottom < -40 || cr.top > innerHeight + 40){ if (!this.away){ this.away = true; this.hideOverlay(); this.dropFloor(); } this.first(); return; }   // the strip has scrolled out with the page
    this.away = false; this.dirty = false; this.t += this.reduced ? 0 : dt; this.tweens.update(dt);
    // a jump across the page (a link to a part far away, a dragged scrollbar) is a cut: the world lands just short of the stop, behind a blink of the page's own colour
    if (!this.reduced && Math.abs(this.exact - this.smooth) > 1.5){ this.smooth = this.exact - Math.sign(this.exact - this.smooth) * 0.5;
      if (this.blinkTw) this.tweens.cancel(this.blinkTw); this.blink = 1; this.blinkTw = this.tweens.add(0.6, k => { this.blink = 1 - k; }, ease.inOut); }
    const prev = this.smooth; this.smooth = this.reduced ? this.exact : damp(this.smooth, this.exact, 4.6, dt); if (Math.abs(this.smooth - this.exact) < 1e-4) this.smooth = this.exact;
    const i = clamp(Math.floor(this.smooth), 0, n - 1), j = Math.min(n - 1, i + 1), f = j === i ? 0 : this.smooth - i, e = sstep(EDGE[0], EDGE[1], f);
    const A = this.slots[i], B = this.slots[j], a = this.strip ? A.shotM : A.shot, b = this.strip ? B.shotM : B.shot, mix = (k, d) => lerp(a[k] == null ? d : a[k], b[k] == null ? d : b[k], e);
    // the light: the theme's, or the night a stop asks for
    this.themeNight = damp(this.themeNight, this.dark ? 1 : 0, 3.2, dt); if (Math.abs(this.themeNight - (this.dark ? 1 : 0)) < 0.012) this.themeNight = this.dark ? 1 : 0;
    this.night = Math.max(this.themeNight, sstep(0.32, 0.68, mix('night', 0))); this.lamp = Math.max(mix('lamp', 1), this.lampUp || 0);
    // The floor blends in linear light, so half way to night it is still pale. The page's type turns light only where light type
    // reads better on it than dark type does, about four fifths of the way, and turns back a little before that.
    const tone = this.night > (this.tone ? 0.75 : 0.81); if (tone !== this.tone){ this.tone = tone; if (this.o.onTone) this.o.onTone(tone); }
    // On a narrow screen the page shows below the strip. Between day and night it takes the floor's colour frame by frame, so
    // there is one ground under both, as on a wide screen where the floor is the whole view.
    const floor = this.strip && this.night > 0.002 && this.night < 0.998 ? '#' + ink(_floor, 'bg', this.night).getHexString() : '';
    if (floor !== this.floorCss){ this.floorCss = floor; if (this.o.onFloor) this.o.onFloor(floor); }
    // the pet: on its way between two stops it runs, and only while the page is actually moving
    const pet = this.pet, pos = pet.root.position, w = {};
    this.slots.forEach((s, k) => { w[s.key] = clamp(1 - Math.abs(this.smooth - k), 0, 1); });
    let px = lerp(A.at[0], B.at[0], e), pz = lerp(A.at[1], B.at[1], e); const py = mix('stand', 0);
    const speed = (this.smooth - prev) / Math.max(dt, 1e-3), moving = !this.reduced && e > 0.02 && e < 0.98 && Math.abs(speed) > 0.03;
    const walking = (w.walk || 0) > 0.86 && this.roam.on && !this.reduced && !moving;
    if (walking){ const ro = this.roam; if (ro.pause > 0) ro.pause -= dt; else { ro.x += ro.dir * dt * 0.95; if (Math.abs(ro.x) > 1.5){ ro.x = Math.sign(ro.x) * 1.5; ro.dir *= -1; ro.pause = 1.2; } } }
    else if (!((w.walk || 0) > 0.5)) this.roam.x = damp(this.roam.x, 0, 4, dt);
    const roamX = this.roam.x * sstep(0.5, 0.9, w.walk || 0); px += roamX;   // the pet strolls; the camera stays with the desk
    pos.set(px, py, pz);
    this.camera.getWorldDirection(_v);
    if (moving) pet.run(Math.sign(speed) * (B.at[0] >= A.at[0] ? 1 : -1) * (_v.z < 0 ? 1 : -1));
    else if (walking && this.roam.pause <= 0) pet.run(this.roam.dir * (_v.z < 0 ? 1 : -1)); else pet.halt();
    pet.root.scale.setScalar(lerp(1, this.petScale, sstep(0.5, 0.9, w.walk || 0)));
    pet.allowHi = !moving && !walking;
    // on the turntable the chosen pet arrives as a figure; the page's pet takes its place once it is there
    const turning = (w.pets || 0) > 0.02 && !(this.props.settled() && pet.key === this.props.chosen);
    if (this.turning && !turning) pet.settleHi(); this.turning = turning; pet.show(!turning);
    // the slot the pet should land in on screen, between the two stops' slots; in the strip, the strip itself
    const full = {left: cr.left + this.W * 0.05, top: cr.top + (this.strip ? this.hud + 2 : this.H * 0.12), width: this.W * 0.9, height: Math.max(80, this.strip ? this.H - this.hud - 64 : this.H * 0.76)};
    const rect = el => { if (this.strip) return full; const r = el.getBoundingClientRect(); return r.width > 2 && r.height > 2 ? r : full; };
    const fa = rect(A.el), fb = j === i ? fa : rect(B.el), R = this.rect;
    // where the two slots are on opposite sides of the page, the crossing happens in the middle of the way, while both mats are rolled up
    R.cx = lerp(fa.left + fa.width / 2, fb.left + fb.width / 2, sstep(0.26, 0.74, e)) - cr.left; R.cy = lerp(fa.top + fa.height / 2, fb.top + fb.height / 2, e) - cr.top;
    R.w = lerp(fa.width, fb.width, e); R.h = lerp(fa.height, fb.height, e);
    // while the world is still catching up with the page, the slots it measures may be far off screen: it stays in view
    const late = sstep(0.3, 0.8, Math.abs(this.exact - this.smooth));
    if (late > 0){ R.cx = lerp(R.cx, clamp(R.cx, this.W * 0.22, this.W * 0.78), late); R.cy = lerp(R.cy, clamp(R.cy, this.H * 0.3, this.H * 0.7), late); }
    // the camera
    const cam = this.camera, fov = mix('fov', 28), frame = mix('frame', 3.3), wide = mix('wide', frame * 0.86) * (this.strip ? 0.6 : 1), tanH = Math.tan(fov * DEG / 2);
    if (this.fine && !this.reduced){ this.par.x = damp(this.par.x, this.pointer.x, 3, dt); this.par.y = damp(this.par.y, this.pointer.y, 3, dt); }
    const introK = 1 - this.intro;
    const az = (mix('az', 0) + this.par.x * 2.6 + introK * -14) * DEG, el = (mix('el', 10) - this.par.y * 1.4 + introK * 9) * DEG;
    const dist = Math.max(frame * this.H / (R.h * 2 * tanH), wide * this.H / (R.w * 2 * tanH)) * (1 + introK * 0.55);
    const la = a.look || [0, 0, 0], lb = b.look || [0, 0, 0];
    const T = _v.set(px - roamX + lerp(la[0], lb[0], e), py + mix('lift', 0.7), pz + lerp(la[2], lb[2], e));
    const P = _v3.set(T.x + Math.sin(az) * Math.cos(el) * dist, T.y + Math.sin(el) * dist, T.z + Math.cos(az) * Math.cos(el) * dist);
    if (this.term.w > 0 && this.term.i >= 0){   // a terminal comes forward: the camera goes most of the way to it, inside the same slot
      const k = this.term.w * 0.66, tp = this.props.termWorld(this.term.i, _v2), nrm = this.props.termNormal(_v4);
      P.lerp(_v5.copy(tp).addScaledVector(nrm, 3.3 * this.H / (R.w * 2 * tanH)), k); T.lerp(tp, k); }
    const ox = (R.cx - this.W / 2) / (this.W / 2), oy = -(R.cy - this.H / 2) / (this.H / 2);
    cam.fov = fov; cam.position.copy(P); cam.lookAt(T); cam.updateProjectionMatrix();
    cam.projectionMatrix.elements[8] = -ox; cam.projectionMatrix.elements[9] = -oy; cam.projectionMatrixInverse.copy(cam.projectionMatrix).invert();
    cam.updateMatrixWorld(); this.ppu = this.H / (2 * dist * tanH);
    // everything else follows
    // each mat is rolled out ahead of the pet as it comes, and rolled up behind it as it leaves
    // (the same eased measure of nearness runs the mat and what stands on it, so one follows the other)
    for (const v of this.desk.padOn) v.x = 0; const we = {};
    this.slots.forEach((s, k) => { const u = i + e - k, near = clamp(1 - Math.abs(u), 0, 1); we[s.key] = near;
      if (s.pad >= 0) this.desk.padOn[s.pad].set(sstep(0.66, 0.9, near) * (k ? 1 : sstep(0, 0.75, this.intro)), u > 0 ? 1 : -1); });
    if (!this.figs && Math.abs(this.smooth - this.petsAt) < 2){ this.figs = true; this.props.loadFigures(this.renderer); }   // the other pets' drawings are fetched as their stop comes near
    this.focus.set(px - roamX, 0, pz); this.desk.update(this.t, this.night, this.lamp, this.focus, this.dpr);
    this.scene.environmentIntensity = lerp(0.6, 0.16, this.night);
    pet.lean.set(this.fine ? this.par.x : 0, this.fine ? this.par.y : 0); pet.update(dt, cam, this.desk.keyDir);
    this.burn = damp(this.burn, this.wantBurn ? 1 : 0, 5, dt);
    const u = pet.u, lampK = lerp(0.42, 1, this.lamp);
    u.uTint.value.setRGB(1, 1, 1).lerp(_c.setRGB(0.5 * lampK + 0.14, 0.47 * lampK + 0.15, 0.42 * lampK + 0.17), this.night);
    u.uRimCol.value.setRGB(0.86, 0.93, 1).lerp(_c.setRGB(0.23, 0.88, 0.65), this.night).lerp(_c.setRGB(1, 0.42, 0.37), this.burn * 0.85);
    u.uRim.value = lerp(0.3, 1.5, this.night) + this.burn * 0.7; u.uShade.value = lerp(0.5, 0.75, this.night);
    _q.copy(pet.card.getWorldQuaternion(_q)).invert(); u.uRimDir.value.copy(this.desk.rimDir).applyQuaternion(_q);
    u.uGlowCol.value.copy(this.rings.items[0].color); u.uGlow.value = this.night * 0.5 * this.rings.items[0].show;
    const near = e < 0.5 ? a : b;
    this.rings.setMode(near.rings); this.rings.update(dt, this.t, this.night, Math.atan2(cam.position.x - px, cam.position.z - pz), this.reduced);
    this.props.update(dt, this.t, we, cam, this.desk.keyDir, this.night, this.lamp, pet.key);
    this.overlay(moving, !!near.labels && (e < 0.15 || e > 0.85), near.bubble, e < 0.5 ? i : j);
    this.post.render(this.scene, cam, {bloom: this.glow ? lerp(0.3, 0.7, this.night) : 0, knee: lerp(1.9, 0.85, this.night), vignette: lerp(0.07, 0.3, this.night), grain: this.reduced ? 0 : 0.022, time: this.t, fade: Math.max(this.fade, this.blink), fadeColor: this.desk.bg});
    this.govern(dt); this.first();
  }
  // the page's own pieces that follow the world: the button over the pet, its bubble, the app's pill under it, the gauge labels
  // say: where the pet's line goes when not over its head ('side'), or 'none' where the strip has no room for it
  overlay(moving, labels, say, nk){
    const ov = this.o.overlay; if (!ov) return; const cam = this.camera, pet = this.pet, s = this.ppu * pet.root.scale.x, X = this.cx0, Y = this.cy0;
    const toScreen = v => { v.project(cam); return [(v.x + 1) / 2 * this.W, (1 - v.y) / 2 * this.H, v.z < 1]; };
    const [mx, my, front] = toScreen(pet.anchor(_v, 'mid')), [hx, hy] = toScreen(pet.anchor(_v2, 'head')), [fx, fy] = toScreen(pet.anchor(_v4, 'feet'));
    const seen = front && pet.card.visible && mx > -60 && mx < this.W + 60 && my > -60 && my < this.H + 60 && Y + my > -40 && Y + my < innerHeight + 40;
    if (ov.hit){ const bw = pet.box.half * 2.2 * s, bh = pet.box.top * 1.08 * s;
      ov.hit.style.visibility = seen ? 'visible' : 'hidden'; ov.hit.style.width = bw.toFixed(1) + 'px'; ov.hit.style.height = bh.toFixed(1) + 'px';
      ov.hit.style.transform = 'translate3d(' + (X + mx - bw / 2).toFixed(1) + 'px,' + (Y + my - bh / 2).toFixed(1) + 'px,0)'; }
    if (ov.bubble){ const bw = ov.bubble.firstElementChild.offsetWidth || 240, half = bw / 2 + 12, sx = X + mx + pet.box.half * s + 4;
      // beside the pet where something stands behind its head: only where that leaves the words alone, and otherwise not at all
      let side = false; if (say === 'side'){ const cp = this.slots[nk] && this.slots[nk].words, r = cp ? cp.getBoundingClientRect() : null; side = sx + bw < (r && r.width > 2 && r.left > sx ? r.left - 14 : innerWidth - 26); }
      const bx = side ? sx : clamp(X + hx, half, Math.max(half, innerWidth - half)), by = side ? Y + hy + (my - hy) * 0.5 : Math.max(Y + hy - 10, this.hud + 66);
      ov.bubble.classList.toggle('side', side); ov.bubble.style.setProperty('--x', bx.toFixed(1) + 'px'); ov.bubble.style.setProperty('--y', by.toFixed(1) + 'px');
      ov.bubble.style.setProperty('--tail', clamp(X + hx - bx, -half + 30, half - 30).toFixed(1) + 'px'); ov.bubble.classList.toggle('away', !seen || say === 'none' || (say === 'side' && !side)); }
    const placed = [];
    if (ov.labels) ov.labels.forEach((el, k) => { if (!el) return; const show = seen && labels && !moving && this.rings.shown(k);
      el.classList.toggle('on', !!show); if (!show) return; let [x, y] = toScreen(this.rings.end(k, _v)); const hw = pet.box.half * 1.15 * s, hh = pet.box.top * 0.56 * s;
      const inside = Math.abs(x - mx) < hw + 8 && Math.abs(y - my) < hh, left = x < mx;   // an end that falls on the pet: the label steps aside
      if (inside) x = left ? mx - hw - 8 : mx + hw + 8;
      for (let n = 0; n < 3; n++) for (const p of placed) if (p.left === left && Math.abs(p.x - x) < 130 && Math.abs(p.y - y) < 27) y = p.y + (y >= p.y ? 27 : -27);   // two ends close together: stack the labels
      placed.push({x, y, left}); el.dataset.side = left ? 'l' : 'r';
      el.style.transform = 'translate3d(' + (X + x).toFixed(1) + 'px,' + (Y + y).toFixed(1) + 'px,0)'; });
    for (let k = 0; k < this.slots.length; k++){ const sl = this.slots[k], el = sl.pill; if (!el) continue;
      const on = seen && !moving && k === this.active && Math.abs(this.smooth - k) < 0.1 && this.term.w < 0.2 && this.intro > 0.8;
      if (on !== sl.pillOn){ sl.pillOn = on; el.classList.toggle('on', on); }
      if (on){ const pw = el.offsetWidth, lo = !this.strip && innerWidth > 1020 ? 52 : 8, x = clamp(X + fx - pw / 2, lo, Math.max(lo, innerWidth - pw - 8));   // clear of the ladder at the left edge
        el.style.transform = 'translate3d(' + x.toFixed(1) + 'px,' + (Y + fy + (this.strip ? 8 : 18)).toFixed(1) + 'px,0)'; } }
    const rest = !moving && Math.abs(this.smooth - this.active) < 0.12; if (rest !== this.rest){ this.rest = rest; document.documentElement.classList.toggle('world-rest', rest); }
    // a hand over what can be pressed in the world
    if (this.fine && this.px != null && (this.frames & 3) === 0){ const over = this.hoverAt && this.hoverAt.closest && this.hoverAt.closest('a,button,input,select,label,summary,[role="button"],[data-ui]');
      document.documentElement.classList.toggle('world-press', !over && !!this.pick(this.px, this.py)); }
  }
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
  destroy(){
    if (!this.alive) return; this.alive = false; cancelAnimationFrame(this.raf); this.dropFloor(); for (const f of this.off) f(); if (this.ro) this.ro.disconnect();
    // nothing the world placed stays where it left it: the page lays these out itself from here
    const ov = this.o.overlay || {}; document.documentElement.classList.remove('world-press', 'world-rest');
    for (const el of [ov.hit, ov.bubble, ...(ov.labels || []), ...this.slots.map(s => s.pill)]) if (el){ el.removeAttribute('style'); el.classList.remove('on', 'away', 'side'); }
    this.pet.dispose(); this.rings.dispose(); this.props.dispose(); this.desk.dispose(); this.post.dispose();
    this.scene.traverse(o => { if (o.geometry) o.geometry.dispose(); const ms = o.material ? (Array.isArray(o.material) ? o.material : [o.material]) : []; for (const m of ms){ for (const k in m){ const v = m[k]; if (v && v.isTexture) v.dispose(); } m.dispose(); } });
    this.renderer.dispose();
  }
}

// The page calls this once. It answers with the world, or null when this device cannot draw it (the page then shows flat pets).
export function createStage(canvas, options){
  try { return new World(canvas, options || {}); } catch (e) { console.warn('[world]', e); return null; }
}
