// The pet, modelled: the app's black cat as a small vinyl figure. Everything is built here from spheres, capsules and lathes,
// so there is no file to download. It stands on its feet at the origin, faces +z and is one unit tall to the tips of its ears.
// It breathes, blinks, sways its tail, turns its head to what it is looking at, and can wave, hop, walk, think and droop.
import * as THREE from 'three';
import {TAU, clamp, lerp, damp, sstep, ease, drawn} from './kit.js';

export const COL = {fur: 0x35363B, jacket: 0x2E2F34, pants: 0x25262A, deep: 0x111113, mint: 0x79E3C2, red: 0xE2573F, tag: 0xA3A3A0, whisk: 0xEDE8F7};
const HEAD = [0.232, 0.19, 0.206];          // the head's half sizes
const _v = new THREE.Vector3(), _v2 = new THREE.Vector3(), _v3 = new THREE.Vector3(), _q = new THREE.Quaternion(), _m = new THREE.Matrix4();
const wrap = a => { while (a > Math.PI) a -= TAU; while (a < -Math.PI) a += TAU; return a; };

// an ellipsoid with true normals
function ell(rx, ry, rz, ws = 36, hs = 26){ const g = new THREE.SphereGeometry(1, ws, hs); g.scale(rx, ry, rz); g.computeVertexNormals(); return g; }
// a limb that hangs from its pivot: a capsule from y = 0 down to y = -len
function limb(r, len, seg = 20){ const g = new THREE.CapsuleGeometry(r, Math.max(1e-3, len - 2 * r), 8, seg); g.translate(0, -len / 2, 0); return g; }
function rrShape(w, h, r){ const s = new THREE.Shape(), x = -w / 2, y = -h / 2; r = Math.min(r, w / 2 - 1e-4, h / 2 - 1e-4);
  s.moveTo(x + r, y); s.lineTo(x + w - r, y); s.absarc(x + w - r, y + r, r, -Math.PI / 2, 0, false); s.lineTo(x + w, y + h - r); s.absarc(x + w - r, y + h - r, r, 0, Math.PI / 2, false);
  s.lineTo(x + r, y + h); s.absarc(x + r, y + h - r, r, Math.PI / 2, Math.PI, false); s.lineTo(x, y + r); s.absarc(x + r, y + r, r, Math.PI, Math.PI * 1.5, false); return s; }
// a small block with soft edges, centred, facing +z
function block(w, h, d, r, b){ b = Math.min(b, d / 2 - 1e-4, w / 2 - 1e-4, h / 2 - 1e-4);
  const g = new THREE.ExtrudeGeometry(rrShape(w - 2 * b, h - 2 * b, Math.max(r - b, 1e-3)), {depth: d - 2 * b, bevelEnabled: true, bevelSize: b, bevelThickness: b, bevelSegments: 3, curveSegments: 8});
  g.translate(0, 0, -(d - 2 * b) / 2); return g; }
// a triangle with soft corners, point down: the nose
function noseShape(w, h, r){ const P = [new THREE.Vector2(-w / 2, h / 2), new THREE.Vector2(0, -h / 2), new THREE.Vector2(w / 2, h / 2)], sh = new THREE.Shape();
  for (let i = 0; i < 3; i++){ const p = P[i], q = P[(i + 1) % 3], o = P[(i + 2) % 3], d1 = q.clone().sub(p).normalize(), d0 = p.clone().sub(o).normalize(), s0 = p.clone().addScaledVector(d0, -r), s1 = p.clone().addScaledVector(d1, r);
    if (i === 0) sh.moveTo(s0.x, s0.y); else sh.lineTo(s0.x, s0.y); sh.quadraticCurveTo(p.x, p.y, s1.x, s1.y); } sh.closePath(); return sh; }
// the head: a ball made wider across the cheeks and a little flat underneath, with the least swelling under the nose
function headAt(x, y, z, out){ const low = sstep(0.15, -0.55, y), jowl = 1 + 0.13 * low * (1 - sstep(-0.55, -1, y) * 0.5);
  const muzzle = sstep(0.6, 0.95, z) * sstep(-0.72, -0.5, y) * sstep(-0.12, -0.32, y) * sstep(0.42, 0.18, Math.abs(x));
  return out.set(x * HEAD[0] * jowl, (y < 0 ? y * (1 - 0.06 * low) : y) * HEAD[1], z * HEAD[2] * (1 + 0.05 * low) + 0.013 * muzzle); }
const _h1 = new THREE.Vector3(), _h2 = new THREE.Vector3(), _h3 = new THREE.Vector3();
function faceAt(X, Y, out){ let y = Y / HEAD[1]; if (Y < 0) for (let i = 0; i < 5; i++) y = Y / (HEAD[1] * (1 - 0.06 * sstep(0.15, -0.55, y)));
  const low = sstep(0.15, -0.55, y), x = X / (HEAD[0] * (1 + 0.13 * low * (1 - sstep(-0.55, -1, y) * 0.5)));
  return headAt(x, y, Math.sqrt(Math.max(0, 1 - x * x - y * y)), out); }
// a point on the face as it is seen from the front (x, y in head units), and the way out of it there
function onHead(X, Y, lift, out, nrm){ const e = 0.002;
  if (nrm){ faceAt(X + e, Y, _h1).sub(faceAt(X - e, Y, _h2)); _h3.copy(_h1); faceAt(X, Y + e, _h1).sub(faceAt(X, Y - e, _h2)); nrm.crossVectors(_h3, _h1).normalize(); }
  faceAt(X, Y, out); if (lift && nrm) out.addScaledVector(nrm, lift); return out; }
// a patch lying on the face. ring: its outline as [x, y] round (cx, cy), anticlockwise; lift(k): how far it stands off the skin
// from its middle (0) to its edge (1). So an eye or a nose follows the head instead of being stuck on it.
function patch(cx, cy, ring, lift, rings = 7){ const n = ring.length, pos = [], idx = [], p = new THREE.Vector3(), nr = new THREE.Vector3();
  onHead(cx, cy, lift(0), p, nr); pos.push(p.x, p.y, p.z);
  for (let i = 1; i <= rings; i++){ const k = i / rings; for (let j = 0; j < n; j++){ onHead(cx + ring[j][0] * k, cy + ring[j][1] * k, lift(k), p, nr); pos.push(p.x, p.y, p.z); } }
  for (let j = 0; j < n; j++) idx.push(0, 1 + j, 1 + (j + 1) % n);
  for (let i = 1; i < rings; i++) for (let j = 0; j < n; j++){ const a = 1 + (i - 1) * n + j, b = 1 + (i - 1) * n + (j + 1) % n; idx.push(a, a + n, b, b, a + n, b + n); }
  const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setIndex(idx); return g; }
const oval = (rx, ry, n = 36) => Array.from({length: n}, (_, j) => [Math.cos(j / n * TAU) * rx, Math.sin(j / n * TAU) * ry]);
// a closed outline through a few points, evenly stepped
function outline(ctrl, n = 52){ const c = new THREE.CatmullRomCurve3(ctrl.map(p => new THREE.Vector3(p[0], p[1], 0)), true, 'catmullrom', 0.5); return c.getSpacedPoints(n).slice(0, n).map(p => [p.x, p.y]); }
// a tube whose thickness changes along its way: r(u) from one end (0) to the other (1); it closes to a point where r does
function sweep(pts, r, seg = 72, rad = 14){ const c = new THREE.CatmullRomCurve3(pts, false, 'catmullrom', 0.5), pos = [], idx = [], P = new THREE.Vector3(), T = new THREE.Vector3(), N = new THREE.Vector3(0, 1, 0), B = new THREE.Vector3();
  for (let i = 0; i <= seg; i++){ const u = i / seg; c.getPointAt(u, P); c.getTangentAt(u, T); N.addScaledVector(T, -N.dot(T)).normalize(); B.crossVectors(T, N); const rr = r(u);
    for (let j = 0; j <= rad; j++){ const a = j / rad * TAU, cs = Math.cos(a) * rr, sn = Math.sin(a) * rr; pos.push(P.x + N.x * cs + B.x * sn, P.y + N.y * cs + B.y * sn, P.z + N.z * cs + B.z * sn); } }
  for (let i = 0; i < seg; i++) for (let j = 0; j < rad; j++){ const a = i * (rad + 1) + j, b = a + rad + 1; idx.push(a, a + 1, b, b, a + 1, b + 1); }
  const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setIndex(idx); g.computeVertexNormals(); return g; }
// the jacket's outline, turned round the spine: [radius, height above the feet]
const COAT = [[0, 0.236], [0.11, 0.236], [0.168, 0.242], [0.19, 0.262], [0.186, 0.29], [0.178, 0.312], [0.188, 0.38], [0.193, 0.455], [0.182, 0.515], [0.145, 0.556], [0.092, 0.584], [0, 0.59]];
const COAT_Z = 0.84;                         // it is a little flatter front to back
function coatR(y){ for (let i = 1; i < COAT.length; i++){ const p = COAT[i - 1], n = COAT[i]; if (y <= n[1] && n[1] > p[1]) return lerp(p[0], n[0], (y - p[1]) / (n[1] - p[1])); } return 0.1; }
// a point on the jacket at angle a round the spine (0 is the front) and height y, and the way out of it
function onCoat(a, y, lift, out, nrm){ const r = coatR(y); out.set(Math.sin(a) * r, y, Math.cos(a) * r * COAT_Z);
  if (nrm) nrm.set(Math.sin(a), 0, Math.cos(a) / COAT_Z).normalize(); if (lift && nrm) out.addScaledVector(nrm, lift); return out; }

// The tail is a tube drawn again each frame along a curve that sways.
class Tail {
  constructor(mat, band){
    const N = this.N = 26, R = this.R = 12; this.geo = new THREE.BufferGeometry();
    this.pos = new Float32Array((N + 1) * (R + 1) * 3); this.nor = new Float32Array((N + 1) * (R + 1) * 3);
    const idx = []; for (let i = 0; i < N; i++) for (let j = 0; j < R; j++){ const a = i * (R + 1) + j, b = a + R + 1; idx.push(a, a + 1, b, b, a + 1, b + 1); }
    this.geo.setIndex(idx); this.geo.setAttribute('position', new THREE.BufferAttribute(this.pos, 3)); this.geo.setAttribute('normal', new THREE.BufferAttribute(this.nor, 3));
    this.mesh = new THREE.Mesh(this.geo, mat); this.mesh.frustumCulled = false; this.mesh.castShadow = true;
    this.tip = new THREE.Mesh(new THREE.SphereGeometry(1, 16, 12), mat); this.tip.castShadow = true;
    this.band = new THREE.Mesh(new THREE.CylinderGeometry(1, 1, 1, 20, 1, false), band); this.band.castShadow = true;
    // out of the back, down and round to the cat's right, then up into a curl
    this.rest = [[0, 0.02, -0.02], [-0.07, -0.05, -0.1], [-0.19, -0.115, -0.115], [-0.3, -0.1, -0.09], [-0.355, -0.02, -0.07], [-0.325, 0.055, -0.06], [-0.27, 0.06, -0.055]].map(p => new THREE.Vector3(p[0], p[1], p[2]));
    this.curve = new THREE.CatmullRomCurve3(this.rest.map(p => p.clone()), false, 'catmullrom', 0.5);
    this.group = new THREE.Group(); this.group.add(this.mesh, this.tip, this.band); this.T = new THREE.Vector3(); this.Nn = new THREE.Vector3(); this.B = new THREE.Vector3(); this.P = new THREE.Vector3();
  }
  radius(t){ return lerp(0.041, 0.034, sstep(0, 0.7, t)); }
  // sway: how far it swings; lift: how much it rises (walking, glad)
  update(t, sway, lift){
    const pts = this.curve.points, n = pts.length;
    for (let i = 1; i < n; i++){ const k = i / (n - 1), r = this.rest[i];
      pts[i].set(r.x + Math.sin(t * 1.5 - k * 2.2) * 0.03 * k * sway, r.y + lift * 0.16 * k * k + Math.sin(t * 1.1 - k * 1.7) * 0.012 * k * sway, r.z + Math.cos(t * 1.5 - k * 2.2) * 0.05 * k * sway - lift * 0.05 * k); }
    const N = this.N, R = this.R, P = this.P, T = this.T, Nn = this.Nn, B = this.B; this.curve.updateArcLengths();
    this.curve.getTangentAt(0, T); Nn.set(0, 1, 0).addScaledVector(T, -T.y).normalize();
    for (let i = 0; i <= N; i++){ const u = i / N; this.curve.getPointAt(u, P); this.curve.getTangentAt(u, T);
      Nn.addScaledVector(T, -Nn.dot(T)).normalize(); B.crossVectors(T, Nn); const r = this.radius(u);
      for (let j = 0; j <= R; j++){ const a = j / R * TAU, c = Math.cos(a), s = Math.sin(a), o = (i * (R + 1) + j) * 3;
        const nx = c * Nn.x + s * B.x, ny = c * Nn.y + s * B.y, nz = c * Nn.z + s * B.z;
        this.pos[o] = P.x + nx * r; this.pos[o + 1] = P.y + ny * r; this.pos[o + 2] = P.z + nz * r; this.nor[o] = nx; this.nor[o + 1] = ny; this.nor[o + 2] = nz; }
      if (i === N){ this.tip.position.copy(P); this.tip.scale.setScalar(r); } }
    this.geo.attributes.position.needsUpdate = true; this.geo.attributes.normal.needsUpdate = true;
    const ub = 0.8; this.curve.getPointAt(ub, P); this.curve.getTangentAt(ub, T); this.band.position.copy(P); this.band.quaternion.setFromUnitVectors(_v.set(0, 1, 0), T);
    const rb = this.radius(ub) + 0.0014; this.band.scale.set(rb, 0.034, rb);
  }
}

const _burn = new THREE.Color(0xFF6B5E);
export class Cat {
  constructor({tweens, reduced} = {}){
    this.tweens = tweens; this.reduced = !!reduced; this.key = 'cat'; this.H = 1;
    this.root = new THREE.Group(); this.root.name = 'cat'; this.box = {half: 0.3, top: 1, foot: 0};
    const grain = this.grain = drawn(128, 128, (g, w, h) => { const im = g.createImageData(w, h); for (let i = 0; i < w * h; i++){ const v = 112 + Math.random() * 32; im.data[i * 4] = im.data[i * 4 + 1] = im.data[i * 4 + 2] = v; im.data[i * 4 + 3] = 255; } g.putImageData(im, 0, 0); }, {srgb: false, aniso: 4});
    grain.wrapS = grain.wrapT = THREE.RepeatWrapping; grain.repeat.set(5, 5);
    // the face is satin vinyl; the clothes are cloth, matt and a little rough
    const clay = (hex, rough, sheen = 0x8C8B88, amt = 0.55, bump = 0.3) => new THREE.MeshPhysicalMaterial({color: hex, roughness: rough, metalness: 0, sheen: amt, sheenRoughness: 0.6, sheenColor: new THREE.Color(sheen), bumpMap: grain, bumpScale: bump, envMapIntensity: 1.25});
    const M = this.mats = {fur: clay(COL.fur, 0.5, 0xA4A3A0, 0.32, 0.06), jacket: clay(COL.jacket, 0.84, 0x8A8986, 0.5, 0.2), pants: clay(COL.pants, 0.8, 0x74736F, 0.4, 0.16),
      seam: new THREE.MeshStandardMaterial({color: 0x3D3E44, roughness: 0.56}), line: new THREE.MeshStandardMaterial({color: 0x0C0C0E, roughness: 0.55}),
      iris: new THREE.MeshStandardMaterial({color: 0xA6F0D8, roughness: 0.3, emissive: 0x79E3C2, emissiveIntensity: 0.1}),
      deep: new THREE.MeshStandardMaterial({color: COL.deep, roughness: 0.6}),
      mint: new THREE.MeshStandardMaterial({color: COL.mint, roughness: 0.42, emissive: COL.mint, emissiveIntensity: 0.12}),
      eye: new THREE.MeshPhysicalMaterial({color: COL.mint, roughness: 0.16, clearcoat: 1, clearcoatRoughness: 0.08, emissive: COL.mint, emissiveIntensity: 0.16}),
      pupil: new THREE.MeshPhysicalMaterial({color: 0x0B0C0E, roughness: 0.12, clearcoat: 1, clearcoatRoughness: 0.06}),
      shine: new THREE.MeshBasicMaterial({color: 0xFFFFFF}),
      red: new THREE.MeshStandardMaterial({color: COL.red, roughness: 0.45}),
      tag: new THREE.MeshStandardMaterial({color: COL.tag, roughness: 0.38, metalness: 0.55}),
      whisk: new THREE.MeshStandardMaterial({color: 0xE6E4DE, roughness: 0.5, emissive: 0xE6E4DE, emissiveIntensity: 0.06}),
      mouth: new THREE.MeshStandardMaterial({color: 0x6E807C, roughness: 0.5, emissive: 0x4E8E7A, emissiveIntensity: 0.14})};   // a line you can read on a dark face
    const add = (parent, geo, mat, x = 0, y = 0, z = 0) => { const m = new THREE.Mesh(geo, mat); m.position.set(x, y, z); m.castShadow = true; m.receiveShadow = true; parent.add(m); return m; };
    const G = (parent, x = 0, y = 0, z = 0) => { const g = new THREE.Group(); g.position.set(x, y, z); parent.add(g); return g; };

    // feet on the ground: everything hangs from "body", which hops and squashes
    const body = this.body = G(this.root);
    const hips = this.hips = G(body, 0, 0.27, 0);
    const torso = this.torso = G(hips); torso.rotation.order = 'YXZ';

    // ── jacket ──
    const coat = new THREE.LatheGeometry(COAT.map(p => new THREE.Vector2(p[0], p[1] - 0.27)), 56); coat.scale(1, 1, COAT_Z); coat.computeVertexNormals();
    add(torso, coat, M.jacket);
    const T = (x, y, z) => new THREE.Vector3(x, y - 0.27, z);          // points given from the feet, placed in the torso
    const along = (pts, r, mat, closed = false) => { const c = new THREE.CatmullRomCurve3(pts, closed, 'catmullrom', 0.5); return add(torso, new THREE.TubeGeometry(c, Math.max(12, pts.length * 6), r, 8, closed), mat); };
    const nrm = new THREE.Vector3(), p0 = new THREE.Vector3();
    // the zip: a dark track down to the hem, mint teeth at the top, and the pull hanging from them
    { const pts = []; for (let i = 0; i <= 8; i++){ const y = lerp(0.268, 0.5, i / 8); onCoat(0, y, 0.001, p0, nrm); pts.push(T(p0.x, p0.y, p0.z)); } along(pts, 0.0062, M.deep);
      for (let i = 0; i < 9; i++){ const y = lerp(0.29, 0.43, i / 8); onCoat(0, y, 0.0058, p0, nrm); add(torso, block(0.012, 0.006, 0.004, 0.002, 0.001), M.pants, p0.x, p0.y - 0.27, p0.z).castShadow = false; }
      const top = []; for (let i = 0; i <= 4; i++){ const y = lerp(0.47, 0.522, i / 4); onCoat(0, y, 0.004, p0, nrm); top.push(T(p0.x, p0.y, p0.z)); } along(top, 0.0072, M.mint);
      onCoat(0, 0.474, 0.013, p0, nrm); const pull = G(torso, p0.x, p0.y - 0.27, p0.z); pull.rotation.x = 0.1; this.pull = pull;
      add(pull, block(0.03, 0.024, 0.015, 0.009, 0.004), M.mint, 0, 0.008, 0);
      const tabS = rrShape(0.029, 0.052, 0.0125); tabS.holes.push(new THREE.Path().absarc(0, -0.011, 0.0062, 0, TAU, true)); tabS.holes.push(new THREE.Path().absarc(0, 0.012, 0.0042, 0, TAU, true));
      const tab = new THREE.ExtrudeGeometry(tabS, {depth: 0.005, bevelEnabled: true, bevelSize: 0.0016, bevelThickness: 0.0016, bevelSegments: 2, curveSegments: 10}); add(pull, tab, M.mint, 0, -0.03, 0.004).rotation.x = -0.08; }
    // the hem is a roll of its own
    { const hem = new THREE.TorusGeometry(0.181, 0.024, 12, 56); hem.rotateX(Math.PI / 2); hem.scale(1, 1, COAT_Z); hem.computeVertexNormals(); add(torso, hem, M.jacket, 0, 0.262 - 0.27, 0); }
    // pocket seams, the badge, the little patch
    for (const s of [-1, 1]){ const pts = []; for (let i = 0; i <= 4; i++){ const k = i / 4; onCoat(s * lerp(0.5, 0.95, k), lerp(0.4, 0.33, k), 0.0005, p0, nrm); pts.push(T(p0.x, p0.y, p0.z)); } along(pts, 0.0028, M.deep); }
    { onCoat(-0.5, 0.468, 0.004, p0, nrm); const b = add(torso, new THREE.CylinderGeometry(0.024, 0.026, 0.014, 28), M.red, p0.x, p0.y - 0.27, p0.z); b.quaternion.setFromUnitVectors(_v.set(0, 1, 0), nrm); }
    { onCoat(0.52, 0.468, 0.003, p0, nrm); const b = add(torso, block(0.034, 0.016, 0.008, 0.004, 0.002), M.mint, p0.x, p0.y - 0.27, p0.z); b.quaternion.setFromUnitVectors(_v.set(0, 0, 1), nrm); }
    // the hood, bunched round the neck: thick behind the head, thinner as its two edges come down the chest to the zip
    { const pts = []; for (let i = 0; i <= 28; i++){ const c = lerp(-3.02, 3.02, i / 28), f = (1 - Math.cos(c)) / 2, y = lerp(0.592, 0.5, Math.pow(f, 1.7)), r = Math.max(0.122, coatR(y) * 0.95);
        pts.push(T(Math.sin(c) * r * 1.1, y, -Math.cos(c) * r * lerp(1.0, COAT_Z, f) - 0.008)); }
      const roll = sweep(pts, u => { const e = Math.min(u, 1 - u) * 2; return lerp(0.017, 0.043, sstep(0.02, 0.42, e)) * Math.sqrt(1 - Math.pow(1 - Math.min(1, e / 0.045), 2)) + 1e-4; }, 96, 16); add(torso, roll, M.jacket);
      add(torso, ell(0.142, 0.08, 0.088), M.jacket, 0, 0.556 - 0.27, -0.12); }
    // the tag on its clip, at the right hip
    { const hang = this.tag = G(torso, -0.118, 0.262 - 0.27, 0.142); const clip = new THREE.TorusGeometry(0.019, 0.006, 8, 24); clip.scale(0.8, 1.35, 1);
      add(hang, clip, M.mint, 0, -0.012, 0); const plate = G(hang, -0.004, -0.076, 0.004); plate.rotation.z = 0.12;
      add(plate, block(0.078, 0.082, 0.018, 0.012, 0.005), M.pants); add(plate, block(0.05, 0.054, 0.006, 0.006, 0.002), M.tag, 0, 0, 0.0085); }

    // ── arms: shoulder, elbow, hand ──
    this.arms = [-1, 1].map(s => {   // -1: the cat's right arm (on the left as you face it)
      const sh = G(torso, s * 0.166, 0.518 - 0.27, 0), up = add(sh, limb(0.05, 0.16), M.jacket), el = G(sh, 0, -0.118, 0), fore = add(el, limb(0.0455, 0.13), M.jacket);
      add(sh, new THREE.CylinderGeometry(0.0508, 0.0508, 0.011, 24, 1, true), M.mint, 0, -0.07, 0);    // the stripe on the sleeve
      const cuff = new THREE.TorusGeometry(0.0445, 0.0048, 8, 24); cuff.rotateX(Math.PI / 2); add(el, cuff, M.jacket, 0, -0.112, 0);
      const hand = G(el, 0, -0.132, 0); add(hand, ell(0.047, 0.043, 0.046, 22, 16), M.fur);
      // the pads show when the paw is turned to you
      const pads = G(hand); add(pads, ell(0.02, 0.016, 0.008, 14, 10), M.mint, 0, -0.004, -0.04);
      for (let i = -1; i <= 1; i++) add(pads, ell(0.0095, 0.0105, 0.006, 10, 8), M.mint, i * 0.02, -0.03 + Math.abs(i) * 0.006, -0.037);
      return {s, sh, el, hand}; });

    // ── legs ──
    this.legs = [-1, 1].map(s => { const hip = G(hips, s * 0.084, 0.0, 0); add(hip, limb(0.07, 0.235), M.pants);
      add(hip, ell(0.074, 0.047, 0.098, 24, 16), M.fur, s * 0.004, -0.222, 0.03);
      for (let i = -1; i <= 1; i++) add(hip, ell(0.02, 0.021, 0.024, 12, 10), M.fur, s * 0.004 + i * 0.037, -0.241, 0.098 - Math.abs(i) * 0.01);
      return {s, hip}; });

    // ── tail ──
    this.tail = new Tail(M.fur, M.mint); this.tail.group.position.set(0, 0.03, -0.125); hips.add(this.tail.group);

    // ── head ──
    const neck = this.neck = G(torso, 0, 0.575 - 0.27, 0); neck.rotation.order = 'YXZ';
    const head = this.head = G(neck, 0, 0.17, 0.012);
    { const hg = new THREE.SphereGeometry(1, 64, 48), P = hg.attributes.position;   // wider across the cheeks, a little flat underneath
      for (let i = 0; i < P.count; i++){ headAt(P.getX(i), P.getY(i), P.getZ(i), p0); P.setXYZ(i, p0.x, p0.y, p0.z); }
      hg.computeVertexNormals(); add(head, hg, M.fur); }
    // ears: thick, soft, each with a mint outline
    this.ears = [-1, 1].map(s => {
      const e = G(head, s * 0.152, 0.088, -0.014); e.rotation.order = 'ZYX'; const rest = {z: -s * 0.44, y: s * 0.3, x: -0.1}; e.rotation.set(rest.x, rest.y, rest.z);
      const tri = (w, h, lean, r) => { const sh = new THREE.Shape(), a = new THREE.Vector2(-w / 2, 0), b = new THREE.Vector2(w / 2, 0), c = new THREE.Vector2(lean, h), P = [a, b, c];
        for (let i = 0; i < 3; i++){ const p = P[i], q = P[(i + 1) % 3], o = P[(i + 2) % 3], d1 = q.clone().sub(p).normalize(), d0 = p.clone().sub(o).normalize();
          const s0 = p.clone().addScaledVector(d0, -r), s1 = p.clone().addScaledVector(d1, r); if (i === 0) sh.moveTo(s0.x, s0.y); else sh.lineTo(s0.x, s0.y); sh.quadraticCurveTo(p.x, p.y, s1.x, s1.y); }
        sh.closePath(); return sh; };
      const outer = new THREE.ExtrudeGeometry(tri(0.184, 0.236, s * 0.024, 0.052), {depth: 0.022, bevelEnabled: true, bevelSize: 0.024, bevelThickness: 0.024, bevelSegments: 10, curveSegments: 20}); outer.translate(0, 0, -0.011);
      add(e, outer, M.fur);
      const inShape = tri(0.14, 0.184, s * 0.019, 0.038), hole = tri(0.096, 0.126, s * 0.014, 0.024); const hp = new THREE.Path(hole.getPoints(8).map(p => new THREE.Vector2(p.x, p.y + 0.024))); inShape.holes.push(hp);
      const line = new THREE.ExtrudeGeometry(inShape, {depth: 0.006, bevelEnabled: true, bevelSize: 0.002, bevelThickness: 0.002, bevelSegments: 2, curveSegments: 10}); add(e, line, M.mint, 0, 0.026, 0.0285);
      const dark = new THREE.ShapeGeometry(tri(0.13, 0.172, s * 0.018, 0.035), 10); add(e, dark, M.deep, 0, 0.031, 0.0356);
      return {s, e, rest, tw: 0}; });
    // the plate on the forehead and the dash in it
    { const pts = [], w = 0.04, y0 = 0.056, y1 = 0.168, edge = rrShape(w * 2, y1 - y0, 0.016).getSpacedPoints(64).slice(0, 64);   // many steps: the head curves away under a long straight edge
      for (const p of edge){ onHead(p.x, p.y + (y0 + y1) / 2, 0.0011, p0, nrm); pts.push(p0.clone()); }
      const c = new THREE.CatmullRomCurve3(pts, true, 'catmullrom', 0.5); add(head, new THREE.TubeGeometry(c, 128, 0.0026, 6, true), M.line).castShadow = false;
      const fill = patch(0, (y0 + y1) / 2, edge.map(p => [p.x, p.y]), () => 0.0009, 10); fill.computeVertexNormals(); add(head, fill, M.seam).castShadow = false;
      onHead(0, 0.142, 0.002, p0, nrm); const dash = add(head, new THREE.CapsuleGeometry(0.0048, 0.03, 6, 10), M.mint, p0.x, p0.y, p0.z); dash.rotation.z = Math.PI / 2; }
    // eyes, lying on the face: a dark line round, the mint, a paler crescent, the tall pupil, a light. Round above and outside,
    // drawn to a point low and inside, and wide open.
    const ALMOND = [[0.061, 0.012], [0.044, 0.041], [0.008, 0.05], [-0.03, 0.04], [-0.053, 0.012], [-0.06, -0.022], [-0.034, -0.043], [0.006, -0.049], [0.043, -0.034]];
    this.eyes = [-1, 1].map(s => {
      const cx = s * 0.106, cy = -0.036; onHead(cx, cy, 0, p0, nrm); const eye = G(head, p0.x, p0.y, p0.z); eye.quaternion.setFromUnitVectors(_v.set(0, 0, 1), nrm);
      const inv = eye.quaternion.clone().invert(), at = p0.clone(), lid = G(eye);
      const lay = (ox, oy, ring, lift, mat, parent = lid) => { const g = patch(cx + ox, cy + oy, ring, lift); g.translate(-at.x, -at.y, -at.z); g.applyQuaternion(inv); g.computeVertexNormals(); const m = add(parent, g, mat); m.castShadow = false; return m; };
      const ring = outline(s > 0 ? ALMOND : ALMOND.map(p => [-p[0], p[1]]).reverse());
      lay(0, 0.002, ring.map(p => [p[0] * 1.13, p[1] * 1.14]), () => 0.0012, M.line);
      lay(0, 0, ring, k => 0.0022 + 0.0058 * (1 - k * k), M.eye);
      lay(-0.016, 0.004, oval(0.03, 0.034), k => 0.0064 + 0.0016 * (1 - k * k), M.iris);                               // the paler side, where the light comes from
      // the pupil is made where it rests, then slides in the eye's own plane to follow the look
      const pupil = G(lid); { const g = patch(cx + s * -0.002, cy, oval(0.0155, 0.034), k => 0.0096 + 0.0012 * (1 - k * k)); g.translate(-at.x, -at.y, -at.z); g.applyQuaternion(inv); g.computeVertexNormals(); add(pupil, g, M.pupil).castShadow = false; }
      lay(s * -0.002 - 0.005, 0.018, oval(0.0078, 0.0098, 18), () => 0.0122, M.shine); lay(s * -0.002 + 0.006, -0.02, oval(0.0034, 0.0034, 12), () => 0.012, M.shine);
      return {s, eye, lid, pupil}; });
    // nose, mouth, whiskers
    { const nose = patch(0, -0.079, outline([[-0.0235, 0.012], [-0.006, 0.0165], [0.006, 0.0165], [0.0235, 0.012], [0.012, -0.006], [0, -0.0155], [-0.012, -0.006]].reverse(), 30), k => 0.002 + 0.006 * (1 - k * k)); nose.computeVertexNormals(); add(head, nose, M.mint).castShadow = false;
      const stroke = (pts, r = 0.0044) => { const c = new THREE.CatmullRomCurve3(pts.map(([x, y]) => onHead(x, y, 0.0018, p0, nrm).clone()), false, 'catmullrom', 0.5); add(head, new THREE.TubeGeometry(c, 28, r, 8, false), M.mouth).castShadow = false; };
      stroke([[0, -0.094], [0, -0.102], [0, -0.109]]);                                                                    // from the nose down
      for (const s of [-1, 1]) stroke([[0, -0.109], [s * 0.012, -0.119], [s * 0.028, -0.118], [s * 0.04, -0.107]]);       // and up into a smile each side
      this.whiskers = []; for (const s of [-1, 1]) for (const i of [-0.5, 0.5]){ onHead(s * 0.172, -0.084 + i * 0.03, -0.002, p0, nrm); const w = G(head, p0.x, p0.y, p0.z); w.rotation.set(0, s * 0.42, s * (-0.08 + i * 0.2));
        const g = new THREE.CylinderGeometry(0.0042, 0.0016, 0.118, 8); g.rotateZ(Math.PI / 2); g.translate(s * 0.059, 0, 0); const m = add(w, g, M.whisk); m.castShadow = false; this.whiskers.push({w, s, i}); } }

    // what is too small to change the shape of the shadow casts none (the zip's teeth, the marks on the face): each would be one more thing drawn into the shadow map
    this.root.updateMatrixWorld(true);
    this.root.traverse(o => { if (!o.isMesh || !o.castShadow || o.frustumCulled === false) return; const g = o.geometry; if (!g.boundingSphere) g.computeBoundingSphere(); o.getWorldScale(p0); if (g.boundingSphere.radius * Math.max(p0.x, p0.y, p0.z) < 0.0276) o.castShadow = false; });

    // ── state ──
    this.t = Math.random() * 20; this.state = 'idle'; this.rest = 'idle'; this.facing = 0; this.faceTo = 0; this.twistA = 0; this.twistV = 0; this.held = false; this.brace = 0; this.braceV = 0; this.hop = 0; this.squash = 0; this.air = 0; this.wave = 0; this.gait = 0; this.phase = 0; this.speed = 0; this.pace = 0; this.dash = 0;
    this.think = 0; this.sad = 0; this.glad = 0; this.look = new THREE.Vector3(0, 0.75, 4); this.lookOn = 1; this.hy = 0; this.hp = 0; this.blink = 0; this.nextBlink = 1.5; this.nextTwitch = 3; this.lean = new THREE.Vector2(); this.night = 0;
    this.visible = true; this.pose(0);
  }
  // ── what it is asked to do ──
  setPet(){ return Promise.resolve(); }
  show(v){ this.root.visible = !!v; }
  play(name){ if (name === 'waving') this.hello(); else if (name === 'jumping') this.jump(); else this.setRest(name); }
  setRest(name){ this.rest = name; }
  // walking: speed in units a second along heading (a yaw); 0 stops. pace: how fast the desk really goes by under it; past a walk it runs
  go(speed, heading, pace = 0){ this.speed = speed; this.pace = pace; if (speed > 0.01 && heading != null) this.faceTo = heading; }
  face(yaw){ this.faceTo = yaw; }
  lookAt(v){ this.look.copy(v); }
  hello(){ if (this.reduced || this.waveTw) return; const tw = this.tweens;
    this.waveTw = tw.add(0.28, k => { this.wave = k; }, ease.out3, () => { this.waveTw = tw.add(1.25, () => {}, ease.lin, () => { this.waveTw = tw.add(0.4, k => { this.wave = 1 - k; }, ease.inOut, () => { this.wave = 0; this.waveTw = null; }); }); }); }
  jump(height = 0.55){ if (this.reduced || this.jumpTw) return; const tw = this.tweens;
    this.jumpTw = tw.add(0.17, k => { this.squash = 0.17 * Math.sin(k * Math.PI * 0.5); }, ease.lin, () => {
      this.jumpTw = tw.add(0.58, k => { this.hop = height * 4 * k * (1 - k); this.squash = lerp(0.17, -0.1, sstep(0, 0.25, k)) * (1 - sstep(0.8, 1, k)); this.air = Math.sin(k * Math.PI); }, ease.lin, () => {
        this.hop = 0; this.air = 0; this.jumpTw = tw.add(0.3, k => { this.squash = 0.15 * Math.sin(k * Math.PI) * (1 - k * 0.6); }, ease.lin, () => { this.squash = 0; this.jumpTw = null; }); }); }); }
  // Turned by hand, as a toy on a desk is: it goes round with the drag, and let go it swings back to where it was facing.
  twist(d){ this.held = true; this.twistA += d; this.twistV = 0; }
  letGo(){ this.held = false; this.twistA = wrap(this.twistA); if (this.reduced){ this.twistA = 0; this.twistV = 0; } }   // (turned more than once round, it comes back the short way)
  poke(){ if (this.reduced || this.jumpTw) return; this.tweens.add(0.5, k => { this.squash = 0.08 * Math.sin(k * Math.PI * 2) * (1 - k); }, ease.lin, () => { this.squash = 0; }); }
  // head top, middle, feet in the world: what the page's bubble, hit area and pill follow
  anchor(out, which){ const s = this.root.scale.y; out.copy(this.root.position);
    if (which === 'head') out.y += (this.hop + 1.05) * s; else if (which === 'mid') out.y += (this.hop + 0.5) * s; return out; }
  // ── one frame ──
  update(dt, camera){
    const R = this.reduced; this.t += R ? 0 : dt; const t = this.t;
    // which way the body faces: where it is walking, or what it was told
    this.facing += wrap(this.faceTo - this.facing) * (R ? 1 : 1 - Math.exp(-(this.speed > 0.01 ? 9 : 5.5) * dt));
    if (!this.held && (this.twistA !== 0 || this.twistV !== 0)){ this.twistV += (-70 * this.twistA - 9.5 * this.twistV) * dt; this.twistA += this.twistV * dt; if (R || (Math.abs(this.twistA) < 0.002 && Math.abs(this.twistV) < 0.02)){ this.twistA = 0; this.twistV = 0; } }
    this.root.rotation.y = this.facing + this.twistA;
    const moving = this.speed > 0.01 && !R; this.gait = R ? 0 : damp(this.gait, moving ? 1 : 0, moving ? 9 : 7, dt); this.dash = R ? 0 : damp(this.dash, moving ? clamp((this.pace - 4.5) / 5, 0, 1) : 0, 6, dt); if (this.gait > 0.002) this.phase += dt * (5.2 + this.speed * 3.4 + this.dash * 3);
    // brace: about to jump, and knowing it (the last second of a countdown): down a little on its legs, arms back
    this.braceV = R ? 0 : damp(this.braceV, this.brace, this.brace ? 5 : 10, dt);
    this.think = damp(this.think, this.rest === 'waiting' && !moving ? 1 : 0, 5, dt); this.sad = damp(this.sad, this.rest === 'failed' && !moving ? 1 : 0, 4, dt);
    // what it looks at, in its own frame: the head takes most of the turn, the chest a little, the eyes the rest
    _v.copy(this.look).sub(_v2.copy(this.root.position).setY(this.root.position.y + 0.75 * this.root.scale.y)); const yawTo = Math.atan2(_v.x, _v.z), dist = Math.hypot(_v.x, _v.z);
    let ry = clamp(wrap(yawTo - this.facing - this.twistA), -1.15, 1.15) * this.lookOn, rp = clamp(-Math.atan2(_v.y, Math.max(0.2, dist)), -0.6, 0.55) * this.lookOn;
    ry += this.lean.x * 0.32; rp -= this.lean.y * 0.2; ry *= 1 - this.gait * 0.7; rp = rp * (1 - this.gait * 0.6) + this.sad * 0.5 - this.think * 0.16;
    this.hy = R ? ry : damp(this.hy, ry, 7, dt); this.hp = R ? rp : damp(this.hp, rp, 7, dt);
    if (!R){ this.nextBlink -= dt; if (this.nextBlink < 0){ this.nextBlink = 2.2 + Math.random() * 3.6; this.blinkT = 0.16; } if (this.blinkT > 0) this.blinkT -= dt;
      this.nextTwitch -= dt; if (this.nextTwitch < 0){ this.nextTwitch = 2.5 + Math.random() * 5; const e = this.ears[Math.random() < 0.5 ? 0 : 1]; this.tweens.add(0.34, k => { e.tw = Math.sin(k * Math.PI) * (1 - k * 0.3); }, ease.lin, () => { e.tw = 0; }); } }
    this.pose(dt);
  }
  // every joint from the numbers above
  pose(){
    const t = this.t, g = this.gait, ph = this.phase, sw = Math.sin(ph), air = Math.max(this.air, this.airExt || 0), wave = this.wave, th = this.think, sad = this.sad, R = this.reduced;
    const breath = R ? 0 : Math.sin(t * 1.9), shift = R ? 0 : Math.sin(t * 0.62);
    // da: running. Longer in the stride, lower in the chest, more spring in the step
    const br = this.braceV, sq = this.squash + br * 0.1, da = this.dash, bob = Math.abs(Math.cos(ph)) * (0.022 + 0.055 * da) * g;
    this.body.position.y = this.hop + bob; this.body.scale.set(1 + sq * 0.55, 1 - sq, 1 + sq * 0.55);
    this.hips.position.x = shift * 0.006 * (1 - g); this.hips.rotation.z = shift * 0.018 * (1 - g) + sw * 0.05 * g; this.hips.rotation.y = sw * 0.14 * g;
    const T = this.torso; T.rotation.x = g * (0.14 + 0.2 * da) + sad * 0.12 - air * 0.1 + this.hp * 0.12 + br * 0.1; T.rotation.y = this.hy * 0.18 - sw * 0.2 * g; T.rotation.z = -shift * 0.014 * (1 - g);
    T.scale.set(1 + breath * 0.008, 1 + breath * 0.012, 1 + breath * 0.014);
    const N = this.neck; N.rotation.y = this.hy * 0.8; N.rotation.x = this.hp * 0.85 - g * (0.08 + 0.15 * da); N.rotation.z = -this.hy * 0.1 + th * 0.16 + shift * 0.012 + wave * -0.1; N.position.y = 0.575 - 0.27 + breath * 0.003;
    // arms. raise: out to the side; swing: forward; bend: the elbow; twist: the paw turned to the camera
    this.arms.forEach(a => { const s = a.s, lead = s > 0;   // the cat's left paw is the one that waves
      let raise = 0.46 * (1 - g * 0.5) + air * 1.7, swing = -0.1 * (1 - g) - s * sw * (0.62 + 0.38 * da) * g + air * 0.2, bend = 0.3 + g * (0.75 + 0.3 * da) + air * 0.25, inw = 0.78 * (1 - g) * (1 - air), turn = air;
      if (lead){ raise = lerp(raise, 2.55, wave); swing = lerp(swing, 0.15, wave); bend = lerp(bend, 0.12, wave); inw = lerp(inw, -0.5 + Math.sin(t * 13) * 0.34, wave); turn = Math.max(turn, wave); }
      // thinking: the right paw comes up to the chin, the left holds its elbow
      if (th > 0.001){ if (!lead){ raise = lerp(raise, 0.2, th); swing = lerp(swing, 1.12, th); bend = lerp(bend, 2.25, th); inw = lerp(inw, 0.55, th); } else { raise = lerp(raise, 0.12, th); swing = lerp(swing, 0.5, th); bend = lerp(bend, 1.5, th); inw = lerp(inw, 1.0, th); } }
      raise = lerp(raise, 0.16, sad); bend = lerp(bend, 0.12, sad); inw = lerp(inw, 0.05, sad);
      if (br > 0.001){ swing = lerp(swing, -0.42, br * 0.7); bend = lerp(bend, 0.85, br * 0.7); }
      a.sh.rotation.set(-swing, 0, s * raise); a.el.rotation.set(-bend, 0, -s * inw); a.hand.rotation.y = lerp(0, Math.PI, turn) * 1; });
    this.legs.forEach(l => { const s = l.s; l.hip.rotation.x = -s * sw * (0.62 + 0.26 * da) * g - air * 0.45; l.hip.rotation.z = s * (0.085 + air * 0.2); l.hip.position.y = Math.max(0, s * Math.cos(ph)) * (0.02 + 0.03 * da) * g; });
    this.ears.forEach(e => { e.e.rotation.set(e.rest.x - sad * 0.25 + air * 0.12, e.rest.y, e.rest.z - e.s * (e.tw * 0.26 + sad * 0.42) + (R ? 0 : Math.sin(t * 0.9 + e.s) * 0.012)); });
    const bl = this.blinkT > 0 ? Math.sin(clamp(this.blinkT / 0.16, 0, 1) * Math.PI) : 0, open = Math.max(0.06, 1 - bl - sad * 0.25 - th * 0.08);
    this.eyes.forEach(e => { e.lid.scale.y = open; e.pupil.position.x = clamp(this.hy * 0.012 + this.lean.x * 0.004, -0.011, 0.011); e.pupil.position.y = clamp(-this.hp * 0.01, -0.006, 0.006); });
    this.whiskers.forEach(w => { w.w.rotation.z = w.s * (-0.08 + w.i * 0.2) + (R ? 0 : Math.sin(t * 2.1 + w.i) * 0.02) - w.s * sad * 0.25; });
    this.tag.rotation.z = (R ? 0 : Math.sin(t * 1.4) * 0.04) + sw * 0.3 * g; this.tag.rotation.x = Math.cos(ph) * 0.2 * g - air * 0.5;
    this.tail.update(t, R ? 0 : 1 + g * 1.4 + wave * 1.2, g * 0.6 + air * 1.1 + wave * 0.5 - sad * 0.5 + da * 0.5);
    const glow = 0.12 + this.night * 0.9; this.mats.mint.emissiveIntensity = 0.12 + this.night * 0.68; this.mats.eye.emissiveIntensity = glow * 1.3;
    this.mats.mint.color.setHex(COL.mint).lerp(_burn, this.burn || 0); this.mats.mint.emissive.copy(this.mats.mint.color);   // spending fast: its trim runs hot
  }
  dispose(){ this.root.traverse(o => { if (o.geometry) o.geometry.dispose(); }); for (const k in this.mats) this.mats[k].dispose(); this.grain.dispose(); }
}
