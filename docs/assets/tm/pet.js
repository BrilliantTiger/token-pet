// A pet as a lit relief: the cut-out picture pushed out into a front shell and a back shell, with a card between them that closes the outline.
// Light, rim and the pet-shaped shadow are computed live, so it stands in the scene instead of lying on it.
import {THREE} from './core.js';
const HMAX = 0.27;   // the relief's blue 1.0 is this fraction of the pet's height: make_site_sprites.py writes the pictures for the same number
const loader = new THREE.TextureLoader(), cache = {};
const load = u => cache[u] || (cache[u] = new Promise((res, rej) => loader.load(u, res, undefined, rej)));
const VERT = `uniform sampler2D uRelief, uColor; uniform float uDepth, uSide, uBreath, uSquash; varying vec2 vUv; varying vec3 vW; varying mat3 vM;
void main(){ vUv = uv; vM = mat3(modelMatrix); float h = texture2D(uRelief, uv).b * smoothstep(0.5, 0.97, texture2D(uColor, uv).a); vec3 p = position; p.z += uSide * h * uDepth;
  float up = smoothstep(0.05, 1.0, uv.y); p.y *= 1.0 + uBreath * 0.014 * up; p.x *= 1.0 - uBreath * 0.006 * up; p.y *= 1.0 + uSquash; p.x *= 1.0 - uSquash * 0.5; p.z *= 1.0 - uSquash * 0.5;
  vec4 w = modelMatrix * vec4(p, 1.0); vW = w.xyz; gl_Position = projectionMatrix * viewMatrix * w; }`;
const FRAG = `uniform sampler2D uColor, uRelief; uniform vec3 uL, uLc, uAmb, uRim; uniform float uSide, uCard, uGain, uFade; varying vec2 vUv; varying vec3 vW; varying mat3 vM;
void main(){ vec4 c = texture2D(uColor, vUv); float cut = uCard > 0.5 ? 0.34 : 0.52; float fw = fwidth(c.a) * 0.75; float a = smoothstep(cut - fw, cut + fw, c.a) * uFade; if (a < 0.01) discard;
  vec3 r = texture2D(uRelief, vUv).rgb; vec2 n2 = r.rg * 2.0 - 1.0; float nz = sqrt(max(1.0 - dot(n2, n2), 0.03));
  vec3 N = normalize(vM * vec3(n2, nz * (uCard > 0.5 ? 1.0 : uSide))); vec3 V = normalize(cameraPosition - vW); if (dot(N, V) < -0.2) N = -N; vec3 L = normalize(uL);
  vec3 base = pow(c.rgb, vec3(2.2)); float ndl = dot(N, L); float diff = smoothstep(-0.45, 0.95, ndl);
  vec3 col = base * (uAmb + uLc * diff); float fres = pow(1.0 - max(dot(N, V), 0.0), 3.0); col += uRim * fres * (0.25 + 0.75 * max(ndl, 0.0));
  vec3 H = normalize(L + V); col += uLc * pow(max(dot(N, H), 0.0), 70.0) * 0.10 * smoothstep(0.15, 0.5, nz); if (uSide < 0.0) col *= 0.82;
  gl_FragColor = vec4(pow(col * uGain, vec3(1.0 / 2.2)), a); }`;
const DEPTH_V = 'varying vec2 vUv; varying vec2 vZW; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); vZW = gl_Position.zw; }';
const DEPTH_F = '#include <packing>\nuniform sampler2D uColor; varying vec2 vUv; varying vec2 vZW; void main(){ if (texture2D(uColor, vUv).a < 0.5) discard; gl_FragColor = packDepthToRGBA(0.5 * vZW.x / vZW.y + 0.5); }';
// small: the 192 px pair, for a pet that is only ever seen tiny
export async function loadPet(name, small, base = 'assets/pets/') { const s = small ? '-s.webp' : '.webp', [color, relief] = await Promise.all([load(base + name + '-color' + s), load(base + name + '-relief' + s)]); color.anisotropy = 8; relief.minFilter = THREE.LinearFilter; relief.generateMipmaps = false; return {color, relief}; }
// height in world units; the feet are at y = 0. set(name) swaps the character in place.
export async function makePet(name, height, o = {}) {
  let tx = await loadPet(name, o.small); const g = new THREE.Group(), mats = [], meshes = [];
  const build = () => { const asp = tx.color.image.width / tx.color.image.height, rows = o.rows || 100, geo = new THREE.PlaneGeometry(height * asp, height, Math.round(rows * asp), rows); geo.translate(0, height / 2, 0); return geo; };
  let geo = build();
  for (const side of [1, -1, 0]) {
    const mat = new THREE.ShaderMaterial({vertexShader: VERT, fragmentShader: FRAG, side: THREE.DoubleSide, alphaToCoverage: true, toneMapped: false,
      uniforms: {uColor: {value: tx.color}, uRelief: {value: tx.relief}, uDepth: {value: height * HMAX}, uSide: {value: side}, uCard: {value: side === 0 ? 1 : 0}, uBreath: {value: 0}, uSquash: {value: 0}, uGain: {value: 1}, uFade: {value: 1},
        uL: {value: new THREE.Vector3(-0.3, 0.6, 0.75)}, uLc: {value: new THREE.Color(0.6, 0.58, 0.54)}, uAmb: {value: new THREE.Color(0.64, 0.65, 0.67)}, uRim: {value: new THREE.Color(0.1, 0.1, 0.11)}}});
    mat.map = tx.color;   // the shadow pass reads the cut-out from here
    const m = new THREE.Mesh(geo, mat); m.castShadow = o.cast !== false; m.frustumCulled = false;
    m.customDepthMaterial = new THREE.ShaderMaterial({uniforms: {uColor: {value: tx.color}}, side: THREE.DoubleSide, vertexShader: DEPTH_V, fragmentShader: DEPTH_F});
    g.add(m); mats.push(mat); meshes.push(m);
  }
  g.userData = {name, mats, height,
    uni(k, v) { for (const m of mats) m.uniforms[k].value = v; },
    light(v) { for (const m of mats) m.uniforms.uL.value.copy(v); },
    async set(n) { if (n === g.userData.name) return; tx = await loadPet(n, o.small); g.userData.name = n; const old = geo; geo = build(); for (const m of meshes) { m.geometry = geo; m.material.uniforms.uColor.value = tx.color; m.material.uniforms.uRelief.value = tx.relief; m.material.map = tx.color; m.customDepthMaterial.uniforms.uColor.value = tx.color; } old.dispose(); }};
  return g;
}
