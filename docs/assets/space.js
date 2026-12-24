// Token Pet's home page is one room. The reader scrolls and a camera walks around a plinth: the pet stands on it, three gauge
// rings turn around the pet, the headlines stand on the floor behind them and every block of words and every control of the page
// is placed in the same room and follows the same camera. This file is the conductor: it reads the scroll position, moves the
// camera, the rings, the type and the page's pieces, and draws the picture. What each chapter does lives in space/acts.js.
import * as THREE from 'three';
import {makePost} from './space/post.js';
import {PX, makeCss3d, poseToCamera, mixPose, matrixCss} from './space/rig.js';
import {INK, levelColor, makeEnv, makeRing, makePlinth, makeFloor, makeMirror, makeBeam, makePet, makeDust, makeSkyline, makeDoor} from './space/parts.js';
import {makeType, TYPE_K, TYPE_MIRROR, TYPE_SOFT} from './space/type.js';
import {STAGE, ROOM, MOOD, CHAPTERS, TRAVEL, ARRIVE} from './space/chapters.js';
import {makeActs} from './space/acts.js';

const DEG = Math.PI / 180;
const clamp = (v, a, b) => Math.max(a, Math.min(b, v)), lerp = (a, b, t) => a + (b - a) * t;
const sstep = (a, b, x) => { const t = clamp((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); };
const damp = (a, b, k, dt) => b + (a - b) * Math.exp(-k * dt);
const ROWS = ['idle', 'waving', 'jumping', 'failed', 'waiting', 'running'];
const MS = {idle: 170, waving: 130, jumping: 105, failed: 140, waiting: 180, running: 85};

export async function boot(host) {
  const {canvas, layer, track} = host, markRoot = host.marks, root = document.documentElement, n = CHAPTERS.length;
  const reduced = !!host.reduced, small = !!host.small;
  const renderer = new THREE.WebGLRenderer({canvas, antialias: false, alpha: false, stencil: false, powerPreference: 'high-performance'});
  if (!renderer.extensions.has('EXT_color_buffer_float') && !renderer.extensions.has('EXT_color_buffer_half_float')) { renderer.dispose(); throw new Error('no float target'); }
  renderer.toneMapping = THREE.NoToneMapping;

  // ── the room ──
  const scene = new THREE.Scene(); scene.background = INK.bg.clone();
  scene.environment = makeEnv(renderer);
  const camera = new THREE.PerspectiveCamera(30, 1, 0.3, 180);
  const key = new THREE.SpotLight(0xffffff, 160, 40, 0.4, 0.85, 1.6); key.position.set(2.5, 10, 5); key.target.position.set(0, 1.6, 0); scene.add(key, key.target);
  const back = new THREE.PointLight(INK.mint.getHex(), 26, 16, 1.8); back.position.set(-3, 3.4, -4.5); scene.add(back);
  const floor = makeFloor(); scene.add(floor); floor.userData.u.uMarks.value = n;
  const plinth = makePlinth(STAGE.R, STAGE.H); scene.add(plinth);
  const rings = STAGE.rings.map(R => makeRing(R)); rings.forEach(r => scene.add(r));
  const beam = makeBeam(STAGE.H, 9.5, 2.0, 0.75); scene.add(beam);
  const dust = makeDust(small ? 50 : 90); scene.add(dust);
  const pet = makePet(STAGE.pet); scene.add(pet);
  // beyond the plinth: the far edge and, in its one gap, the doorway of light
  const skyline = makeSkyline(ROOM.edge, ROOM.door.at), door = makeDoor(ROOM.door.w, ROOM.door.h); scene.add(skyline, door);
  const doorAt = new THREE.Vector3(Math.sin(ROOM.door.at * DEG) * ROOM.door.far, ROOM.door.h * 0.5, Math.cos(ROOM.door.at * DEG) * ROOM.door.far);
  door.position.set(doorAt.x, 0, doorAt.z); door.rotation.y = ROOM.door.at * DEG + Math.PI;
  // every chapter's light: the ledger's words turned into colours once
  const moods = CHAPTERS.map(c => { const m = Object.assign({}, MOOD, c.mood || {}); return {tint: new THREE.Color(m.tint[0], m.tint[1], m.tint[2]), bg: new THREE.Color(m.bg), door: m.door, sky: m.sky, pool: m.pool, exp: m.exp}; });
  const mood = {tint: moods[0].tint.clone(), bg: moods[0].bg.clone(), door: MOOD.door, sky: MOOD.sky, pool: MOOD.pool, exp: MOOD.exp};
  // the floor is told where the doorway stands and which way its light falls: toward the plinth
  { const fu = floor.userData.u, dl = Math.hypot(doorAt.x, doorAt.z) || 1;
    fu.uDoor.value.set(doorAt.x, doorAt.z, -doorAt.x / dl, -doorAt.z / dl); fu.uDoorCol.value.copy(door.userData.u.uCol.value); }
  const typeRoot = new THREE.Group(); scene.add(typeRoot);
  const shade = plinth.userData.shade;
  const post = makePost(renderer, {levels: small ? 4 : 5}), mirror = makeMirror(small ? 0.4 : 0.5), css = makeCss3d([layer]);
  post.bright.uThr.value = 2.0; post.bright.uKnee.value = 1.6; post.uniforms.uBloom.value = 0.85;

  // ── the window, and what follows from its size ──
  const S = {W: 1, H: 1, dpr: 1, variant: 'wide', dock: 0, ks: 1, rev: 0, c: 0, ct: 0, cur: -1, u: 0, time: 0, intro: reduced ? 1 : 0, spin: 0, spinV: 0, px: 0, py: 0, sx: 0, sy: 0, ready: false, lost: false, flat: false, snap: false};
  const poses = [], frames = [], tops = []; let total = 0, trackH = 0;
  const tmpCam = new THREE.PerspectiveCamera(), vA = new THREE.Vector3(), vB = new THREE.Vector3(), vC = new THREE.Vector3(), vDir = new THREE.Vector3(), vRight = new THREE.Vector3(), vUp = new THREE.Vector3();
  const cA = new THREE.Color(), mQ = new THREE.Quaternion(), mQ2 = new THREE.Quaternion(), mE = new THREE.Euler(), mM = new THREE.Matrix4(), mS = new THREE.Vector3(), mP = new THREE.Vector3();
  const pieces = {};
  layer.querySelectorAll('[data-pc]').forEach(el => { const sec = el.closest('[data-ch]'); pieces[el.dataset.pc] = {el, ch: sec ? CHAPTERS.findIndex(c => c.id === sec.dataset.ch) : -1, on: false}; });

  function resolvePose(i) {
    const ch = CHAPTERS[i], P = ch.pose[S.variant], th = Math.tan(P.fov * DEG / 2), usable = S.H - S.dock;
    let cx = P.cx, cy = P.cy, dia;
    if (P.fit) { const pc = pieces[P.fit];
      const top = P.top * S.H, bottom = Math.max(top + 170, (pc && pc.rect ? pc.rect.t : 0.6 * usable) - 6);
      dia = Math.min(bottom - top, (P.sw || 0.92) * S.W); cy = (top + bottom) / 2 / S.H; }
    else dia = Math.min(P.sh * usable, P.sw * S.W);
    const r = (2 * STAGE.ball.r / dia) * S.H / (2 * th), az = P.az * DEG, el = P.el * DEG;
    vDir.set(Math.sin(az) * Math.cos(el), Math.sin(el), Math.cos(az) * Math.cos(el)); vRight.set(Math.cos(az), 0, -Math.sin(az)); vUp.crossVectors(vDir, vRight);
    const vh = 2 * r * th, vw = vh * S.W / S.H, dx = (cx - 0.5) * vw, dy = (cy - 0.5) * vh;
    // sx, dia: where the stage is seen in the window (its middle and its width in px), for what must be kept clear of it
    return {az: P.az, el: P.el, r, fov: P.fov, sx: cx * S.W, dia, at: [-vRight.x * dx + vUp.x * dy, STAGE.ball.y - vRight.y * dx + vUp.y * dy, -vRight.z * dx + vUp.z * dy]};
  }
  function frameOf(pose) {
    tmpCam.aspect = S.W / S.H; tmpCam.fov = pose.fov; tmpCam.updateProjectionMatrix(); poseToCamera(tmpCam, pose);
    const q = tmpCam.quaternion.clone();
    return {pos: tmpCam.position.clone(), q, right: new THREE.Vector3(1, 0, 0).applyQuaternion(q), up: new THREE.Vector3(0, 1, 0).applyQuaternion(q), fwd: new THREE.Vector3(0, 0, -1).applyQuaternion(q), th: Math.tan(pose.fov * DEG / 2)};
  }
  // a point of the window (fractions) at a depth in front of that frame's camera
  const place = (fr, x, y, depth, out) => { const vh = 2 * depth * fr.th, vw = vh * S.W / S.H;
    return out.copy(fr.pos).addScaledVector(fr.fwd, depth).addScaledVector(fr.right, (x - 0.5) * vw).addScaledVector(fr.up, (0.5 - y) * vh); };
  // where each piece will be seen when its chapter has come to rest: a box in the window. Nothing of the room is needed for it.
  function boxPieces() {
    const usable = S.H - S.dock;
    for (let i = 0; i < n; i++) { const ch = CHAPTERS[i];
      for (const name in ch.pieces) { const pc = pieces[name]; if (!pc) continue; const s = ch.pieces[name][S.variant];
        pc.el.classList.toggle('off', !s); pc.rect = null; if (!s) continue;
        const sc = S.ks * (s.k || 1), w = pc.el.offsetWidth * sc, h = pc.el.offsetHeight * sc, under = s.stack && pieces[s.stack] && pieces[s.stack].rect;
        const y = under ? under.t - (s.gap == null ? 14 : s.gap) : s.foot && host.footH ? usable - host.footH() - 18 : s.y * usable;
        pc.rect = {l: s.x * S.W - s.ax * w, t: y - s.ay * h, w, h, y, sc}; } }
  }
  function placePieces() {
    for (let i = 0; i < n; i++) { const ch = CHAPTERS[i], fr = frames[i];
      for (const name in ch.pieces) { const pc = pieces[name]; if (!pc || !pc.rect) continue; const s = ch.pieces[name][S.variant];
        const depth = Math.max(1.4, poses[i].r + s.d), k = S.H / (2 * depth * fr.th);
        place(fr, s.x, pc.rect.y / S.H, depth, mP);
        mE.set((s.pitch || 0) * DEG, (s.yaw || 0) * DEG, 0, 'YXZ'); mQ.copy(fr.q).multiply(mQ2.setFromEuler(mE));
        // a turned piece is seen larger at its near end: bring it back inside the window
        const cam = restCam(i), w0 = pc.el.offsetWidth, h0 = pc.el.offsetHeight, u = pc.rect.sc / k, usable = S.H - S.dock;
        let minX = 1e9, maxX = -1e9, minY = 1e9, maxY = -1e9;
        for (const cx of [-s.ax * w0, (1 - s.ax) * w0]) for (const cy of [-s.ay * h0, (1 - s.ay) * h0]) {
          vA.set(cx * u, -cy * u, 0).applyQuaternion(mQ).add(mP).project(cam);
          const px = (vA.x + 1) / 2 * S.W, py = (1 - vA.y) / 2 * S.H; minX = Math.min(minX, px); maxX = Math.max(maxX, px); minY = Math.min(minY, py); maxY = Math.max(maxY, py); }
        let dx = 0, dy = 0;
        if (maxY > usable - 10) dy = usable - 10 - maxY; else if (minY < hudH() - 8) dy = Math.min(hudH() - 8 - minY, usable - 10 - maxY);
        if (maxX > S.W - 8) dx = S.W - 8 - maxX; else if (minX < 8) dx = Math.min(8 - minX, S.W - 8 - maxX);
        if (!s.free && (Math.abs(dx) > 0.5 || Math.abs(dy) > 0.5)) { pc.rect.l += dx; pc.rect.t += dy; pc.rect.y += dy; place(fr, s.x + dx / S.W, pc.rect.y / S.H, depth, mP); }
        mM.compose(mP, mQ, mS.setScalar(PX / k * pc.rect.sc));
        pc.el.style.transformOrigin = (s.ax * 100) + '% ' + (s.ay * 100) + '%'; pc.el.style.transform = matrixCss(mM, s.ax, s.ay);
        // its four corners in the room, for the floor to keep still under it
        const wc = pc.world || (pc.world = [new THREE.Vector3(), new THREE.Vector3(), new THREE.Vector3(), new THREE.Vector3()]); let ci = 0;
        for (const cx of [-s.ax * w0, (1 - s.ax) * w0]) for (const cy of [-s.ay * h0, (1 - s.ay) * h0]) wc[ci++].set(cx * u, -cy * u, 0).applyQuaternion(mQ).add(mP);
      } }
  }
  function measure() {
    let y = 0; for (let i = 0; i < n; i++) { tops[i] = y; y += (CHAPTERS[i].hold + TRAVEL + ARRIVE) * trackH; }
    total = tops[n - 1] + CHAPTERS[n - 1].hold * trackH; track.style.height = Math.ceil(total + trackH) + 'px';
  }
  function layout() {
    if (S.flat) return;
    S.ks = S.variant === 'tall' ? 1 : clamp(Math.min((S.H - S.dock) / 880, S.W / 1400), 0.72, 1.3);
    acts.prepare(); boxPieces(); S.footH = host.footH ? host.footH() : 0;
    for (let i = 0; i < n; i++) { poses[i] = resolvePose(i); frames[i] = frameOf(poses[i]); }
    placePieces(); acts.layout();
    S.typeStamp = [S.variant, S.W, S.H, S.dock, host.lang(), S.rev].join('|') + '|' + Object.keys(pieces).map(k => (pieces[k].rect ? Math.round(pieces[k].rect.t) : '')).join(',');
  }
  let lastTW = 0;
  function resize() {
    // a window too low for the room (a phone lying on its side) gets the page as plain words, and the room again when it is taller
    const flat = innerHeight < 470 || innerWidth < 300;
    if (flat !== S.flat) { S.flat = flat; S.snap = !flat; host.onMode && host.onMode(flat ? 'flat' : 'space');
      if (flat) { for (const k in pieces) { const pc = pieces[k]; pc.el.style.transform = ''; pc.el.style.transformOrigin = ''; pc.el.classList.remove('off', 'on'); pc.on = false; }
        layer.firstElementChild.style.transform = ''; layer.style.perspective = ''; delete root.dataset.view; delete root.dataset.short; delete root.dataset.narrow; } }
    if (S.flat) return;
    const w = Math.max(1, canvas.clientWidth), h = Math.max(1, canvas.clientHeight);
    S.W = w; S.H = h; S.variant = w / h < 0.86 ? 'tall' : 'wide'; root.dataset.view = S.variant;
    if (S.variant === 'tall' && h < 760) root.dataset.short = ''; else delete root.dataset.short;
    if (S.variant === 'wide' && w < 1100) root.dataset.narrow = ''; else delete root.dataset.narrow;
    S.dock = host.dock ? host.dock() : 0;
    const want = Math.min(devicePixelRatio || 1, small ? 1.75 : 2), budget = small ? 2.6e6 : 5.2e6;
    S.dpr = Math.max(1, Math.min(want * S.q, Math.sqrt(budget / (w * h))));
    renderer.setPixelRatio(S.dpr); renderer.setSize(w, h, false);
    const bw = Math.round(w * S.dpr), bh = Math.round(h * S.dpr);
    post.setSize(bw, bh, small ? 0 : 4); mirror.setSize(bw, bh);
    camera.aspect = w / h; camera.updateProjectionMatrix(); dust.userData.u.uPx.value = bh;
    if (w !== lastTW || !trackH) { lastTW = w; trackH = Math.max(h, innerHeight || h); measure(); }   // the page's length changes with the width only: a phone's toolbar sliding away must not move the reader
    layout();
    if (S.snap) { S.snap = false; readScroll(); S.c = S.ct; }
  }
  S.q = 1;

  // ── headlines: built when their chapter is near, one a frame, and let go when it is far ──
  const types = new Map(); let fontsOk = false, splitBox = null;
  const linesOf = keys => { splitBox = splitBox || document.createElement('div'); const out = [];
    for (const k of keys) { splitBox.innerHTML = host.t(k); let cur = '';
      splitBox.childNodes.forEach(nd => { if (nd.nodeName === 'BR') { out.push(cur.trim()); cur = ''; } else cur += nd.textContent; }); if (cur.trim()) out.push(cur.trim()); }
    return out; };
  const hudH = () => (S.variant === 'tall' ? 80 : 86);
  function restCam(i) { tmpCam.aspect = S.W / S.H; tmpCam.fov = poses[i].fov; tmpCam.updateProjectionMatrix(); poseToCamera(tmpCam, poses[i]); tmpCam.updateMatrixWorld(true); return tmpCam; }
  // A headline is given by where the foot of its last line will be seen (x, and yf or "just above that piece"). It stands on the
  // floor where that line of sight meets the floor, so its place in the room follows from how the reader will see it.
  function buildType(i, spec, key) {
    let T = spec[S.variant]; if (!T) return null;
    const lines = spec.lines || linesOf(spec.key), fr = frames[i], pose = poses[i], usable = S.H - S.dock, al = T.align == null ? -1 : T.align, nl = lines.length;
    let size, maxW = 0, yf = 0, afloat = false;
    if (T.stage) { mP.set(-Math.sin(pose.az * DEG) * T.back, 0.02, -Math.cos(pose.az * DEG) * T.back); size = T.size; }
    else { yf = (T.yf == null ? 0.5 : T.yf) * usable; const pc = T.above && pieces[T.above], side = T.xOf && pieces[T.xOf] && pieces[T.xOf].rect;
      if (pc && pc.rect) yf = Math.min(yf, pc.rect.t - (T.gap == null ? 30 : T.gap));
      if (side) T = Object.assign({}, T, {x: side.l / S.W, maxW: side.w / S.W});          // a narrow window: the headline starts where the words under it start
      const tx = (T.x - 0.5) * 2 * fr.th * S.W / S.H, ty = (0.5 - yf / S.H) * 2 * fr.th;
      vDir.copy(fr.fwd).addScaledVector(fr.right, tx).addScaledVector(fr.up, ty);        // its part along the camera's own axis is 1, so a step along it is a depth
      let depth = pose.r + (T.back == null ? 16 : T.back); const hit = vDir.y < -1e-4 ? (fr.pos.y - 0.02) / -vDir.y : Infinity;
      afloat = hit > depth + 0.05 || T.mirror === false || !!T.lay; depth = Math.min(depth, hit);  // a wall whose foot is seen above the horizon hangs in the air, and the floor does not mirror it (nor one that lies on it)
      mP.copy(fr.pos).addScaledVector(vDir, depth);
      const k = S.H / (2 * depth * fr.th), room = Math.max(40, yf - hudH());
      const graze = T.lay ? clamp(-vDir.y / vDir.length(), 0.3, 1) : 1;                       // letters that lie on the floor are seen shortened: they are written taller by that much
      size = Math.min(clamp(T.hpx[0] * S.H, T.hpx[1], T.hpx[2]), room / (nl * 0.98)) / k / graze; maxW = T.maxW * S.W / k; }
    const g = makeType({lines: lines.map((text, j) => ({text, ink: spec.inks[Math.min(j, spec.inks.length - 1)]})), size, maxW, bend: T.bend || 0, align: al,
      maxTex: small ? 2048 : 4096, px: small ? 240 : 400, color: spec.color, gain: spec.gain, weight: spec.weight});
    const Wd = g.userData.width, Ht = g.userData.height, sh = -al * Wd / 2, bend = T.bend || 0;
    for (const m of g.children) m.position.x = sh;                                         // the group's own origin is the anchor: the left end, the middle or the right end of the foot
    g.position.copy(mP); g.rotation.order = 'YXZ'; g.rotation.y = (pose.az + (T.yaw || 0)) * DEG;
    if (T.lay) { g.rotation.x = -Math.PI / 2; g.position.y = 0.012; }                      // written on the floor, its head away from the reader
    if (!T.stage) {   // a turned or bent wall is seen larger at its near end: make it fit the room it was given
      const cam = restCam(i); g.updateMatrixWorld(true); let minX = 1e9, maxX = -1e9, minY = 1e9;
      for (const u of [-Wd / 2, 0, Wd / 2]) for (const y of [0, Ht]) {
        vA.set((bend ? Math.sin(u / bend) * bend : u) + sh, y, bend ? (1 - Math.cos(u / bend)) * bend : 0).applyMatrix4(g.matrixWorld).project(cam);
        const px = (vA.x + 1) / 2 * S.W, py = (1 - vA.y) / 2 * S.H; minX = Math.min(minX, px); maxX = Math.max(maxX, px); minY = Math.min(minY, py); }
      const ax = T.x * S.W, L = (al < 0 ? T.x : al > 0 ? T.x - T.maxW : T.x - T.maxW / 2) * S.W; let R = L + T.maxW * S.W, sc = 1;
      // written on the floor beside the stage, it ends short of the outermost ring however narrow the window is
      if (T.lay && al < 0 && pose.sx > ax) R = Math.min(R, pose.sx - STAGE.rings[2] / STAGE.ball.r * pose.dia / 2 - 0.022 * S.W);
      if (maxX > R + 1 && maxX - ax > 1) sc = Math.min(sc, (R - ax) / (maxX - ax));
      if (minX < L - 1 && ax - minX > 1 && ax - L > 1) sc = Math.min(sc, (ax - L) / (ax - minX));
      if (minY < hudH() && yf - minY > 1) sc = Math.min(sc, (yf - hudH()) / (yf - minY));
      g.scale.setScalar(clamp(sc, 0.4, 1)); }
    g.userData.foot.value.set(g.position.y, g.userData.size * g.scale.y * 1.25);
    g.userData.key = key; g.userData.afloat = afloat; g.userData.box = T.lay || T.stage ? null : [sh - Wd / 2, sh + Wd / 2, Ht]; typeRoot.add(g); return g;
  }
  function dropType(id) { const g = types.get(id); if (!g) return; typeRoot.remove(g); g.userData.dispose(); types.delete(id); }
  function tendTypes() {
    if (!fontsOk) return false;
    const near = Math.round(S.c); let built = false;
    const want = new Map();
    for (const i of [near, near + 1, near - 1]) { if (i < 0 || i >= n) continue;
      for (const [name, spec, rev] of [['h', CHAPTERS[i].type, 0]].concat(acts.types(i) || [])) if (spec) want.set(i + ':' + name, {i, spec, key: i + '|' + name + '|' + S.typeStamp + '|' + rev}); }
    for (const [id, g] of types) { const w = want.get(id); if (w ? w.key !== g.userData.key : Math.abs(g.userData.ch - S.c) > 2.2) dropType(id); }
    for (const [id, w] of want) { if (types.has(id) || built) continue;
      const g = buildType(w.i, w.spec, w.key); if (!g) continue; g.userData.ch = w.i; g.userData.spec = w.spec; types.set(id, g); built = true; }
    return built;
  }

  // ── the pet: its drawings, which cell is shown, where it stands ──
  const P = {name: 'cat', row: 'idle', frame: 0, acc: 0, loop: true, then: null, still: true, pos: new THREE.Vector3(0, STAGE.H, 0), to: new THREE.Vector3(0, STAGE.H, 0), scale: 1, scaleTo: 1, hop: 0, hopV: 0, sq: 0, flip: 0, turn: 1, sink: 0, swap: null, alpha: 1, face: 0, rim: INK.mint.clone()};
  const sheets = {}, stills = {}, loader = new THREE.TextureLoader(), counts = host.sprites.pets;
  const loadTex = (url, mip) => new Promise((ok, no) => loader.load(url, t => { t.colorSpace = THREE.NoColorSpace; t.premultiplyAlpha = true; t.generateMipmaps = mip; t.minFilter = mip ? THREE.LinearMipmapLinearFilter : THREE.LinearFilter; t.magFilter = THREE.LinearFilter; t.anisotropy = 4; ok(t); }, undefined, no));
  const loadPet = name => (sheets[name] && stills[name]) ? Promise.resolve() : Promise.all([loadTex(host.base + 'sprites/' + name + '.webp', false).then(t => { sheets[name] = t; }), loadTex(host.base + 'sprites/portraits/' + name + '.webp', true).then(t => { stills[name] = t; })]);
  const pu = pet.userData.u;
  function showCell() {
    const still = P.still && stills[P.name];
    pu.uMap.value = still ? stills[P.name] : sheets[P.name];
    if (still) { pu.uCell.value.set(0, 0, 1, 1); pu.uTexel.value.set(1 / 768, 1 / 832); } else { pu.uCell.value.set(P.frame, ROWS.indexOf(P.row), 8, 6); pu.uTexel.value.set(1 / 1536, 1 / 1248); }
  }
  // row: one of ROWS. loop keeps it going; otherwise it runs once (times times) and goes on to then (the standing still by default)
  function play(row, opt) { opt = opt || {}; if (P.row === row && P.loop && opt.loop) return;
    P.row = row; P.frame = 0; P.acc = 0; P.loop = !!opt.loop; P.times = opt.times || 1; P.then = opt.then || null; P.still = row === 'idle' && !opt.live; showCell(); }
  function hop(v) { if (P.hop <= 0.001) P.hopV = v == null ? 3.4 : v; }
  function stepPet(dt) {
    if (!P.still) { P.acc += dt * 1000; const ms = MS[P.row] || 150, cnt = (counts[P.name] || counts.cat)[P.row] || 6;
      while (P.acc >= ms) { P.acc -= ms; P.frame++;
        if (P.frame >= cnt) { if (P.loop || --P.times > 0) P.frame = 0; else { const next = P.then; P.then = null; play(next || 'idle', next && next !== 'idle' ? {loop: true} : {}); break; } } }
      showCell(); }
    if (P.swap) { P.swap.t += dt / 0.7; const t = P.swap.t;   // a new friend: the pet goes down into what it stands on, and the other comes up out of it
      if (t >= 0.5 && !P.swap.done) { P.swap.done = true; P.name = P.swap.name; P.rim.copy(P.swap.rim); play('waving', {times: 2}); RT.forEach(r => { r.flash = 0.9; }); shockT = 0; shockG = 0.2; }
      const k = Math.min(1, t) < 0.5 ? Math.min(1, t) * 2 : 2 - Math.min(1, t) * 2;        // 0 … 1 … 0
      P.sink = t < 0.5 ? k * k : k * k * k;                                                 // down slowly at first, up fast and settling
      if (t >= 1) { P.swap = null; P.sink = 0; hop(2.4); } }
    P.hopV -= 9.5 * dt; P.hop = Math.max(0, P.hop + P.hopV * dt); if (P.hop <= 0 && P.hopV < 0) { if (P.hopV < -1.2) P.sq = Math.min(0.22, -P.hopV * 0.05); P.hopV = 0; }
    P.sq = damp(P.sq, 0, 9, dt);
    P.pos.lerp(P.to, 1 - Math.exp(-6 * dt)); P.scale = damp(P.scale, P.scaleTo, 7, dt);
    const breathe = P.still && !reduced ? Math.sin(S.time * 1.7) * 0.008 : 0;
    pet.position.set(P.pos.x, P.pos.y + P.hop - P.sink * STAGE.pet * P.scale * 1.05, P.pos.z); pu.uCutY.value = P.sink > 0.001 ? P.pos.y + 0.004 : -1e3;
    pet.scale.set(P.scale * (1 + P.sq * 0.7 - breathe * 0.6), P.scale * (1 - P.sq + breathe + Math.min(0.12, Math.max(0, P.hopV) * 0.02)), 1);
    pet.rotation.y = Math.atan2(camera.position.x - pet.position.x, camera.position.z - pet.position.z);
    // seen from above, the drawing leans back toward the reader so that it is not seen squashed
    pet.rotation.x = -clamp(Math.atan2(camera.position.y - (pet.position.y + STAGE.pet * 0.5), Math.hypot(camera.position.x - pet.position.x, camera.position.z - pet.position.z)) * 0.8, 0, 0.72);
    pu.uFlip.value = P.flip; pu.uAlpha.value = P.alpha; pu.uRim.value.lerp(P.rim, 1 - Math.exp(-5 * dt));
    // which edge of the drawing the room's lights catch: the small light behind the plinth (in the friend's colour) and the doorway
    vRight.setFromMatrixColumn(camera.matrixWorld, 0); vUp.setFromMatrixColumn(camera.matrixWorld, 1); vDir.setFromMatrixColumn(camera.matrixWorld, 2).negate();
    vC.set(pet.position.x, pet.position.y + STAGE.pet * 0.5 * P.scale, pet.position.z);
    vA.copy(back.position).sub(vC).normalize(); vB.copy(doorAt).sub(vC).normalize();
    const la = Math.hypot(vA.dot(vRight), vA.dot(vUp)) || 1, lb = Math.hypot(vB.dot(vRight), vB.dot(vUp)) || 1;
    pu.uSideDir.value.set(vA.dot(vRight) / la, vA.dot(vUp) / la, vB.dot(vRight) / lb, vB.dot(vUp) / lb);
    pu.uSideA.value.copy(pu.uRim.value).multiplyScalar(1.5 * clamp(0.3 + 0.7 * vA.dot(vDir), 0, 1) * la);
    pu.uSideB.value.copy(door.userData.u.uCol.value).multiplyScalar(0.9 * mood.door * clamp(0.3 + 0.7 * vB.dot(vDir), 0, 1) * lb);
    pu.uBody.value.set(la * clamp(0.3 + 0.7 * vA.dot(vDir), 0, 1), lb * clamp(mood.door / 2.3, 0, 1));   // how much each light is to the side of the pet as seen from here
    plinth.userData.shade.material.opacity = clamp(1 - P.hop * 1.4, 0.15, 1) * (1 - P.sink) * (Math.hypot(P.pos.x, P.pos.z) < 0.5 ? 1 : 0);
  }
  const petApi = {state: P, play, hop, load: loadPet,
    swap(name, rim) { if (name === P.name && !P.swap) return Promise.resolve(); return loadPet(name).then(() => { P.swap = {name, rim: rim || INK.mint, t: 0, done: false}; }); },
    // where the pet's head is, for what is said above it
    head(out) { return out.set(pet.position.x, pet.position.y + STAGE.pet * 0.93 * P.scale, pet.position.z); },
    // the pet's box in the window, in pixels: [left, top, right, bottom]
    box() { vA.set(pet.position.x, pet.position.y + STAGE.pet * 0.45 * P.scale, pet.position.z).project(camera); vB.set(pet.position.x, pet.position.y + STAGE.pet * 0.9 * P.scale, pet.position.z).project(camera);
      const cx = (vA.x + 1) / 2 * S.W, cy = (1 - vA.y) / 2 * S.H, hh = Math.abs((1 - vB.y) / 2 * S.H - cy) * 1.15, hw = hh * 0.72; return [cx - hw, cy - hh, cx + hw, cy + hh]; }};

  // ── the rings: how each stands in each kind of chapter. A ring lies in its own flat plane; q turns it, p is its centre. ──
  const RT = [0, 1, 2].map(() => ({a: {q: new THREE.Quaternion(), p: new THREE.Vector3(), s: 1}, b: {q: new THREE.Quaternion(), p: new THREE.Vector3(), s: 1}, fill: 0, col: INK.mint.clone(), gain: 3.2, dim: 1, flash: 0}));
  const X1 = new THREE.Vector3(1, 0, 0), Y1 = new THREE.Vector3(0, 1, 0), qa = new THREE.Quaternion(), qb = new THREE.Quaternion();
  const GYRO = [[52, 14, 20], [-60, -9, 140], [66, 6, 260]];   // tilt, degrees a second around the upright, where it starts
  const yaw = (deg, out) => out.setFromAxisAngle(Y1, deg * DEG), tilt = (deg, out) => out.setFromAxisAngle(X1, deg * DEG);
  function ringPose(mode, k, i, o) {
    const t = reduced ? 0 : S.time, az = poses[i].az, R = STAGE.rings[k];
    o.p.set(0, STAGE.cy, 0); o.s = 1;
    if (mode === 'gyro') { const g = GYRO[k]; yaw(g[2] + g[1] * t, o.q).multiply(tilt(g[0], qa)); }
    else if (mode === 'hoops') { yaw(az + t * (k - 1) * 6, o.q).multiply(tilt([7, -5, 6][k], qa)); o.p.y = STAGE.H + [1.62, 0.95, 0.28][k]; o.s = 1.42 / R; }
    else if (mode === 'dial') { yaw(az, o.q).multiply(tilt(-4, qa)); o.p.y = STAGE.H + 0.42; }
    else if (mode === 'flat') { yaw(az + t * 3 * (k - 1), o.q); o.p.y = STAGE.H + 0.3 + k * 0.02; }
    else if (mode === 'clock' || mode === 'portal') { yaw(az, o.q).multiply(tilt(90, qa)); o.p.set(-Math.sin(az * DEG) * 0.86, STAGE.cy - 0.04, -Math.cos(az * DEG) * 0.86); }
    else if (mode === 'park') { yaw(az, o.q); o.p.y = 0.075 + k * 0.004; o.s = [1.02, 1.0, 0.98][k]; }
    else if (mode === 'arch') { if (k === 2) { yaw(az, o.q).multiply(tilt(90, qa)); o.p.set(-Math.sin(az * DEG) * 0.9, STAGE.cy - 0.1, -Math.cos(az * DEG) * 0.9); } else { yaw(az + t * (k ? -5 : 5), o.q); o.p.y = 0.08 + k * 0.03; } }
    else if (mode === 'coil') { yaw(az + t * 8 * (k % 2 ? -1 : 1), o.q).multiply(tilt([10, -8, 9][k], qa)); o.p.y = STAGE.H + [0.25, 1.05, 1.85][k]; o.s = 1.36 / R; }
    return o;
  }

  // ── what is pinned to a point of the room but stays flat on the window: what the pet says, the rings' labels ──
  const pins = [];
  function pin(el, at, opt) { const p = {el, at, opt: opt || {}, v: new THREE.Vector3(), shown: null}; pins.push(p); return p; }
  // opt.out: a label goes to the side of its point that is away from the pet (the number is the gap it keeps);
  // opt.apart: labels of one group make room for one another; opt.keep: it stays inside the window.
  const packs = new Map();
  const putPin = (p, x, y) => { p.el.style.transform = 'translate(' + (Math.round(x * 2) / 2) + 'px,' + (Math.round(y * 2) / 2) + 'px)'; };
  function stepPins() {
    const axis = (vB.set(0, STAGE.cy, 0).project(camera).x + 1) / 2 * S.W; packs.clear();
    for (const p of pins) { const w = p.at(p.v); let show = !!w;
      if (show) { p.v.project(camera); show = p.v.z < 1 && p.v.z > -1; }
      if (show !== p.shown) { p.shown = show; p.el.classList.toggle('gone', !show); }
      if (!show) continue;
      let x = (p.v.x + 1) / 2 * S.W + (p.opt.dx || 0); const y = (1 - p.v.y) / 2 * S.H + (p.opt.dy || 0);
      const wd = p.opt.out != null || p.opt.keep || p.opt.apart ? p.el.offsetWidth : 0;
      if (p.opt.out != null && x < axis) x -= wd + p.opt.out * 2;
      if (p.opt.keep) { const k = p.opt.keep(S); x = clamp(x, k[0], Math.max(k[0], S.W - wd - k[1])); }
      if (p.opt.apart) { let a = packs.get(p.opt.apart); if (!a) packs.set(p.opt.apart, a = []); a.push({p, x, y, w: wd, h: p.el.offsetHeight}); continue; }
      putPin(p, x, y); }
    for (const a of packs.values()) { a.sort((m, q) => m.y - q.y);
      for (let i = 1; i < a.length; i++) for (let j = 0; j < i; j++) { const m = a[j], q = a[i];
        if (q.x < m.x + m.w + 8 && m.x < q.x + q.w + 8 && q.y - m.y < m.h + 3) q.y = m.y + m.h + 3; }
      for (const q of a) putPin(q.p, q.x, q.y); }
  }

  // ── scrolling: where on the page the reader is, as "chapter 2.35" ──
  function readScroll() {
    const y = clamp(scrollY, 0, total); let i = 0; while (i < n - 1 && y >= tops[i + 1]) i++;
    const hold = CHAPTERS[i].hold * trackH, into = y - tops[i];
    S.u = clamp(into / Math.max(1, hold), 0, 1); S.ui = i;
    S.ct = i >= n - 1 ? n - 1 : i + sstep(0, 1, (into - hold) / (TRAVEL * trackH));
  }
  let cutT = 0;
  function go(target, instant) {
    const i = typeof target === 'string' ? CHAPTERS.findIndex(c => c.id === target) : target; if (i < 0 || i >= n) return false;
    const y = Math.round(tops[i]) + 1, far = Math.abs(i - S.c) > 1.5;
    if (instant || reduced || far) { clearTimeout(cutT); root.classList.add('cut');
      cutT = setTimeout(() => { scrollTo(0, y); readScroll(); S.c = S.ct; root.classList.remove('cut'); }, instant ? 0 : 200); }
    else scrollTo({top: y, behavior: 'smooth'});
    return true;
  }

  // ── what each chapter does ──
  const X = {THREE, host, S, STAGE, CHAPTERS, INK, levelColor, scene, camera, rings, RT, plinth, floor, beam, pet: petApi, pieces, pin, go, clamp, lerp, sstep, damp, reduced, small,
    frames, poses, place, tops, ringPose, seek(i, u) { scrollTo({top: Math.round(tops[i] + clamp(u, 0, 1) * CHAPTERS[i].hold * trackH), behavior: reduced ? 'auto' : 'smooth'}); }, pointer: {x: -1e4, y: -1e4, on: false}, flashAll(v) { RT.forEach(r => { r.flash = v; }); }, shock(g) { shockT = 0; shockG = g == null ? 1 : g; }};
  let shockT = 9, shockG = 0;
  const acts = makeActs(X);

  // ── pointer: a press on the pet, a drag that walks the camera a little way around, the cursor's place ──
  { let down = null;
    const inBox = e => { const b = petApi.box(), r = canvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top; return x > b[0] && x < b[2] && y > b[1] && y < b[3]; };
    canvas.addEventListener('pointerdown', e => { if (e.button) return; down = {x: e.clientX, y: e.clientY, sx: e.clientX, pet: inBox(e), moved: false, id: e.pointerId}; try { canvas.setPointerCapture(e.pointerId); } catch (er) {} });
    canvas.addEventListener('pointermove', e => { const r = canvas.getBoundingClientRect(); X.pointer.x = e.clientX - r.left; X.pointer.y = e.clientY - r.top; X.pointer.on = e.pointerType === 'mouse';
      S.px = (X.pointer.x / S.W) * 2 - 1; S.py = (X.pointer.y / S.H) * 2 - 1;
      canvas.style.cursor = inBox(e) ? 'pointer' : (down && down.moved ? 'grabbing' : 'grab');
      if (!down || e.pointerId !== down.id) return;
      if (!down.moved && Math.abs(e.clientX - down.x) > 6) { down.moved = true; root.classList.add('dragging'); }
      if (down.moved) { const dx = e.clientX - down.sx; down.sx = e.clientX; S.spin = clamp(S.spin - dx * 0.16, -70, 70); S.spinV = -dx * 0.16; S.held = true; } });
    const up = e => { if (!down) return; const d = down; down = null; S.held = false; root.classList.remove('dragging');
      if (d.moved) host.onPet && host.onPet('drag'); else if (d.pet && e.type === 'pointerup') { acts.press('pet'); host.onPet && host.onPet('poke'); } };
    canvas.addEventListener('pointerup', up); canvas.addEventListener('pointercancel', up);
    canvas.addEventListener('pointerleave', () => { X.pointer.on = false; S.px = S.py = 0; });
    canvas.addEventListener('dblclick', e => { if (inBox(e)) acts.press('pet2'); }); }

  // ── one frame ──
  const pose = {az: 0, el: 0, r: 10, fov: 30, at: [0, 0, 0]}, clock = new THREE.Clock(); let slow = 0, fast = 0, raf = 0;
  function frame() {
    raf = requestAnimationFrame(frame);
    const dt = Math.min(0.05, clock.getDelta()); if (S.lost || S.flat || document.hidden) return;
    S.time += dt;
    readScroll();
    S.c = reduced ? Math.round(S.ct) : (Math.abs(S.c - S.ct) < 0.0004 ? S.ct : damp(S.c, S.ct, 6.5, dt));
    if (S.ready && S.intro < 1) S.intro = Math.min(1, S.intro + dt / 2.1);
    const i = Math.min(n - 2, Math.floor(S.c)), t = S.c - i, e = t, cur = clamp(Math.round(S.c), 0, n - 1);
    if (cur !== S.cur) { const was = S.cur; S.cur = cur; if (was >= 0) acts.leave(was); acts.enter(cur); host.onChapter && host.onChapter(cur, CHAPTERS[cur].id); }
    const io = 1 - Math.pow(1 - S.intro, 3);
    for (const name in pieces) { const pc = pieces[name], on = pc.ch >= 0 && Math.abs(S.c - pc.ch) < 0.3 && S.intro > 0.5 && !pc.out; if (on !== pc.on) { pc.on = on; pc.el.classList.toggle('on', on); }
      pc.vis = damp(pc.vis || 0, on ? 1 : 0, 5, dt); }

    // camera: between the two chapters' places, a little with the pointer, a little with a drag, and the way in at the start
    mixPose(poses[i], poses[i + 1], e, pose);
    if (!S.held) { S.spin = damp(S.spin, 0, 2.4, dt); }
    S.sx = damp(S.sx, reduced ? 0 : S.px, 3, dt); S.sy = damp(S.sy, reduced ? 0 : S.py, 3, dt);
    pose.az += S.spin + S.sx * -2.2 - (1 - io) * 34; pose.el = clamp(pose.el + S.sy * -1.1 + (1 - io) * 13, -2, 80); pose.r *= 1 + (1 - io) * 0.42;
    poseToCamera(camera, pose);

    // rings
    const A = CHAPTERS[i], B = CHAPTERS[i + 1], fa = acts.fills(i), fb = acts.fills(i + 1);
    for (let k = 0; k < 3; k++) { const r = RT[k], g = rings[k], u = g.userData.u;
      ringPose(A.rings, k, i, r.a); acts.ring(i, k, r.a); ringPose(B.rings, k, i + 1, r.b); acts.ring(i + 1, k, r.b);
      const ee = sstep(0, 1, e);
      g.quaternion.slerpQuaternions(r.a.q, r.b.q, ee); g.position.lerpVectors(r.a.p, r.b.p, ee); g.scale.setScalar(lerp(r.a.s, r.b.s, ee));
      const f = lerp(fa[k], fb[k], ee) * sstep(0.25, 0.95, S.intro + (reduced ? 1 : 0)); r.fill = reduced ? f : damp(r.fill, f, 6, dt);
      u.uFill.value = r.fill; u.uCol.value.lerp(acts.color ? acts.color(cur, k, r.fill) : levelColor(r.fill), 1 - Math.exp(-6 * dt));
      r.flash = damp(r.flash, 0, 4, dt); u.uFlash.value = r.flash; u.uTime.value = S.time; u.uDim.value = damp(u.uDim.value, r.dim, 5, dt); }

    stepPet(dt); acts.update(dt, cur, e);

    // headlines
    tendTypes();
    // a headline is in focus at its own chapter only: on the way to it and away from it, it is a blur that comes up or sinks
    for (const g of types.values()) { const d = Math.abs(S.c - g.userData.ch), v = sstep(0.44, 0.08, d) * sstep(0.2, 0.9, S.intro) * (g.userData.spec.show == null ? 1 : g.userData.spec.show());
      g.visible = v > 0.001; g.userData.vis = v; if (g.visible) { g.userData.reveal(reduced ? (d < 0.5 ? 1 : 0) : v); g.userData.blur.value = reduced ? 0 : 4.4 * sstep(0.06, 0.46, d) + 3.2 * (1 - sstep(0.35, 1, S.intro)); } }

    // floor, light, air: each chapter has its own, and the room goes from one to the next with the camera
    { const a = moods[i], b = moods[i + 1], ee = sstep(0, 1, e), ta = acts.tint && acts.tint(i), tb = acts.tint && acts.tint(i + 1), kk = 1 - Math.exp(-4 * dt);
      cA.copy(ta || a.tint).lerp(tb || b.tint, ee); mood.tint.lerp(cA, kk); cA.copy(a.bg).lerp(b.bg, ee); mood.bg.lerp(cA, kk);
      mood.door = damp(mood.door, lerp(a.door, b.door, ee), 4, dt); mood.sky = damp(mood.sky, lerp(a.sky, b.sky, ee), 4, dt); mood.pool = damp(mood.pool, lerp(a.pool, b.pool, ee), 4, dt); mood.exp = damp(mood.exp, lerp(a.exp, b.exp, ee), 4, dt); }
    const fu = floor.userData.u; fu.uCam.value.copy(camera.position);
    fu.uTint.value.copy(mood.tint); fu.uBg.value.copy(mood.bg); fu.uPool.value = mood.pool; scene.background.copy(mood.bg); post.uniforms.uExposure.value = mood.exp;
    beam.userData.u.uTint.value.copy(mood.tint).lerp(INK.paper, 0.35); dust.userData.u.uTint.value.copy(beam.userData.u.uTint.value);
    const grow = reduced ? 1 : sstep(0.15, 1, S.intro); skyline.userData.u.uGrow.value = grow; skyline.userData.u.uGain.value = mood.sky;
    // the doorway opens as its chapter comes: a slit of light first. A narrow window does not look as far to the side as it stands, so
    // there the frame is left out and only its light comes in across the floor.
    { const lit = clamp(mood.door / 2.3, 0, 1), du = door.userData.u, open = reduced ? (lit > 0.5 ? 1 : 0) : sstep(0.12, 0.96, lit);
      du.uOpen.value = open; du.uGain.value = (1.9 + 0.6 * lit) * sstep(0.02, 0.2, lit) * grow; door.visible = S.variant !== 'tall';
      fu.uDoorL.value.set(ROOM.door.w / 2 * open, 0.085 * lit * grow, STAGE.R * 1.3); }
    shockT += dt; fu.uShock.value.set(0.6 + shockT * 7.5, 0.22 + shockT * 0.5, shockG * Math.max(0, 1 - shockT / 1.4));
    // Where the pieces of the page are seen right now. A piece the camera's turn has carried partly out of the window is put away
    // before it is seen cut off (and comes back only when it is whole again); under the pieces that are there the floor goes quiet.
    { const hu = fu.uHush.value, hk = fu.uHushK.value; let nH = 0; hk.set(0, 0, 0, 0); fu.uView.value.set(S.W, S.H);
      for (const name in pieces) { const pc = pieces[name]; if (!pc.world || !pc.rect || pc.ch < 0) { pc.out = false; continue; }
        const away = Math.abs(S.c - pc.ch); if (away > 0.42) { pc.out = false; continue; }
        let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9, seen = true;
        for (const c of pc.world) { vA.copy(c).project(camera); if (vA.z > 1) { seen = false; break; }
          const px = (vA.x + 1) / 2 * S.W, py = (vA.y + 1) / 2 * S.H; x0 = Math.min(x0, px); x1 = Math.max(x1, px); y0 = Math.min(y0, py); y1 = Math.max(y1, py); }
        if (!seen) { pc.out = true; continue; }
        const room = Math.min(x0, S.W - x1, y0, S.H - y1);                       // how far inside the window its nearest edge is
        pc.out = away > 0.05 && room < (pc.out ? 16 : 9);
        if (nH < 4 && pc.vis > 0.01) { hu[nH].set((x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2); hk.setComponent(nH, pc.vis); nH++; } }
      // the page's footer lies along the foot of the window in the last chapter
      const kf = S.footH ? sstep(0.42, 0.14, Math.abs(S.c - (n - 1))) * sstep(0.5, 1, S.intro) : 0;
      if (nH < 4 && kf > 0.01) { hu[nH].set(S.W / 2, S.dock + S.footH / 2, S.W / 2, S.footH / 2); hk.setComponent(nH, kf); } }
    // and behind a headline that stands in the room the far hours stand back, so its letters are read against the dark
    { const su = skyline.userData.u, hu = su.uHush.value; let nH = 0; su.uHushK.value.set(0, 0); su.uView.value.set(S.W, S.H);
      for (const [, g] of types) { const bx = g.userData.box, vis = g.userData.vis || 0; if (nH > 1 || !bx || !g.visible || vis < 0.02) continue;
        let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9, seen = true;
        for (const lx of [bx[0], bx[1]]) for (const ly of [0, bx[2]]) { vA.set(lx, ly, 0).applyMatrix4(g.matrixWorld).project(camera); if (vA.z > 1) { seen = false; break; }
          const px = (vA.x + 1) / 2 * S.W, py = (vA.y + 1) / 2 * S.H; x0 = Math.min(x0, px); x1 = Math.max(x1, px); y0 = Math.min(y0, py); y1 = Math.max(y1, py); }
        if (!seen) continue;
        hu[nH].set((x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2); su.uHushK.value.setComponent(nH, vis); nH++; } }
    dust.userData.u.uTime.value = S.time; dust.userData.u.uFocus.value = pose.r;
    plinth.userData.lipM.color.lerp(cA.copy(P.rim).multiplyScalar(1.5), 0.08);
    stepPins();

    // the picture: first what the floor mirrors, then the room
    mirror.update(camera); floor.visible = beam.visible = dust.visible = shade.visible = false; TYPE_K.value = 0.2; TYPE_MIRROR.value = 1; TYPE_SOFT.value = 1.5;
    const skyK = skyline.userData.u.uHushK.value, sk0 = skyK.x, sk1 = skyK.y; skyK.set(0, 0);   // the boxes are places in the window, not in its mirror image
    for (const g of types.values()) if (g.userData.afloat) { g.userData.seen = g.visible; g.visible = false; }
    renderer.setRenderTarget(mirror.rt); renderer.setClearColor(mood.bg, 1); renderer.clear(); renderer.render(scene, mirror.cam);
    for (const g of types.values()) if (g.userData.afloat) g.visible = g.userData.seen;
    floor.visible = beam.visible = dust.visible = shade.visible = true; TYPE_K.value = 1; TYPE_MIRROR.value = 0; TYPE_SOFT.value = 0; skyK.set(sk0, sk1);
    fu.tRefl.value = mirror.rt.texture; fu.uTexMat.value.copy(mirror.mat);
    post.uniforms.uTime.value = S.time; post.render(scene, camera);
    css.sync(camera, S.W, S.H);

    if (!S.ready && fontsOk && types.has('0:h') && sheets.cat) { S.ready = true; host.onReady && host.onReady(); }
    if (S.ready && S.intro >= 1 && !S.opened) { S.opened = true; host.onOpened && host.onOpened(); }
    // a slow machine gets a smaller picture before it gets a stuttering one
    if (S.ready) { if (dt > 0.03) slow++; else if (dt < 0.02) fast++; if (slow > 50) { slow = fast = 0; if (S.q > 0.56) { S.q *= 0.82; resize(); } } if (slow + fast > 400) slow = fast = 0; }
  }

  canvas.addEventListener('webglcontextlost', e => { e.preventDefault(); S.lost = true; });
  canvas.addEventListener('webglcontextrestored', () => { S.lost = false; resize(); });
  let rz = 0; const onResize = () => { cancelAnimationFrame(rz); rz = requestAnimationFrame(resize); };
  addEventListener('resize', onResize); if (typeof ResizeObserver !== 'undefined') new ResizeObserver(onResize).observe(canvas);

  await Promise.all([loadPet('cat'), host.fonts ? host.fonts() : Promise.resolve()]).catch(() => {});
  fontsOk = true; showCell(); S.snap = true; resize();
  if (document.fonts && document.fonts.addEventListener) document.fonts.addEventListener('loadingdone', () => { S.rev++; layout(); });
  frame();
  if (/[?&]debug=1/.test(location.search)) window.__space = {S, P, RT, poses, tops, pieces, types, camera, acts, scene, pet, plinth, rings, typeRoot, floor, mirror, post, renderer, skyline, door, mood};

  return {go, chapters: CHAPTERS.map(c => c.id),
    at() { return {i: S.cur, id: CHAPTERS[Math.max(0, S.cur)].id}; },
    relayout() { resize(); },
    repaint() { acts.repaint(); layout(); },
    act(name, data) { return acts.act(name, data); },
    wake() { onResize(); }};
}
