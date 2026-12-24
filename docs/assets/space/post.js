// The picture's last step: the room is drawn in linear light into a float target, its bright parts are blurred into a glow
// (a dual-filter chain, cheap enough for a phone), and both are bent onto the screen by a tone curve that keeps a light's colour.
import * as THREE from 'three';

const VS = 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }';
const BRIGHT = `
uniform sampler2D tSrc; uniform float uThr; uniform float uKnee; varying vec2 vUv;
void main(){ vec4 s = texture2D(tSrc, vUv); float l = max(s.r, max(s.g, s.b)); float w = smoothstep(uThr, uThr + uKnee, l);
  gl_FragColor = vec4(min(s.rgb, vec3(24.0)) * w, 1.0); }`;
const DOWN = `
uniform sampler2D tSrc; uniform vec2 uHalf; varying vec2 vUv;
void main(){ vec3 s = texture2D(tSrc, vUv).rgb * 4.0;
  s += texture2D(tSrc, vUv - uHalf).rgb; s += texture2D(tSrc, vUv + uHalf).rgb;
  s += texture2D(tSrc, vUv + vec2(uHalf.x, -uHalf.y)).rgb; s += texture2D(tSrc, vUv - vec2(uHalf.x, -uHalf.y)).rgb;
  gl_FragColor = vec4(s / 8.0, 1.0); }`;
const UP = `
uniform sampler2D tSrc; uniform vec2 uHalf; uniform float uGain; varying vec2 vUv;
void main(){ vec3 s = texture2D(tSrc, vUv + vec2(-uHalf.x * 2.0, 0.0)).rgb;
  s += texture2D(tSrc, vUv + vec2(-uHalf.x, uHalf.y)).rgb * 2.0; s += texture2D(tSrc, vUv + vec2(0.0, uHalf.y * 2.0)).rgb;
  s += texture2D(tSrc, vUv + vec2(uHalf.x, uHalf.y)).rgb * 2.0; s += texture2D(tSrc, vUv + vec2(uHalf.x * 2.0, 0.0)).rgb;
  s += texture2D(tSrc, vUv + vec2(uHalf.x, -uHalf.y)).rgb * 2.0; s += texture2D(tSrc, vUv + vec2(0.0, -uHalf.y * 2.0)).rgb;
  s += texture2D(tSrc, vUv + vec2(-uHalf.x, -uHalf.y)).rgb * 2.0;
  gl_FragColor = vec4(s / 12.0 * uGain, 1.0); }`;
const FINAL = `
uniform sampler2D tScene; uniform sampler2D tBloom; uniform float uBloom; uniform float uExposure; uniform float uFade; uniform float uTime; varying vec2 vUv;
float aces(float x){ return clamp((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0.0, 1.0); }
float hash(vec2 p){ return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
void main(){ vec3 c = (texture2D(tScene, vUv).rgb + texture2D(tBloom, vUv).rgb * uBloom) * uExposure;
  float m = max(c.r, max(c.g, c.b)); c = mix(c, vec3(m), smoothstep(3.0, 16.0, m) * 0.5); m = max(max(c.r, max(c.g, c.b)), 0.00001); c *= aces(m) / m;
  vec2 q = vUv - 0.5; c *= 1.0 - dot(q, q) * 0.5;
  c = pow(c, vec3(1.0 / 2.2)) + (hash(gl_FragCoord.xy + fract(uTime) * 61.0) - 0.5) / 255.0;
  gl_FragColor = vec4(c * uFade, 1.0); }`;

export function makePost(renderer, opt = {}) {
  const levels = opt.levels || 5;
  const tri = new THREE.BufferGeometry();
  tri.setAttribute('position', new THREE.BufferAttribute(new Float32Array([-1, -1, 0, 3, -1, 0, -1, 3, 0]), 3));
  tri.setAttribute('uv', new THREE.BufferAttribute(new Float32Array([0, 0, 2, 0, 0, 2]), 2));
  const quad = new THREE.Mesh(tri); quad.frustumCulled = false;
  const qs = new THREE.Scene(); qs.add(quad);
  const qc = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
  const mat = (fs, u, add) => new THREE.ShaderMaterial({vertexShader: VS, fragmentShader: fs, uniforms: u, depthTest: false, depthWrite: false,
    blending: add ? THREE.CustomBlending : THREE.NoBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, blendEquation: THREE.AddEquation});
  const mBright = mat(BRIGHT, {tSrc: {value: null}, uThr: {value: 1.0}, uKnee: {value: 0.9}});
  const mDown = mat(DOWN, {tSrc: {value: null}, uHalf: {value: new THREE.Vector2()}});
  const mUp = mat(UP, {tSrc: {value: null}, uHalf: {value: new THREE.Vector2()}, uGain: {value: 1}}, true);
  const mFinal = mat(FINAL, {tScene: {value: null}, tBloom: {value: null}, uBloom: {value: 0.9}, uExposure: {value: 1.0}, uFade: {value: 1}, uTime: {value: 0}});
  let scene = null, chain = [], W = 0, H = 0;
  const rt = (w, h, o) => new THREE.WebGLRenderTarget(Math.max(1, w), Math.max(1, h), Object.assign({type: THREE.HalfFloatType, depthBuffer: false, magFilter: THREE.LinearFilter, minFilter: THREE.LinearFilter}, o));
  const pass = (m, target) => { quad.material = m; renderer.setRenderTarget(target); renderer.render(qs, qc); };
  return {
    uniforms: mFinal.uniforms, bright: mBright.uniforms,
    setSize(w, h, samples) {
      if (w === W && h === H) return; W = w; H = h;
      if (scene) scene.dispose(); chain.forEach(t => t.dispose());
      scene = rt(w, h, {depthBuffer: true, samples: samples || 0});
      chain = []; let cw = w >> 1, ch = h >> 1;
      for (let i = 0; i < levels && cw > 8 && ch > 8; i++) { chain.push(rt(cw, ch)); cw >>= 1; ch >>= 1; }
    },
    render(world, camera) {
      const auto = renderer.autoClear; renderer.autoClear = true;
      renderer.setRenderTarget(scene); renderer.setClearColor(0x000000, 0); renderer.clear(); renderer.render(world, camera);
      mBright.uniforms.tSrc.value = scene.texture; pass(mBright, chain[0]);
      for (let i = 1; i < chain.length; i++) { mDown.uniforms.tSrc.value = chain[i - 1].texture; mDown.uniforms.uHalf.value.set(0.5 / chain[i - 1].width, 0.5 / chain[i - 1].height); pass(mDown, chain[i]); }
      renderer.autoClear = false;
      for (let i = chain.length - 1; i > 0; i--) { mUp.uniforms.tSrc.value = chain[i].texture; mUp.uniforms.uHalf.value.set(0.5 / chain[i].width, 0.5 / chain[i].height); pass(mUp, chain[i - 1]); }
      renderer.autoClear = true;
      mFinal.uniforms.tScene.value = scene.texture; mFinal.uniforms.tBloom.value = chain[0].texture;
      renderer.setRenderTarget(null); renderer.setClearColor(0x000000, 0); pass(mFinal, null);
      renderer.autoClear = auto;
    },
    dispose() { if (scene) scene.dispose(); chain.forEach(t => t.dispose()); [mBright, mDown, mUp, mFinal].forEach(m => m.dispose()); tri.dispose(); },
  };
}
