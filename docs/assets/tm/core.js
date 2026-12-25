// The stage every part of the machine is built on: renderer, light, the toy materials and rounded solids.
import * as THREE from 'three';
export {THREE};
export const INK = 0x23201c, CREAM = 0xf5efe3, WHITE = 0xffffff;

export function makeStage(canvas) {
  const renderer = new THREE.WebGLRenderer({canvas, antialias: true, alpha: true, powerPreference: 'high-performance'});
  renderer.outputColorSpace = THREE.SRGBColorSpace; renderer.toneMapping = THREE.NeutralToneMapping; renderer.toneMappingExposure = 1.02;
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(26, 1, 0.1, 140);
  // the room the toy is photographed in: a pale dome and three soft lamps, kept as reflections on the plastic
  const room = new THREE.Scene();
  room.add(new THREE.Mesh(new THREE.SphereGeometry(30, 32, 16), new THREE.ShaderMaterial({side: THREE.BackSide,
    vertexShader: 'varying vec3 vP; void main(){ vP = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
    fragmentShader: 'varying vec3 vP; void main(){ float h = normalize(vP).y; vec3 top = vec3(1.0, 0.985, 0.95), mid = vec3(0.92, 0.88, 0.82), bot = vec3(0.62, 0.56, 0.5); vec3 c = h > 0.0 ? mix(mid, top, smoothstep(0.0, 0.7, h)) : mix(mid, bot, smoothstep(0.0, -0.6, h)); gl_FragColor = vec4(c, 1.0); }'})));
  const lamp = (w, h, x, y, z, i) => { const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({color: new THREE.Color(i, i, i * 0.96), side: THREE.DoubleSide})); m.position.set(x, y, z); m.lookAt(0, 0, 0); room.add(m); };
  lamp(12, 7, -9, 10, 8, 7); lamp(8, 9, 11, 4, 7, 2.4); lamp(16, 3, 0, 3, -14, 1.4);
  const pm = new THREE.PMREMGenerator(renderer); scene.environment = pm.fromScene(room, 0.03).texture; pm.dispose(); scene.environmentIntensity = 0.7;
  scene.add(new THREE.HemisphereLight(0xffffff, 0xe9d9c0, 0.9));
  const sun = new THREE.DirectionalLight(0xfff3e2, 2.25); sun.castShadow = true;
  Object.assign(sun.shadow.camera, {left: -3.6, right: 3.6, top: 3.8, bottom: -3.8, near: 1, far: 30}); sun.shadow.mapSize.set(1024, 1024); sun.shadow.radius = 5; sun.shadow.bias = -0.0005; sun.shadow.normalBias = 0.025;
  scene.add(sun, sun.target);
  return {renderer, scene, camera, sun};
}

export const plastic = (color, o = {}) => new THREE.MeshPhysicalMaterial(Object.assign({color, roughness: 0.46, clearcoat: 0.3, clearcoatRoughness: 0.4}, o));
export const gloss = (color, o = {}) => plastic(color, Object.assign({roughness: 0.34, clearcoat: 0.65, clearcoatRoughness: 0.25}, o));
export function rrShape(w, h, R, seg = 12) { R = Math.max(0.0005, Math.min(R, w / 2, h / 2)); const pts = [], cx = w / 2 - R, cy = h / 2 - R;
  const corner = (ox, oy, a0) => { for (let i = 0; i <= seg; i++) { const a = a0 + (i / seg) * Math.PI / 2, p = new THREE.Vector2(ox + Math.cos(a) * R, oy + Math.sin(a) * R), l = pts[pts.length - 1]; if (!l || l.distanceTo(p) > 1e-4) pts.push(p); } };
  corner(cx, -cy, -Math.PI / 2); corner(cx, cy, 0); corner(-cx, cy, Math.PI / 2); corner(-cx, -cy, Math.PI); if (pts[0].distanceTo(pts[pts.length - 1]) < 1e-4) pts.pop(); return new THREE.Shape(pts); }
// a box with rounded corners (R, seen from the front) and softened edges (b)
export function rbox(w, h, d, R = 0.12, b = 0.04) { b = Math.min(b, d / 2 - 0.001, R * 0.6);
  const g = new THREE.ExtrudeGeometry(rrShape(w, h, R), {depth: Math.max(0.001, d - 2 * b), bevelEnabled: true, bevelThickness: b, bevelSize: b, bevelOffset: -b, bevelSegments: 5}); g.translate(0, 0, -(d - 2 * b) / 2); return g; }
export const put = (g, geo, mat, x = 0, y = 0, z = 0, o = {}) => { const m = new THREE.Mesh(geo, mat); m.position.set(x, y, z); m.castShadow = o.cast !== false; m.receiveShadow = o.recv !== false; if (o.name) m.name = o.name; g.add(m); return m; };

// clear plastic: mostly a rim and two window reflections
export function makeGlass(tint = 0xffffff) { return new THREE.ShaderMaterial({transparent: true, depthWrite: false, side: THREE.DoubleSide, toneMapped: false, uniforms: {uTint: {value: new THREE.Color(tint)}},
  vertexShader: 'varying vec3 vN; varying vec3 vW; void main(){ vN = normalize(mat3(modelMatrix) * normal); vec4 w = modelMatrix * vec4(position, 1.0); vW = w.xyz; gl_Position = projectionMatrix * viewMatrix * w; }',
  fragmentShader: 'uniform vec3 uTint; varying vec3 vN; varying vec3 vW; void main(){ vec3 N = normalize(vN), V = normalize(cameraPosition - vW); if (dot(N, V) < 0.0) N = -N; float f = pow(1.0 - max(dot(N, V), 0.0), 2.4); vec3 R = reflect(-V, N); float k1 = smoothstep(0.985, 0.998, dot(R, normalize(vec3(-0.55, 0.62, 0.56)))); float k2 = smoothstep(0.93, 0.99, dot(R, normalize(vec3(0.6, 0.35, 0.72)))) * 0.35; float band = smoothstep(0.55, 0.9, R.y) * 0.10; float a = clamp(0.05 + f * 0.5 + k1 * 0.9 + k2 + band, 0.0, 0.96); gl_FragColor = vec4(mix(uTint, vec3(1.0), clamp(k1 + k2 + f * 0.5, 0.0, 1.0)), a); }'}); }
export const lerp = (a, b, t) => a + (b - a) * t, clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v)), ease = t => t * t * (3 - 2 * t);
// a value that follows its target like something with weight
export function spring(v = 0, k = 120, d = 14) { const s = {v, t: v, vel: 0, step(dt) { const a = (s.t - s.v) * k - s.vel * d; s.vel += a * dt; s.v += s.vel * dt; return s.v; }}; return s; }
// the back of a bay: lighter in the middle, shaded under the housing and along the sides
export function bayTex(a, b) { const c = document.createElement('canvas'); c.width = c.height = 256; const x = c.getContext('2d'); let g = x.createLinearGradient(0, 0, 0, 256); g.addColorStop(0, a); g.addColorStop(1, b); x.fillStyle = g; x.fillRect(0, 0, 256, 256);
  g = x.createLinearGradient(0, 0, 0, 80); g.addColorStop(0, 'rgba(20,14,6,.34)'); g.addColorStop(1, 'rgba(20,14,6,0)'); x.fillStyle = g; x.fillRect(0, 0, 256, 80);
  for (const [x0, x1] of [[0, 34], [256, 222]]) { g = x.createLinearGradient(x0, 0, x1, 0); g.addColorStop(0, 'rgba(20,14,6,.2)'); g.addColorStop(1, 'rgba(20,14,6,0)'); x.fillStyle = g; x.fillRect(Math.min(x0, x1), 0, 34, 256); }
  g = x.createLinearGradient(0, 256, 0, 214); g.addColorStop(0, 'rgba(20,14,6,.16)'); g.addColorStop(1, 'rgba(20,14,6,0)'); x.fillStyle = g; x.fillRect(0, 214, 256, 42);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; return t; }
export function softShadowTex(image) { const w = 96, h = Math.round(96 * image.height / image.width), a = document.createElement('canvas'), b = document.createElement('canvas'); a.width = w; a.height = h; b.width = 20; b.height = Math.round(20 * h / w);
  let x = a.getContext('2d'); x.drawImage(image, 0, 0, w, h); x.globalCompositeOperation = 'source-in'; x.fillStyle = '#fff'; x.fillRect(0, 0, w, h);
  const y = b.getContext('2d'); y.imageSmoothingQuality = 'high'; y.drawImage(a, 0, 0, b.width, b.height); x.globalCompositeOperation = 'source-over'; x.clearRect(0, 0, w, h); x.imageSmoothingQuality = 'high'; x.drawImage(b, 0, 0, w, h);
  const t = new THREE.CanvasTexture(a); t.colorSpace = THREE.SRGBColorSpace; return t; }
