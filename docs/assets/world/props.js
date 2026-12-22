// What stands on the desk at each stop: a laptop and a coaster with a dial, a three-key pad, a lamp, a monitor with three
// terminals, three medallions, a turntable of pets, a keyboard and a mug, a release card, a parcel. Soft forms in the page's palette.
import * as THREE from 'three';
import {TAU, clamp, lerp, damp, ease, drawn, roundRect, roundedPlane, FONT} from './kit.js';
import {STATIONS} from './desk.js';
import {Figure} from './pet.js';
import {arcMaterial} from './rings.js';

const lit = m => { m.castShadow = true; m.receiveShadow = true; return m; };
function rr(w, d, r){
  const s = new THREE.Shape(), x = -w / 2, y = -d / 2; r = Math.min(r, w / 2 - 1e-3, d / 2 - 1e-3);
  s.moveTo(x + r, y); s.lineTo(x + w - r, y); s.absarc(x + w - r, y + r, r, -Math.PI / 2, 0, false);
  s.lineTo(x + w, y + d - r); s.absarc(x + w - r, y + d - r, r, 0, Math.PI / 2, false);
  s.lineTo(x + r, y + d); s.absarc(x + r, y + d - r, r, Math.PI / 2, Math.PI, false);
  s.lineTo(x, y + r); s.absarc(x + r, y + r, r, Math.PI, Math.PI * 1.5, false); return s;
}
// a block lying on the desk: w along x, h up, d along z, every edge softened
export function slab(w, h, d, r = 0.08, b = 0.03){
  b = Math.min(b, h / 2 - 1e-3, r);
  const g = new THREE.ExtrudeGeometry(rr(w - 2 * b, d - 2 * b, Math.max(r - b, 0.005)), {depth: h - 2 * b, bevelEnabled: true, bevelSize: b, bevelThickness: b, bevelSegments: 3, curveSegments: 10});
  g.rotateX(-Math.PI / 2); g.translate(0, b, 0); return g;
}
// a block standing up: w by h facing +z, t thick, centred
export function panel(w, h, t, r = 0.1, b = 0.02){
  const g = new THREE.ExtrudeGeometry(rr(w - 2 * b, h - 2 * b, Math.max(r - b, 0.005)), {depth: t - 2 * b, bevelEnabled: true, bevelSize: b, bevelThickness: b, bevelSegments: 2, curveSegments: 10});
  g.translate(0, 0, -(t - 2 * b) / 2); return g;
}
let BLOB = null;
// the soft dark patch where something meets the desk
function blob(rx, rz, a = 0.42){
  if (!BLOB) BLOB = drawn(128, 128, (g, w) => { const gr = g.createRadialGradient(w / 2, w / 2, 0, w / 2, w / 2, w / 2);
    gr.addColorStop(0, 'rgba(0,0,0,1)'); gr.addColorStop(0.55, 'rgba(0,0,0,.42)'); gr.addColorStop(1, 'rgba(0,0,0,0)'); g.fillStyle = gr; g.fillRect(0, 0, w, w); }, {mip: false});
  const m = new THREE.Mesh(new THREE.PlaneGeometry(rx * 2, rz * 2), new THREE.MeshBasicMaterial({map: BLOB, transparent: true, depthWrite: false, opacity: a, color: 0x0d0a05, fog: false}));
  m.rotation.x = -Math.PI / 2; m.position.y = 0.012; m.renderOrder = 0; return m;
}
// one of the page's own inline marks (a provider's logo, the download arrow) as a texture
export function markTexture(id, color, size = 256){
  const tex = drawn(size, size, () => {}), sym = document.getElementById(id);
  if (!sym) return tex;
  const svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="' + (sym.getAttribute('viewBox') || '0 0 24 24') + '" width="' + size + '" height="' + size + '" fill="' + color + '" color="' + color + '">' + sym.innerHTML + '</svg>';
  const img = new Image(); img.onload = () => tex.userData.redraw(g => { const p = size * 0.14; g.drawImage(img, p, p, size - 2 * p, size - 2 * p); });
  img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg); return tex;
}
const decal = (tex, w, h, more) => new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial(Object.assign({map: tex, transparent: true, depthWrite: false}, more)));
const flat = (m, y) => { m.rotation.x = -Math.PI / 2; m.position.y = y; m.renderOrder = 0; return m; };
const PROVIDERS = [['claude', 'm-claude', '#D97757'], ['codex', 'm-openai', '#18160F'], ['gemini', 'm-gemini', '#3B7DF0']];
const TERM_W = 2.5, TERM_H = 1.62;

function drawTerm(g, w, h, d){
  g.clearRect(0, 0, w, h); roundRect(g, 1, 1, w - 2, h - 2, 22); g.fillStyle = d.front ? '#1B1A13' : '#15140F'; g.fill();
  g.lineWidth = 2; g.strokeStyle = d.wait ? 'rgba(255,197,61,.75)' : d.done ? 'rgba(59,224,166,.7)' : 'rgba(255,255,255,.16)'; g.stroke();
  for (let i = 0; i < 3; i++){ g.beginPath(); g.arc(28 + i * 20, 30, 6, 0, TAU); g.fillStyle = '#56544a'; g.fill(); }
  g.font = '600 20px ' + FONT.mono + ',' + FONT.body; g.textBaseline = 'middle'; g.textAlign = 'left'; g.fillStyle = '#F3EFE6'; g.fillText(d.name || '', 98, 31);
  if (d.state){ g.font = '600 16px ' + FONT.body; const tw = g.measureText(d.state).width + 22; roundRect(g, w - tw - 18, 16, tw, 30, 15);
    g.fillStyle = d.wait ? '#FFC53D' : '#3BE0A6'; g.fill(); g.fillStyle = '#16150F'; g.fillText(d.state, w - tw - 7, 32); }
  g.fillStyle = 'rgba(255,255,255,.1)'; g.fillRect(1, 58, w - 2, 1.5);
  let y = 92; g.font = '500 19px ' + FONT.mono + ',' + FONT.body;
  for (const [cls, text] of d.lines || []){ g.fillStyle = cls === 'p' ? '#50C878' : cls === 'q' ? '#FFC53D' : '#A39D8F'; g.fillText(text, 26, y, w - 52); y += 31; }
}
// the laptop's screen: a terminal with one prompt and the shape of some output; no words to translate
function drawLaptop(g, w, h){
  g.fillStyle = '#12110D'; g.fillRect(0, 0, w, h); g.fillStyle = 'rgba(255,255,255,.07)'; g.fillRect(0, 0, w, 36);
  for (let i = 0; i < 3; i++){ g.beginPath(); g.arc(24 + i * 19, 18, 5.5, 0, TAU); g.fillStyle = '#4b493f'; g.fill(); }
  g.font = '600 28px ' + FONT.mono; g.textBaseline = 'middle'; g.textAlign = 'left'; g.fillStyle = '#50C878'; g.fillText('\u276F', 34, 86); g.fillStyle = '#F3EFE6'; g.fillText('claude', 68, 86);
  const bars = [[68, 0.5, '#6b675b'], [68, 0.34, '#6b675b'], [100, 0.42, '#4f4c43'], [100, 0.27, '#4f4c43'], [68, 0.2, '#3BE0A6'], [68, 0.4, '#FFC53D']];
  bars.forEach(([x, k, col], i) => { roundRect(g, x, 124 + i * 40, w * k, 15, 7.5); g.fillStyle = col; g.fill(); });
  // the last line is a question: the session is waiting for its person, which is what the pet is there to say
  const qy = 124 + (bars.length - 1) * 40 + 8; g.fillStyle = '#FFC53D'; g.fillText('?', 36, qy); g.fillStyle = '#F3EFE6'; g.fillRect(68 + w * 0.4 + 14, qy - 14, 15, 26);
}
// a dial, printed white so it can be tinted. ccw: the scale starts at the right and runs anticlockwise seen from above, as the gauge rings fill
function dialTexture(ccw){
  return drawn(1024, 1024, (g, w) => { const c = w / 2, A = v => (ccw ? -v * TAU : v * TAU - Math.PI / 2); g.translate(c, c); g.strokeStyle = '#fff'; g.fillStyle = '#fff';
    for (let i = 0; i < 100; i++){ const a = A(i / 100), long = i % 10 === 0, r0 = long ? 404 : 424, r1 = 446;
      g.lineWidth = long ? 4 : 2; g.beginPath(); g.moveTo(Math.cos(a) * r0, Math.sin(a) * r0); g.lineTo(Math.cos(a) * r1, Math.sin(a) * r1); g.stroke(); }
    g.font = '600 30px ' + FONT.mono; g.textAlign = 'center'; g.textBaseline = 'middle';
    for (let i = 0; i < 4; i++){ if (ccw && i === 2) continue;   // 50 is one of the marked limits there
      const a = A(i / 4); g.fillText(String(i * 25), Math.cos(a) * 366, Math.sin(a) * 366); }
    g.lineWidth = 2; g.beginPath(); g.arc(0, 0, 470, 0, TAU); g.stroke(); g.globalAlpha = 0.5; g.beginPath(); g.arc(0, 0, 250, 0, TAU); g.stroke(); });
}
// where a gauge changes colour, as in the app: amber from 50%, red from 85%
function limitsTexture(){
  return drawn(1024, 1024, (g, w) => { g.translate(w / 2, w / 2); g.lineCap = 'round'; g.font = '700 28px ' + FONT.mono; g.textAlign = 'center'; g.textBaseline = 'middle';
    for (const [v, col] of [[0.5, '#FFC53D'], [0.85, '#FF6B5E']]){ const a = -v * TAU; g.strokeStyle = col; g.fillStyle = col; g.lineWidth = 9;
      g.beginPath(); g.moveTo(Math.cos(a) * 394, Math.sin(a) * 394); g.lineTo(Math.cos(a) * 456, Math.sin(a) * 456); g.stroke(); g.fillText(String(Math.round(v * 100)), Math.cos(a) * 490, Math.sin(a) * 490); } });
}

export class Props {
  constructor({base, tweens, pooled, reduced}){
    this.group = new THREE.Group(); this.group.name = 'props'; this.tweens = tweens; this.reduced = reduced; this.base = base;
    this.pickable = []; this.figures = []; this.t = 0; this.sets = [];
    const at = (key, dx = 0, dz = 0) => { const g = new THREE.Group(); g.position.set(STATIONS[key][0] + dx, 0, STATIONS[key][1] + dz); this.group.add(g); this.sets.push({key, g}); return g; };
    const P = m => (pooled ? pooled(m) : m);   // at night these dim with distance from the pet, as the desk does
    const clay = (hex, rough = 0.72, more) => P(new THREE.MeshStandardMaterial(Object.assign({color: hex, roughness: rough, metalness: 0}, more)));
    const glaze = (hex, more) => P(new THREE.MeshPhysicalMaterial(Object.assign({color: hex, roughness: 0.2, metalness: 0, clearcoat: 1, clearcoatRoughness: 0.14}, more)));
    const white = glaze(0xFFFFFF), ink = clay(0x1E1E20, 0.5), cream = clay(0xFAF6EC), sand = clay(0xDDD4C2), coral = clay(0xE2573F, 0.55), kraft = clay(0xC8A478, 0.86);
    const alu = P(new THREE.MeshStandardMaterial({color: 0xD6D0C4, roughness: 0.3, metalness: 0.82}));
    // the lamp is the one dark thing that has to read against the night: a shade lighter and glossier than the other ink, so its edges catch what light there is
    const lampInk = clay(0x2E2D2B, 0.36), rim = P(new THREE.MeshStandardMaterial({color: 0xB8B1A3, roughness: 0.34, metalness: 0.82}));
    this.mats = {white, ink, cream, sand, coral, kraft, alu};

    // 00 hero and 09 download: a ceramic coaster whose top is a dial
    const dialTex = dialTexture(false);
    const coaster = key => { const g = at(key);
      const pts = [[0, 0], [1.24, 0], [1.3, 0.03], [1.3, 0.075], [1.26, 0.11], [0, 0.11]].map(p => new THREE.Vector2(p[0], p[1]));
      g.add(lit(new THREE.Mesh(new THREE.LatheGeometry(pts, 96), white)), blob(1.7, 1.7, 0.5));
      const top = flat(decal(dialTex, 2.5, 2.5, {opacity: 0.5, color: 0x18160F}), 0.113); g.add(top); return {g, top}; };
    this.coasters = [coaster('hero'), coaster('download')];
    this.stand = 0.11;   // the pet stands this high at those two stops

    // 00 hero: the computer the pet lives on, a terminal open on it
    { const g = at('hero', 2.75, -2.7); g.rotation.y = -0.44;
      g.add(lit(new THREE.Mesh(slab(3.3, 0.11, 2.2, 0.16, 0.03), alu)), blob(2.2, 1.6, 0.46));
      g.add(flat(new THREE.Mesh(roundedPlane(2.9, 1.1, 0.06), clay(0x1E1E20, 0.6)), 0.113).translateZ(0)); g.children[g.children.length - 1].position.z = -0.32;
      g.add(flat(new THREE.Mesh(roundedPlane(1.1, 0.62, 0.05), clay(0xC4BEB1, 0.4, {metalness: 0.5})), 0.113)); g.children[g.children.length - 1].position.z = 0.66;
      const lid = new THREE.Group(); lid.position.set(0, 0.11, -1.06); lid.rotation.x = -0.2; g.add(lid);
      lid.add(lit(new THREE.Mesh(panel(3.3, 2.16, 0.07, 0.14, 0.02), alu)).translateY(1.08));
      this.lapScreen = new THREE.Mesh(roundedPlane(3.06, 1.92, 0.07), new THREE.MeshBasicMaterial({map: drawn(640, 400, drawLaptop, {aniso: 8})})); this.lapScreen.position.set(0, 1.08, 0.037); lid.add(this.lapScreen); }

    // 01 providers: a three-key pad; each key is one AI and can be pressed
    { const g = at('providers', 2.0, -0.9); g.rotation.y = 0.18; g.scale.setScalar(0.9);
      g.add(lit(new THREE.Mesh(slab(2.5, 0.2, 1.02, 0.16, 0.04), ink)), blob(1.7, 0.95, 0.44));
      this.keys = PROVIDERS.map(([key, id, color], i) => {
        const k = new THREE.Group(); k.position.set((i - 1) * 0.76, 0.2, 0); g.add(k);
        const cap = lit(new THREE.Mesh(slab(0.66, 0.24, 0.72, 0.13, 0.05), P(cream.clone()))); k.add(cap);
        const face = flat(decal(markTexture(id, color), 0.46, 0.46), 0.243); k.add(face);
        const led = flat(new THREE.Mesh(new THREE.PlaneGeometry(0.4, 0.035), new THREE.MeshBasicMaterial({color: 0x3BE0A6})), 0.206); led.position.set(k.position.x, 0.206, 0.43); g.add(led);
        cap.userData.pick = {kind: 'provider', key}; this.pickable.push(cap);
        return {key, k, cap, led, on: true, down: 0};
      }); }

    // 02 usage: the gauges lie flat here, on a printed dial that marks where their colour changes
    { const g = at('usage');
      this.usageDial = flat(decal(dialTexture(true), 3.9, 3.9, {opacity: 0.5, color: 0xE9E3D3, fog: false}), 0.006);
      this.usageLimits = flat(decal(limitsTexture(), 3.9, 3.9, {fog: false}), 0.007); g.add(this.usageDial, this.usageLimits); }

    // 03 reset: a desk lamp, and the countdown standing in the dark behind the pet
    { const g = at('reset', -2.65, -1.25);
      g.add(lit(new THREE.Mesh(new THREE.CylinderGeometry(0.46, 0.5, 0.09, 48), lampInk)).translateY(0.045), blob(0.85, 0.85, 0.4));
      const stem = lit(new THREE.Mesh(new THREE.CylinderGeometry(0.035, 0.035, 2.85, 16), lampInk)); stem.position.set(0.21, 1.42, 0); stem.rotation.z = -0.15; g.add(stem);
      const arm = lit(new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.03, 1.6, 16), lampInk)); arm.position.set(1.13, 2.98, 0.28); arm.rotation.z = Math.PI / 2 - 0.2; arm.rotation.y = -0.34; g.add(arm);
      const head = new THREE.Group(); head.position.set(1.85, 3.1, 0.56); head.rotation.set(-0.22, 0, 0.26); g.add(head);   // the shade looks at the pet
      const shade = lit(new THREE.Mesh(new THREE.LatheGeometry([[0.1, 0.36], [0.16, 0.34], [0.44, 0.02], [0.46, 0]].map(p => new THREE.Vector2(p[0], p[1])), 48), P(new THREE.MeshStandardMaterial({color: 0x2E2D2B, roughness: 0.36, side: THREE.DoubleSide}))));
      this.bulb = new THREE.Mesh(new THREE.CircleGeometry(0.4, 40), new THREE.MeshBasicMaterial({color: 0xFFE2B0})); this.bulb.rotation.x = Math.PI / 2; this.bulb.position.y = 0.03;
      const cg = new THREE.ConeGeometry(1.5, 3.1, 48, 1, true); cg.translate(0, -1.55, 0);
      this.cone = new THREE.Mesh(cg, new THREE.ShaderMaterial({uniforms: {uA: {value: 0}, uColor: {value: new THREE.Color(0xFFD9A0)}}, transparent: true, depthWrite: false, side: THREE.DoubleSide, blending: THREE.AdditiveBlending,
        vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
        fragmentShader: 'uniform float uA; uniform vec3 uColor; varying vec2 vUv; void main(){ gl_FragColor = vec4(uColor * uA * pow(max(vUv.y, 0.0), 1.7), 1.0); }'}));
      this.cone.renderOrder = 3; this.cone.visible = false; head.add(shade, this.bulb, this.cone);
      const back = at('reset', 0, -2.7);
      this.cdTex = drawn(768, 320, () => {}, {mip: false}); this.cd = decal(this.cdTex, 5.4, 2.25, {color: 0xffffff, opacity: 0, fog: false}); this.cd.position.y = 1.85; this.cd.renderOrder = 0; back.add(this.cd);
      this.cdText = ''; this.cdZero = false;
      this.wave = flat(new THREE.Mesh(new THREE.RingGeometry(0.96, 1, 96), new THREE.MeshBasicMaterial({color: 0x3BE0A6, transparent: true, opacity: 0, depthWrite: false})), 0.02);
      this.wave.visible = false; this.group.add(this.wave); }

    // 04 alerts: a monitor; three terminal windows hang a little in front of its glass
    { const g = at('alerts', 1.35, -2.4); g.rotation.y = -0.2; this.monitor = g;
      g.add(lit(new THREE.Mesh(new THREE.CylinderGeometry(0.95, 1.0, 0.07, 64), alu)).translateY(0.035), blob(1.6, 1.3, 0.44));
      g.add(lit(new THREE.Mesh(slab(0.3, 1.7, 0.16, 0.06, 0.02), alu)));
      const body = new THREE.Group(); body.position.y = 3.0; body.rotation.x = -0.06; g.add(body);
      body.add(lit(new THREE.Mesh(panel(5.6, 3.4, 0.2, 0.2, 0.03), cream)));
      const glass = new THREE.Mesh(roundedPlane(5.3, 3.1, 0.1), new THREE.MeshBasicMaterial({color: 0x100F0B})); glass.position.z = 0.103; body.add(glass);
      this.screen = glass;
      const spots = [[-1.28, 0.62, 0.1, 0.08], [1.22, 0.5, 0.18, -0.08], [0.08, -0.64, 0.27, 0]];
      this.terms = spots.map(([x, y, z, turn], i) => { const tex = drawn(512, 332, () => {}, {aniso: 8});
        const m = new THREE.Mesh(roundedPlane(TERM_W, TERM_H, 0.11), new THREE.MeshBasicMaterial({map: tex, transparent: true, color: 0xffffff}));
        m.position.set(x, y, 0.105 + z); m.rotation.y = turn; body.add(m); m.userData.pick = {kind: 'term', i}; this.pickable.push(m);
        return {m, tex, home: new THREE.Vector3(x, y, 0.105 + z), front: 0, data: {name: '', lines: []}}; }); }

    // 05 connect: three medallions on stands, each with a ring that fills while it installs
    { const g = at('connect', 1.75, -0.35); g.rotation.y = -0.26;
      this.coins = PROVIDERS.map(([key, id, color], i) => {
        const s = new THREE.Group(); s.position.set((i - 1) * 0.86, 0, (i - 1) * -0.2); g.add(s);
        s.add(lit(new THREE.Mesh(new THREE.CylinderGeometry(0.27, 0.33, 0.6 + i * 0.16, 40), sand)).translateY((0.6 + i * 0.16) / 2), blob(0.58, 0.58, 0.4));
        const c = new THREE.Group(); c.position.y = 0.6 + i * 0.16 + 0.46; s.add(c);
        const disc = lit(new THREE.Mesh(new THREE.CylinderGeometry(0.4, 0.4, 0.09, 56), white)); disc.rotation.x = Math.PI / 2; c.add(disc);
        const mark = markTexture(id, color), face = decal(mark, 0.5, 0.5), back = decal(mark, 0.5, 0.5);   // both faces carry the mark: it turns while it installs
        face.position.z = 0.048; back.position.z = -0.048; back.rotation.y = Math.PI; c.add(face, back);
        const ring = new THREE.Mesh(new THREE.TorusGeometry(0.47, 0.024, 10, 96), arcMaterial(0x3BE0A6)); ring.rotation.z = Math.PI / 2; c.add(ring);
        c.add(new THREE.Mesh(new THREE.TorusGeometry(0.47, 0.016, 8, 96), rim));   // the rim is what parts a white face from the cream behind it
        return {key, c, ring, state: 0, pct: 0, shown: 0};
      }); }

    // 06 pets: a turntable with all five; the chosen one comes to the front, where the page's own pet takes its place
    { this.turnY = 0.12; this.turnR = 1.48; this.petKeys = ['cat', 'dog', 'fox', 'scorpion', 'elephant']; this.turnA = 0; this.turnTo = 0; this.chosen = 'cat';
      const g = at('pets', 0, -this.turnR); this.turn = new THREE.Group(); g.add(this.turn);
      const pts = [[0, 0], [2.1, 0], [2.15, 0.03], [2.15, 0.08], [2.11, 0.12], [0, 0.12]].map(p => new THREE.Vector2(p[0], p[1]));
      this.turn.add(lit(new THREE.Mesh(new THREE.LatheGeometry(pts, 120), white))); g.add(blob(2.8, 2.8, 0.5));
      const R = this.turnR / 2.1 * 512;
      const plateTex = drawn(1024, 1024, (gx, w) => { gx.translate(w / 2, w / 2); gx.strokeStyle = '#fff'; gx.lineWidth = 2;
        for (const r of [R - 118, R + 118, 500]){ gx.beginPath(); gx.arc(0, 0, r, 0, TAU); gx.stroke(); }
        for (let i = 0; i < 5; i++){ const a = i / 5 * TAU + Math.PI / 2; gx.beginPath(); gx.arc(Math.cos(a) * R, Math.sin(a) * R, 104, 0, TAU); gx.stroke(); } });
      this.turn.add(flat(decal(plateTex, 4.2, 4.2, {opacity: 0.3, color: 0x18160F}), 0.123));
      this.spot = flat(new THREE.Mesh(new THREE.RingGeometry(0.5, 0.55, 72), new THREE.MeshBasicMaterial({color: 0x17B383, transparent: true, depthWrite: false})), 0.127); this.spot.position.z = this.turnR; g.add(this.spot);
      this.figures = this.petKeys.map((key, i) => { const f = new Figure(base, key); const a = i / 5 * TAU;   // drawn when loadFigures is called
        f.root.position.set(Math.sin(a) * this.turnR, this.turnY, Math.cos(a) * this.turnR); this.turn.add(f.root);
        f.mesh.userData.pick = {kind: 'pet', key}; this.pickable.push(f.mesh); return f; }); }

    // 07 walk: a keyboard and a mug; the pet strolls along the front of them
    { const g = at('walk', 0.25, -2.0), kb = new THREE.Group(); kb.scale.setScalar(0.8); kb.rotation.y = 0.07; g.add(kb, blob(2.5, 1.25, 0.44));
      kb.add(lit(new THREE.Mesh(slab(5.0, 0.22, 1.9, 0.16, 0.04), ink)));
      const cap = slab(0.27, 0.13, 0.27, 0.05, 0.03), rows = [14, 14, 13, 12, 9], n = rows.reduce((a, b) => a + b, 0);
      const keys = new THREE.InstancedMesh(cap, P(new THREE.MeshStandardMaterial({color: 0xffffff, roughness: 0.6})), n); keys.castShadow = true; keys.receiveShadow = true;
      const m4 = new THREE.Matrix4(), col = new THREE.Color(); let k = 0;
      rows.forEach((count, r) => { const span = 4.5, pitch = span / 14, x0 = -(count - 1) * pitch / 2;
        for (let c = 0; c < count; c++){ const wide = r === 4 && c === 4 ? 4.2 : 1;
          m4.makeScale(wide, 1, 1).setPosition(x0 + c * pitch + (r === 4 && c > 4 ? pitch * 1.6 : r === 4 && c === 4 ? pitch * 0.8 : 0) - (r === 4 ? pitch * 0.8 : 0), 0.22, -0.66 + r * 0.33); keys.setMatrixAt(k, m4);
          col.setHex(r === 2 && c === count - 1 ? 0x17B383 : (r === 0 && c === 0) ? 0xE2573F : (c + r * 3) % 11 === 0 ? 0xD8CFBD : 0xF3EEE2); keys.setColorAt(k, col); k++; } });
      keys.instanceMatrix.needsUpdate = true; if (keys.instanceColor) keys.instanceColor.needsUpdate = true; kb.add(keys);
      const mug = at('walk', 1.5, -3.3); mug.rotation.y = -0.5;
      mug.add(lit(new THREE.Mesh(new THREE.LatheGeometry([[0, 0], [0.4, 0], [0.44, 0.04], [0.46, 0.92], [0.42, 0.96], [0.39, 0.92], [0.38, 0.1], [0, 0.08]].map(p => new THREE.Vector2(p[0], p[1])), 56), coral)), blob(0.8, 0.8, 0.46));
      const handle = lit(new THREE.Mesh(new THREE.TorusGeometry(0.24, 0.055, 12, 32, Math.PI), coral)); handle.position.set(0.44, 0.5, 0); handle.rotation.z = -Math.PI / 2; mug.add(handle);
      const coffee = new THREE.Mesh(new THREE.CircleGeometry(0.39, 40), clay(0x2B1D12, 0.3)); coffee.rotation.x = -Math.PI / 2; coffee.position.y = 0.84; mug.add(coffee); }

    // 08 releases: a few cards; the one standing carries the current version
    { const g = at('releases', 1.2, -0.5); this.relTex = drawn(512, 340, () => {}); this.version = '';
      for (let i = 0; i < 3; i++){ const c = lit(new THREE.Mesh(slab(1.7, 0.02, 1.12, 0.07, 0.008), cream)); c.position.set(-0.12 * i, 0.002 + i * 0.022, 0.1 * i); c.rotation.y = 0.16 - i * 0.2; g.add(c); }
      const up = new THREE.Group(); up.position.set(0.1, 0.07, -0.35); up.rotation.set(-0.28, -0.25, 0); g.add(up, blob(1.3, 0.95, 0.4));
      up.add(lit(new THREE.Mesh(panel(1.9, 1.26, 0.03, 0.08, 0.008), white)).translateY(0.63));
      const face = decal(this.relTex, 1.9, 1.26); face.position.set(0, 0.63, 0.017); up.add(face); }

    // 09 download: the parcel it arrives in
    { const g = at('download', 2.0, -1.5); g.rotation.y = -0.5; const BW = 1.6, BH = 1.0, BD = 1.2;
      g.add(lit(new THREE.Mesh(slab(BW, BH, BD, 0.05, 0.02), kraft)), blob(1.3, 1.08, 0.46));
      // the flaps meet along the top; the tape runs over that seam and a little way down both ends
      const paper = clay(0xEFE7D6, 0.42), crease = new THREE.MeshBasicMaterial({color: 0x7D6240, transparent: true, opacity: 0.55, depthWrite: false});
      g.add(flat(new THREE.Mesh(new THREE.PlaneGeometry(BW - 0.08, 0.014), crease), BH + 0.001), flat(new THREE.Mesh(new THREE.PlaneGeometry(BW - 0.02, 0.22), paper), BH + 0.002));
      for (const sx of [-1, 1]){ const end = new THREE.Mesh(new THREE.PlaneGeometry(0.22, 0.3), paper); end.rotation.y = sx * Math.PI / 2; end.position.set(sx * (BW / 2 + 0.002), BH - 0.15, 0); g.add(end);
        const edge = new THREE.Mesh(new THREE.PlaneGeometry(0.014, BH - 0.1), crease); edge.position.set(sx * (BW / 2 - 0.035), BH / 2, BD / 2 + 0.001); g.add(edge); }
      this.boxTex = drawn(512, 352, () => {}, {aniso: 8});
      const label = new THREE.Mesh(roundedPlane(1.02, 0.7, 0.045), clay(0xFFFFFF, 0.62, {map: this.boxTex})); label.position.set(-0.12, 0.47, BD / 2 + 0.003); g.add(label); }

    // a burst of tokens for the moment a limit resets
    { const n = 44; this.bits = new THREE.InstancedMesh(new THREE.PlaneGeometry(0.07, 0.07), new THREE.MeshBasicMaterial({color: 0xffffff, side: THREE.DoubleSide, transparent: true}), n);
      this.bits.frustumCulled = false; this.bits.visible = false; this.bits.renderOrder = 3; this.group.add(this.bits);
      this.bitState = Array.from({length: n}, () => ({p: new THREE.Vector3(), v: new THREE.Vector3(), r: Math.random() * TAU, w: (Math.random() - 0.5) * 14}));
      const cols = [0x3BE0A6, 0xFFC53D, 0xFF6B5E, 0xFBF8F1], c = new THREE.Color();
      for (let i = 0; i < n; i++){ c.setHex(cols[i % 4]).multiplyScalar(1.6); this.bits.setColorAt(i, c); } this.bits.instanceColor.needsUpdate = true; this.bitLife = 0; }
    this._c = new THREE.Color(); this._m = new THREE.Matrix4(); this._q = new THREE.Quaternion(); this._s = new THREE.Vector3(1, 1, 1); this._e = new THREE.Euler();
    this.setVersion(''); this.setCountdown('0:05', false);   // the page says which version is out as soon as it has the world
  }
  // ── what the page tells the props ──
  // The five drawings are asked for together and put on the graphics card one at a time, a few frames apart: five uploads in
  // one frame is a stutter on a phone.
  loadFigures(renderer){ const got = this.figures.map(f => f.fetch()); let p = Promise.resolve();
    this.figures.forEach((f, i) => { p = p.then(() => got[i]).then(t => f.show(t, renderer)).then(() => new Promise(r => setTimeout(r, 80))); }); return p; }
  setProviders(state){ for (const k of this.keys) if (k.key in state) k.on = !!state[k.key]; }
  pressKey(key){ const k = this.keys.find(x => x.key === key); if (!k || this.reduced) return; this.tweens.add(0.28, e => { k.down = Math.sin(e * Math.PI) * 0.09; }, ease.lin, () => { k.down = 0; }); }
  setCountdown(text, zero){ if (text === this.cdText && zero === this.cdZero) return; this.cdText = text; this.cdZero = zero;
    this.cdTex.userData.redraw((g, w, h) => { g.font = '700 250px ' + FONT.mono; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillStyle = '#fff'; g.fillText(text, w / 2, h / 2 + 14); }); }
  setTerms(list){ list.forEach((d, i) => { const t = this.terms[i]; if (!t) return; t.data = d; t.tex.userData.redraw((g, w, h) => drawTerm(g, w, h, d)); t.wantFront = d.front ? 1 : 0; }); }
  termWorld(i, out){ return this.terms[i].m.getWorldPosition(out); }
  termNormal(out){ return out.set(0, 0, 1).transformDirection(this.screen.matrixWorld); }
  setAI(state){ for (const c of this.coins) if (state[c.key]){ c.state = state[c.key].s; c.pct = state[c.key].pct; } }
  setVersion(tag){ if (tag === this.version) return; this.version = tag;
    // the parcel's label: what is inside, which version, a bar code
    this.boxTex.userData.redraw((g, w, h) => { g.fillStyle = '#FBF8F1'; g.fillRect(0, 0, w, h); g.fillStyle = '#0A8A5F'; roundRect(g, 30, 30, 92, 92, 20); g.fill();
      g.strokeStyle = '#FBF8F1'; g.lineWidth = 11; g.lineCap = 'round'; g.lineJoin = 'round'; g.beginPath(); g.moveTo(76, 52); g.lineTo(76, 96); g.moveTo(56, 78); g.lineTo(76, 98); g.lineTo(96, 78); g.stroke();
      g.fillStyle = '#18160F'; g.textBaseline = 'alphabetic'; g.textAlign = 'left'; g.font = '700 52px ' + FONT.display; g.fillText('Token Pet', 146, 82); g.font = '600 26px ' + FONT.mono; g.fillStyle = '#48443A'; g.fillText(tag, 148, 120);
      g.fillStyle = 'rgba(24,22,15,.16)'; g.fillRect(30, 152, w - 60, 2); g.fillStyle = '#48443A'; g.font = '500 22px ' + FONT.mono; g.fillText('macOS  /  Windows', 30, 196);
      g.fillStyle = '#18160F'; let x = 30; for (let i = 0; x < w - 34; i++){ const bw = [3, 6, 2, 9, 4, 2, 7, 3, 5, 2, 8][i % 11]; g.fillRect(x, 226, bw, 96); x += bw + [4, 3, 6, 3, 5, 7, 3, 4][i % 8]; } });
    this.relTex.userData.redraw((g, w, h) => { g.fillStyle = '#18160F'; g.textBaseline = 'alphabetic'; g.textAlign = 'left'; g.font = '600 22px ' + FONT.mono; g.fillText('RELEASE', 40, 70);
      g.font = '700 112px ' + FONT.display; g.fillText(tag, 36, 196, 440); g.fillStyle = '#12B07E'; g.beginPath(); g.arc(52, 262, 9, 0, TAU); g.fill();
      g.fillStyle = '#48443A'; g.font = '500 24px ' + FONT.mono; g.fillText('github.com/BrilliantTiger', 76, 270); }); }
  choose(key, snap){ const i = this.petKeys.indexOf(key); if (i < 0) return; this.chosen = key; let to = -i / 5 * TAU;
    while (to - this.turnA > Math.PI) to -= TAU; while (to - this.turnA < -Math.PI) to += TAU; this.turnTo = to; if (snap) this.turnA = to; }
  // true once the turntable has brought the chosen pet to the front
  settled(){ return Math.abs(this.turnTo - this.turnA) < 0.03; }
  pulse(center, color){ if (this.reduced) return; this.wave.position.set(center.x, 0.02, center.z); this.wave.material.color.setHex(color); this.wave.visible = true;
    this.tweens.add(1.1, e => { this.wave.scale.setScalar(0.4 + e * 4.2); this.wave.material.opacity = 0.85 * (1 - e); }, ease.out3, () => { this.wave.visible = false; }); }
  burst(center){ if (this.reduced) return; this.bitLife = 1.7; this.bits.visible = true;
    for (const b of this.bitState){ const a = Math.random() * TAU, sp = 0.6 + Math.random() * 1.5; b.p.set(center.x, 0.7 + Math.random() * 0.4, center.z); b.v.set(Math.cos(a) * sp, 2.6 + Math.random() * 2.6, Math.sin(a) * sp * 0.7); } }
  // w: how far each stop is in view (0..1); petKey: the pet the page's own pet is showing now
  update(dt, t, w, camera, light, night, lampOn, petKey){
    this.t = t;
    for (const s of this.sets){ const k = clamp(((w[s.key] || 0) - 0.82) / 0.16, 0, 1); s.g.visible = k > 0;   // what belongs to a stop grows out of its mat once the mat is down, and is gone before the mat is rolled up
      if (k > 0) s.g.scale.setScalar(this.reduced ? 1 : Math.max(0.001, ease.back(k))); }
    for (const k of this.keys){ k.k.position.y = 0.2 - k.down - (k.on ? 0 : 0.045); k.led.material.color.setHex(k.on ? 0x3BE0A6 : 0x4A483C).multiplyScalar(k.on ? 1.5 + night : 1); }
    this.bulb.material.color.setHex(0xFFE2B0).multiplyScalar(lerp(0.9, lerp(0.16, 2.6, lampOn), night));   // off at night it still glows a little: a lamp, not a shape
    const beam = night * lampOn * clamp(w.reset || 0, 0, 1); this.cone.visible = beam > 0.01; this.cone.material.uniforms.uA.value = beam * 0.16;
    // the countdown shows only at its stop, and only in the dark
    const cdA = clamp(w.reset || 0, 0, 1) * night; this.cd.visible = cdA > 0.01; this.cd.material.opacity = cdA * 0.9;
    this.cd.material.color.setHex(this.cdZero ? 0x3BE0A6 : 0xFF6B5E).multiplyScalar(1.05);
    for (const term of this.terms){ term.front = damp(term.front, term.wantFront || 0, 7, dt);
      term.m.position.copy(term.home); term.m.position.z += term.front * 0.42; term.m.scale.setScalar(1 + term.front * 0.1);
      const dim = this.terms.some(x => x.wantFront) && !term.wantFront ? 0.5 : 1; term.m.material.color.setScalar(damp(term.m.material.color.r, dim * (1 + term.front * 0.25 + night * 0.2), 8, dt)); }
    this.screen.material.color.setHex(0x100F0B).multiplyScalar(1 + night); this.lapScreen.material.color.setScalar(1 + night * 0.5);
    for (const c of this.coins){ const want = c.state === 4 ? 1 : c.state === 1 ? c.pct / 100 * 0.9 : c.state > 1 ? 0.95 : 0; c.shown = damp(c.shown, want, 8, dt);
      c.ring.material.uniforms.uFill.value = c.shown; c.ring.material.uniforms.uColor.value.setHex(c.state === 4 ? 0x3BE0A6 : 0xFFC53D); c.ring.material.uniforms.uGlow.value = 1.2 + night * 1.6;
      c.c.rotation.y = this.reduced ? 0 : Math.sin(t * 0.8 + c.c.position.y * 3) * 0.12 + (c.state > 0 && c.state < 4 ? t * 2.2 : 0); }
    this.turnA = this.reduced ? this.turnTo : damp(this.turnA, this.turnTo, 5, dt); this.turn.rotation.y = this.turnA;
    const near = (w.pets || 0) > 0.02, swapped = this.settled() && petKey === this.chosen;
    for (const f of this.figures){ f.root.visible = near && !(f.key === this.chosen && swapped); if (f.root.visible) f.update(camera, light); }
    this.spot.material.color.setHex(0x17B383).multiplyScalar(1.2 + night); this.spot.material.opacity = swapped ? 0.95 : 0.35;
    if (this.bitLife > 0){ this.bitLife -= dt; const m = this._m;
      this.bitState.forEach((b, i) => { b.v.y -= 6.4 * dt; b.p.addScaledVector(b.v, dt); if (b.p.y < 0.03){ b.p.y = 0.03; b.v.set(0, 0, 0); } b.r += b.w * dt;
        this._q.setFromEuler(this._e.set(b.r, b.r * 0.7, b.r * 1.3)); this._s.setScalar(clamp(this.bitLife / 0.5, 0, 1)); m.compose(b.p, this._q, this._s); this.bits.setMatrixAt(i, m); });
      this.bits.instanceMatrix.needsUpdate = true; if (this.bitLife <= 0) this.bits.visible = false; }
    for (const c of this.coasters) c.top.material.opacity = lerp(0.5, 0.3, night);
    this.usageDial.material.opacity = lerp(0.5, 0.34, night); this.usageLimits.material.color.setScalar(lerp(1, 0.8, night));
  }
  dispose(){ for (const f of this.figures) f.dispose(); }
}
