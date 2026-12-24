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
uniform vec2 uView; uniform vec4 uHush[4]; uniform vec4 uHushK; varying vec4 vClip;
uniform vec4 uDoor; uniform vec3 uDoorL; uniform vec3 uDoorCol;   // the doorway: where it stands on the floor (xy) and the way from it to the plinth (zw); half its open width, how bright, how wide the plinth is
#define TAU 6.2831853
float ring(float r, float at, float w){ return 1.0 - smoothstep(w * 0.5, w * 0.5 + 0.014, abs(r - at)); }
// how far inside a box of the window (centre and half size, in the window's pixels) this point is: 1 inside, falling off around it
float under(vec2 sp, vec4 b, float k){ vec2 dd = abs(sp - b.xy) - b.zw; float sd = length(max(dd, 0.0)) + min(max(dd.x, dd.y), 0.0); return (1.0 - smoothstep(-6.0, 64.0, sd)) * k; }
void main(){ vec2 p = vPos.xz; float r = length(p); float a = atan(p.x, p.y); a = a < 0.0 ? a + TAU : a;
  vec3 V = normalize(uCam - vPos); float F = 0.05 + 0.95 * pow(1.0 - clamp(V.y, 0.0, 1.0), 4.0);
  vec4 q = uTexMat * vec4(vPos, 1.0); vec2 uv = q.xy / q.w;
  float lod = mix(0.7, 4.3, smoothstep(1.4, 9.0, r));                    // polished at the plinth's foot, satin farther out: what stands far away is mirrored as a glow
  vec3 refl = texture2D(tRefl, uv, lod).rgb * 0.6 + texture2D(tRefl, uv, lod + 1.7).rgb * 0.4;
  float far = exp(-r * 0.055);
  float pool = exp(-r * r / 9.0) * 0.05 * uPool + exp(-r * r / 70.0) * 0.012;
  float lines = 0.0; for (int i = 2; i <= 9; i++) lines += ring(r, float(i) * 1.5, 0.012);
  float seg = TAU / uMarks; float d = abs(mod(a + seg * 0.5, seg) - seg * 0.5) * r;
  float tk = (1.0 - smoothstep(0.014, 0.028, d)) * step(6.80, r) * step(r, 7.28);
  float fine = (1.0 - smoothstep(0.006, 0.016, abs(mod(a + TAU / 480.0, TAU / 240.0) - TAU / 480.0) * r)) * step(6.96, r) * step(r, 7.12) * 0.5;
  float track = ring(r, 7.04, 0.03);
  float lit = track * step(a, uProg * TAU);
  float sd = (r - uShock.x) / max(0.05, uShock.y); float shock = exp(-sd * sd) * uShock.z;
  // under a piece of the page the floor keeps still: its print fades and its light dims, the way a ground does under something held over it
  vec2 sp = (vClip.xy / vClip.w * 0.5 + 0.5) * uView;
  float hush = max(max(under(sp, uHush[0], uHushK.x), under(sp, uHush[1], uHushK.y)), max(under(sp, uHush[2], uHushK.z), under(sp, uHush[3], uHushK.w)));
  vec3 print = uTint * ((lines * 0.05 + tk * 0.26 + fine * 0.12 + track * 0.08 + lit * 2.4) * (1.0 - 0.97 * hush) + shock * 3.0);
  vec3 col = vec3(0.009, 0.0095, 0.0095) + uTint * pool * (1.0 - 0.45 * hush) + refl * F * uGloss * (1.0 - 0.78 * hush) + print;
  // the doorway's light lies across the floor from its threshold to the plinth and on, and the plinth throws its shadow away from the door
  vec2 dp = p - uDoor.xy; float along = dot(dp, uDoor.zw), across = abs(dp.x * uDoor.w - dp.y * uDoor.z);
  float hw = uDoorL.x * (1.0 + along * 0.016);
  float band = (1.0 - smoothstep(hw - 0.02 - along * 0.003, hw + 0.03 + along * 0.014, across)) * smoothstep(0.0, 0.4, along) * exp(-along / 46.0);
  float dc = dot(-uDoor.xy, uDoor.zw), past = max(0.0, along - dc), sw = uDoorL.z * (1.0 + past * 0.01);
  float shadow = (1.0 - smoothstep(sw - 0.02, sw + 0.05 + past * 0.035, across)) * smoothstep(dc - uDoorL.z * 0.6, dc + 0.1, along);
  vec3 carpet = uDoorCol * band * (1.0 - 0.9 * shadow) * uDoorL.y * (1.0 - 0.55 * hush);
  gl_FragColor = vec4(mix(uBg, col, far) + carpet, 1.0); }`;
export function makeFloor() {
  const u = {tRefl: {value: null}, uTexMat: {value: new THREE.Matrix4()}, uBg: {value: INK.bg.clone()}, uTint: {value: new THREE.Color(0.7, 0.95, 0.85)}, uCam: {value: new THREE.Vector3()},
    uProg: {value: 0}, uMarks: {value: 12}, uPool: {value: 1}, uShock: {value: new THREE.Vector3(0, 0.3, 0)}, uGloss: {value: 0.85},
    uView: {value: new THREE.Vector2(1, 1)}, uHush: {value: [new THREE.Vector4(), new THREE.Vector4(), new THREE.Vector4(), new THREE.Vector4()]}, uHushK: {value: new THREE.Vector4()},
    uDoor: {value: new THREE.Vector4(0, 40, 0, -1)}, uDoorL: {value: new THREE.Vector3(1, 0, 1)}, uDoorCol: {value: new THREE.Color(0.86, 1.0, 0.94)}};
  const geo = new THREE.CircleGeometry(90, 96); geo.rotateX(-Math.PI / 2);
  const m = new THREE.Mesh(geo, new THREE.ShaderMaterial({uniforms: u, vertexShader: 'varying vec3 vPos; varying vec4 vClip; void main(){ vPos = (modelMatrix * vec4(position, 1.0)).xyz; gl_Position = projectionMatrix * viewMatrix * vec4(vPos, 1.0); vClip = gl_Position; }', fragmentShader: FLOOR_FS}));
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
uniform sampler2D uMap; uniform vec4 uCell; uniform vec3 uRim; uniform float uRimK; uniform float uGain; uniform vec2 uTexel; uniform float uFlip; uniform float uAlpha;
uniform vec3 uSideA; uniform vec3 uSideB; uniform vec4 uSideDir; uniform vec2 uBody; uniform float uCutY; varying vec2 vUv; varying float vWy;
// the picture's last step bends bright values (see post.js); this is that curve backwards, so the drawing arrives as it was drawn
float inv(float c){ c = clamp(c, 0.0, 0.985); return (-0.59 * c + 0.03 - sqrt(max(0.0, -1.0127 * c * c + 1.3702 * c + 0.0009))) / (2.0 * (2.43 * c - 2.51)); }
void main(){ if (vWy < uCutY) discard;
  vec2 st = vec2(mix(vUv.x, 1.0 - vUv.x, uFlip), vUv.y); vec2 uv = (vec2(uCell.x, uCell.w - 1.0 - uCell.y) + st) / uCell.zw; vec4 t = texture2D(uMap, uv);
  if (t.a < 0.012) discard;
  vec3 c = pow(t.rgb / t.a, vec3(2.2)) * uGain; float m = max(c.r, max(c.g, c.b)); c *= inv(m) / max(m, 0.0001);
  // The drawing is flat and the room's light is not: a round body is taken to be behind it, fuller in the middle, and the side of
  // it toward each of the room's lights is a little lighter, the far side a little darker. As the camera walks round, that light
  // walks across the pet. The drawing itself never glows (a white coat is white, not a lamp): only light that falls on it does.
  vec2 sn = clamp(vec2((vUv.x - 0.5) * 1.9, (vUv.y - 0.45) * 1.3), -1.0, 1.0);
  c *= 1.0 + 0.26 * (uBody.x * dot(sn, uSideDir.xy) + uBody.y * dot(sn, uSideDir.zw)) + 0.07 * sn.y;
  m = max(c.r, max(c.g, c.b)); c *= min(1.0, 1.5 / max(m, 0.0001));
  float n = texture2D(uMap, uv + vec2(uTexel.x * 2.5, uTexel.y * 2.0)).a + texture2D(uMap, uv + vec2(-uTexel.x * 2.5, uTexel.y * 2.0)).a + texture2D(uMap, uv + vec2(0.0, uTexel.y * 3.5)).a;
  c += uRim * clamp(1.0 - n / 3.0, 0.0, 1.0) * uRimK;
  // the edge of the drawing that faces a light of the room catches it: which edge that is changes as the camera walks round
  vec2 o = vec2(0.011, 0.0102) / uCell.zw;                                  // about a hundredth of the drawing, whichever picture it is read from
  vec2 nr = vec2(texture2D(uMap, uv - vec2(o.x, 0.0)).a - texture2D(uMap, uv + vec2(o.x, 0.0)).a, texture2D(uMap, uv - vec2(0.0, o.y)).a - texture2D(uMap, uv + vec2(0.0, o.y)).a);
  nr.x *= 1.0 - 2.0 * uFlip; float edge = clamp(length(nr) * 1.5, 0.0, 1.0); nr = normalize(nr + vec2(1e-5));
  c += (uSideA * pow(clamp(dot(nr, uSideDir.xy), 0.0, 1.0), 1.6) + uSideB * pow(clamp(dot(nr, uSideDir.zw), 0.0, 1.0), 1.6)) * edge;
  gl_FragColor = vec4(c * t.a * uAlpha, t.a * uAlpha); }`;
export function makePet(height) {
  const w = height * 192 / 208, geo = new THREE.PlaneGeometry(w, height); geo.translate(0, height / 2 - height * 5 / 208, 0);
  const u = {uMap: {value: null}, uCell: {value: new THREE.Vector4(0, 0, 1, 1)}, uRim: {value: INK.mint.clone()}, uRimK: {value: 0.7}, uGain: {value: 1.0}, uTexel: {value: new THREE.Vector2(1 / 768, 1 / 832)}, uFlip: {value: 0}, uAlpha: {value: 1},
    uSideA: {value: new THREE.Color(0, 0, 0)}, uSideB: {value: new THREE.Color(0, 0, 0)}, uSideDir: {value: new THREE.Vector4(1, 0, -1, 0)}, uBody: {value: new THREE.Vector2(0, 0)}, uCutY: {value: -1e3}};
  const m = new THREE.Mesh(geo, new THREE.ShaderMaterial({uniforms: u, vertexShader: 'varying vec2 vUv; varying float vWy; void main(){ vUv = uv; vec4 w = modelMatrix * vec4(position, 1.0); vWy = w.y; gl_Position = projectionMatrix * viewMatrix * w; }', fragmentShader: PET_FS, transparent: true, depthWrite: false, side: THREE.DoubleSide,
    blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor, blendSrcAlpha: THREE.OneFactor, blendDstAlpha: THREE.OneMinusSrcAlphaFactor}));
  m.userData = {u, height}; m.renderOrder = 5; m.rotation.order = 'YXZ'; return m;
}

// ── the room beyond the plinth. Nothing of it is the same all the way round, so the camera's walk is seen against it. ──
const rnd = i => { const v = Math.sin(i * 127.1 + 311.7) * 43758.5453; return v - Math.floor(v); };
// The far edge: a week of hours standing in a circle, each as tall as that hour's use. The week starts at the doorway and goes
// round to it again — busy days stand tall, the weekend lies low — so no two sides of the room have the same horizon. It is
// scenery, not the reader's numbers.
export function makeSkyline(R, doorDeg) {
  const days = 7, per = 24, n = days * per, gapDoor = 15, gap = 5, span = (360 - gapDoor - (days - 1) * gap) / days, geo = new THREE.BoxGeometry(1, 1, 1); geo.translate(0, 0.5, 0);
  const week = [1.0, 0.8, 1.2, 0.9, 0.7, 0.3, 0.2];                       // Monday … Sunday
  const col = new Float32Array(n * 3), lvl = new Float32Array(n), m4 = new THREE.Matrix4(), q = new THREE.Quaternion(), p = new THREE.Vector3(), sc = new THREE.Vector3(), up = new THREE.Vector3(0, 1, 0);
  const bump = (h, c, w) => Math.exp(-((h - c) * (h - c)) / (2 * w * w));
  // uHush: boxes of the window (centre and half size, in its pixels) where a headline stands; behind one the hours stand back
  const u = {uGain: {value: 1}, uGrow: {value: 0}, uView: {value: new THREE.Vector2(1, 1)}, uHush: {value: [new THREE.Vector4(), new THREE.Vector4()]}, uHushK: {value: new THREE.Vector2()}};
  const mesh = new THREE.InstancedMesh(geo, new THREE.ShaderMaterial({uniforms: u,
    vertexShader: `attribute vec3 aCol; attribute float aLvl; uniform float uGrow; varying vec3 vCol; varying float vT; varying float vH; varying vec4 vClip;
void main(){ vCol = aCol; vT = position.y; float g = clamp(uGrow * 1.7 - aLvl * 0.7, 0.0, 1.0); g = 1.0 - pow(1.0 - g, 3.0);
  vec3 q = position; q.y *= g; vH = max(0.3, length(instanceMatrix[1].xyz) * g); gl_Position = projectionMatrix * viewMatrix * modelMatrix * instanceMatrix * vec4(q, 1.0); vClip = gl_Position; }`,
    fragmentShader: `uniform float uGain; uniform vec2 uView; uniform vec4 uHush[2]; uniform vec2 uHushK; varying vec3 vCol; varying float vT; varying float vH; varying vec4 vClip;
float under(vec2 sp, vec4 b, float k){ vec2 dd = abs(sp - b.xy) - b.zw; float sd = length(max(dd, 0.0)) + min(max(dd.x, dd.y), 0.0); return (1.0 - smoothstep(-10.0, 80.0, sd)) * k; }
void main(){ float cap = smoothstep(1.0 - 0.42 / vH, 1.0 - 0.14 / vH, vT); float stem = 0.01 + 0.075 * vT * vT;     // a bar of a chart: a column that is seen, brightest at its top
  vec2 sp = (vClip.xy / vClip.w * 0.5 + 0.5) * uView; float hush = max(under(sp, uHush[0], uHushK.x), under(sp, uHush[1], uHushK.y));
  gl_FragColor = vec4(vCol * (stem + cap * 0.5) * uGain * (1.0 - 0.85 * hush), 1.0); }`}), n);
  for (let d = 0; d < days; d++) for (let h = 0; h < per; h++) { const i = d * per + h;
    const v = Math.min(1, (week[d] * (0.5 * bump(h, 10.5, 1.9) + 0.62 * bump(h, 15.5, 2.4) + 0.24 * bump(h, 21, 1.3)) + 0.02) * (0.6 + 0.8 * rnd(i)));   // most hours are under half: the colours are the gauges' own (half: amber, 85%: coral)
    const a = (doorDeg + gapDoor / 2 + d * (span + gap) + (h + 0.5) / per * span) * Math.PI / 180;
    p.set(Math.sin(a) * R, 0, Math.cos(a) * R); q.setFromAxisAngle(up, a); sc.set(0.22, 0.35 + v * 5.2, 0.22); mesh.setMatrixAt(i, m4.compose(p, q, sc));
    const c = levelColor(v); col[i * 3] = c.r; col[i * 3 + 1] = c.g; col[i * 3 + 2] = c.b; lvl[i] = v; }
  geo.setAttribute('aCol', new THREE.InstancedBufferAttribute(col, 3)); geo.setAttribute('aLvl', new THREE.InstancedBufferAttribute(lvl, 1));
  mesh.instanceMatrix.needsUpdate = true; mesh.frustumCulled = false; mesh.userData.u = u; return mesh;
}
// One side of the room has a way out: a doorway in the gap where the week begins. It is a frame as deep as a wall is thick — two
// jambs and a lintel, dark like the room — with nothing behind it until a chapter lights it: then a slit of light opens from the
// middle, the faces of the frame that look into the opening catch it, and it lies across the floor (the floor draws that part).
export function makeDoor(w, h) {
  const t = 0.5, deep = 1.8, g = new THREE.Group();
  const u = {uCol: {value: new THREE.Color(0.86, 1.0, 0.94)}, uGain: {value: 0}, uOpen: {value: 0}, uHalf: {value: w / 2}, uTop: {value: h}};   // uOpen: 0 shut, 1 open
  const pg = new THREE.PlaneGeometry(w, h); pg.translate(0, h / 2, 0);
  const glow = new THREE.Mesh(pg, new THREE.ShaderMaterial({uniforms: u, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide,
    vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
    fragmentShader: `uniform vec3 uCol; uniform float uGain; uniform float uOpen; varying vec2 vUv;
void main(){ float x = abs(vUv.x - 0.5) * 2.0; if (x > uOpen + 0.02) discard;
  float a = (1.0 - smoothstep(uOpen, uOpen + 0.02, x)) * (0.84 + 0.16 * vUv.y) * uGain;
  gl_FragColor = vec4(uCol * a, 1.0); }`}));                                // added as it is: with a for alpha too, the light would be a squared, and all glow
  glow.renderOrder = 1; g.add(glow);
  const frame = new THREE.ShaderMaterial({uniforms: u,
    vertexShader: 'varying vec3 vP; varying vec3 vN; void main(){ vP = position; vN = normal; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
    fragmentShader: `uniform vec3 uCol; uniform float uGain; uniform float uOpen; uniform float uHalf; uniform float uTop; varying vec3 vP; varying vec3 vN;
void main(){ float lit = uGain * smoothstep(0.7, 1.0, uOpen);              // the light reaches the frame when the doorway stands wide open
  float inner = max(step(0.5, -vN.x * sign(vP.x)) * step(vP.y, uTop), step(0.5, -vN.y) * step(abs(vP.x), uHalf));   // a face that looks into the opening
  float front = step(0.5, vN.z), d = max(abs(vP.x) - uHalf, vP.y - uTop);  // on the face toward the room: how far from the opening's edge
  float arris = front * (1.0 - smoothstep(0.0, 0.06, d));
  // a face is one plane and is lit as one: the opening, the faces that look into it and the face toward the room are three clear
  // steps of light with sharp edges between them (a soft fall from one to the next is read as a blur, not as a wall's thickness)
  gl_FragColor = vec4(vec3(0.0016, 0.0019, 0.0018) + uCol * lit * (inner * (0.075 + 0.03 * exp(-vP.z / 1.2)) + arris * 0.18 + front * 0.014), 1.0); }`});
  for (const [x, y, sx, sy] of [[-(w + t) / 2, h / 2, t, h], [(w + t) / 2, h / 2, t, h], [0, h + t / 2, w + 2 * t, t]]) {
    const bg = new THREE.BoxGeometry(sx, sy, deep); bg.translate(x, y, deep / 2); g.add(new THREE.Mesh(bg, frame)); }
  g.userData.u = u; return g;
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
