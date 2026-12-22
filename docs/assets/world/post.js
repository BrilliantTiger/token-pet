// The picture after the scene is drawn: soft glow for lit things, a neutral tone curve that leaves the pets' own colours
// alone, a little vignette and grain. One multisampled target, two small blur targets.
import * as THREE from 'three';

const VERT = 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }';
const BRIGHT = `
  uniform sampler2D tSrc; uniform float uKnee; varying vec2 vUv;
  void main(){ vec3 c = texture2D(tSrc, vUv).rgb; float l = max(c.r, max(c.g, c.b));
    float k = smoothstep(uKnee, uKnee + 0.6, l); gl_FragColor = vec4(c * k, 1.0); }`;
const BLUR = `
  uniform sampler2D tSrc; uniform vec2 uDir; varying vec2 vUv;
  void main(){ vec3 c = texture2D(tSrc, vUv).rgb * 0.227027;
    c += (texture2D(tSrc, vUv + uDir * 1.384615).rgb + texture2D(tSrc, vUv - uDir * 1.384615).rgb) * 0.316216;
    c += (texture2D(tSrc, vUv + uDir * 3.230769).rgb + texture2D(tSrc, vUv - uDir * 3.230769).rgb) * 0.070270;
    gl_FragColor = vec4(c, 1.0); }`;
const FINAL = `
  uniform sampler2D tScene, tBloomA, tBloomB; uniform float uBloom, uVig, uGrain, uTime, uFade; uniform vec3 uFadeCol; varying vec2 vUv;
  // Khronos PBR Neutral: colours below the shoulder pass through untouched
  vec3 neutral(vec3 c){ const float s = 0.8 - 0.04, d = 0.15; float p = max(c.r, max(c.g, c.b)); if (p < s) return c;
    float e = 1.0 - s, n = 1.0 - e * e / (p + e - s); c *= n / p; float g = 1.0 - 1.0 / (d * (p - n) + 1.0); return mix(c, vec3(n), g); }
  float hash(vec2 p){ p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
  void main(){
    vec3 c = texture2D(tScene, vUv).rgb;
    c += (texture2D(tBloomA, vUv).rgb * 0.6 + texture2D(tBloomB, vUv).rgb * 0.9) * uBloom;
    c = neutral(c);
    vec2 q = vUv - 0.5; c *= 1.0 - uVig * smoothstep(0.35, 0.95, length(q * vec2(1.0, 0.85)));
    c = mix(c, uFadeCol, uFade);
    c = mix(c * 12.92, 1.055 * pow(max(c, vec3(0.0031308)), vec3(1.0 / 2.4)) - 0.055, step(vec3(0.0031308), c));
    c += (hash(vUv * vec2(1920.0, 1080.0) + fract(uTime) * 61.0) - 0.5) * uGrain;
    gl_FragColor = vec4(c, 1.0);
  }`;

export class Post {
  constructor(renderer, q){
    this.r = renderer; this.q = q;
    const gl = renderer.getContext();
    this.type = gl.getExtension('EXT_color_buffer_float') || gl.getExtension('EXT_color_buffer_half_float') ? THREE.HalfFloatType : THREE.UnsignedByteType;
    const mk = (samples, depth) => new THREE.WebGLRenderTarget(4, 4, {type: this.type, samples, depthBuffer: depth, stencilBuffer: false,
      minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter, colorSpace: THREE.LinearSRGBColorSpace});
    this.scene = mk(q.msaa, true); this.a1 = mk(0, false); this.a2 = mk(0, false); this.b1 = mk(0, false); this.b2 = mk(0, false);
    this.cam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
    this.tri = new THREE.Mesh(new THREE.BufferGeometry(), null); this.tri.frustumCulled = false;
    this.tri.geometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array([-1, -1, 0, 3, -1, 0, -1, 3, 0]), 3));
    this.tri.geometry.setAttribute('uv', new THREE.BufferAttribute(new Float32Array([0, 0, 2, 0, 0, 2]), 2));
    const mat = (frag, uniforms) => new THREE.ShaderMaterial({vertexShader: VERT, fragmentShader: frag, uniforms, depthTest: false, depthWrite: false, toneMapped: false});
    this.mBright = mat(BRIGHT, {tSrc: {value: null}, uKnee: {value: 0.95}});
    this.mBlur = mat(BLUR, {tSrc: {value: null}, uDir: {value: new THREE.Vector2()}});
    this.mFinal = mat(FINAL, {tScene: {value: null}, tBloomA: {value: null}, tBloomB: {value: null}, uBloom: {value: 0.5}, uVig: {value: 0.12},
      uGrain: {value: 0.018}, uTime: {value: 0}, uFade: {value: 0}, uFadeCol: {value: new THREE.Color(0xF1EDE4)}});
    this.w = 4; this.h = 4;
  }
  setSize(w, h){
    this.w = w; this.h = h; this.scene.setSize(w, h);
    const hw = Math.max(2, w >> 1), hh = Math.max(2, h >> 1), qw = Math.max(2, w >> 2), qh = Math.max(2, h >> 2);
    this.a1.setSize(hw, hh); this.a2.setSize(hw, hh); this.b1.setSize(qw, qh); this.b2.setSize(qw, qh);
  }
  pass(material, target){ this.tri.material = material; this.r.setRenderTarget(target); this.r.render(this.tri, this.cam); }
  render(scene, camera, p){
    const r = this.r;
    r.setRenderTarget(this.scene); r.render(scene, camera);
    const bloom = this.q.bloom && p.bloom > 0.001;
    if (bloom){
      this.mBright.uniforms.tSrc.value = this.scene.texture; this.mBright.uniforms.uKnee.value = p.knee == null ? 0.95 : p.knee; this.pass(this.mBright, this.a1);
      const u = this.mBlur.uniforms;
      u.tSrc.value = this.a1.texture; u.uDir.value.set(1 / this.a1.width, 0); this.pass(this.mBlur, this.a2);
      u.tSrc.value = this.a2.texture; u.uDir.value.set(0, 1 / this.a1.height); this.pass(this.mBlur, this.a1);
      u.tSrc.value = this.a1.texture; u.uDir.value.set(1 / this.b1.width, 0); this.pass(this.mBlur, this.b1);
      u.tSrc.value = this.b1.texture; u.uDir.value.set(0, 1 / this.b1.height); this.pass(this.mBlur, this.b2);
      u.tSrc.value = this.b2.texture; u.uDir.value.set(1.6 / this.b1.width, 0); this.pass(this.mBlur, this.b1);
      u.tSrc.value = this.b1.texture; u.uDir.value.set(0, 1.6 / this.b1.height); this.pass(this.mBlur, this.b2);
    }
    const f = this.mFinal.uniforms;
    f.tScene.value = this.scene.texture; f.tBloomA.value = this.a1.texture; f.tBloomB.value = this.b2.texture;
    f.uBloom.value = bloom ? p.bloom : 0; f.uVig.value = p.vignette; f.uGrain.value = p.grain; f.uTime.value = p.time; f.uFade.value = p.fade || 0;
    if (p.fadeColor) f.uFadeCol.value.copy(p.fadeColor);
    this.pass(this.mFinal, null);
  }
  dispose(){ for (const t of [this.scene, this.a1, this.a2, this.b1, this.b2]) t.dispose(); for (const m of [this.mBright, this.mBlur, this.mFinal]) m.dispose(); this.tri.geometry.dispose(); }
}
