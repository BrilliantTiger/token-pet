// The desk: the one place the whole page happens in. A cream surface with no horizon, a dark felt cutting mat under every
// stop, a measured line from mat to mat, three lights with one shadow, and at night a pool of lamp light that stays with the pet.
import * as THREE from 'three';
import {lerp, drawn, FONT, INK, ink, untone, UNTONE} from './kit.js';

// where the pet stands for each part of the page: [x along the desk, z]. One unit is about 10 cm; the pet is one unit tall.
export const STATIONS = {hero: [0, 0], providers: [10, 0.4], usage: [20, 0], reset: [30, -0.2], alerts: [40, 0.5], connect: [50, 0],
  pets: [60, 1.6], walk: [70, 0.5], releases: [80, 0], download: [90, 0]};
export const ORDER = Object.keys(STATIONS);
// the mat under each stop, from where the pet stands: [centre x, centre z, half width, half depth]
export const PADS = {hero: [1.075, -0.75, 2.875, 2.5], providers: [1.1, -0.05, 2.3, 1.9], usage: [0, 0, 2.55, 2.55], reset: [-1.0, -0.7, 2.5, 2.3],
  alerts: [1.375, -1.15, 3.725, 2.6], connect: [1.2, -0.15, 2.3, 1.8], pets: [0.25, -1.48, 2.65, 2.9], walk: [0.25, -1.25, 2.65, 2.65],
  releases: [0.85, -0.3, 2.25, 1.8], download: [0.875, -0.5, 2.625, 2.1]};
// a mat's number is printed in its front left corner; where the pill would cover that, somewhere it can be read: [x, z] from the stop
const MARKS = {hero: [-0.8, -2.45], providers: [2.45, 1.2], download: [2.15, 0.84]};
const PAD_R = '0.3';

const _c = new THREE.Color(), _c2 = new THREE.Color();

function softEnvironment(renderer){
  // three soft boxes and a warm room: enough for the gloss on ceramic and glass, with no image to download
  const pm = new THREE.PMREMGenerator(renderer), s = new THREE.Scene(), g = new THREE.BoxGeometry();
  const room = new THREE.Mesh(g, new THREE.MeshBasicMaterial({color: 0x4a463f, side: THREE.BackSide})); room.scale.setScalar(24); s.add(room);
  const lamp = (x, y, z, sx, sy, sz, v) => { const m = new THREE.Mesh(g, new THREE.MeshBasicMaterial({color: new THREE.Color(v, v * 0.97, v * 0.91)}));
    m.position.set(x, y, z); m.scale.set(sx, sy, sz); s.add(m); };
  lamp(-7, 8, 5, 7, 0.2, 7, 16); lamp(9, 5, -7, 0.2, 6, 8, 6); lamp(0, 11, 0, 16, 0.2, 16, 1.1);
  const rt = pm.fromScene(s, 0.04); pm.dispose(); g.dispose();
  return rt;
}

export class Desk {
  constructor(renderer, q){
    this.q = q; this.group = new THREE.Group(); this.group.name = 'desk';
    this.env = softEnvironment(renderer);
    this.pool = {uPool: {value: new THREE.Vector4(0, 0, 5.5, 0)}};   // x, z, radius, amount
    const pooled = m => { m.onBeforeCompile = sh => {   // night: light falls off away from the pet
      sh.uniforms.uPool = this.pool.uPool;
      sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nvarying vec3 vPoolPos;')
        .replace('#include <worldpos_vertex>', '#include <worldpos_vertex>\nvec4 poolAt = vec4(transformed, 1.0);\n#ifdef USE_INSTANCING\npoolAt = instanceMatrix * poolAt;\n#endif\nvPoolPos = (modelMatrix * poolAt).xyz;');
      sh.fragmentShader = sh.fragmentShader.replace('#include <common>', '#include <common>\nuniform vec4 uPool; varying vec3 vPoolPos;')
        .replace('#include <dithering_fragment>', 'float pd = distance(vPoolPos.xz, uPool.xy); gl_FragColor.rgb *= mix(1.0, 0.1 + 0.9 * smoothstep(uPool.z, uPool.z * 0.22, pd), uPool.w);\n#include <dithering_fragment>');
    }; return m; };
    this.pooled = pooled;
    // The floor is the page's background colour wherever you look, so there is no horizon and the page's type sits on it as
    // on paper. What changes it: shadow, a pool of light near the pet, the mats, and the line that runs from mat to mat.
    const first = STATIONS.hero[0], last = STATIONS.download[0];
    const pads = ORDER.map(k => new THREE.Vector4(STATIONS[k][0] + PADS[k][0], STATIONS[k][1] + PADS[k][1], PADS[k][2], PADS[k][3]));
    // how much of each mat is rolled out (0..1), and the edge it is rolled out from (-1 its left, 1 its right)
    this.padOn = ORDER.map(() => new THREE.Vector2(1, -1));
    const col = () => ({value: new THREE.Color()});
    this.floorU = {uBg: col(), uLit: col(), uInk: col(), uShade: col(), uPad: col(), uPadLit: col(), uPadInk: col(), uPadShade: {value: 0.42},
      uPool: this.pool.uPool, uPads: {value: pads}, uPadOn: {value: this.padOn}, uTrack: {value: new THREE.Vector3(1.35, first, last)}};
    this.surfaceMat = new THREE.ShadowMaterial(); this.surfaceMat.transparent = false; this.surfaceMat.fog = false;
    this.surfaceMat.onBeforeCompile = sh => { Object.assign(sh.uniforms, this.floorU);
      sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nvarying vec3 vPoolPos;')
        .replace('#include <worldpos_vertex>', '#include <worldpos_vertex>\nvPoolPos = (modelMatrix * vec4(transformed, 1.0)).xyz;');
      sh.fragmentShader = sh.fragmentShader.replace('#include <common>', '#include <common>\nuniform vec3 uBg, uLit, uInk, uShade, uPad, uPadLit, uPadInk, uTrack; uniform float uPadShade; uniform vec4 uPool; uniform vec4 uPads[10]; uniform vec2 uPadOn[10]; varying vec3 vPoolPos;\n' + UNTONE)
        .replace(/gl_FragColor\s*=\s*vec4\(\s*color\s*,[^;]*;/, [
          'vec2 pp = vPoolPos.xz; float pd = distance(pp, uPool.xy), pool = smoothstep(uPool.z, uPool.z * 0.1, pd);',
          'float sd = 1e3; vec2 loc = vec2(0.0);',
          'for (int i = 0; i < 10; i++){ vec2 on = uPadOn[i]; if (on.x < 0.004) continue; vec4 p = uPads[i]; float hw = p.z * on.x; vec2 q = abs(pp - vec2(p.x + on.y * (p.z - hw), p.y)) - vec2(hw, p.w) + ' + PAD_R + '; float d = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - ' + PAD_R + '; if (d < sd){ sd = d; loc = pp - p.xy + p.zw; } }',
          'vec2 fw = max(fwidth(pp), vec2(1e-4)); float aa = max(fw.x, fw.y), onPad = 1.0 - smoothstep(-aa, aa, sd);',
          // printed on a mat: a 5 cm grid, and a line just inside its edge
          'vec2 gd = abs(fract(loc / 0.5 + 0.5) - 0.5) * 0.5;',
          'float grid = max((1.0 - smoothstep(0.0, fw.x * 1.3, gd.x)) * clamp(0.02 / fw.x, 0.0, 1.0), (1.0 - smoothstep(0.0, fw.y * 1.3, gd.y)) * clamp(0.02 / fw.y, 0.0, 1.0));',
          'float print = max(grid * 0.24 * step(sd, -0.2), (1.0 - smoothstep(0.0, aa * 1.4, abs(sd + 0.2))) * 0.55);',
          // the measured line the pet runs along
          'float tz = pp.y - uTrack.x, td = abs(fract(pp.x / 0.25 + 0.5) - 0.5) * 0.25, whole = step(abs(fract(pp.x + 0.5) - 0.5), 0.01);',
          'float tick = (1.0 - smoothstep(0.0, fw.x * 1.3, td)) * clamp(0.03 / fw.x, 0.0, 1.0) * step(0.0, tz) * step(tz, mix(0.07, 0.17, whole));',
          'float track = max(tick, 1.0 - smoothstep(0.0, fw.y * 1.3, abs(tz))) * step(uTrack.y, pp.x) * step(pp.x, uTrack.z) * (1.0 - onPad) * smoothstep(3.4, 1.3, abs(pp.x - uPool.x));',
          'vec3 desk = mix(mix(uBg, uLit, pool), uInk, track * 0.2);',
          'desk *= 1.0 - (1.0 - smoothstep(0.0, 0.13, sd)) * (1.0 - onPad) * 0.15;',   // a mat has some thickness: it shades the desk along its edge
          'vec3 pad = mix(mix(uPad, uPadLit, pool), uPadInk, print);',
          'float sh = (1.0 - getShadowMask()) * smoothstep(16.0, 7.0, pd);',
          'vec3 col = mix(desk * mix(vec3(1.0), uShade, sh), pad * mix(1.0, uPadShade, sh), onPad);',
          'gl_FragColor = vec4(untone(col), 1.0);'].join('\n')); };
    const surface = new THREE.Mesh(new THREE.PlaneGeometry(700, 700), this.surfaceMat); surface.rotation.x = -Math.PI / 2; surface.position.x = 45; surface.receiveShadow = true;
    this.group.add(surface);
    // each mat carries its stop's number, as the page's own index does
    this.marks = ORDER.map((key, i) => { const st = STATIONS[key], p = PADS[key];
      const tex = drawn(256, 168, g => { g.fillStyle = '#fff'; g.font = '700 150px ' + FONT.display; g.textBaseline = 'alphabetic'; g.fillText(String(i).padStart(2, '0'), 4, 140); }, {aniso: 8});
      const m = new THREE.Mesh(new THREE.PlaneGeometry(1.28, 0.84), new THREE.MeshBasicMaterial({map: tex, transparent: true, depthWrite: false, fog: false}));
      const at = MARKS[key] || [p[0] - p[2] + 1.0, p[1] + p[3] - 0.76]; m.rotation.x = -Math.PI / 2; m.position.set(st[0] + at[0], 0.004, st[1] + at[1]); m.renderOrder = 0; this.group.add(m); return m; });
    this.hemi = new THREE.HemisphereLight(0xFFF7EA, 0xD9CFBB, 0.6);
    this.key = new THREE.DirectionalLight(0xFFF0DA, 3); this.key.castShadow = true;
    const sh = this.key.shadow; sh.mapSize.set(q.shadow, q.shadow); sh.camera.near = 1; sh.camera.far = 36; sh.bias = -0.0004; sh.normalBias = 0.03; sh.radius = 6; sh.blurSamples = q.tier > 0 ? 14 : 8;
    Object.assign(sh.camera, {left: -9, right: 9, top: 9, bottom: -9}); sh.camera.updateProjectionMatrix();
    this.rim = new THREE.DirectionalLight(0xCFE3FF, 0.6);
    this.group.add(this.hemi, this.key, this.key.target, this.rim, this.rim.target);
    this.keyDir = new THREE.Vector3(-0.68, 0.56, 0.48).normalize(); this.rimDir = new THREE.Vector3(0.62, 0.42, -0.66).normalize();
    // motes in the light: they give the air some depth, and the camera something to move past
    const n = q.dust, pos = new Float32Array(n * 3), seed = new Float32Array(n);
    for (let i = 0; i < n; i++){ pos[i * 3] = (Math.random() - 0.5) * 22; pos[i * 3 + 1] = Math.random() * 5 + 0.15; pos[i * 3 + 2] = (Math.random() - 0.5) * 12; seed[i] = Math.random(); }
    const dg = new THREE.BufferGeometry(); dg.setAttribute('position', new THREE.BufferAttribute(pos, 3)); dg.setAttribute('aSeed', new THREE.BufferAttribute(seed, 1));
    this.dustU = {uTime: {value: 0}, uCenter: {value: new THREE.Vector3()}, uColor: {value: new THREE.Color(1, 1, 1)}, uSize: {value: 1}, uAlpha: {value: 0.5}};
    this.dust = new THREE.Points(dg, new THREE.ShaderMaterial({uniforms: this.dustU, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
      vertexShader: ['uniform float uTime, uSize; uniform vec3 uCenter; attribute float aSeed; varying float vA;',
        'void main(){ vec3 p = position; p.y += sin(uTime * 0.25 + aSeed * 40.0) * 0.25; p.x += cos(uTime * 0.18 + aSeed * 31.0) * 0.3;',
        '  p.x = uCenter.x + mod(p.x - uCenter.x + 11.0, 22.0) - 11.0;',   // the cloud travels with the camera
        '  vec4 mv = modelViewMatrix * vec4(p, 1.0); gl_Position = projectionMatrix * mv;',
        '  gl_PointSize = uSize * (0.6 + aSeed) * 60.0 / -mv.z; vA = (0.35 + 0.65 * fract(aSeed * 7.3)) * smoothstep(5.2, 2.2, distance(p.xz, uCenter.xz)); }'].join('\n'),
      fragmentShader: 'uniform vec3 uColor; uniform float uAlpha; varying float vA; void main(){ float d = length(gl_PointCoord - 0.5); float a = smoothstep(0.5, 0.08, d); gl_FragColor = vec4(uColor * a * vA * uAlpha, 1.0); }'}));
    this.dust.frustumCulled = false; this.dust.renderOrder = 4; this.group.add(this.dust);
    this.bg = new THREE.Color(INK.day.bg); this.fog = new THREE.Fog(INK.day.bg, 13, 44);
  }
  // night 0..1, lamp 0..1 (how much of the night's warm lamp is on), the point the light follows, the pixel ratio
  update(t, night, lamp, focus, dpr){
    ink(this.bg, 'bg', night); untone(this.bg); this.fog.color.copy(this.bg); this.fog.near = lerp(16, 10, night); this.fog.far = lerp(52, 32, night);
    const U = this.floorU; ink(U.uBg.value, 'bg', night); ink(U.uInk.value, 'ink', night);
    U.uLit.value.setHex(0xF7F3EA).lerp(_c.setHex(0x121A16).lerp(_c2.setHex(0x2B2318), lamp), night);
    U.uShade.value.setRGB(0.56, 0.52, 0.47).lerp(_c.setRGB(0.3, 0.29, 0.27), night);
    U.uPad.value.setHex(0x24392F).lerp(_c.setHex(0x0B110E), night);
    U.uPadLit.value.setHex(0x2B4539).lerp(_c.setHex(0x101A15).lerp(_c2.setHex(0x27301F), lamp), night);
    U.uPadInk.value.setHex(0xE9E3D3).lerp(_c.setHex(0x93A092), night); U.uPadShade.value = lerp(0.42, 0.3, night);
    this.hemi.intensity = lerp(0.6, 0.06, night); this.hemi.color.setHex(0xFFF7EA).lerp(_c.setHex(0x9FB4C8), night); this.hemi.groundColor.setHex(0xD9CFBB).lerp(_c.setHex(0x1A1814), night);
    this.key.intensity = lerp(3.0, lerp(0.04, 1.5, lamp), night); this.key.color.setHex(0xFFF0DA).lerp(_c.setHex(0xFFCB8E), night);
    this.rim.intensity = lerp(0.6, 1.0, night); this.rim.color.setHex(0xCFE3FF).lerp(_c.setHex(0x3BE0A6), night);
    this.key.target.position.copy(focus); this.key.position.copy(focus).addScaledVector(this.keyDir, 16);
    this.rim.target.position.copy(focus); this.rim.position.copy(focus).addScaledVector(this.rimDir, 12);
    this.pool.uPool.value.set(focus.x, focus.z, lerp(11, lerp(4.2, 4.8, lamp), night), night);
    this.marks.forEach((m, i) => { const k = Math.min(1, Math.max(0, (this.padOn[i].x - 0.8) / 0.2)); m.visible = k > 0.01; m.material.color.copy(U.uPadInk.value); m.material.opacity = lerp(0.4, 0.3, night) * k; });
    this.dustU.uTime.value = t; this.dustU.uCenter.value.copy(focus); this.dustU.uSize.value = dpr;
    this.dustU.uColor.value.setHex(0xFFF3DC).lerp(_c.setHex(0x9FF5D4), night); this.dustU.uAlpha.value = lerp(0.08, 0.2, night);
  }
  dispose(){ this.env.dispose(); }
}
