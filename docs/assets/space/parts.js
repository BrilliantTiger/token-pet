// What stands in the studio: a plinth, the pet on it, three gauge rings that turn around the pet, a polished floor that mirrors
// them and carries the page's dial, and a beam of light from above. Everything is made here in code — nothing is downloaded
// except the pets' own drawings.
import * as THREE from 'three';

export const INK = {mint: new THREE.Color(0x3df2ae), amber: new THREE.Color(0xffc247), coral: new THREE.Color(0xff5d52), paper: new THREE.Color(0xf2f4ee), bg: new THREE.Color(0x050606)};
export const levelColor = v => (v >= 0.85 ? INK.coral : v >= 0.5 ? INK.amber : INK.mint);

// the studio's lights, as an environment the metal can mirror: softboxes around a dark room
export function makeEnv(renderer) {
  const pm = new THREE.PMREMGenerator(renderer), s = new THREE.Scene();
  const box = (w, h, color, k, pos) => { const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({color: new THREE.Color(color).multiplyScalar(k), side: THREE.DoubleSide}));
    m.position.set(pos[0], pos[1], pos[2]); m.lookAt(0, 1.2, 0); s.add(m); };
  box(10, 3.4, 0xffffff, 6.5, [0, 9, 2]); box(1.0, 9, 0xfff1e0, 15, [-9, 3, 3.5]); box(0.8, 9, 0xdaf6ff, 10, [9, 3.5, 1.5]);
  box(8, 0.9, 0x62ffc8, 5, [0, 2.6, -10]); box(12, 0.5, 0xffffff, 2.0, [0, -4, 6]);
  const tex = pm.fromScene(s, 0.03).texture; pm.dispose(); s.traverse(o => { if (o.isMesh) { o.geometry.dispose(); o.material.dispose(); } });
  return tex;
}

function bandPoints(R, a, b, c, n) {
  const pts = [], arc = (cx, cy, a0, a1) => { for (let i = 0; i <= n; i++) { const t = a0 + (a1 - a0) * i / n; pts.push(new THREE.Vector2(cx + Math.cos(t) * c, cy + Math.sin(t) * c)); } };
  arc(R + a - c, -b + c, -Math.PI / 2, 0); arc(R + a - c, b - c, 0, Math.PI / 2); arc(R - a + c, b - c, Math.PI / 2, Math.PI); arc(R - a + c, -b + c, Math.PI, Math.PI * 1.5);
  pts.push(pts[0].clone()); return pts;
}
function tickTexture() {
  const c = document.createElement('canvas'); c.width = 2048; c.height = 64; const g = c.getContext('2d');
  g.fillStyle = '#000'; g.fillRect(0, 0, c.width, c.height); g.fillStyle = '#fff';
  for (let i = 0; i < 200; i++) { const x = i / 200 * c.width, long = i % 10 === 0, mid = i % 5 === 0; g.globalAlpha = long ? 0.9 : mid ? 0.55 : 0.3; g.fillRect(Math.round(x), 0, long ? 3 : 2, long ? 26 : mid ? 18 : 11); }
  const t = new THREE.CanvasTexture(c); t.wrapS = THREE.RepeatWrapping; t.anisotropy = 8; return t;
}
const ARC_FS = `
uniform float uFill; uniform vec3 uCol; uniform float uGain; uniform float uTime; uniform float uDim; uniform float uFlash; varying vec2 vUv;
void main(){ float u = vUv.x; float on = 1.0 - smoothstep(uFill - 0.0015, uFill + 0.0015, u);
  float head = exp(-pow((u - uFill) * 110.0, 2.0)) * step(0.004, uFill);
  float flow = 0.88 + 0.12 * sin(u * 140.0 - uTime * 2.4);
  vec3 c = mix(vec3(0.05, 0.055, 0.055), uCol * uGain * flow, on) + uCol * head * uGain * 2.6 + uCol * uFlash * 6.0;
  gl_FragColor = vec4(c * uDim, 1.0); }`;
let sharedTicks = null;
// a ring: a dark band of metal with a tube of light let into its outer face; the lit part of the tube is the gauge's value
export function makeRing(R, opt = {}) {
  const a = opt.a || 0.02, b = opt.b || 0.04, seg = opt.seg || 220, g = new THREE.Group();
  const ticks = sharedTicks || (sharedTicks = tickTexture());
  const body = new THREE.Mesh(new THREE.LatheGeometry(bandPoints(R, a, b, 0.011, 4), seg),
    new THREE.MeshPhysicalMaterial({color: 0x1a1c1d, metalness: 0.96, roughness: 0.22, clearcoat: 0.7, clearcoatRoughness: 0.16, envMapIntensity: 1.4, emissive: 0xffffff, emissiveMap: ticks, emissiveIntensity: 0.14}));
  const tubeR = 0.011, tg = new THREE.TorusGeometry(R + a + tubeR * 0.5, tubeR, 10, seg); tg.rotateX(Math.PI / 2);
  const u = {uFill: {value: 0}, uCol: {value: INK.mint.clone()}, uGain: {value: 3.2}, uTime: {value: 0}, uDim: {value: 1}, uFlash: {value: 0}};
  const arc = new THREE.Mesh(tg, new THREE.ShaderMaterial({uniforms: u, vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }', fragmentShader: ARC_FS}));
  g.add(body, arc); g.userData = {R, u, body, arc};
  return g;
}

function dialTexture(size) {
  const c = document.createElement('canvas'); c.width = c.height = size; const g = c.getContext('2d'), m = size / 2;
  const bg = g.createRadialGradient(m, m, 0, m, m, m); bg.addColorStop(0, '#151818'); bg.addColorStop(0.6, '#0c0e0e'); bg.addColorStop(1, '#070808');
  g.fillStyle = bg; g.fillRect(0, 0, size, size);
  g.lineWidth = 1; for (let r = m * 0.1; r < m * 0.985; r += size / 220) { g.strokeStyle = 'rgba(255,255,255,' + (0.02 + 0.03 * Math.abs(Math.sin(r * 0.37))) + ')'; g.beginPath(); g.arc(m, m, r, 0, Math.PI * 2); g.stroke(); }
  g.save(); g.translate(m, m);
  for (let i = 0; i < 100; i++) { const long = i % 10 === 0, mid = i % 5 === 0; g.save(); g.rotate(i / 100 * Math.PI * 2);
    g.fillStyle = 'rgba(235,245,240,' + (long ? 0.85 : mid ? 0.5 : 0.28) + ')'; g.fillRect(-size / 512 * (long ? 1.4 : 0.8), -m * 0.96, size / 512 * (long ? 2.8 : 1.6), m * (long ? 0.075 : mid ? 0.05 : 0.032));
    g.restore(); }
  g.strokeStyle = 'rgba(235,245,240,0.26)'; g.lineWidth = size / 512; for (const r of [0.985, 0.8]) { g.beginPath(); g.arc(0, 0, m * r, 0, Math.PI * 2); g.stroke(); }
  g.restore();
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; return t;
}
// the plinth: a column of dark metal whose top is a small dial; the pet stands on it
export function makePlinth(R, H) {
  const g = new THREE.Group();
  const metal = new THREE.MeshPhysicalMaterial({color: 0x131516, metalness: 0.95, roughness: 0.3, clearcoat: 0.5, clearcoatRoughness: 0.25, envMapIntensity: 1.25});
  const top = new THREE.MeshPhysicalMaterial({map: dialTexture(1024), metalness: 0.7, roughness: 0.34, clearcoat: 0.4, clearcoatRoughness: 0.3, envMapIntensity: 0.9});
  const col = new THREE.Mesh(new THREE.CylinderGeometry(R, R, H, 96, 1), [metal, top, new THREE.MeshBasicMaterial({visible: false})]); col.position.y = H / 2;   // no underside: the camera in the floor's mirror looks up from below
  const pts = [[R * 1.55, 0], [R * 1.55, 0.035], [R * 1.5, 0.06], [R * 1.08, 0.075], [R * 1.02, 0.13], [R, 0.16]].map(p => new THREE.Vector2(p[0], p[1]));
  const foot = new THREE.Mesh(new THREE.LatheGeometry(pts, 96), metal);
  const lipM = new THREE.MeshBasicMaterial({color: INK.mint.clone().multiplyScalar(1.5)});
  const lip = new THREE.Mesh(new THREE.TorusGeometry(R * 1.003, 0.005, 8, 160), lipM); lip.rotation.x = Math.PI / 2; lip.position.y = H - 0.012;
  const groove = new THREE.Mesh(new THREE.TorusGeometry(R * 1.004, 0.004, 8, 160), new THREE.MeshBasicMaterial({color: 0x000000})); groove.rotation.x = Math.PI / 2; groove.position.y = H - 0.085;
  // the pet's own shade on the dial, so it stands on the plinth and not above it
  const sc = document.createElement('canvas'); sc.width = sc.height = 128; const sg = sc.getContext('2d'), gr = sg.createRadialGradient(64, 64, 4, 64, 64, 64);
  gr.addColorStop(0, 'rgba(0,0,0,0.85)'); gr.addColorStop(0.55, 'rgba(0,0,0,0.4)'); gr.addColorStop(1, 'rgba(0,0,0,0)'); sg.fillStyle = gr; sg.fillRect(0, 0, 128, 128);
  const shade = new THREE.Mesh(new THREE.PlaneGeometry(R * 1.7, R * 1.1), new THREE.MeshBasicMaterial({map: new THREE.CanvasTexture(sc), transparent: true, depthWrite: false}));
  shade.rotation.x = -Math.PI / 2; shade.position.y = H + 0.002; shade.renderOrder = 1;
  g.add(col, foot, lip, groove, shade); g.userData = {lipM, shade, top, H, R};
  return g;
}

// the floor mirrors what stands on it (a second, smaller picture taken from under the floor) and carries the dial of the page:
// circles, a mark for every chapter and an arc that says how far down the page the reader is
const FLOOR_FS = `
uniform sampler2D tRefl; uniform mat4 uTexMat; uniform vec3 uBg; uniform vec3 uTint; uniform vec3 uCam;
uniform float uProg; uniform float uMarks; uniform float uPool; uniform vec3 uShock; uniform float uGloss; varying vec3 vPos;
#define TAU 6.2831853
float ring(float r, float at, float w){ return 1.0 - smoothstep(w * 0.5, w * 0.5 + 0.014, abs(r - at)); }
void main(){ vec2 p = vPos.xz; float r = length(p); float a = atan(p.x, p.y); a = a < 0.0 ? a + TAU : a;
  vec3 V = normalize(uCam - vPos); float F = 0.05 + 0.95 * pow(1.0 - clamp(V.y, 0.0, 1.0), 4.0);
  vec4 q = uTexMat * vec4(vPos, 1.0); vec2 uv = q.xy / q.w;
  vec3 refl = texture2D(tRefl, uv, 0.6).rgb * 0.55 + texture2D(tRefl, uv, 2.6).rgb * 0.45;
  float far = exp(-r * 0.055);
  float pool = exp(-r * r / 9.0) * 0.05 * uPool + exp(-r * r / 70.0) * 0.012;
  float lines = 0.0; for (int i = 2; i <= 9; i++) lines += ring(r, float(i) * 1.5, 0.012);
  float seg = TAU / uMarks; float d = abs(mod(a + seg * 0.5, seg) - seg * 0.5) * r;
  float tk = (1.0 - smoothstep(0.014, 0.028, d)) * step(6.80, r) * step(r, 7.28);
  float fine = (1.0 - smoothstep(0.006, 0.016, abs(mod(a + TAU / 480.0, TAU / 240.0) - TAU / 480.0) * r)) * step(6.96, r) * step(r, 7.12) * 0.5;
  float track = ring(r, 7.04, 0.03);
  float lit = track * step(a, uProg * TAU);
  float sd = (r - uShock.x) / max(0.05, uShock.y); float shock = exp(-sd * sd) * uShock.z;
  vec3 print = uTint * (lines * 0.05 + tk * 0.26 + fine * 0.12 + track * 0.08 + lit * 2.4 + shock * 3.0);
  vec3 col = vec3(0.009, 0.0095, 0.0095) + uTint * pool + refl * F * uGloss + print;
  gl_FragColor = vec4(mix(uBg, col, far), 1.0); }`;
export function makeFloor() {
  const u = {tRefl: {value: null}, uTexMat: {value: new THREE.Matrix4()}, uBg: {value: INK.bg.clone()}, uTint: {value: new THREE.Color(0.7, 0.95, 0.85)}, uCam: {value: new THREE.Vector3()},
    uProg: {value: 0}, uMarks: {value: 12}, uPool: {value: 1}, uShock: {value: new THREE.Vector3(0, 0.3, 0)}, uGloss: {value: 0.85}};
  const geo = new THREE.CircleGeometry(90, 96); geo.rotateX(-Math.PI / 2);
  const m = new THREE.Mesh(geo, new THREE.ShaderMaterial({uniforms: u, vertexShader: 'varying vec3 vPos; void main(){ vPos = (modelMatrix * vec4(position, 1.0)).xyz; gl_Position = projectionMatrix * viewMatrix * vec4(vPos, 1.0); }', fragmentShader: FLOOR_FS}));
  m.userData.u = u; return m;
}
// the camera under the floor: where the real one would be seen from in a mirror lying on the ground
export function makeMirror(scale) {
  const rt = new THREE.WebGLRenderTarget(4, 4, {type: THREE.HalfFloatType, depthBuffer: true, generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter, magFilter: THREE.LinearFilter});
  const cam = new THREE.PerspectiveCamera(), mat = new THREE.Matrix4(), f = new THREE.Vector3(), up = new THREE.Vector3(), tg = new THREE.Vector3();
  return {rt, cam, mat,
    setSize(w, h) { rt.setSize(Math.max(2, Math.round(w * scale)), Math.max(2, Math.round(h * scale))); },
    update(c) {
      cam.position.set(c.position.x, -c.position.y, c.position.z);
      f.set(0, 0, -1).applyQuaternion(c.quaternion); tg.copy(c.position).add(f); tg.y = -tg.y;
      up.set(0, 1, 0).applyQuaternion(c.quaternion); up.y = -up.y; cam.up.copy(up); cam.lookAt(tg);
      cam.projectionMatrix.copy(c.projectionMatrix); cam.projectionMatrixInverse.copy(c.projectionMatrixInverse); cam.updateMatrixWorld(true);
      mat.set(0.5, 0, 0, 0.5, 0, 0.5, 0, 0.5, 0, 0, 0.5, 0.5, 0, 0, 0, 1).multiply(cam.projectionMatrix).multiply(cam.matrixWorldInverse);
    }};
}

// light from above, seen in the air: a cone that is brighter where the eye looks along more of it
export function makeBeam(y0, y1, r0, r1) {
  const geo = new THREE.CylinderGeometry(r1, r0, y1 - y0, 64, 1, true); geo.translate(0, (y0 + y1) / 2, 0);
  const u = {uTint: {value: new THREE.Color(0.8, 1.0, 0.92)}, uGain: {value: 0.05}, uY: {value: new THREE.Vector2(y0, y1)}};
  const m = new THREE.Mesh(geo, new THREE.ShaderMaterial({uniforms: u, transparent: true, depthWrite: false, side: THREE.DoubleSide, blending: THREE.AdditiveBlending,
    vertexShader: 'varying vec3 vN; varying vec3 vV; varying float vY; void main(){ vec4 w = modelMatrix * vec4(position, 1.0); vY = w.y; vN = normalize(mat3(modelMatrix) * normal); vV = normalize(cameraPosition - w.xyz); gl_Position = projectionMatrix * viewMatrix * w; }',
    fragmentShader: 'uniform vec3 uTint; uniform float uGain; uniform vec2 uY; varying vec3 vN; varying vec3 vV; varying float vY; void main(){ float f = abs(dot(normalize(vN), normalize(vV))); float h = smoothstep(uY.y, uY.x, vY); float a = pow(f, 2.2) * (0.25 + 0.75 * h) * uGain * smoothstep(uY.x, uY.x + 0.6, vY + 0.6); gl_FragColor = vec4(uTint * a, a); }'}));
  m.renderOrder = 6; m.userData.u = u; return m;
}

// the pet is its own drawing: a still at four times the size while it stands, a cell of the sprite sheet while it moves, on a card
// that turns to face the reader and is lit along its upper edge by what is around it
const PET_FS = `
uniform sampler2D uMap; uniform vec4 uCell; uniform vec3 uRim; uniform float uRimK; uniform float uGain; uniform vec2 uTexel; uniform float uFlip; uniform float uAlpha; varying vec2 vUv;
// the picture's last step bends bright values (see post.js); this is that curve backwards, so the drawing arrives as it was drawn
float inv(float c){ c = clamp(c, 0.0, 0.985); return (-0.59 * c + 0.03 - sqrt(max(0.0, -1.0127 * c * c + 1.3702 * c + 0.0009))) / (2.0 * (2.43 * c - 2.51)); }
void main(){ vec2 st = vec2(mix(vUv.x, 1.0 - vUv.x, uFlip), vUv.y); vec2 uv = (vec2(uCell.x, uCell.w - 1.0 - uCell.y) + st) / uCell.zw; vec4 t = texture2D(uMap, uv);
  if (t.a < 0.012) discard;
  vec3 c = pow(t.rgb / t.a, vec3(2.2)) * uGain; float m = max(c.r, max(c.g, c.b)); c *= inv(m) / max(m, 0.0001);
  float n = texture2D(uMap, uv + vec2(uTexel.x * 2.5, uTexel.y * 2.0)).a + texture2D(uMap, uv + vec2(-uTexel.x * 2.5, uTexel.y * 2.0)).a + texture2D(uMap, uv + vec2(0.0, uTexel.y * 3.5)).a;
  c += uRim * clamp(1.0 - n / 3.0, 0.0, 1.0) * uRimK;
  gl_FragColor = vec4(c * t.a * uAlpha, t.a * uAlpha); }`;
export function makePet(height) {
  const w = height * 192 / 208, geo = new THREE.PlaneGeometry(w, height); geo.translate(0, height / 2 - height * 5 / 208, 0);
  const u = {uMap: {value: null}, uCell: {value: new THREE.Vector4(0, 0, 1, 1)}, uRim: {value: INK.mint.clone()}, uRimK: {value: 0.7}, uGain: {value: 1.0}, uTexel: {value: new THREE.Vector2(1 / 768, 1 / 832)}, uFlip: {value: 0}, uAlpha: {value: 1}};
  const m = new THREE.Mesh(geo, new THREE.ShaderMaterial({uniforms: u, vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }', fragmentShader: PET_FS, transparent: true, depthWrite: false, side: THREE.DoubleSide,
    blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor, blendSrcAlpha: THREE.OneFactor, blendDstAlpha: THREE.OneMinusSrcAlphaFactor}));
  m.userData = {u, height}; m.renderOrder = 5; return m;
}

const DUST_VS = `
attribute vec4 aSeed; uniform float uTime; uniform float uPx; uniform float uFocus; varying float vA;
void main(){ vec3 p = position; p.y += sin(uTime * 0.11 * aSeed.x + aSeed.y * 6.28) * 0.4; p.x += cos(uTime * 0.08 * aSeed.z + aSeed.w * 6.28) * 0.5; p.z += sin(uTime * 0.06 * aSeed.w + aSeed.x * 6.28) * 0.5;
  vec4 mv = modelViewMatrix * vec4(p, 1.0); gl_Position = projectionMatrix * mv;
  float blur = clamp(abs(-mv.z - uFocus) / uFocus, 0.0, 1.0);
  gl_PointSize = uPx * (0.010 + blur * 0.06 * (0.5 + aSeed.y)) / max(0.1, -mv.z); vA = (0.5 - blur * 0.4) * (0.3 + 0.7 * aSeed.z); }`;
export function makeDust(n) {
  const pos = new Float32Array(n * 3), seed = new Float32Array(n * 4);
  for (let i = 0; i < n; i++) { const r = 1.5 + Math.random() * 9, a = Math.random() * Math.PI * 2; pos[i * 3] = Math.cos(a) * r; pos[i * 3 + 1] = 0.3 + Math.random() * 6; pos[i * 3 + 2] = Math.sin(a) * r;
    for (let k = 0; k < 4; k++) seed[i * 4 + k] = Math.random(); }
  const geo = new THREE.BufferGeometry(); geo.setAttribute('position', new THREE.BufferAttribute(pos, 3)); geo.setAttribute('aSeed', new THREE.BufferAttribute(seed, 4));
  const u = {uTime: {value: 0}, uPx: {value: 1000}, uFocus: {value: 10}, uTint: {value: new THREE.Color(0.8, 1.0, 0.92)}};
  const m = new THREE.Points(geo, new THREE.ShaderMaterial({uniforms: u, vertexShader: DUST_VS,
    fragmentShader: 'uniform vec3 uTint; varying float vA; void main(){ float d = length(gl_PointCoord - 0.5); float a = smoothstep(0.5, 0.15, d) * vA; gl_FragColor = vec4(uTint * a * 0.7, a * 0.4); }',
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending}));
  m.frustumCulled = false; m.userData.u = u; m.renderOrder = 8; return m;
}
