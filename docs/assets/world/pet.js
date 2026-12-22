// The pet. Its art is the app's own 2D frames, so the world gives it body instead of redrawing it: the card is a mesh that
// swells out from the pet's outline (the outline's blurred alpha is the height), takes the scene's light on that shape,
// always turns to face the camera, and throws a real shadow. A sharp 4x portrait stands in while the pet is at rest.
import * as THREE from 'three';
import {clamp, damp, ease} from './kit.js';

const CELL_W = 192, CELL_H = 208, COLS = 8;
export const PET_H = 1.3, PET_W = PET_H * CELL_W / CELL_H;       // world size of one sprite cell
const MS = {idle: 430, waiting: 340, failed: 260, waving: 200, jumping: 150, running: 90};   // the app's frame times
const ONCE = new Set(['waving', 'jumping']);
// pets with no large original: their portrait is a frame enlarged, so the moving frames stay
const SOFT = new Set(['cat']);
const FALLBACK = {rows: ['idle', 'waving', 'jumping', 'failed', 'waiting', 'running'], counts: {idle: 6, waving: 4, jumping: 5, failed: 8, waiting: 6, running: 8}};

const HEIGHT = `
  uniform sampler2D uMap, uHi; uniform vec4 uCell; uniform float uHiMix, uLod;
  float alphaAt(vec2 uv, float lodS, float lodH){
    vec2 c = clamp(uv, 0.06, 0.94);   // stay inside the cell: a blurred sample must not reach the next frame
    float a = textureLod(uMap, uCell.xy + c * uCell.zw, lodS + uLod).a;
    if (uHiMix > 0.001) a = mix(a, textureLod(uHi, c, lodH).a, uHiMix);
    return a;
  }
  float heightAt(vec2 uv){
    return smoothstep(0.12, 0.95, alphaAt(uv, 3.0, 5.0)) * 0.45 + smoothstep(0.22, 1.0, alphaAt(uv, 4.6, 6.6)) * 0.55;
  }`;
const VERT = HEIGHT + `
  uniform float uFlip, uDepth, uBreath; varying vec2 vUv;
  void main(){
    vec2 u = uv; if (uFlip < 0.0) u.x = 1.0 - u.x;
    vUv = u;
    float h = heightAt(u);
    vec3 p = position;
    float chest = smoothstep(0.12, 0.55, uv.y) * (1.0 - smoothstep(0.6, 0.98, uv.y));
    p.z += h * uDepth * (1.0 + uBreath * chest * 0.16);
    p.y += uBreath * chest * 0.010;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(p, 1.0);
  }`;
const FRAG = HEIGHT + `
  uniform vec3 uTint, uRimCol, uKeyDir, uRimDir, uGlowCol; uniform float uFlip, uShade, uRim, uGlow, uAlpha;
  varying vec2 vUv;
  void main(){
    vec2 c = clamp(vUv, 0.0, 1.0);
    vec4 base = texture2D(uMap, uCell.xy + c * uCell.zw);
    if (uHiMix > 0.001) base = mix(base, texture2D(uHi, c), uHiMix);
    if (base.a < 0.3) discard;   // the soft fringe would write depth and cut a halo into what is behind
    float e = 0.016;
    float hx = heightAt(vUv + vec2(e, 0.0)) - heightAt(vUv - vec2(e, 0.0));
    float hy = heightAt(vUv + vec2(0.0, e)) - heightAt(vUv - vec2(0.0, e));
    vec3 n = normalize(vec3(-hx * 2.4 * uFlip, -hy * 2.4, 1.0));
    float ndl = dot(n, normalize(uKeyDir));
    float shade = mix(1.0, 0.66 + 0.46 * smoothstep(-0.6, 0.8, ndl), uShade);
    float edge = pow(clamp(1.0 - n.z, 0.0, 1.0), 1.5);
    float rim = edge * smoothstep(-0.1, 0.7, dot(n, normalize(uRimDir)));
    vec3 col = base.rgb * uTint * shade + uRimCol * rim * uRim + uGlowCol * uGlow * edge * (1.0 - 0.6 * vUv.y);
    gl_FragColor = vec4(col, base.a * uAlpha);
  }`;

function loadTexture(url){
  // a drawing from this site is asked for as the page's own images are (no CORS mode), so the preloaded copy is the one used
  const loader = new THREE.TextureLoader(); try { if (new URL(url, location.href).origin === location.origin) loader.setCrossOrigin(undefined); } catch (e) {}
  return new Promise((ok, fail) => loader.load(url, t => {
    t.colorSpace = THREE.SRGBColorSpace; t.generateMipmaps = true; t.minFilter = THREE.LinearMipmapLinearFilter; t.magFilter = THREE.LinearFilter;
    t.anisotropy = 4;
    // decoded before it is handed on, off the main thread where the browser can: the frame that first shows it only uploads it
    const im = t.image, done = () => ok(t); if (im && typeof im.decode === 'function') im.decode().then(done, done); else done(); }, undefined, fail));
}
// where the pet stands inside its cell: read once from the first idle frame
function measure(img, whole){
  const c = document.createElement('canvas'); c.width = CELL_W; c.height = CELL_H;
  const g = c.getContext('2d', {willReadFrequently: true});
  if (whole) g.drawImage(img, 0, 0, img.width, img.height, 0, 0, CELL_W, CELL_H); else g.drawImage(img, 0, 0, CELL_W, CELL_H, 0, 0, CELL_W, CELL_H);
  const d = g.getImageData(0, 0, CELL_W, CELL_H).data; let x0 = CELL_W, x1 = 0, y0 = CELL_H, y1 = 0;
  for (let y = 0; y < CELL_H; y++) for (let x = 0; x < CELL_W; x++) if (d[(y * CELL_W + x) * 4 + 3] > 48){
    if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
  if (x1 <= x0) return {foot: 0.02, top: PET_H * 0.92, cx: 0, half: PET_W * 0.36};
  const foot = (CELL_H - 1 - y1) / CELL_H * PET_H;
  return {foot, top: (CELL_H - y0) / CELL_H * PET_H - foot, cx: ((x0 + x1 + 1) / 2 / CELL_W - 0.5) * PET_W, half: (x1 - x0 + 1) / 2 / CELL_W * PET_W};
}

let BLANK = null;
// the swelling card: its uniforms, material and mesh (the pet itself, and the other pets waiting on the turntable)
export function relief(segX = 56, segY = 60){
  if (!BLANK){ BLANK = new THREE.DataTexture(new Uint8Array([0, 0, 0, 0]), 1, 1); BLANK.needsUpdate = true; }
  const u = {
    uMap: {value: BLANK}, uHi: {value: BLANK}, uCell: {value: new THREE.Vector4(0, 0, 1, 1)}, uHiMix: {value: 0}, uLod: {value: 0}, uFlip: {value: 1},
    uDepth: {value: 0.2}, uBreath: {value: 0}, uTint: {value: new THREE.Color(1, 1, 1)}, uRimCol: {value: new THREE.Color(1, 1, 1)},
    uKeyDir: {value: new THREE.Vector3(-0.4, 0.6, 0.7)}, uRimDir: {value: new THREE.Vector3(0.7, 0.5, -0.2)}, uGlowCol: {value: new THREE.Color(0, 0, 0)},
    uShade: {value: 0.55}, uRim: {value: 0.5}, uGlow: {value: 0}, uAlpha: {value: 1},
  };
  const geo = new THREE.PlaneGeometry(PET_W, PET_H, segX, segY); geo.translate(0, PET_H / 2, 0);
  const mat = new THREE.ShaderMaterial({uniforms: u, vertexShader: VERT, fragmentShader: FRAG, transparent: true, depthWrite: true});
  const mesh = new THREE.Mesh(geo, mat); mesh.renderOrder = 1; mesh.frustumCulled = false;
  return {u, mat, mesh};
}
// A pet that only stands there: the sharp portrait as a swelling card with its own shadow. The turntable holds four.
export class Figure {
  constructor(base, key){
    this.key = key; this.root = new THREE.Group(); this.card = new THREE.Group(); this.card.rotation.order = 'YXZ'; this.root.add(this.card);
    const r = relief(40, 44); this.u = r.u; this.mesh = r.mesh; this.card.add(r.mesh); this.u.uLod.value = 2; this.box = {foot: 0.02, top: PET_H * 0.9};
    this.shadowMat = new THREE.MeshBasicMaterial({map: null, alphaTest: 0.5, colorWrite: false, depthWrite: false, side: THREE.DoubleSide});
    const sgeo = new THREE.PlaneGeometry(PET_W, PET_H); sgeo.translate(0, PET_H / 2, 0);
    this.caster = new THREE.Mesh(sgeo, this.shadowMat); this.caster.castShadow = true; this.caster.visible = false; this.root.add(this.caster);
    this.base = base; this.ready = null; this.mesh.visible = false;
  }
  // the drawing is fetched when the figure is about to be seen; given the renderer, it is on the graphics card before its first frame
  fetch(){ return this.ready || (this.ready = loadTexture(this.base + 'portraits/' + this.key + '.webp').catch(() => null)); }
  show(t, renderer){
    if (!t || this.tex) return; this.tex = t; this.u.uMap.value = t; this.shadowMat.map = t; this.shadowMat.needsUpdate = true;
    this.box = measure(t.image, true); this.mesh.position.y = -this.box.foot; this.caster.position.y = -this.box.foot; this.mesh.visible = true; this.caster.visible = true;
    try { if (renderer && renderer.initTexture) renderer.initTexture(t); } catch (e) {}
  }
  load(renderer){ return this.fetch().then(t => this.show(t, renderer)); }
  update(camera, light){
    this.root.getWorldPosition(_v); const dx = camera.position.x - _v.x, dz = camera.position.z - _v.z;
    this.root.getWorldQuaternion(_q2); _e.setFromQuaternion(_q2, 'YXZ');
    this.card.rotation.y = Math.atan2(dx, dz) - _e.y; this.card.rotation.x = -Math.atan2(camera.position.y - _v.y - 0.6, Math.hypot(dx, dz)) * 0.42;
    if (light){ this.caster.rotation.y = Math.atan2(light.x, light.z) - _e.y; _q.copy(this.card.getWorldQuaternion(_q2)).invert(); this.u.uKeyDir.value.copy(light).applyQuaternion(_q); }
  }
  dispose(){ if (this.tex) this.tex.dispose(); this.mesh.geometry.dispose(); this.mesh.material.dispose(); this.caster.geometry.dispose(); this.shadowMat.dispose(); }
}

export class Pet {
  constructor({base, meta, tweens, reduced}){
    this.base = base; this.meta = meta || FALLBACK; this.tweens = tweens; this.reduced = reduced;
    this.root = new THREE.Group(); this.root.name = 'pet';
    this.card = new THREE.Group(); this.card.rotation.order = 'YXZ'; this.root.add(this.card);
    const r = relief(); this.u = r.u; this.mat = r.mat; this.mesh = r.mesh; this.card.add(this.mesh);
    // the shadow comes from a second, unseen card that faces the light, so the shadow keeps its shape as the camera moves
    this.shadowMat = new THREE.MeshBasicMaterial({map: null, alphaTest: 0.5, colorWrite: false, depthWrite: false, side: THREE.DoubleSide});
    const sgeo = new THREE.PlaneGeometry(PET_W, PET_H); sgeo.translate(0, PET_H / 2, 0);
    this.caster = new THREE.Mesh(sgeo, this.shadowMat); this.caster.castShadow = true; this.caster.frustumCulled = false; this.caster.visible = false; this.root.add(this.caster);
    this.key = null; this.state = 'idle'; this.rest = 'idle'; this.frame = 0; this.acc = 0; this.flip = 1;
    this.box = {foot: 0.02, top: PET_H * 0.9, cx: 0, half: PET_W * 0.36};
    this.hop = 0; this.squash = 0; this.still = 0; this.hiReady = false; this.allowHi = true; this.breath = 0; this.lean = new THREE.Vector2();
    this.textures = {}; this.portraits = {}; this.t = Math.random() * 10;
  }
  rowOf(state){ const i = this.meta.rows.indexOf(state); return i < 0 ? 0 : i; }
  count(state){ const c = (this.meta.pets && this.meta.pets[this.key]) || this.meta.counts || {}; return c[state] || 1; }
  has(state){ return this.meta.rows.includes(state); }
  async setPet(key){
    if (key === this.key) return;
    const sheet = this.textures[key] || (this.textures[key] = await loadTexture(this.base + key + '.webp'));
    this.key = key; this.box = sheet.userData.box || (sheet.userData.box = measure(sheet.image));
    this.u.uMap.value = sheet; this.sheet = sheet; this.shadowMat.map = sheet; this.shadowMat.needsUpdate = true; this.caster.visible = this.card.visible;
    this.mesh.position.y = -this.box.foot; this.caster.position.y = -this.box.foot;
    this.hiReady = false; this.u.uHiMix.value = 0; this.frame = 0; this.acc = 0; this.paint();
    const want = key;
    (this.portraits[key] ? Promise.resolve(this.portraits[key]) : loadTexture(this.base + 'portraits/' + key + '.webp')).then(t => {
      this.portraits[want] = t; if (this.key !== want) return; this.u.uHi.value = t; this.hiReady = true; }).catch(() => {});
  }
  play(name){ if (!this.has(name)) name = 'idle'; if (this.state === name && !ONCE.has(name)) return; this.state = name; this.frame = 0; this.acc = 0; this.still = 0; this.paint(); }
  setRest(name){ if (!this.has(name)) name = 'idle'; this.rest = name; if (!ONCE.has(this.state) && this.state !== 'running') this.play(name); }
  run(dir){ this.flip = dir < 0 ? -1 : 1; if (this.state !== 'running'){ this.state = 'running'; this.frame = 0; this.acc = 0; this.paint(); } this.still = 0; }
  halt(){ if (this.state === 'running'){ this.flip = 1; this.state = this.rest; this.frame = 0; this.acc = 0; this.paint(); } }
  jump(height = 0.62){
    this.play('jumping'); if (this.reduced) return;
    this.tweens.add(0.16, k => { this.squash = 0.16 * Math.sin(k * Math.PI); }, ease.lin, () => {
      this.tweens.add(0.56, k => { this.hop = height * 4 * k * (1 - k); this.squash = -0.1 * Math.sin(k * Math.PI); }, ease.lin, () => {
        this.hop = 0; this.tweens.add(0.22, k => { this.squash = 0.13 * Math.sin(k * Math.PI) * (1 - k); }, ease.lin, () => { this.squash = 0; }); }); });
  }
  // seen or not (the turntable shows its own figure while it turns)
  show(v){ this.card.visible = v; this.caster.visible = v && !!this.sheet; }
  // straight to the portrait: the figure it takes over from on the turntable is one
  settleHi(){ if (this.hiReady && !SOFT.has(this.key) && this.state === 'idle'){ this.still = 1; this.u.uHiMix.value = 1; } }
  poke(){ if (this.reduced) return; this.tweens.add(0.5, k => { this.squash = 0.09 * Math.sin(k * Math.PI * 2) * (1 - k); }, ease.lin, () => { this.squash = 0; }); }
  paint(){
    const rows = this.meta.rows.length, r = this.rowOf(this.state), f = Math.min(this.frame, COLS - 1);
    this.u.uCell.value.set(f / COLS, 1 - (r + 1) / rows, 1 / COLS, 1 / rows); this.u.uFlip.value = this.flip;
    const m = this.sheet; if (m){ m.repeat.set(1 / COLS, 1 / rows); m.offset.set(f / COLS, 1 - (r + 1) / rows); }
  }
  // head top, centre and half size in world units above the feet: what the page's bubble and hit area follow
  anchor(out, which){
    const b = this.box; out.copy(this.root.position);
    if (which === 'head') out.y += this.hop + b.top + 0.04; else if (which === 'mid') out.y += this.hop + b.top * 0.5;
    return out;
  }
  update(dt, camera, light){
    this.t += dt;
    const n = this.count(this.state), ms = (MS[this.state] || 400) / 1000; let moved = false; this.acc += dt;
    while (this.acc >= ms){ this.acc -= ms; moved = true;
      if (this.frame < n - 1) this.frame++; else if (ONCE.has(this.state)){ this.state = this.rest; this.frame = 0; } else this.frame = 0; }
    if (moved) this.paint();
    this.still = this.state === 'idle' ? this.still + dt : 0;
    const wantHi = this.hiReady && this.allowHi && !SOFT.has(this.key) && this.still > 0.8;
    // the portrait fades in over a pet at rest; any other pose takes over at once, or the two would show through each other
    this.u.uHiMix.value = wantHi ? damp(this.u.uHiMix.value, 1, 9, dt) : this.state === 'idle' ? damp(this.u.uHiMix.value, 0, 26, dt) : 0;
    const cast = this.u.uHiMix.value > 0.5 ? this.u.uHi.value : this.sheet; if (cast && this.shadowMat.map !== cast) this.shadowMat.map = cast;
    this.breath = this.reduced ? 0 : Math.sin(this.t * 1.7) * this.u.uHiMix.value; this.u.uBreath.value = this.breath;
    // face the camera; lean back a little when it looks down, and toward the cursor
    const p = this.root.position, dx = camera.position.x - p.x, dz = camera.position.z - p.z, dy = camera.position.y - (p.y + 0.6);
    const yaw = Math.atan2(dx, dz), pitch = Math.atan2(dy, Math.hypot(dx, dz));
    this.card.rotation.y = yaw + this.lean.x * 0.16; this.card.rotation.x = -pitch * 0.42 - this.lean.y * 0.07;
    const sway = this.reduced ? 0 : Math.sin(this.t * 0.9) * 0.008 * this.u.uHiMix.value;
    this.card.rotation.z = sway;
    this.card.position.y = this.hop; this.card.scale.set(1 + this.squash, 1 - this.squash, 1);
    if (light){
      this.caster.rotation.y = Math.atan2(light.x, light.z); this.caster.position.y = this.hop - this.box.foot;
      _q.copy(this.card.getWorldQuaternion(_q2)).invert(); this.u.uKeyDir.value.copy(light).applyQuaternion(_q);
    }
  }
  dispose(){ for (const k in this.textures) this.textures[k].dispose(); for (const k in this.portraits) this.portraits[k].dispose(); this.mesh.geometry.dispose(); this.mat.dispose(); this.caster.geometry.dispose(); this.shadowMat.dispose(); }
}
const _q = new THREE.Quaternion(), _q2 = new THREE.Quaternion(), _v = new THREE.Vector3(), _e = new THREE.Euler();
