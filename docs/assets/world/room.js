// The place the page happens in: one oak desk under a window, with the things a desk has on it. Everything the journey visits
// stands here from the start, so the camera only ever moves through one room. By day the window's light lies across the wall
// and the desk; by night there is the lamp, the screen and a little moonlight.
// One unit is ten centimetres. The desk top is y = 0, the wall is behind it (-z), the room is in front of it (+z).
import * as THREE from 'three';
import {TAU, clamp, lerp, damp, sstep, drawn, slab, panel, lit, contact, roundRect, FONT, arrived} from './kit.js';

export const DESK = {w: 21, d: 8.6, t: 0.5, wallZ: -4.42};
export const MAT = {x: 0.5, z: 1.15, w: 8.8, d: 3.7, h: 0.04};
export const MONITOR = {x: 0.5, z: -2.95, w: 6.2, h: 3.6, y: 3.32, tilt: -0.05};
export const KEYBOARD = {x: 0.5, z: 1.0, w: 3.1, d: 1.3, pitch: 0.19, top: 0.275};
export const LAMP = {x: -9.7, z: -0.1, aim: [-8.3, 0, -1.55]};
// the way to the sun (low, and from the left more than from the front: what stands on the desk throws a long shadow along it), and the
// point on the desk the middle of its windows falls on
const SUN = new THREE.Vector3(-0.74, 0.53, 0.42).normalize(), SUN_AT = new THREE.Vector3(1.5, 0, 0), SUN_FAR = 38, SUN_ANGLE = 0.29;
// The windows, as the light sees them (u across, v up, in the light's own frame, 22.7 units across and centred on SUN_AT): the near one
// over the middle and the right of the desk, the far one over its left end and the wall beside the screen, the wall between them a band
// of shade. blur: how soft a pane's edge is. And the twigs of what grows outside the far window: where one starts, where it goes, how it sags, its leaves.
const WINDOWS = [{u: -3.2, v: -5.3, cols: 3, rows: 3, pw: 3.3, ph: 3.7, gap: 0.5, blur: 7}, {u: -11.6, v: -5.3, cols: 2, rows: 3, pw: 2.9, ph: 3.7, gap: 0.4, blur: 9}];
const TWIGS = [[-12.0, 2.9, 5.6, -1.0, -0.5, 12], [-11.8, 0.2, 3.6, 1.5, 0.4, 8]];

const rng = seed => () => (seed = (seed * 16807) % 2147483647) / 2147483647;
const V2 = pts => pts.map(p => new THREE.Vector2(p[0], p[1]));

// Oak boards, drawn once: the colour and, in step with it, the relief of the grain.
function oak(q){
  const W = q.tier > 1 ? 2048 : 1024, H = W / 2, PL = 6;
  const paint = bump => (g, w, h) => {
    const R = rng(11), k = w / 2048, ph = h / PL;
    g.fillStyle = bump ? '#8c8c8c' : '#BA966C'; g.fillRect(0, 0, w, h);
    for (let p = 0; p < PL; p++){
      const y0 = p * ph, tone = R() - 0.5, f1 = (0.5 + R() * 0.8) * TAU / w, f2 = (1.6 + R() * 1.8) * TAU / w, p1 = R() * TAU, p2 = R() * TAU, amp = ph * (0.04 + R() * 0.07), arch = R(), ax = R() * w, ay = y0 + (0.25 + R() * 0.5) * ph;
      g.save(); g.beginPath(); g.rect(0, y0, w, ph); g.clip();
      if (!bump){ g.fillStyle = tone > 0 ? 'rgba(255,238,206,' + (tone * 0.3).toFixed(3) + ')' : 'rgba(96,58,22,' + (-tone * 0.26).toFixed(3) + ')'; g.fillRect(0, y0, w, ph); }
      for (let i = 0; i < 60; i++){
        const yy = y0 + (i + R() * 0.9) / 60 * ph, a = 0.05 + R() * 0.2, lw = (0.5 + R() * R() * 3.4) * k, pale = R() < 0.22;
        g.strokeStyle = bump ? 'rgba(20,20,20,' + (a * 1.2).toFixed(3) + ')' : pale ? 'rgba(255,241,216,' + (a * 0.8).toFixed(3) + ')' : 'rgba(128,84,42,' + a.toFixed(3) + ')';
        g.lineWidth = lw; g.beginPath();
        for (let s = 0; s <= 64; s++){ const x = s / 64 * w, y = yy + Math.sin(x * f1 + p1 + i * 0.03) * amp + Math.sin(x * f2 + p2 + i * 0.07) * amp * 0.3; if (s) g.lineTo(x, y); else g.moveTo(x, y); }
        g.stroke();
      }
      if (arch < 0.7) for (let j = 1; j < 9; j++){   // the arches of a flat-sawn board
        g.strokeStyle = bump ? 'rgba(20,20,20,0.12)' : 'rgba(120,76,36,0.16)'; g.lineWidth = (1 + j * 0.25) * k; g.beginPath(); g.ellipse(ax, ay, (90 + j * 70) * k, (2 + j * j * 0.9) * k, 0, 0, TAU); g.stroke(); }
      g.restore();
      g.fillStyle = bump ? 'rgba(0,0,0,0.55)' : 'rgba(86,54,26,0.5)'; g.fillRect(0, y0 - 0.8 * k, w, 1.6 * k);
    }
    for (let i = 0; i < 2400; i++){ const x = R() * w, y = R() * h, l = (4 + R() * 16) * k; g.fillStyle = bump ? 'rgba(0,0,0,0.25)' : 'rgba(98,62,30,0.22)'; g.fillRect(x, y, l, 0.9 * k); }
  };
  const map = drawn(W, H, paint(false), {aniso: 8}), bump = drawn(W / 2, H / 2, paint(true), {srgb: false, aniso: 4});
  for (const t of [map, bump]){ t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(1 / DESK.w, 1 / DESK.d); t.offset.set(0.5, 0.5); }
  return {map, bump};
}
// fine relief for plaster (speckle) and felt (short fibres)
function speckle(n, size, fibre){
  const t = drawn(256, 256, (g, w, h) => { const R = rng(5 + n); g.fillStyle = '#808080'; g.fillRect(0, 0, w, h);
    for (let i = 0; i < n; i++){ const x = R() * w, y = R() * h, s = 1 + R() * size, a = R() * TAU; g.strokeStyle = g.fillStyle = R() < 0.5 ? 'rgba(0,0,0,0.09)' : 'rgba(255,255,255,0.09)';
      if (fibre){ g.lineWidth = 1; g.beginPath(); g.moveTo(x, y); g.lineTo(x + Math.cos(a) * s * 3, y + Math.sin(a) * s * 3); g.stroke(); } else g.fillRect(x, y, s, s); } }, {srgb: false, aniso: 4});
  t.wrapS = t.wrapT = THREE.RepeatWrapping; return t;
}
// What the windows let through, as the light sees it: their panes, soft at the edges as light is after crossing a room, and the shade
// of a branch outside, which the wind moves a little. The panes are drawn once; the branch is drawn small and laid over them (so its
// shade is soft, as the shade of what is far from the wall is), and it alone is drawn again when it moves.
function gobo(q){
  const N = q.tier > 1 ? 1024 : 512, n = N / 4, k = N / 1024, S = N / (2 * SUN_FAR * Math.tan(SUN_ANGLE)), s = S / 4, X = u => N / 2 + u * S, Y = v => N / 2 - v * S;
  const sheet = a => { const c = document.createElement('canvas'); c.width = c.height = a; return c; }, panes = sheet(N), small = sheet(n), pg = panes.getContext('2d'), lg = small.getContext('2d');
  pg.fillStyle = '#000'; pg.fillRect(0, 0, N, N);
  for (const w of WINDOWS){ pg.save(); pg.shadowColor = pg.fillStyle = '#fff'; pg.shadowBlur = w.blur * k; pg.shadowOffsetX = N * 2; pg.translate(-N * 2, 0);
    for (let r = 0; r < w.rows; r++) for (let c = 0; c < w.cols; c++) pg.fillRect(X(w.u + c * (w.pw + w.gap)), Y(w.v + r * (w.ph + w.gap) + w.ph), w.pw * S, w.ph * S); pg.restore(); }
  const R = rng(23), twigs = TWIGS.map(([u, v, du, dv, sag, m]) => ({u, v, du, dv, sag, ph: R() * TAU, leaves: Array.from({length: m}, (_, i) => ({f: (i + 0.5 + R() * 0.6) / m, side: i % 2 ? 1 : -1, len: 0.62 + R() * 0.55, tilt: 0.45 + R() * 0.7, ph: R() * TAU}))}));
  let now = 0;
  const branch = () => { const t = now, gust = 0.55 + 0.45 * Math.sin(t * 0.21) * Math.sin(t * 0.13 + 1.7); lg.clearRect(0, 0, n, n); lg.save(); lg.shadowColor = lg.fillStyle = lg.strokeStyle = 'rgba(0,0,0,0.88)'; lg.shadowBlur = 2.4 * k; lg.shadowOffsetX = n * 2; lg.translate(-n * 2, 0); lg.lineCap = 'round';
    for (const w of twigs){ const L = Math.hypot(w.du, w.dv), tx = w.du / L, ty = w.dv / L, sw = (Math.sin(t * 0.6 + w.ph) * 0.09 + Math.sin(t * 1.45 + w.ph * 2.3) * 0.035) * gust;
      const at = f => { const o = w.sag * 4 * f * (1 - f) + sw * Math.pow(f, 1.4) * L * 0.5; return [n / 2 + (w.u + w.du * f - ty * o) * s, n / 2 - (w.v + w.dv * f + tx * o) * s]; };
      lg.lineWidth = 0.08 * s; lg.beginPath(); for (let i = 0; i <= 12; i++){ const p = at(i / 12); if (i) lg.lineTo(p[0], p[1]); else lg.moveTo(p[0], p[1]); } lg.stroke();
      for (const l of w.leaves){ const p = at(l.f), p2 = at(Math.min(1, l.f + 0.04)), a = Math.atan2(p2[1] - p[1], p2[0] - p[0]) + l.side * l.tilt + Math.sin(t * 1.9 + l.ph) * 0.2 * gust, ln = l.len * s;
        lg.save(); lg.translate(p[0], p[1]); lg.rotate(a); lg.beginPath(); lg.moveTo(0, 0); lg.quadraticCurveTo(ln * 0.5, ln * 0.36, ln, 0); lg.quadraticCurveTo(ln * 0.5, -ln * 0.36, 0, 0); lg.fill(); lg.restore(); } }
    lg.restore(); };
  const tex = drawn(N, N, g => { g.drawImage(panes, 0, 0); branch(); g.imageSmoothingQuality = 'high'; g.drawImage(small, 0, 0, N, N); }, {srgb: false, mip: false, aniso: 1});
  tex.userData.sway = t => { now = t; tex.userData.redraw(); };
  return tex;
}
// A small room for things to reflect: a bright window to the left, a pale ceiling, warm wood below.
function environment(renderer){
  const s = new THREE.Scene(), geo = new THREE.BoxGeometry(), all = [];
  const box = (x, y, z, sx, sy, sz, r, g, b) => { const m = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({color: new THREE.Color(r, g, b), side: THREE.DoubleSide})); m.position.set(x, y, z); m.scale.set(sx, sy, sz); s.add(m); all.push(m.material); };
  box(0, 0, 0, 60, 60, 60, 0.34, 0.32, 0.29); box(-28, 6, 6, 0.4, 20, 22, 6.4, 6.7, 7.2); box(0, 28, 0, 56, 0.4, 56, 1.25, 1.2, 1.1);
  box(0, -14, 0, 56, 0.4, 56, 0.62, 0.47, 0.33); box(28, 2, -4, 0.4, 16, 24, 0.9, 0.78, 0.66); box(0, 6, -28, 40, 20, 0.4, 0.8, 0.76, 0.7);
  box(25, 11, -17, 0.4, 13, 5, 7.6, 6.6, 5.4);   // a narrow bright strip behind and to the right: what is polished (metal, glaze, acrylic) catches it as a line
  const pm = new THREE.PMREMGenerator(renderer), rt = pm.fromScene(s, 0.04); pm.dispose(); geo.dispose(); for (const m of all) m.dispose(); return rt;
}
// The desktop on the screen: an editor, a terminal, a dock. The pet and its pill are laid over it by whoever runs the screen.
export function drawDesktop(g, w, h, bare = true, dark = false){
  const k = w / 1536, bg = g.createLinearGradient(0, 0, w, h); if (dark){ bg.addColorStop(0, '#0F1620'); bg.addColorStop(0.55, '#151824'); bg.addColorStop(1, '#1D1726'); } else { bg.addColorStop(0, '#DCE8DD'); bg.addColorStop(0.55, '#EFE6D3'); bg.addColorStop(1, '#F3D9C4'); } g.fillStyle = bg; g.fillRect(0, 0, w, h);
  const blob = (x, y, r, c) => { const rg = g.createRadialGradient(x, y, 0, x, y, r); rg.addColorStop(0, c); rg.addColorStop(1, 'rgba(255,255,255,0)'); g.fillStyle = rg; g.fillRect(x - r, y - r, r * 2, r * 2); };
  blob(w * 0.2, h * 0.75, 520 * k, dark ? 'rgba(60,170,135,0.3)' : 'rgba(121,227,194,0.5)'); blob(w * 0.85, h * 0.2, 460 * k, dark ? 'rgba(90,110,220,0.2)' : 'rgba(255,255,255,0.65)');
  g.fillStyle = dark ? 'rgba(255,255,255,0.07)' : 'rgba(255,255,255,0.6)'; g.fillRect(0, 0, w, 30 * k); g.fillStyle = dark ? '#E9E5DC' : '#18160F'; g.font = '600 ' + 15 * k + 'px ' + FONT.body; g.textBaseline = 'middle';
  g.fillText('Token Pet', 44 * k, 16 * k); g.font = '500 ' + 15 * k + 'px ' + FONT.body; g.globalAlpha = 0.72; g.fillText('File    Edit    View    Window', 148 * k, 16 * k); g.textAlign = 'right'; g.fillText('10:24', w - 22 * k, 16 * k); g.textAlign = 'left'; g.globalAlpha = 1;
  g.fillStyle = dark ? '#3BE0A6' : '#07704D'; g.beginPath(); g.arc(24 * k, 15 * k, 7 * k, 0, TAU); g.fill();
  const win = (x, y, ww, hh, title, body) => { g.save(); g.shadowColor = 'rgba(30,22,10,0.28)'; g.shadowBlur = 40 * k; g.shadowOffsetY = 16 * k; g.fillStyle = body; roundRect(g, x, y, ww, hh, 13 * k); g.fill(); g.restore();
    g.save(); roundRect(g, x, y, ww, hh, 13 * k); g.clip(); g.fillStyle = 'rgba(255,255,255,0.06)'; g.fillRect(x, y, ww, 38 * k);
    ['#FF5F57', '#FEBC2E', '#28C840'].forEach((c, i) => { g.fillStyle = c; g.beginPath(); g.arc(x + (22 + i * 20) * k, y + 19 * k, 6 * k, 0, TAU); g.fill(); });
    g.fillStyle = 'rgba(242,238,229,0.62)'; g.font = '500 ' + 13.5 * k + 'px ' + FONT.body; g.textAlign = 'center'; g.fillText(title, x + ww / 2, y + 20 * k); g.textAlign = 'left'; g.restore(); };
  if (bare){ dock(); return; }
  // the editor
  const ex = 64 * k, ey = 62 * k, ew = 850 * k, eh = 590 * k; win(ex, ey, ew, eh, 'usage.ts — token-pet', '#1C1D21');
  const R = rng(3), cols = ['#C792EA', '#7FE3C2', '#E6D6A8', '#82AAFF', '#F78C6C'];
  for (let i = 0; i < 19; i++){ const y = ey + (62 + i * 27) * k, ind = [0, 1, 1, 2, 2, 1, 0, 0, 1, 2, 2, 2, 1, 0, 0, 1, 1, 0, 0][i]; g.fillStyle = 'rgba(242,238,229,0.22)'; g.font = '500 ' + 12 * k + 'px ' + FONT.mono; g.textAlign = 'right'; g.fillText(String(i + 1), ex + 40 * k, y); g.textAlign = 'left';
    if (i === 6 || i === 13) continue; let x = ex + (62 + ind * 26) * k; const n = 2 + Math.floor(R() * 4);
    for (let j = 0; j < n; j++){ const len = (26 + R() * 120) * k; g.fillStyle = i % 7 === 5 ? 'rgba(242,238,229,0.25)' : cols[Math.floor(R() * cols.length)]; g.globalAlpha = 0.9; roundRect(g, x, y - 5 * k, len, 10 * k, 5 * k); g.fill(); g.globalAlpha = 1; x += len + 10 * k; } }
  // the terminal, where Claude Code is at work
  const tx = 950 * k, ty = 130 * k, tw = 520 * k, th = 400 * k; win(tx, ty, tw, th, 'claude — zsh', '#141518'); g.font = '500 ' + 14.5 * k + 'px ' + FONT.mono;
  [['#7FE3C2', '❯ claude'], ['#F2EEE5', '● Read src/usage.ts'], ['#F2EEE5', '● Edit usage.ts  +12 −3'], ['#8F8A7D', '  rings follow the 5-hour window'], ['#F2EEE5', '● Bash npm test'], ['#50C878', '  ✓ 42 passed'], ['#FFC53D', '● Waiting for approval…']].forEach((l, i) => { g.fillStyle = l[0]; g.fillText(l[1], tx + 22 * k, ty + (66 + i * 30) * k); });
  dock();
  function dock(){ const dw = 470 * k, dx = (w - dw) / 2, dy = h - 76 * k; g.fillStyle = dark ? 'rgba(255,255,255,0.1)' : 'rgba(255,255,255,0.5)'; roundRect(g, dx, dy, dw, 62 * k, 18 * k); g.fill();
    ['#E3C177', '#8DB4D9', '#DE9A93', '#2B2C2F', '#6DBB98', '#B3A2DA', '#E9E2D3'].forEach((c, i) => { g.fillStyle = c; roundRect(g, dx + (16 + i * 64) * k, dy + 9 * k, 44 * k, 44 * k, 11 * k); g.fill(); }); }
}

const _m4 = new THREE.Matrix4(), _c = new THREE.Color(), _v = new THREE.Vector3();
const C = {skyD: new THREE.Color(0xE6ECF8), skyN: new THREE.Color(0x1B2740), gndD: new THREE.Color(0xD6BE9C), gndN: new THREE.Color(0x0D0A07), sunD: new THREE.Color(0xFFE7C8), sunN: new THREE.Color(0x8FA9E8), bgD: new THREE.Color(0xEDE8DD), bgN: new THREE.Color(0x0B0B09), rimD: new THREE.Color(0xFFE2C4), rimN: new THREE.Color(0x8FA8FF), sunE: new THREE.Color(0xFFB85C), skyE: new THREE.Color(0xE6D3B3)};

export class Room {
  constructor(renderer, q, {base = 'assets/sprites/', bare = true, meta = null} = {}){
    this.q = q; this.base = base; this.rises = []; this.petKey = 'cat'; this.meta = meta; this.idleFrames = 6; this.walk = {on: false, x: 2.42, dir: -1, pause: 0, k: 1}; const g = this.group = new THREE.Group(); this.bg = new THREE.Color().copy(C.bgD); this.env = environment(renderer); this.envIntensity = 0.5; this.keyDir = SUN.clone();
    const add = (parent, geo, mat, x = 0, y = 0, z = 0) => { const m = lit(new THREE.Mesh(geo, mat)); m.position.set(x, y, z); parent.add(m); return m; };
    const grp = (parent, x = 0, y = 0, z = 0) => { const o = new THREE.Group(); o.position.set(x, y, z); parent.add(o); return o; };
    const lathe = (pts, seg = 56) => new THREE.LatheGeometry(V2(pts), seg);
    const std = o => new THREE.MeshStandardMaterial(o), phys = o => new THREE.MeshPhysicalMaterial(o);
    const shade = (w, d, r, soft, a, x, y, z) => { const m = contact(w, d, r, soft, a); m.position.set(x, y + 0.006, z); g.add(m); return m; };
    const wood = oak(q), plaster = speckle(5200, 2.4, false), fibre = speckle(4200, 1.6, true); plaster.repeat.set(44, 17); fibre.repeat.set(16, 6.5);
    const screenTex = this.screenTex = drawn(1536, 892, (gx, w, h) => drawDesktop(gx, w, h, bare), {aniso: 8}), screenDark = this.screenDark = drawn(1536, 892, (gx, w, h) => drawDesktop(gx, w, h, bare, true), {aniso: 8});
    // three kinds of surface, so that the light has something to tell apart: what is dull (paper, felt, kraft, plaster), what is
    // moulded and satin (the cream plastics, under a thin coat), and what shines (metal, glaze, glass, acrylic)
    const M = this.mats = {
      oak: std({map: wood.map, bumpMap: wood.bump, bumpScale: 1.4, roughness: 0.5}), leg: std({color: 0x6E5238, roughness: 0.7}), back: std({color: 0x4E3B29, roughness: 0.8}), floor: std({color: 0x7A5C42, roughness: 0.85}),
      wall: std({color: 0xF4EFE5, roughness: 0.96, bumpMap: plaster, bumpScale: 0.6, emissive: 0xF4EFE5, emissiveIntensity: 0.2}),   // (its own glow by day is the light the room throws back at it: the fill is kept low so that things have a lit and a shaded side, and a wall lit by that alone would be grey)
      felt: phys({color: 0x3F5E4E, roughness: 1, bumpMap: fibre, bumpScale: 1.6, sheen: 0.5, sheenRoughness: 0.7, sheenColor: new THREE.Color(0x9DBBA8)}),
      alu: std({color: 0xD2D3D2, roughness: 0.32, metalness: 1}), graphite: std({color: 0x1F2023, roughness: 0.46, metalness: 0.15}),
      screen: new THREE.MeshBasicMaterial({map: screenTex, toneMapped: false}),
      cream: phys({color: 0xEDE6D6, roughness: 0.52, clearcoat: 0.35, clearcoatRoughness: 0.32}), mouse: phys({color: 0xDDD5C5, roughness: 0.4, clearcoat: 0.45, clearcoatRoughness: 0.22}), kcase: phys({color: 0xE4DCCA, roughness: 0.5, clearcoat: 0.3, clearcoatRoughness: 0.3}), keycap: std({color: 0xffffff, roughness: 0.68}),
      brass: std({color: 0xC09A5E, roughness: 0.28, metalness: 1}), enamel: phys({color: 0x1D4A3A, roughness: 0.34, clearcoat: 0.7, clearcoatRoughness: 0.2}),
      lampIn: std({color: 0xF4EEE2, roughness: 0.7, side: THREE.BackSide, emissive: 0xFFC98A, emissiveIntensity: 0}), bulb: std({color: 0xFFF3DD, roughness: 0.4, emissive: 0xFFD9A8, emissiveIntensity: 0}),
      coral: phys({color: 0xE2674A, roughness: 0.3, clearcoat: 0.8, clearcoatRoughness: 0.12}), coffee: std({color: 0x24160C, roughness: 0.18}),
      pot: phys({color: 0x254536, roughness: 0.4, clearcoat: 0.6, clearcoatRoughness: 0.2}), soil: std({color: 0x2A211A, roughness: 1}), leaf: std({vertexColors: true, roughness: 0.5, side: THREE.DoubleSide}),
      paper: std({color: 0xF6F1E6, roughness: 0.92}), bookA: std({color: 0x1F5C46, roughness: 0.8}), bookB: std({color: 0xD9CBB0, roughness: 0.85}), bookC: std({color: 0x2B2C2F, roughness: 0.8}),
    };
    // the desk, what holds it up, the wall behind and the floor far below
    add(g, slab(DESK.w, DESK.t, DESK.d, 0.2, 0.07), M.oak, 0, -DESK.t, 0);
    for (const s of [-1, 1]) add(g, slab(0.5, 7, 7.4, 0.06, 0.03), M.leg, s * 9.8, -7.5, 0);
    add(g, slab(19.1, 5.4, 0.3, 0.04, 0.02), M.back, 0, -5.9, -3.7);
    const wall = new THREE.Mesh(new THREE.PlaneGeometry(170, 66), M.wall); wall.position.set(0, 12, DESK.wallZ); wall.receiveShadow = true; g.add(wall);
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(170, 70), M.floor); floor.rotation.x = -Math.PI / 2; floor.position.set(0, -7.5, 30); g.add(floor);
    add(g, slab(MAT.w, MAT.h, MAT.d, 0.24, 0.014), M.felt, MAT.x, 0, MAT.z); shade(MAT.w, MAT.d, 0.24, 0.2, 0.3, MAT.x, 0, MAT.z);
    // the monitor
    { const m = this.monitor = grp(g, MONITOR.x, 0, MONITOR.z);
      add(m, slab(2.5, 0.1, 1.7, 0.42, 0.03), M.alu, 0, 0, 0.1); const neck = add(m, slab(0.46, 2.7, 0.14, 0.05, 0.02), M.alu, 0, 0.08, -0.2); neck.rotation.x = -0.06;
      const head = this.screenHead = grp(m, 0, MONITOR.y, 0.02); head.rotation.x = MONITOR.tilt;
      add(head, panel(MONITOR.w + 0.2, MONITOR.h + 0.2, 0.18, 0.1, 0.03), M.graphite);
      const scr = this.screen = new THREE.Mesh(new THREE.PlaneGeometry(MONITOR.w, MONITOR.h), M.screen); scr.position.z = 0.092; head.add(scr);
      // after dark the desktop is the dark one
      const scrN = this.screenNight = new THREE.Mesh(scr.geometry, new THREE.MeshBasicMaterial({map: screenDark, toneMapped: false, transparent: true, opacity: 0, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2})); scrN.position.z = 0.096; scrN.renderOrder = 1; head.add(scrN);   // clear of the day one at any distance: a hair's gap is lost to the depth buffer from across the room
      shade(2.5, 1.7, 0.42, 0.5, 0.5, MONITOR.x, 0, MONITOR.z + 0.1);
      // the app's own pet, as it is on a real screen: the drawn one, with its pill
      const sheet = this.sheet = new THREE.TextureLoader().load(base + 'cat.webp', () => { this.screenPet.visible = true; arrived(); }); sheet.colorSpace = THREE.SRGBColorSpace; sheet.repeat.set(1 / 8, 1 / 6); sheet.offset.set(0, 5 / 6);
      const sp = this.screenPet = new THREE.Mesh(new THREE.PlaneGeometry(0.54, 0.585), new THREE.MeshBasicMaterial({map: sheet, transparent: true, depthWrite: false, toneMapped: false})); sp.position.set(2.42, -1.2, 0.14); sp.renderOrder = 6; sp.visible = false; head.add(sp);
      const pillTex = drawn(512, 96, (gx, w, h) => { gx.fillStyle = '#1C1C1F'; roundRect(gx, 2, 14, w - 4, h - 28, 34); gx.fill(); gx.fillStyle = '#3BE0A6'; gx.beginPath(); gx.arc(44, h / 2, 11, 0, TAU); gx.fill();
        gx.fillStyle = '#F2EEE5'; gx.font = '600 34px ' + FONT.mono; gx.textBaseline = 'middle'; gx.fillText('5h 42%  ·  7d 17%', 72, h / 2 + 2); });
      const pill = this.screenPill = new THREE.Mesh(new THREE.PlaneGeometry(1.0, 0.1875), new THREE.MeshBasicMaterial({map: pillTex, transparent: true, depthWrite: false, toneMapped: false})); pill.position.set(2.3, -0.8, 0.141); pill.renderOrder = 7; head.add(pill); }
    // the keyboard: cream, with sage keys round the letters, one coral and one mint
    { const kb = this.keyboard = grp(g, KEYBOARD.x, MAT.h, KEYBOARD.z); kb.rotation.x = 0.04; add(kb, slab(KEYBOARD.w, 0.17, KEYBOARD.d, 0.1, 0.04), M.kcase);
      const cap = slab(0.166, 0.115, 0.166, 0.03, 0.02, 3, 2), P = cap.attributes.position;   // seventy-eight of them: each is cut coarsely, which at their size does not show
      for (let i = 0; i < P.count; i++) if (P.getY(i) > 0.05){ P.setX(i, P.getX(i) * 0.84); P.setZ(i, P.getZ(i) * 0.84); } cap.computeVertexNormals();
      const rows = [[1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1], [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 2], [1.5, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1.5], [1.75, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 2.25], [2.25, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1.75, 1], [1.25, 1.25, 1.25, 6.25, 1, 1, 1, 1, 1]];
      const n = rows.reduce((a, r) => a + r.length, 0), keys = this.keys = new THREE.InstancedMesh(cap, M.keycap, n); keys.castShadow = true; keys.receiveShadow = true; this.keyAt = []; let k = 0;
      rows.forEach((row, r) => { let u = -7.5; row.forEach((wd, c) => { const x = (u + wd / 2) * KEYBOARD.pitch, z = (r - 2.5) * KEYBOARD.pitch, sx = (wd * KEYBOARD.pitch - 0.024) / 0.166; u += wd;
        this.keyAt.push({x, z, sx, half: wd * KEYBOARD.pitch / 2, down: 0, to: 0}); _m4.makeScale(sx, 1, 1).setPosition(x, 0.12, z); keys.setMatrixAt(k, _m4);
        const mod = wd !== 1 && wd !== 6.25 || r === 0 || (r === 5 && c > 3) || (r === 4 && c === row.length - 1);
        keys.setColorAt(k, _c.setHex(r === 0 && c === 0 ? 0xE2573F : r === 3 && c === row.length - 1 ? 0x5FD3AE : mod ? 0xA3B8A8 : 0xF4EFE4)); k++; }); });
      keys.instanceMatrix.needsUpdate = true; keys.instanceColor.needsUpdate = true; kb.add(keys);
      shade(KEYBOARD.w, KEYBOARD.d, 0.1, 0.28, 0.5, KEYBOARD.x, MAT.h, KEYBOARD.z); }
    // the mouse: a shell that is higher under the palm than at the buttons, on a dark foot a hair smaller than itself, with the split between its two
    // buttons, the line where they end, and a wheel
    { const ms = grp(g, 3.85, MAT.h, 1.4); ms.rotation.y = -0.12; const HP = Math.PI / 2, sq = u => Math.pow(Math.pow(Math.abs(Math.cos(u)), 2.6) + Math.pow(Math.abs(Math.sin(u)), 2.6), -1 / 2.6);   // (its plan is squarer than an ellipse)
      const S = (u, v, o) => { const r = Math.cos(v * HP) * sq(u), z = clamp(r * Math.sin(u), -1, 1); return o.set(r * Math.cos(u) * 0.3 * (1 + 0.05 * z - 0.1 * z * z), 0.03 + Math.pow(Math.sin(v * HP), 0.8) * 0.235 * (0.66 + 0.34 * Math.cos((z - 0.25) * 1.7)), z * 0.52); };
      const NU = 56, NV = 18, pos = [], nor = [], idx = [], a = new THREE.Vector3(), b = new THREE.Vector3(), c = new THREE.Vector3();
      for (let j = 0; j <= NV; j++) for (let i = 0; i <= NU; i++){ const u = i / NU * TAU, v = j / NV, vv = Math.min(v, 0.985) + 0.004; S(u, v, a); pos.push(a.x, a.y, a.z);
        S(u + 0.004, vv, b).sub(S(u - 0.004, vv, c)); S(u, vv + 0.004, c).sub(S(u, vv - 0.004, a)); b.cross(c).normalize(); if (j === NV) b.set(0, -1, 0); nor.push(-b.x, -b.y, -b.z); }
      for (let j = 0; j < NV; j++) for (let i = 0; i < NU; i++){ const p = j * (NU + 1) + i; idx.push(p, p + NU + 1, p + 1, p + 1, p + NU + 1, p + NU + 2); }
      const sg = new THREE.BufferGeometry(); sg.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); sg.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3)); sg.setIndex(idx); add(ms, sg, M.mouse);
      const fs = new THREE.Shape(); for (let i = 0; i < 48; i++){ S(i / 48 * TAU, 0, a); fs[i ? 'lineTo' : 'moveTo'](a.x * 0.955, -a.z * 0.972); } fs.closePath();
      const fg = new THREE.ExtrudeGeometry(fs, {depth: 0.03, bevelEnabled: false, curveSegments: 1}); fg.rotateX(-HP); add(ms, fg, M.graphite, 0, 0.002, 0);
      const seamM = std({color: 0x4B463D, roughness: 0.9}), line = pts => { add(ms, new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), pts.length * 3, 0.0058, 6), seamM).castShadow = false; };
      const Z0 = -0.2, U0 = 1.5 * Math.PI; line(Array.from({length: 14}, (_, i) => S(U0, lerp(0.04, Math.acos(-Z0) / HP, i / 13), new THREE.Vector3())));
      { const pts = []; for (let i = 0; i <= 44; i++){ const u = Math.PI + i / 44 * Math.PI, k = Z0 / (Math.sin(u) * sq(u) - 1e-9); if (k <= 1) pts.push(S(u, Math.acos(k) / HP, new THREE.Vector3())); } line(pts); }
      S(U0, Math.acos(0.52) / HP, a); const wh = add(ms, new THREE.CylinderGeometry(0.05, 0.05, 0.04, 20), M.graphite, 0, a.y - 0.026, a.z); wh.rotation.z = HP;
      shade(0.6, 1.0, 0.28, 0.22, 0.5, 3.85, MAT.h, 1.4); }
    // the lamp: an enamel shade on a brass arc
    { const L = this.lampGroup = grp(g, LAMP.x, 0, LAMP.z); add(L, lathe([[0, 0], [0.74, 0], [0.78, 0.03], [0.77, 0.09], [0.7, 0.13], [0, 0.14]]), M.enamel);
      const arc = new THREE.CatmullRomCurve3([[0, 0.1, 0], [0, 1.36, 0], [0.12, 2.52, 0.05], [0.7, 3.32, 0.3], [1.45, 3.53, 0.6]].map(p => new THREE.Vector3(p[0], p[1], p[2])));
      add(L, new THREE.TubeGeometry(arc, 60, 0.045, 10), M.brass);
      const head = this.lampHead = grp(L, 1.6, 3.38, 0.66); head.rotation.set(-0.25, 0, 0.19);
      const bell = lathe([[0.67, 0], [0.62, 0.16], [0.44, 0.46], [0.2, 0.63], [0.08, 0.66]]); add(head, bell, M.enamel); add(head, bell, M.lampIn).castShadow = false; add(head, lathe([[0, 0.78], [0.09, 0.77], [0.1, 0.66], [0, 0.66]], 20), M.brass);
      add(head, new THREE.SphereGeometry(0.17, 20, 14), M.bulb, 0, 0.24, 0).castShadow = false; shade(1.5, 1.5, 0.75, 0.4, 0.5, LAMP.x, 0, LAMP.z); }
    // a mug of coffee
    { const mug = grp(g, 5.45, 0, -2.55); mug.rotation.y = -0.6; add(mug, lathe([[0, 0], [0.4, 0], [0.44, 0.04], [0.46, 0.92], [0.42, 0.96], [0.39, 0.92], [0.38, 0.1], [0, 0.08]]), M.coral);
      const hd = add(mug, new THREE.TorusGeometry(0.24, 0.055, 12, 32, Math.PI), M.coral, 0.44, 0.5, 0); hd.rotation.z = -Math.PI / 2;
      const cf = new THREE.Mesh(new THREE.CircleGeometry(0.385, 40), M.coffee); cf.rotation.x = -Math.PI / 2; cf.position.y = 0.82; mug.add(cf); shade(0.86, 0.86, 0.43, 0.3, 0.55, 5.45, 0, -2.55); }
    // a snake plant in a pot glazed the lamp's green (the pets' clear stands are seen in front of it, and before a white pot they were not seen at all)
    { const pl = grp(g, 8.6, 0.9, -2.45); add(pl, lathe([[0, 0], [0.6, 0], [0.68, 0.08], [0.82, 1.04], [0.86, 1.12], [0.8, 1.16], [0.74, 1.08], [0, 1.04]]), M.pot);
      const so = new THREE.Mesh(new THREE.CircleGeometry(0.75, 32), M.soil); so.rotation.x = -Math.PI / 2; so.position.y = 1.06; pl.add(so);
      const N = 12, pos = [], colr = [], idx = [], dark = new THREE.Color(0x2C6A49), edge = new THREE.Color(0xA9C97F), mid = new THREE.Color(0x3F8559);
      for (let i = 0; i <= N; i++){ const v = i / N, hw = 0.17 * (1 - Math.pow(v, 2.4)) * (0.5 + 0.5 * Math.min(1, v * 6)), y = v * 2.5, bend = v * v * 0.42, band = 0.5 + 0.5 * Math.sin(v * 34);
        pos.push(-hw, y, bend, 0, y, bend - 0.035, hw, y, bend); _c.copy(dark).lerp(mid, band * 0.7); colr.push(edge.r, edge.g, edge.b, _c.r, _c.g, _c.b, edge.r, edge.g, edge.b);
        if (i < N){ const a = i * 3; idx.push(a, a + 1, a + 3, a + 1, a + 4, a + 3, a + 1, a + 2, a + 4, a + 2, a + 5, a + 4); } }
      const blade = new THREE.BufferGeometry(); blade.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); blade.setAttribute('color', new THREE.Float32BufferAttribute(colr, 3)); blade.setIndex(idx); blade.computeVertexNormals();
      const R = rng(41), blades = new THREE.InstancedMesh(blade, M.leaf, 13), o = new THREE.Object3D(); blades.castShadow = true; blades.receiveShadow = true;
      for (let i = 0; i < 13; i++){ const a = i / 13 * TAU + R() * 0.5, rr = 0.1 + R() * 0.38; o.position.set(Math.cos(a) * rr, 1.02, Math.sin(a) * rr); o.rotation.set(0, 0, 0); o.rotateY(-a + Math.PI / 2 + (R() - 0.5)); o.rotateX(0.04 + R() * 0.2); o.scale.setScalar(0.62 + R() * 0.62); o.updateMatrix(); blades.setMatrixAt(i, o.matrix); }
      pl.add(blades); this.blades = blades; shade(1.3, 1.3, 0.65, 0.5, 0.55, 8.6, 0.9, -2.45); }
    // three small books under the plant, squared up by someone tidy (no wider than the pot above them: an end that stood out past it was seen, from
    // where the pets are looked at, as a grey fleck through a pet's clear stand; and the dark one is at the bottom, behind the riser, for the same reason)
    { const bk = grp(g, 8.62, 0, -2.5); bk.rotation.y = 0.1; let y = 0;
      [[1.8, 0.34, 1.45, M.bookC, 0], [1.62, 0.26, 1.32, M.bookB, -0.07], [1.5, 0.3, 1.22, M.bookA, 0.09]].forEach(([w, h, d, m, turn]) => { const b = grp(bk, 0, y, 0); b.rotation.y = turn;
        add(b, slab(w - 0.1, h - 0.06, d - 0.1, 0.02, 0.01), M.paper, 0.03, 0.03, 0); add(b, slab(w, 0.035, d, 0.04, 0.012), m, 0, 0, 0); add(b, slab(w, 0.035, d, 0.04, 0.012), m, 0, h - 0.035, 0); add(b, slab(0.06, h, d, 0.02, 0.012), m, -w / 2 + 0.03, 0, 0); y += h; });
      this.booksTop = y; shade(1.8, 1.45, 0.06, 0.4, 0.55, 8.62, 0, -2.5).rotation.z = 0.1; }
    // the dark under the cat's feet; the world moves it
    this.under = contact(0.62, 0.5, 0.25, 0.34, 0.5); g.add(this.under);
    // light: the sky through the window on everything, the sun through its panes, and for the night a lamp and the screen
    this.hemi = new THREE.HemisphereLight(C.skyD.getHex(), C.gndD.getHex(), 1.3); g.add(this.hemi);
    const sun = this.sun = new THREE.SpotLight(0xFFE7C8, 5.6, 0, SUN_ANGLE, 0.2, 0); sun.position.copy(SUN).multiplyScalar(SUN_FAR).add(SUN_AT); sun.target.position.copy(SUN_AT);
    sun.castShadow = true; sun.shadow.mapSize.set(q.shadow, q.shadow); sun.shadow.camera.near = SUN_FAR - 16; sun.shadow.camera.far = SUN_FAR + 18; sun.shadow.bias = -0.0006; sun.shadow.normalBias = 0.02; sun.shadow.radius = 2.5; sun.shadow.blurSamples = 10;
    sun.map = this.gobo = gobo(q); this.swayT = 0; this.swayEvery = q.tier > 1 ? 1 / 24 : q.tier > 0 ? 1 / 12 : 0; g.add(sun, sun.target);
    // (a pool no wider than what it is turned on: what stands in front of it stays in the dark)
    const lamp = this.lamp = new THREE.SpotLight(0xFFB46A, 0, 18, 0.72, 0.85, 2); g.add(lamp, lamp.target); lamp.target.position.set(LAMP.aim[0], LAMP.aim[1], LAMP.aim[2]);
    lamp.castShadow = q.tier > 0; lamp.shadow.mapSize.set(1024, 1024); lamp.shadow.camera.near = 0.4; lamp.shadow.camera.far = 14; lamp.shadow.bias = -0.001; lamp.shadow.normalBias = 0.02; lamp.shadow.radius = 4; lamp.shadow.autoUpdate = false;
    g.updateMatrixWorld(true); this.lampHead.getWorldPosition(lamp.position); lamp.position.y -= 0.05;
    const glow = this.glow = new THREE.PointLight(0xCFE0FF, 0.5, 11, 2); glow.position.set(MONITOR.x, MONITOR.y, MONITOR.z + 1.3); g.add(glow);
    // dust: motes in the air over the desk, seen only where light passes through it: in the sun's panes by day (the light's own picture and its own
    // matrix say where those are) and under the lamp by night. Each drifts on a slow loop of its own and sinks, and catches the light as it turns.
    // None is drawn over the screen: a bright speck on a dark terminal window is a dead pixel, not dust
    if (q.dust){ const N = q.dust * 2, R = rng(7), pos = new Float32Array(N * 3), seed = new Float32Array(N * 4); this.rr = renderer; this.dustV = new THREE.Vector2();
      for (let i = 0; i < N; i++){ const near = i < N * 0.2; pos[i * 3] = near ? lerp(-11, -6, R()) : lerp(-10.5, 10.5, R()); pos[i * 3 + 1] = lerp(0.3, 6.2, R()); pos[i * 3 + 2] = near ? lerp(-3.6, 1.4, R()) : lerp(-4.1, 4.8, R()); for (let k = 0; k < 4; k++) seed[i * 4 + k] = R(); }   // (one in five is kept near the lamp, or its small pool of light would have none)
      const dg = new THREE.BufferGeometry(); dg.setAttribute('position', new THREE.BufferAttribute(pos, 3)); dg.setAttribute('aSeed', new THREE.BufferAttribute(seed, 4));
      const dm = new THREE.ShaderMaterial({transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
        uniforms: {uTime: {value: 0}, uPx: {value: 4}, uDay: {value: 1}, uNight: {value: 0}, uSunMat: {value: sun.shadow.matrix}, uGobo: {value: this.gobo}, uLampAt: {value: lamp.position}, uLampDir: {value: new THREE.Vector3().subVectors(lamp.target.position, lamp.position).normalize()}, uMon: {value: new THREE.Vector4(MONITOR.x - MONITOR.w / 2 - 0.2, MONITOR.x + MONITOR.w / 2 + 0.2, MONITOR.y - MONITOR.h / 2 - 0.2, MONITOR.y + MONITOR.h / 2 + 0.2)}, uMonZ: {value: MONITOR.z}},
        vertexShader: `attribute vec4 aSeed; uniform float uTime, uPx, uDay, uNight; uniform mat4 uSunMat; uniform sampler2D uGobo; uniform vec3 uLampAt, uLampDir; uniform vec4 uMon; uniform float uMonZ; varying vec3 vC;
          void main(){ vec3 p = position; float t = uTime;
            p.x += sin(t * (0.05 + aSeed.x * 0.07) + aSeed.y * 6.283) * 0.55 + sin(t * 0.021 + aSeed.z * 6.283) * 0.8; p.z += cos(t * (0.04 + aSeed.y * 0.06) + aSeed.z * 6.283) * 0.5;
            p.y = 0.3 + mod(p.y - 0.3 - t * (0.012 + aSeed.w * 0.02) + sin(t * 0.11 + aSeed.x * 6.283) * 0.2, 5.9);
            vec4 wp = modelMatrix * vec4(p, 1.0), sc = uSunMat * wp; vec2 suv = sc.xy / sc.w;
            float sun = sc.w > 0.0 && suv.x > 0.0 && suv.x < 1.0 && suv.y > 0.0 && suv.y < 1.0 ? smoothstep(0.35, 0.85, texture2D(uGobo, suv).r) : 0.0;
            vec3 dl = wp.xyz - uLampAt; float dn = max(length(dl), 1e-3), cone = smoothstep(0.78, 0.94, dot(dl / dn, uLampDir)) * smoothstep(8.0, 1.2, dn);
            float tw = 0.5 + 0.5 * sin(t * (0.7 + aSeed.z * 1.3) + aSeed.w * 6.283); vec4 mv = viewMatrix * wp; gl_Position = projectionMatrix * mv;
            mat4 pv = projectionMatrix * viewMatrix; vec4 c0 = pv * vec4(uMon.x, uMon.z, uMonZ, 1.0), c1 = pv * vec4(uMon.y, uMon.z, uMonZ, 1.0), c2 = pv * vec4(uMon.x, uMon.w, uMonZ, 1.0), c3 = pv * vec4(uMon.y, uMon.w, uMonZ, 1.0);
            float clear = 1.0; if (min(min(c0.w, c1.w), min(c2.w, c3.w)) > 0.0){ vec2 n0 = c0.xy / c0.w, n1 = c1.xy / c1.w, n2 = c2.xy / c2.w, n3 = c3.xy / c3.w, lo = min(min(n0, n1), min(n2, n3)), hi = max(max(n0, n1), max(n2, n3)), n = gl_Position.xy / gl_Position.w, d = max(lo - n, n - hi); clear = smoothstep(0.0, 0.05, max(d.x, d.y)); }
            vC = (vec3(1.0, 0.93, 0.8) * (0.62 * sun * uDay) + vec3(1.0, 0.72, 0.42) * (0.9 * cone * uNight)) * (0.25 + 0.75 * tw * tw) * smoothstep(1.5, 5.0, -mv.z) * clamp(-mv.z / 15.0, 0.4, 1.0) * clear;
            gl_PointSize = uPx * (0.6 + aSeed.x * 0.9) * 14.0 / max(4.0, -mv.z); }`,
        fragmentShader: `varying vec3 vC; void main(){ vec2 d = gl_PointCoord - 0.5; float a = smoothstep(1.0, 0.0, dot(d, d) * 4.0); gl_FragColor = vec4(vC * a * a, 1.0); }`});
      const dust = this.dust = new THREE.Points(dg, dm); dust.frustumCulled = false; dust.renderOrder = 5; g.add(dust); }
    // a low light from behind and to the right, as from a second window: it draws the far edge of whatever stands on the desk, the
    // black cat most of all. It casts no shadow and hardly reaches what lies flat.
    const rim = this.rim = new THREE.DirectionalLight(0xFFE2C4, 1); rim.position.set(13, 5.2, -9.5); rim.target.position.set(1.5, 0.6, 0.6); g.add(rim, rim.target);
    this.frame = 0; this.spriteT = 0;
  }
  // what the cat stands on at a point of the desk: the mat, the keys, anything a part of the page has put down
  ground(x, z){
    let y = Math.abs(x - MAT.x) < MAT.w / 2 && Math.abs(z - MAT.z) < MAT.d / 2 ? MAT.h : 0;
    const kx = (KEYBOARD.w / 2 + 0.06 - Math.abs(x - KEYBOARD.x)) / 0.16, kz = (KEYBOARD.d / 2 + 0.06 - Math.abs(z - KEYBOARD.z)) / 0.16;
    if (kx > 0 && kz > 0) y = Math.max(y, MAT.h + (KEYBOARD.top - MAT.h) * Math.min(1, kx, kz));
    for (const r of this.rises){ const d = Math.hypot(x - r.disc[0], z - r.disc[1]); if (d < r.disc[2] + 0.14) y = Math.max(y, r.h * clamp((r.disc[2] + 0.14 - d) / 0.14, 0, 1)); }
    return y;
  }
  // the pet on the screen is whichever one the reader has chosen
  setScreenPet(key){ if (key === this.petKey) return; this.petKey = key; const pm = this.meta && this.meta.pets && this.meta.pets[key];
    new THREE.TextureLoader().load(this.base + key + '.webp', t => { if (this.petKey !== key){ t.dispose(); return; } t.colorSpace = THREE.SRGBColorSpace; t.repeat.copy(this.sheet.repeat); t.offset.copy(this.sheet.offset);
      const old = this.sheet; this.sheet = t; this.idleFrames = pm && pm.idle || 6; this.frame = 0; this.screenPet.material.map = t; this.screenPet.material.needsUpdate = true; this.screenPet.visible = true; old.dispose(); arrived(); }); }
  // keys go down under whatever stands on them: pts are world points
  pressKeys(pts, dt){
    const kb = this.keyboard, keys = this.keys; let moved = false; kb.updateMatrixWorld(); const inv = _m4.copy(kb.matrixWorld).invert(), loc = pts.map(p => _v.copy(p).applyMatrix4(inv).clone());
    for (let i = 0; i < this.keyAt.length; i++){ const K = this.keyAt[i]; K.to = 0; for (const p of loc) if (Math.abs(p.x - K.x) < K.half + 0.02 && Math.abs(p.z - K.z) < 0.115 && p.y < 0.5) K.to = 1;
      if (Math.abs(K.to - K.down) > 0.004){ K.down = damp(K.down, K.to, K.to ? 30 : 14, dt); moved = true; const m = new THREE.Matrix4().makeScale(K.sx, 1, 1).setPosition(K.x, 0.12 - K.down * 0.078, K.z); keys.setMatrixAt(i, m); } }
    if (moved) keys.instanceMatrix.needsUpdate = true; return moved;
  }
  // far: how much the picture is about the far end of the desk, which neither the lamp nor the screen reaches. By night the room's
  // own light is let in a little more there, so that what stands in it still has a form.
  // low: how much of the room's own light by night is taken away, where a lamp is what lights the picture
  update(t, night, lampOn, dt = 0, far = 0, low = 0){
    const L = clamp(lampOn, 0, 1.6) * night, M = this.mats, q = clamp(low, 0, 1) * night;
    if (this.dust){ const u = this.dust.material.uniforms; u.uTime.value = t; u.uDay.value = (1 - night) * (1 - night); u.uNight.value = Math.min(1, L); u.uPx.value = this.rr.getDrawingBufferSize(this.dustV).y / 900 * 2.4; }
    this.sun.intensity = lerp(5.6, 1.1 + far * 0.35, night) * (1 - 0.42 * q); this.sun.color.copy(C.sunD).lerp(C.sunN, night);
    this.hemi.intensity = lerp(1.3, 0.3 + far * 0.16, night) * (1 - 0.6 * q); M.wall.emissiveIntensity = lerp(0.2, 0, sstep(0, 0.6, night)); this.hemi.color.copy(C.skyD).lerp(C.skyN, night); this.hemi.groundColor.copy(C.gndD).lerp(C.gndN, night);
    this.lamp.intensity = L * 60; if (this.lamp.castShadow){ this.lamp.shadow.autoUpdate = L > 0.01; if (L > 0.01) this.lamp.shadow.needsUpdate = true; }
    this.rim.intensity = lerp(1.05, 0.5 + far * 0.4, night) * (1 - 0.6 * q); this.rim.color.copy(C.rimD).lerp(C.rimN, night); this.glow.intensity = lerp(0.5, 4.6, night) * (1 - 0.5 * q); M.lampIn.emissiveIntensity = L * 1.85; M.bulb.emissiveIntensity = L * 3.8; M.screen.color.setScalar(lerp(0.96, 0.9, night)); this.screenNight.material.opacity = sstep(0.25, 0.75, night); this.screenNight.visible = night > 0.25;
    this.envIntensity = lerp(0.5, 0.13, night) * (1 - 0.5 * q); this.bg.copy(C.bgD).lerp(C.bgN, night);
    // between day and night there is an evening: for that while the light comes in warm (from day's cream straight to night's blue it would pass through grey)
    const dusk = 4 * night * (1 - night); if (dusk > 0.001){ this.sun.color.lerp(C.sunE, dusk * 0.72); this.sun.intensity *= 1 + dusk * 0.18; this.hemi.color.lerp(C.skyE, dusk * 0.35); this.hemi.groundColor.lerp(C.sunE, dusk * 0.18); this.rim.color.lerp(C.sunE, dusk * 0.45); }
    if (this.swayEvery && t - this.swayT >= this.swayEvery){ this.swayT = t; this.gobo.userData.sway(t); }   // the branch outside moves, a few times a second (and not at all on a slow machine, or where time stands still)
    this.blades.rotation.z = Math.sin(t * 0.7) * 0.014; this.blades.rotation.x = Math.sin(t * 0.53 + 1.3) * 0.011;   // the plant is never quite still
    // the pet on the screen breathes through its idle drawings; in the part about walking it walks the screen's lower edge, as the app's
    // does, and it may be sent to stand somewhere else along that edge (home), which it walks to as well
    const W = this.walk, home = W.home == null ? 2.42 : W.home; let run = false;
    if (W.on){ if (W.pause > 0) W.pause -= dt; else { W.x += W.dir * dt * 0.8; run = true; if (Math.abs(W.x) > 2.5){ W.x = clamp(W.x, -2.5, 2.5); W.dir *= -1; W.pause = 0.9; } } }
    else if (Math.abs(W.x - home) > 0.02){ if (W.snap) W.x = home; else { W.dir = Math.sign(home - W.x); W.x += W.dir * Math.min(dt * 1.1, Math.abs(home - W.x)); run = true; } }
    const n = run ? 8 : this.idleFrames; this.spriteT += dt; if (this.spriteT > (run ? 0.09 : 0.16)){ this.spriteT = 0; this.frame = (this.frame + 1) % n; } if (this.frame >= n) this.frame = 0;
    this.sheet.offset.set(this.frame / 8, run ? 0 : 5 / 6); const sp = this.screenPet; sp.position.x = W.x; sp.position.y = -1.2 + (W.k - 1) * 0.29; sp.scale.set((run ? W.dir : 1) * W.k, W.k, 1);
    this.screenPill.position.x = W.x - 0.12; this.screenPill.visible = !run;
    this.pillFlash = damp(this.pillFlash || 0, 0, 4.5, dt); { const pf = this.pillFlash; this.screenPill.material.color.setRGB(1 + pf * 1.2, 1 + pf * 2, 1 + pf * 1.5); this.screenPill.scale.setScalar(1 + pf * 0.08); }   // it has just been given new figures
  }
  dispose(){ this.env.dispose(); this.gobo.dispose(); this.sheet.dispose(); this.screenNight.material.dispose(); }
}
