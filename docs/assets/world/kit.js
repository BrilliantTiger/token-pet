// Small things every part of the world uses: numbers, tweens, drawn textures, the colours the page and the world share.
import * as THREE from 'three';

export const TAU = Math.PI * 2, DEG = Math.PI / 180;
// Something that was fetched has arrived (a drawing, a sprite sheet). A world that stands still (reduced motion) draws itself again.
export const arrivals = new Set(), arrived = () => { for (const f of arrivals) f(); };
export const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
export const lerp = (a, b, t) => a + (b - a) * t;
export const sstep = (a, b, x) => { const t = clamp((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); };
// frame-rate independent approach to a target
export const damp = (c, t, lambda, dt) => c + (t - c) * (1 - Math.exp(-lambda * dt));
export const ease = {
  out3: t => 1 - Math.pow(1 - t, 3),
  out5: t => 1 - Math.pow(1 - t, 5),
  inOut: t => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2),
  back: t => { const c = 1.70158; return 1 + (c + 1) * Math.pow(t - 1, 3) + c * Math.pow(t - 1, 2); },
  lin: t => t,
};

// One-off motions (a hop, a burst, a camera push) that run beside the scroll-driven state.
export class Tweens {
  constructor(){ this.list = []; }
  add(dur, fn, easing = ease.out3, done){ const tw = {t: 0, dur: Math.max(1e-3, dur), fn, easing, done}; this.list.push(tw); return tw; }
  cancel(tw){ const i = this.list.indexOf(tw); if (i >= 0) this.list.splice(i, 1); }
  update(dt){
    for (let i = this.list.length - 1; i >= 0; i--){
      const tw = this.list[i]; tw.t += dt; const k = clamp(tw.t / tw.dur, 0, 1); tw.fn(tw.easing(k), k);
      if (k >= 1){ this.list.splice(this.list.indexOf(tw), 1); if (tw.done) tw.done(); }
    }
  }
}

// The page's palette (docs/index.html custom properties), as the world's two lighting states.
export const INK = {
  day:   {bg: 0xF1EDE4, floor: 0xEFEADF, mark: 0x18160F, markA: 0.10, track: 0xBDB5A3, ok: 0x12B07E, warn: 0xE59A0C, bad: 0xE2432F, prop: 0xFBF8F1, propDark: 0x1C1C1F, ink: 0x18160F},
  night: {bg: 0x0E0E0B, floor: 0x10100D, mark: 0xF2EEE5, markA: 0.10, track: 0x4A483C, ok: 0x3BE0A6, warn: 0xFFC53D, bad: 0xFF6B5E, prop: 0x24241D, propDark: 0x1C1C1F, ink: 0xF2EEE5},
};
const _a = new THREE.Color(), _b = new THREE.Color();
// colour k of the palette at a point between day (0) and night (1); the mix is done in linear light
export function ink(out, k, night){ _a.setHex(INK.day[k]); _b.setHex(INK.night[k]); return out.copy(_a).lerp(_b, night); }
// what to hand the tone curve so that it hands back c (linear): the page's colours then stay themselves on screen
export function untone(c){ const n = Math.max(c.r, c.g, c.b); if (n > 0.76) c.multiplyScalar(Math.min(0.0576 / Math.max(1 - n, 1e-3) + 0.52, 12) / n); return c; }
export const UNTONE = 'vec3 untone(vec3 c){ float n = max(c.r, max(c.g, c.b)); return n > 0.76 ? c * (min(0.0576 / max(1.0 - n, 1e-3) + 0.52, 12.0) / n) : c; }';
export const band = v => (v >= 0.85 ? 'bad' : v >= 0.5 ? 'warn' : 'ok');

// ── drawn textures ──
// A texture drawn with the 2D canvas: floor marks, dials, terminal windows, medallion faces.
const DRAWN = new Set();
export function drawn(w, h, draw, {srgb = true, mip = true, aniso = 8} = {}){
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  const g = c.getContext('2d'); let last = draw, lettered = false;
  // which drawings hold words: those are the ones a late typeface changes
  const fill = g.fillText, stroke = g.strokeText;
  g.fillText = function(){ lettered = true; return fill.apply(g, arguments); }; g.strokeText = function(){ lettered = true; return stroke.apply(g, arguments); };
  // Every drawing starts on a clean context and leaves one behind. A drawing may move the origin or thin its ink without
  // undoing it, and drawn a second time it is still the same picture.
  const run = () => { g.save(); lettered = false; try { g.clearRect(0, 0, w, h); g.beginPath(); last(g, w, h); } finally { g.restore(); } };
  run();
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = srgb ? THREE.SRGBColorSpace : THREE.NoColorSpace;
  t.generateMipmaps = mip; t.minFilter = mip ? THREE.LinearMipmapLinearFilter : THREE.LinearFilter; t.anisotropy = aniso;
  t.userData.redraw = fn => { if (fn) last = fn; run(); t.needsUpdate = true; };
  t.userData.lettered = () => lettered;
  DRAWN.add(t); t.addEventListener('dispose', () => DRAWN.delete(t));
  return t;
}
// The drawings that hold words, once more as they were last drawn: a typeface that arrives after the first drawing takes its
// stand-in's place.
export function repaint(){ let n = 0; for (const t of DRAWN) if (t.userData.lettered()){ t.userData.redraw(); n++; } return n; }
// ── drawn textures: end ──
export function roundRect(g, x, y, w, h, r){
  g.beginPath(); g.moveTo(x + r, y); g.arcTo(x + w, y, x + w, y + h, r); g.arcTo(x + w, y + h, x, y + h, r);
  g.arcTo(x, y + h, x, y, r); g.arcTo(x, y, x + w, y, r); g.closePath();
}
export const FONT = {
  display: '"Bricolage Grotesque Variable","Bricolage Grotesque","Pretendard Variable",Pretendard,system-ui,sans-serif',
  body: '"Pretendard Variable",Pretendard,-apple-system,"Segoe UI",system-ui,sans-serif',
  mono: 'ui-monospace,"SF Mono",SFMono-Regular,Menlo,Consolas,monospace',
};

// A flat panel with round corners: a window, a card, a plate.
export function roundedPlane(w, h, r, seg = 6){
  const s = new THREE.Shape(), x = -w / 2, y = -h / 2;
  s.moveTo(x + r, y); s.lineTo(x + w - r, y); s.absarc(x + w - r, y + r, r, -Math.PI / 2, 0, false);
  s.lineTo(x + w, y + h - r); s.absarc(x + w - r, y + h - r, r, 0, Math.PI / 2, false);
  s.lineTo(x + r, y + h); s.absarc(x + r, y + h - r, r, Math.PI / 2, Math.PI, false);
  s.lineTo(x, y + r); s.absarc(x + r, y + r, r, Math.PI, Math.PI * 1.5, false);
  const geo = new THREE.ShapeGeometry(s, seg);
  const pos = geo.attributes.position, uv = geo.attributes.uv;   // uv 0..1 over the panel
  for (let i = 0; i < pos.count; i++) uv.setXY(i, (pos.getX(i) - x) / w, (pos.getY(i) - y) / h);
  return geo;
}

// ── soft blocks ──
export function rrShape(w, d, r){
  const s = new THREE.Shape(), x = -w / 2, y = -d / 2; r = Math.min(r, w / 2 - 1e-3, d / 2 - 1e-3);
  s.moveTo(x + r, y); s.lineTo(x + w - r, y); s.absarc(x + w - r, y + r, r, -Math.PI / 2, 0, false);
  s.lineTo(x + w, y + d - r); s.absarc(x + w - r, y + d - r, r, 0, Math.PI / 2, false);
  s.lineTo(x + r, y + d); s.absarc(x + r, y + d - r, r, Math.PI / 2, Math.PI, false);
  s.lineTo(x, y + r); s.absarc(x + r, y + r, r, Math.PI, Math.PI * 1.5, false); return s;
}
// a block lying on the desk: w along x, h up, d along z, every edge softened
export function slab(w, h, d, r = 0.08, b = 0.03, curve = 10, bevel = 3){   // curve, bevel: how finely the corners and the edges are cut (a small thing that there are many of takes fewer)
  b = Math.min(b, h / 2 - 1e-3, r);
  const g = new THREE.ExtrudeGeometry(rrShape(w - 2 * b, d - 2 * b, Math.max(r - b, 0.005)), {depth: h - 2 * b, bevelEnabled: true, bevelSize: b, bevelThickness: b, bevelSegments: bevel, curveSegments: curve});
  g.rotateX(-Math.PI / 2); g.translate(0, b, 0); return g;
}
// a block standing up: w by h facing +z, t thick, centred
export function panel(w, h, t, r = 0.1, b = 0.02){
  const g = new THREE.ExtrudeGeometry(rrShape(w - 2 * b, h - 2 * b, Math.max(r - b, 0.005)), {depth: t - 2 * b, bevelEnabled: true, bevelSize: b, bevelThickness: b, bevelSegments: 2, curveSegments: 10});
  g.translate(0, 0, -(t - 2 * b) / 2); return g;
}
export const lit = m => { m.castShadow = true; m.receiveShadow = true; return m; };
// The dark that gathers where something stands on the desk: darkest under its footprint (w by d, corners r), gone "soft" further out.
const CONTACT_V = 'varying vec2 vP; void main(){ vP = position.xy; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }';
const CONTACT_F = 'uniform vec2 uHalf; uniform float uR, uSoft, uA; varying vec2 vP;' +
  'void main(){ vec2 q = abs(vP) - uHalf + uR; float d = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - uR; float k = 1.0 - smoothstep(-uSoft * 0.3, uSoft, d); gl_FragColor = vec4(0.045, 0.032, 0.02, k * k * uA); }';
export function contact(w, d, r = 0.1, soft = 0.4, a = 0.55){
  const m = new THREE.Mesh(new THREE.PlaneGeometry(w + soft * 2, d + soft * 2), new THREE.ShaderMaterial({uniforms: {uHalf: {value: new THREE.Vector2(w / 2, d / 2)}, uR: {value: Math.min(r, w / 2, d / 2)}, uSoft: {value: soft}, uA: {value: a}},
    vertexShader: CONTACT_V, fragmentShader: CONTACT_F, transparent: true, depthWrite: false}));
  m.rotation.x = -Math.PI / 2; m.position.y = 0.008; m.renderOrder = 1; return m;
}

// What this device gets. The governor in world.js steps down from here when frames run long.
export function qualityFor(){
  const coarse = matchMedia('(pointer: coarse)').matches, small = Math.min(innerWidth, innerHeight) < 700;
  const mem = navigator.deviceMemory || 8, cores = navigator.hardwareConcurrency || 8;
  const low = mem <= 4 || cores <= 4;
  // pixels: how many the picture may have, whatever the window's size (a large window is drawn less sharp, never slower)
  if (coarse || small) return {tier: low ? 0 : 1, dpr: low ? 1.25 : 1.6, pixels: low ? 1.2e6 : 2.2e6, msaa: low ? 2 : 4, shadow: low ? 1024 : 1536, bloom: !low, dof: !low, dust: low ? 30 : 60};
  return {tier: low ? 1 : 2, dpr: low ? 1.5 : 2, pixels: low ? 2.6e6 : 5.2e6, msaa: 4, shadow: 2048, bloom: true, dof: true, dust: low ? 60 : 110};
}

export function disposeTree(root){
  root.traverse(o => {
    if (o.geometry) o.geometry.dispose();
    const ms = o.material ? (Array.isArray(o.material) ? o.material : [o.material]) : [];
    for (const m of ms){ for (const k in m){ const v = m[k]; if (v && v.isTexture) v.dispose(); } m.dispose(); }
  });
}
