// The picture after the scene is drawn: what is far from the point of focus goes soft, as through a lens held close; lit
// things glow; a neutral tone curve leaves the page's own colours alone; a little vignette and grain. One multisampled
// target that keeps its depth, and small targets at half and quarter size for the lens and the glow.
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
// the lens, first half: the picture at half size, and beside each pixel how far out of focus it is (in half-size pixels; nearer
// than the focus is negative). Where a pixel covers both something near and something far, the near one decides.
const LENS_IN = `
  uniform sampler2D tSrc, tDepth; uniform vec2 uTexel, uFrostPx; uniform vec3 uFrostK, uFrostR; uniform vec4 uFrostA, uFrostB, uFrostC; uniform float uNear, uFar, uFocus, uRange, uK, uMax; varying vec2 vUv;
  // frost: a sheet of the page lies over the picture there (r: its corners in the picture; rad: how round they are, in the page's pixels), and what is
  // under it is as soft as the lens can make it, the way glass would have it
  float under(vec4 r, float rad){ vec2 p = abs((vUv - (r.xy + r.zw) * 0.5) * uFrostPx) - (r.zw - r.xy) * 0.5 * uFrostPx + rad; return 1.0 - smoothstep(-1.0, 1.0, length(max(p, 0.0)) + min(max(p.x, p.y), 0.0) - rad); }
  float away(vec2 uv){ float d = texture2D(tDepth, uv).x; return uNear * uFar / (uFar - d * (uFar - uNear)); }
  void main(){ vec2 o = uTexel * 0.5, a = vUv - o, b = vUv + o, c1 = vec2(b.x, a.y), d1 = vec2(a.x, b.y);
    vec3 c = min((texture2D(tSrc, a).rgb + texture2D(tSrc, b).rgb + texture2D(tSrc, c1).rgb + texture2D(tSrc, d1).rgb) * 0.25, vec3(6.0));
    float z = min(min(away(a), away(b)), min(away(c1), away(d1))), s = z - uFocus;
    float cc = clamp((abs(s) - uRange) / z * uK, 0.0, uMax) * sign(s), fr = max(max(under(uFrostA, uFrostR.x) * uFrostK.x, under(uFrostB, uFrostR.y) * uFrostK.y), under(uFrostC, uFrostR.z) * uFrostK.z);
    gl_FragColor = vec4(c, mix(cc, max(abs(cc), uMax), fr)); }`;
// second half: each pixel gathers from a disc round it whatever is blurred enough to reach it. What lies behind something
// sharper does not spill over it; what lies in front does.
const LENS = `
  uniform sampler2D tSrc; uniform vec2 uTexel; uniform float uStep; varying vec2 vUv;
  float ign(vec2 p){ return fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715)))); }
  void main(){ vec4 c0 = texture2D(tSrc, vUv); float s0 = abs(c0.a), tot = 1.0, radius = uStep, a0 = ign(gl_FragCoord.xy) * 6.2831853, sz = s0; vec3 acc = c0.rgb;
    for (int i = 0; i < TAPS; i++){ float ang = a0 + float(i) * 2.39996323; vec4 s = texture2D(tSrc, vUv + vec2(cos(ang), sin(ang)) * uTexel * radius); float r = abs(s.a);
      if (s.a > c0.a) r = min(r, s0 * 2.0);
      float m = smoothstep(radius - 0.5, radius + 0.5, r); acc += mix(acc / tot, s.rgb, m); sz += mix(sz / tot, r, m); tot += 1.0; radius += uStep / radius; }
    gl_FragColor = vec4(acc / tot, sz / tot); }`;
const FINAL = `
  uniform sampler2D tScene, tBloomA, tBloomB, tLens; uniform float uBloom, uVig, uGrain, uTime, uFade, uLens, uFoot; uniform vec3 uFadeCol, uWashL, uWashR; uniform vec2 uLensTexel, uEdge, uCalm, uCorner; uniform vec4 uBand; varying vec2 vUv;
  // the wash on one side of the picture: w = where across it the wash is full, where it has gone, how much; e: how much more of the page
  // by the picture's own edge on that side; k: how much of what is brighter than the page (lift) is taken down under it; c: how much
  // more of the page at the foot of that side, where what lies at the front of the desk would show through the words' ground as a smudge
  // b: from how far up the picture to how far up it the words on that side are (the wash is theirs, and is not laid where they are not)
  float washAt(vec3 w, float e, float k, float lift, float c, vec2 b){
    float s = clamp((vUv.x - w.y) / (w.x - w.y), 0.0, 1.0), r = s * s * (3.0 - 2.0 * s);
    float lo = clamp((vUv.y - b.x) / 0.22 + 1.0, 0.0, 1.0), hi = clamp((b.y - vUv.y) / 0.22 + 1.0, 0.0, 1.0), v = lo * lo * (3.0 - 2.0 * lo) * hi * hi * (3.0 - 2.0 * hi), a = w.z * r * v;
    float d = clamp((vUv.x - w.x) / (step(0.5, w.x) - w.x), 0.0, 1.0); a += (1.0 - a) * e * v * d * d * (3.0 - 2.0 * d);
    float g = clamp(1.0 - vUv.y / 0.36, 0.0, 1.0); a += (1.0 - a) * c * r * v * g * g * (3.0 - 2.0 * g);
    return a + (1.0 - a) * k * r * lift * v; }
  // Khronos PBR Neutral: colours below the shoulder pass through untouched
  vec3 neutral(vec3 c){ const float s = 0.8 - 0.04, d = 0.15; float p = max(c.r, max(c.g, c.b)); if (p < s) return c;
    float e = 1.0 - s, n = 1.0 - e * e / (p + e - s); c *= n / p; float g = 1.0 - 1.0 / (d * (p - n) + 1.0); return mix(c, vec3(n), g); }
  float hash(vec2 p){ p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
  void main(){
    vec3 c = texture2D(tScene, vUv).rgb;
    if (uLens > 0.0){ vec2 o = uLensTexel * 0.5; vec4 d = (texture2D(tLens, vUv - o) + texture2D(tLens, vUv + o) + texture2D(tLens, vUv + vec2(o.x, -o.y)) + texture2D(tLens, vUv + vec2(-o.x, o.y))) * 0.25;
      c = mix(c, d.rgb, smoothstep(0.3, 1.5, d.a) * uLens); }
    c += (texture2D(tBloomA, vUv).rgb * 0.6 + texture2D(tBloomB, vUv).rgb * 0.9) * uBloom;
    c = neutral(c);
    vec2 q = vUv - 0.5; c *= 1.0 - uVig * smoothstep(0.35, 0.95, length(q * vec2(1.0, 0.85)));
    float lp = sqrt(dot(uFadeCol, vec3(0.2126, 0.7152, 0.0722))), lc = sqrt(dot(c, vec3(0.2126, 0.7152, 0.0722))), lift = smoothstep(0.1, 0.45, lc - lp);
    c = mix(c, uFadeCol, 1.0 - (1.0 - washAt(uWashL, uEdge.x, uCalm.x, lift, uCorner.x, uBand.xy)) * (1.0 - washAt(uWashR, uEdge.y, uCalm.y, lift, uCorner.y, uBand.zw)));
    float ft = clamp(1.0 - vUv.y / 0.17, 0.0, 1.0); c = mix(c, uFadeCol, uFoot * ft * ft * (3.0 - 2.0 * ft));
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
    this.scene = mk(q.msaa, true); this.lens = !!q.dof;
    if (this.lens){ this.scene.depthTexture = new THREE.DepthTexture(4, 4); this.l1 = mk(0, false); this.l2 = mk(0, false); }
    this.a1 = mk(0, false); this.a2 = mk(0, false); this.b1 = mk(0, false); this.b2 = mk(0, false);
    this.cam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
    this.tri = new THREE.Mesh(new THREE.BufferGeometry(), null); this.tri.frustumCulled = false;
    this.tri.geometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array([-1, -1, 0, 3, -1, 0, -1, 3, 0]), 3));
    this.tri.geometry.setAttribute('uv', new THREE.BufferAttribute(new Float32Array([0, 0, 2, 0, 0, 2]), 2));
    const mat = (frag, uniforms) => new THREE.ShaderMaterial({vertexShader: VERT, fragmentShader: frag, uniforms, depthTest: false, depthWrite: false, toneMapped: false});
    this.mBright = mat(BRIGHT, {tSrc: {value: null}, uKnee: {value: 0.95}});
    this.mBlur = mat(BLUR, {tSrc: {value: null}, uDir: {value: new THREE.Vector2()}});
    this.taps = q.tier > 1 ? 44 : 26;
    this.mLensIn = mat(LENS_IN, {tSrc: {value: null}, tDepth: {value: null}, uTexel: {value: new THREE.Vector2()}, uNear: {value: 0.1}, uFar: {value: 100}, uFocus: {value: 5}, uRange: {value: 0.5}, uK: {value: 0}, uMax: {value: 12}, uFrostPx: {value: new THREE.Vector2(1, 1)}, uFrostK: {value: new THREE.Vector3()}, uFrostA: {value: new THREE.Vector4()}, uFrostB: {value: new THREE.Vector4()}, uFrostC: {value: new THREE.Vector4()}, uFrostR: {value: new THREE.Vector3(16, 16, 16)}});
    this.mLens = mat('#define TAPS ' + this.taps + '\n' + LENS, {tSrc: {value: null}, uTexel: {value: new THREE.Vector2()}, uStep: {value: 1.5}});
    this.mFinal = mat(FINAL, {tScene: {value: null}, tBloomA: {value: null}, tBloomB: {value: null}, tLens: {value: null}, uLens: {value: 0}, uLensTexel: {value: new THREE.Vector2()}, uBloom: {value: 0.5}, uVig: {value: 0.12},
      uGrain: {value: 0.018}, uTime: {value: 0}, uFade: {value: 0}, uFadeCol: {value: new THREE.Color(0xF1EDE4)}, uWashL: {value: new THREE.Vector3(0.2, 0.6, 0)}, uWashR: {value: new THREE.Vector3(0.8, 0.4, 0)}, uEdge: {value: new THREE.Vector2()}, uCalm: {value: new THREE.Vector2()}, uCorner: {value: new THREE.Vector2()}, uBand: {value: new THREE.Vector4(-1, 2, -1, 2)}, uFoot: {value: 0}});
    this.w = 4; this.h = 4;
  }
  setSize(w, h){
    this.w = w; this.h = h; this.scene.setSize(w, h);
    const hw = Math.max(2, w >> 1), hh = Math.max(2, h >> 1), qw = Math.max(2, w >> 2), qh = Math.max(2, h >> 2);
    this.a1.setSize(hw, hh); this.a2.setSize(hw, hh); this.b1.setSize(qw, qh); this.b2.setSize(qw, qh); if (this.lens){ this.l1.setSize(hw, hh); this.l2.setSize(hw, hh); }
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
    // the lens: p.dof = {focus: how far away the sharp plane is, range: how deep it is, k: how fast things soften beyond it}
    // p.frost: up to three sheets of the page that lie over the picture, each [left, bottom, right, top (0..1 of the picture), how much, how round its corners are
    // in the page's pixels]; frostW, frostH: the picture in the page's pixels. What is under a sheet is softened whatever the lens is doing.
    const f = this.mFinal.uniforms, F = p.frost, frost = !!(F && (F[0][4] > 0 || F[1][4] > 0 || F[2][4] > 0)), dof = this.lens && p.dof && (p.dof.k > 0 || frost) ? p.dof : null;
    if (dof){ const a = this.mLensIn.uniforms, b = this.mLens.uniforms, max = Math.max(3, this.l1.height * 0.0135), N = this.taps;
      a.tSrc.value = this.scene.texture; a.tDepth.value = this.scene.depthTexture; a.uTexel.value.set(1 / this.w, 1 / this.h); a.uNear.value = camera.near; a.uFar.value = camera.far;
      a.uFocus.value = dof.focus; a.uRange.value = dof.range == null ? 0.5 : dof.range; a.uK.value = dof.k * this.l1.height; a.uMax.value = max;
      a.uFrostK.value.set(frost ? F[0][4] : 0, frost ? F[1][4] : 0, frost ? F[2][4] : 0); if (frost){ a.uFrostA.value.fromArray(F[0]); a.uFrostB.value.fromArray(F[1]); a.uFrostC.value.fromArray(F[2]); a.uFrostR.value.set(F[0][5], F[1][5], F[2][5]); a.uFrostPx.value.set(p.frostW || 1, p.frostH || 1); }
      this.pass(this.mLensIn, this.l1);
      b.tSrc.value = this.l1.texture; b.uTexel.value.set(1 / this.l1.width, 1 / this.l1.height); b.uStep.value = -N + Math.sqrt(N * N + max * max); this.pass(this.mLens, this.l2);
      f.tLens.value = this.l2.texture; f.uLensTexel.value.set(1 / this.l1.width, 1 / this.l1.height); }
    f.uLens.value = dof ? 1 : 0;
    f.tScene.value = this.scene.texture; f.tBloomA.value = this.a1.texture; f.tBloomB.value = this.b2.texture;
    f.uBloom.value = bloom ? p.bloom : 0; f.uVig.value = p.vignette; f.uGrain.value = p.grain; f.uTime.value = p.time; f.uFade.value = p.fade || 0;
    if (p.fadeColor) f.uFadeCol.value.copy(p.fadeColor);
    // washL, washR: the wash on each side of the picture, as [where across the picture it is full, where it has gone, how much,
    // how much more of the page there is by the time the picture's own edge is reached, how much of what is brighter than the page
    // (a lit screen by night) is taken down under it]; foot: the lower edge runs out into the page
    const L = p.washL, R = p.washR; if (L) f.uWashL.value.set(L[0], L[1], L[2]); else f.uWashL.value.z = 0; if (R) f.uWashR.value.set(R[0], R[1], R[2]); else f.uWashR.value.z = 0;
    f.uEdge.value.set(L ? L[3] : 0, R ? R[3] : 0); f.uCalm.value.set(L ? L[4] : 0, R ? R[4] : 0); f.uCorner.value.set(L ? L[5] || 0 : 0, R ? R[5] || 0 : 0); f.uBand.value.set(L && L[6] != null ? L[6] : -1, L && L[7] != null ? L[7] : 2, R && R[6] != null ? R[6] : -1, R && R[7] != null ? R[7] : 2); f.uFoot.value = p.foot || 0;
    this.pass(this.mFinal, null);
  }
  dispose(){ for (const t of [this.scene, this.a1, this.a2, this.b1, this.b2, this.l1, this.l2]) if (t) t.dispose(); if (this.scene.depthTexture) this.scene.depthTexture.dispose();
    for (const m of [this.mBright, this.mBlur, this.mLensIn, this.mLens, this.mFinal]) m.dispose(); this.tri.geometry.dispose(); }
}
