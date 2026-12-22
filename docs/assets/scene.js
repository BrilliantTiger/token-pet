// Token Pet site — the 3D stage. Plain WebGL2, no libraries.
//
// One rig is drawn over the whole viewport: the chosen pet as an acrylic standee on a round base,
// with three gauge rings around it (the same session / weekly / model numbers the app's pill shows).
// The page tells the stage which "slot" element the rig should stand in; the rig hops there and
// stays glued to that element while the page scrolls.  Everything the page needs is on the object
// createStage() returns; the page keeps working without it (no WebGL2, reduced motion, an error).

const TAU = Math.PI * 2, RAD = Math.PI / 180;
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const lerp = (a, b, t) => a + (b - a) * t;
const ease = t => t * t * (3 - 2 * t);

// ── sprite sheets: 8 columns x 5 rows of 192 x 208 cells, written by make_site_sprites.py ──
const CELL = [192, 208], SHEET = [1536, 1040];
const ROWS = { idle: 0, waving: 1, jumping: 2, failed: 3, waiting: 4 };
const FRAMES = { idle: 7, waving: 4, jumping: 5, failed: 8, waiting: 6 };
const FRAME_MS = { idle: 430, waving: 200, jumping: 150, failed: 240, waiting: 340 };
const PET_FRAMES = { cat: { idle: 6 } };
export const PETS = ["cat", "dog", "fox", "scorpion", "elephant"];
// the colour of each pet's base inlay, picked from its own art
const PET_TINT = { cat: [0.36, 0.91, 0.76], dog: [0.96, 0.52, 0.36], fox: [0.98, 0.55, 0.2], scorpion: [0.62, 0.45, 0.98], elephant: [0.93, 0.42, 0.4] };

// ── 4x4 matrices, column-major ──
const M = {
  ident: () => new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]),
  mul(out, a, b) {
    const o = M._t;
    for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++)
      o[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3];
    out.set(o); return out;
  },
  _t: new Float32Array(16),
  perspective(out, fovy, aspect, near, far) {
    const f = 1 / Math.tan(fovy / 2); out.fill(0);
    out[0] = f / aspect; out[5] = f; out[10] = (far + near) / (near - far); out[11] = -1; out[14] = 2 * far * near / (near - far); return out;
  },
  lookAt(out, e, c, u) {
    let zx = e[0] - c[0], zy = e[1] - c[1], zz = e[2] - c[2], l = Math.hypot(zx, zy, zz); zx /= l; zy /= l; zz /= l;
    let xx = u[1] * zz - u[2] * zy, xy = u[2] * zx - u[0] * zz, xz = u[0] * zy - u[1] * zx; l = Math.hypot(xx, xy, xz); xx /= l; xy /= l; xz /= l;
    const yx = zy * xz - zz * xy, yy = zz * xx - zx * xz, yz = zx * xy - zy * xx;
    out.set([xx, yx, zx, 0, xy, yy, zy, 0, xz, yz, zz, 0, -(xx * e[0] + xy * e[1] + xz * e[2]), -(yx * e[0] + yy * e[1] + yz * e[2]), -(zx * e[0] + zy * e[1] + zz * e[2]), 1]);
    return out;
  },
  // translate * rotateY(ry) * rotateX(rx) * rotateZ(rz) * scale
  trs(out, tx, ty, tz, rx, ry, rz, sx, sy, sz) {
    const cx = Math.cos(rx), sxn = Math.sin(rx), cy = Math.cos(ry), syn = Math.sin(ry), cz = Math.cos(rz), szn = Math.sin(rz);
    const m00 = cy * cz + syn * sxn * szn, m01 = -cy * szn + syn * sxn * cz, m02 = syn * cx;
    const m10 = cx * szn, m11 = cx * cz, m12 = -sxn;
    const m20 = -syn * cz + cy * sxn * szn, m21 = syn * szn + cy * sxn * cz, m22 = cy * cx;
    out.set([m00 * sx, m10 * sx, m20 * sx, 0, m01 * sy, m11 * sy, m21 * sy, 0, m02 * sz, m12 * sz, m22 * sz, 0, tx, ty, tz, 1]);
    return out;
  },
  point(out, m, x, y, z) {
    out[0] = m[0] * x + m[4] * y + m[8] * z + m[12]; out[1] = m[1] * x + m[5] * y + m[9] * z + m[13]; out[2] = m[2] * x + m[6] * y + m[10] * z + m[14];
    out[3] = m[3] * x + m[7] * y + m[11] * z + m[15]; return out;
  },
};

// ── shaders ──
const LIGHT = String.raw`
uniform vec3 uAmb;
vec3 shade(vec3 base, vec3 n, float gloss){
  vec3 L = normalize(vec3(-0.45, 0.78, 0.5));
  float d = dot(n, L) * 0.5 + 0.5; d *= d;
  vec3 h = normalize(L + vec3(0.0, 0.0, 1.0));
  float s = pow(max(dot(n, h), 0.0), mix(16.0, 96.0, gloss)) * gloss;
  float box = smoothstep(0.7, 0.93, dot(n, normalize(vec3(0.42, 0.8, 0.42)))) * 0.2 * gloss;
  float rim = pow(1.0 - max(n.z, 0.0), 3.5);
  return base * (uAmb + d * (vec3(1.0) - uAmb)) + vec3(s + box) + rim * 0.16 * mix(base, vec3(1.0), 0.5);
}`;
const VS_MESH = String.raw`#version 300 es
layout(location=0) in vec3 aPos; layout(location=1) in vec3 aNor; layout(location=2) in float aT;
uniform mat4 uPV, uM; uniform mat3 uN;
out vec3 vN; out vec3 vL; out float vT;
void main(){ vN = uN * aNor; vL = aPos; vT = aT; gl_Position = uPV * uM * vec4(aPos, 1.0); }`;
const FS_MESH = String.raw`#version 300 es
precision highp float;
in vec3 vN; in vec3 vL; in float vT;
uniform vec3 uColor, uEmis, uAccent; uniform float uGloss, uAlpha, uFill, uPulse; uniform int uMode;
out vec4 o;
` + LIGHT + String.raw`
void main(){
  vec3 n = normalize(vN);
  if (uMode == 1){                                                                                           // ring, filled part
    if (vT > uFill) discard;
    float p = fract(vT / max(uFill, 0.001) - uPulse) - 0.5, band = exp(-p * p * 70.0) * smoothstep(0.0, 0.08, vT / max(uFill, 0.001));
    o = vec4(shade(uColor, n, 0.85) * 0.55 + uEmis + vec3(band * 0.34), 1.0); return;
  }
  if (uMode == 2){ if (vT <= uFill) discard; o = vec4(shade(uColor, n, 0.3) * uAlpha, uAlpha); return; }      // ring, the rest
  vec3 c = shade(uColor, n, uGloss) + uEmis;
  if (uMode == 3){                                                                                           // base: an inlaid ring on top
    float r = length(vL.xz), top = step(0.118, vL.y);
    float inlay = (1.0 - smoothstep(0.012, 0.024, abs(r - 0.78))) * top;
    c = mix(c, uAccent, inlay);
    float slot = (1.0 - smoothstep(0.0, 0.02, abs(vL.z) - 0.035)) * step(abs(vL.x), 0.56) * top;                  // where the standee sits
    c *= 1.0 - slot * 0.45;
  }
  o = vec4(c * uAlpha, uAlpha);
}`;
const VS_SPRITE = String.raw`#version 300 es
layout(location=0) in vec2 aQ;
uniform mat4 uPV, uM; uniform vec4 uRect;
out vec2 vUv; out vec2 vQ;
void main(){ vQ = aQ; vUv = uRect.xy + vec2(aQ.x, 1.0 - aQ.y) * uRect.zw; gl_Position = uPV * uM * vec4(aQ.x - 0.5, aQ.y, 0.0, 1.0); }`;
const FS_SPRITE = String.raw`#version 300 es
precision highp float;
in vec2 vUv; in vec2 vQ;
uniform sampler2D uTex; uniform vec4 uRect; uniform vec2 uTexel; uniform int uMode; uniform float uSheen, uOpacity, uPlate; uniform vec3 uTint;
out vec4 o;
vec4 samp(vec2 uv){ vec2 lo = uRect.xy + uTexel * 0.5, hi = uRect.xy + uRect.zw - uTexel * 0.5; return texture(uTex, clamp(uv, lo, hi)); }
void main(){
  if (uMode == 2){                                   // the shadow the standee casts on the floor
    vec2 lo = uRect.xy + uTexel * 4.0, hi = uRect.xy + uRect.zw - uTexel * 4.0;
    float a = textureLod(uTex, clamp(vUv, lo, hi), 2.6).a;
    o = vec4(0.0, 0.0, 0.0, a * uOpacity * mix(1.0, 0.18, vQ.y)); return;
  }
  vec4 c = samp(vUv);
  vec4 b = (samp(vUv + vec2(uTexel.x, 0.0)) + samp(vUv - vec2(uTexel.x, 0.0)) + samp(vUv + vec2(0.0, uTexel.y)) + samp(vUv - vec2(0.0, uTexel.y))) * 0.25;
  vec3 col = c.rgb / max(c.a, 0.001);
  vec3 blur = b.rgb / max(b.a, 0.001);
  col = clamp(col + (col - blur) * 0.55 * step(0.9, min(c.a, b.a)), 0.0, 1.0);   // the sheets are drawn larger than they were made
  float a = smoothstep(0.18, 0.82, c.a);
  if (uMode == 0){ if (a < 0.6) discard; o = vec4(col, 1.0); return; }            // the solid part, with depth
  // the acrylic plate: the sprite's outline grown by a margin, a bright cut edge, a sheen that moves as it turns
  float dil = c.a;
  for (int i = 0; i < 12; i++){
    float t = float(i) * 0.5235988;
    dil = max(dil, samp(vUv + vec2(cos(t), sin(t)) * uTexel * 9.0).a);
    dil = max(dil, samp(vUv + vec2(cos(t + 0.26), sin(t + 0.26)) * uTexel * 5.0).a);
  }
  float plate = smoothstep(0.02, 0.4, dil) * uPlate;
  float edge = plate * (1.0 - smoothstep(0.25, 0.75, dil));
  float d = vQ.x * 0.85 + vQ.y * 0.55 - uSheen;
  float sheen = exp(-d * d * 26.0) * 0.5 + exp(-(d - 0.42) * (d - 0.42) * 90.0) * 0.25;
  float pa = plate * (0.1 + sheen * 0.22) + edge * 0.5;
  vec3 pc = mix(uTint, vec3(1.0), 0.55 + sheen * 0.45);
  o = vec4(col * a, a) + vec4(pc * pa, pa) * (1.0 - a);
  o *= uOpacity;
}`;
const VS_DISC = String.raw`#version 300 es
layout(location=0) in vec2 aQ;
uniform mat4 uPV, uM; uniform vec3 uCenter; uniform vec2 uSize; uniform int uBillboard;
out vec2 vQ;
void main(){
  vQ = aQ * 2.0 - 1.0;
  if (uBillboard == 1){ vec4 c = uPV * vec4(uCenter, 1.0); c.xy += vQ * uSize * c.w; gl_Position = c; }
  else gl_Position = uPV * uM * vec4(vQ.x, 0.0, vQ.y, 1.0);
}`;
const FS_DISC = String.raw`#version 300 es
precision highp float;
in vec2 vQ; uniform vec3 uColor; uniform float uAlpha, uAdd, uPow;
out vec4 o;
void main(){ float f = pow(clamp(1.0 - length(vQ), 0.0, 1.0), uPow) * uAlpha; o = vec4(uColor * f, f * (1.0 - uAdd)); }`;

// ── meshes ──
function torus(r, segU, segV) {       // major radius 1; t runs 0..1 from the left, round the front, to the right, round the back
  const p = [], n = [], t = [], idx = [];
  for (let i = 0; i <= segU; i++) for (let j = 0; j <= segV; j++) {
    const u = i / segU * TAU, v = j / segV * TAU, cu = -Math.cos(u), su = Math.sin(u), cv = Math.cos(v), sv = Math.sin(v);
    p.push((1 + r * cv) * cu, r * sv, (1 + r * cv) * su); n.push(cv * cu, sv, cv * su); t.push(i / segU);
  }
  for (let i = 0; i < segU; i++) for (let j = 0; j < segV; j++) { const a = i * (segV + 1) + j, b = a + segV + 1; idx.push(a, a + 1, b, b, a + 1, b + 1); }
  return { p, n, t, idx };
}
function sphere(seg, rings) {
  const p = [], n = [], t = [], idx = [];
  for (let i = 0; i <= rings; i++) for (let j = 0; j <= seg; j++) {
    const th = i / rings * Math.PI, ph = j / seg * TAU, x = Math.sin(th) * Math.cos(ph), y = Math.cos(th), z = Math.sin(th) * Math.sin(ph);
    p.push(x, y, z); n.push(x, y, z); t.push(0);
  }
  for (let i = 0; i < rings; i++) for (let j = 0; j < seg; j++) { const a = i * (seg + 1) + j, b = a + seg + 1; idx.push(a, b, a + 1, b, b + 1, a + 1); }
  return { p, n, t, idx };
}
function lathe(profile, seg) {        // profile: [radius, y] pairs from the top centre outwards and down; flat-shaded between pairs
  const p = [], n = [], t = [], idx = [];
  for (let k = 0; k < profile.length - 1; k++) {
    const [r0, y0] = profile[k], [r1, y1] = profile[k + 1];
    let nx = y0 - y1, ny = r1 - r0; const l = Math.hypot(nx, ny) || 1; nx /= l; ny /= l;
    const base = p.length / 3;
    for (let j = 0; j <= seg; j++) {
      const a = j / seg * TAU, c = Math.cos(a), s = Math.sin(a);
      p.push(r0 * c, y0, r0 * s, r1 * c, y1, r1 * s); n.push(nx * c, ny, nx * s, nx * c, ny, nx * s); t.push(0, 0);
    }
    for (let j = 0; j < seg; j++) { const a = base + j * 2; idx.push(a, a + 2, a + 1, a + 1, a + 2, a + 3); }
  }
  return { p, n, t, idx };
}

export function createStage(canvas, opts = {}) {
  const gl = canvas.getContext("webgl2", { antialias: true, alpha: true, premultipliedAlpha: true, powerPreference: "high-performance" });
  if (!gl) return null;
  const reduced = !!opts.reducedMotion, overlay = opts.overlay || {};

  const compile = (vs, fs) => {
    const prog = gl.createProgram();
    for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
      const sh = gl.createShader(type); gl.shaderSource(sh, src); gl.compileShader(sh);
      if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) throw new Error("shader: " + gl.getShaderInfoLog(sh));
      gl.attachShader(prog, sh);
    }
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error("program: " + gl.getProgramInfoLog(prog));
    const u = {}, n = gl.getProgramParameter(prog, gl.ACTIVE_UNIFORMS);
    for (let i = 0; i < n; i++) { const name = gl.getActiveUniform(prog, i).name; u[name] = gl.getUniformLocation(prog, name); }
    return { prog, u };
  };
  const mesh = g => {
    const vao = gl.createVertexArray(); gl.bindVertexArray(vao);
    const put = (loc, data, size) => { gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(data), gl.STATIC_DRAW); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, size, gl.FLOAT, false, 0, 0); };
    put(0, g.p, 3); put(1, g.n, 3); put(2, g.t, 1);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(g.idx), gl.STATIC_DRAW);
    gl.bindVertexArray(null);
    return { vao, count: g.idx.length };
  };
  let P;
  try { P = { mesh: compile(VS_MESH, FS_MESH), sprite: compile(VS_SPRITE, FS_SPRITE), disc: compile(VS_DISC, FS_DISC) }; }
  catch (e) { if (opts.onError) opts.onError(e); return null; }
  const G = {
    ring: mesh(torus(0.036, 160, 14)), track: mesh(torus(0.011, 160, 8)), ball: mesh(sphere(18, 12)),
    base: mesh(lathe([[0, 0.12], [0.9, 0.12], [0.97, 0.085], [0.97, 0.012], [0.94, 0], [0, 0]], 72)),
  };
  const quad = gl.createVertexArray(); gl.bindVertexArray(quad);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([0, 0, 1, 0, 0, 1, 0, 1, 1, 0, 1, 1]), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0); gl.bindVertexArray(null);

  // ── textures: one sheet per pet, loaded the first time it is shown ──
  const tex = {};
  function loadPet(name) {
    if (tex[name]) return tex[name].ready;
    const entry = tex[name] = { t: null, ok: false, ready: null };
    entry.ready = new Promise(resolve => {
      const img = new Image(); img.decoding = "async";
      img.onload = () => {
        const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t);
        gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
        gl.generateMipmap(gl.TEXTURE_2D);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
        entry.t = t; entry.ok = true; wake(); resolve(true);
      };
      img.onerror = () => resolve(false);
      img.src = (opts.sprites || "assets/sprites/") + name + ".webp";
    });
    return entry.ready;
  }

  // ── state ──
  const S = {
    dark: !!opts.dark, pet: opts.pet || "cat", nextPet: null, flip: 0,           // flip: 0..1 while the standee turns to show another pet
    anim: "idle", mood: "idle", frame: 0, frameAt: 0, loopUntil: 0, slotDark: null, pop: 1,
    yaw: 0, yawV: 0, yawTo: 0, tilt: 0, squash: 0, hopY: 0, wob: 0, wobV: 0,
    px: 0, py: 0, camX: 0, camY: 0,                                               // pointer, eased
    cx: 0, cy: 0, size: 0, has: false,                                            // where the rig is on screen (CSS px)
    hop: null, slot: null, slots: new Map(),
    rings: [{ v: 0, to: 0.42, show: 0, on: 1 }, { v: 0, to: 0.17, show: 0, on: 1 }, { v: 0, to: 0.12, show: 0, on: 1 }],
    burn: 0, burnTo: 0, t: 0, last: 0, raf: 0, running: false, dpr: 1, w: 0, h: 0, alive: true, drag: null, entered: 0,
  };
  // three gauge rings in one tilted plane: session inside, weekly, then the model's
  const RING = [{ R: 1.22, tilt: 21, roll: -7, phase: -18 }, { R: 1.48, tilt: 21, roll: -7, phase: 6 }, { R: 1.74, tilt: 21, roll: -7, phase: 30 }];
  const BOX = 4.2, FOV = 30 * RAD, DIST = 11.5, TARGET = [0, 1.05, 0];
  const mP = M.ident(), mV = M.ident(), mPV = M.ident(), mM = M.ident(), mT = M.ident(), mR = [M.ident(), M.ident(), M.ident()], v4 = new Float32Array(4), n3 = new Float32Array(9);
  const ringColor = v => v >= 0.85 ? [1.0, 0.33, 0.27] : v >= 0.5 ? [0.98, 0.72, 0.2] : [0.16, 0.82, 0.6];

  function resize() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    S.dpr = Math.min(window.devicePixelRatio || 1, w < 760 ? 1.75 : 2);
    if (w * h * S.dpr * S.dpr > 7.5e6) S.dpr = Math.max(1, Math.sqrt(7.5e6 / (w * h)));          // a very large window is drawn a little softer
    const pw = Math.round(w * S.dpr), ph = Math.round(h * S.dpr);
    if (canvas.width !== pw || canvas.height !== ph) { canvas.width = pw; canvas.height = ph; }
    S.w = w; S.h = h; gl.viewport(0, 0, pw, ph);
  }

  // where a slot wants the rig: centre and size in CSS px, in viewport coordinates
  function slotBox(slot) {
    const r = slot.el.getBoundingClientRect();
    const size = Math.min(r.width, r.height) * (slot.scale || 1);
    return { cx: r.left + r.width * (slot.ax == null ? 0.5 : slot.ax), cy: r.top + r.height * (slot.ay == null ? 0.5 : slot.ay), size, vis: r.bottom > -size * 0.3 && r.top < S.h + size * 0.3 && r.width > 0 };
  }

  function setAnim(name, loopMs) {
    if (!(name in ROWS)) name = "idle";
    S.anim = name; S.frame = 0; S.frameAt = S.t; S.loopUntil = loopMs ? S.t + loopMs : 0;
  }
  const frameCount = name => (PET_FRAMES[S.pet] && PET_FRAMES[S.pet][name]) || FRAMES[name];

  function step(dt) {
    S.t += dt;
    // pointer → camera drift and the standee turning to look
    S.camX = lerp(S.camX, S.px, 1 - Math.exp(-dt / 220)); S.camY = lerp(S.camY, S.py, 1 - Math.exp(-dt / 220));
    const k = 0.00018, damp = 0.0125;                 // a soft spring
    S.yawTo = S.drag ? S.yawTo : S.px * 0.42 + Math.sin(S.t / 2600) * 0.06;
    S.yawV += ((S.yawTo - S.yaw) * k - S.yawV * damp) * dt; S.yaw += S.yawV * dt;
    S.wobV += (-S.wob * 0.00035 - S.wobV * 0.006) * dt; S.wob += S.wobV * dt;
    // sprite frames
    const ms = FRAME_MS[S.anim];
    if (S.t - S.frameAt >= ms) {
      S.frameAt = S.t; S.frame++;
      if (S.frame >= frameCount(S.anim)) {
        if (S.anim === S.mood || (S.loopUntil && S.t < S.loopUntil)) S.frame = 0; else setAnim(S.mood);   // a mood loops; a wave or a jump plays once
      }
    }
    // changing pets: turn edge-on, swap the sheet, turn back
    if (S.nextPet) {
      const before = S.flip; S.flip = Math.min(1, S.flip + dt / 520);
      if (before < 0.5 && S.flip >= 0.5 && tex[S.nextPet] && tex[S.nextPet].ok) { S.pet = S.nextPet; setAnim("waving"); }
      if (S.flip >= 0.5 && S.pet !== S.nextPet) S.flip = 0.5;                       // wait edge-on until the sheet has arrived
      if (S.flip >= 1) { S.flip = 0; S.nextPet = null; }
    }
    // hop between slots; otherwise stay glued to the slot
    const slot = S.slot && S.slots.get(S.slot);
    if (slot) {
      const b = slotBox(slot);
      if (S.hop) {
        S.hop.t = Math.min(1, S.hop.t + dt / S.hop.dur);
        const e = ease(S.hop.t);
        S.cx = lerp(S.hop.cx, b.cx, e); S.cy = lerp(S.hop.cy, b.cy, e); S.size = lerp(S.hop.size, b.size, e);
        S.hopY = Math.sin(Math.PI * S.hop.t) * Math.min(160, 60 + Math.hypot(b.cx - S.hop.cx, b.cy - S.hop.cy) * 0.18);
        S.squash = Math.sin(Math.PI * S.hop.t) * 0.12 - (S.hop.t > 0.9 ? (S.hop.t - 0.9) * 1.6 : 0);
        if (S.hop.t >= 0.5) S.slotDark = slot.dark == null ? null : !!slot.dark;
        if (S.hop.t >= 1) { S.hop = null; S.hopY = 0; S.squash = 0; S.wobV += 0.0016; }
      } else { S.cx = b.cx; S.cy = b.cy; S.size = b.size; S.slotDark = slot.dark == null ? null : !!slot.dark; }
      S.has = b.vis || !!S.hop;
    } else S.has = false;
    S.entered = Math.min(1, S.entered + dt / 900); S.pop = Math.min(1, S.pop + dt / 520);
    // a jump in place (a reset, a double click)
    if (S.jump) { S.jump.t += dt / 620; const j = S.jump.t; if (j >= 1) { S.jump = null; S.jumpY = 0; S.wobV += 0.0012; } else S.jumpY = Math.sin(Math.PI * j) * 0.55; } else S.jumpY = 0;
    // rings
    for (const r of S.rings) {
      r.v = lerp(r.v, r.to, 1 - Math.exp(-dt / 260)); r.show = lerp(r.show, r.on * S.entered, 1 - Math.exp(-dt / 300));
    }
    S.burn = lerp(S.burn, S.burnTo, 1 - Math.exp(-dt / 400));
  }

  const setMesh = (u, model, color, o = {}) => {
    gl.uniformMatrix4fv(u.uM, false, model);
    M.mul(mT, mV, model);
    const sx = Math.hypot(mT[0], mT[1], mT[2]) || 1, sy = Math.hypot(mT[4], mT[5], mT[6]) || 1, sz = Math.hypot(mT[8], mT[9], mT[10]) || 1;
    n3[0] = mT[0] / sx; n3[1] = mT[1] / sx; n3[2] = mT[2] / sx; n3[3] = mT[4] / sy; n3[4] = mT[5] / sy; n3[5] = mT[6] / sy; n3[6] = mT[8] / sz; n3[7] = mT[9] / sz; n3[8] = mT[10] / sz;
    gl.uniformMatrix3fv(u.uN, false, n3);
    gl.uniform3fv(u.uColor, color); gl.uniform3fv(u.uEmis, o.emis || [0, 0, 0]); gl.uniform1f(u.uGloss, o.gloss == null ? 0.6 : o.gloss);
    gl.uniform1f(u.uAlpha, o.alpha == null ? 1 : o.alpha); gl.uniform1i(u.uMode, o.mode || 0); gl.uniform1f(u.uFill, o.fill || 0); gl.uniform1f(u.uPulse, o.pulse || 0);
  };
  const drawMesh = g => { gl.bindVertexArray(g.vao); gl.drawElements(gl.TRIANGLES, g.count, gl.UNSIGNED_SHORT, 0); };

  function toScreen(out, x, y, z) {          // world → CSS px in the viewport
    M.point(v4, mPV, x, y, z);
    out[0] = (v4[0] / v4[3] * 0.5 + 0.5) * S.w; out[1] = (1 - (v4[1] / v4[3] * 0.5 + 0.5)) * S.h; return out;
  }
  const sc = [0, 0], sc2 = [0, 0];

  function draw() {
    gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    if (!S.has || S.size < 8) { place(false); return; }
    const aspect = S.w / S.h, dark = S.slotDark != null ? S.slotDark : S.dark;
    // camera: a little above, drifting with the pointer; then the picture is moved and sized to the slot (a lens shift, so the rig
    // looks the same wherever it stands)
    const az = S.camX * 0.13, el = 8 * RAD - S.camY * 0.05;
    const eye = [TARGET[0] + Math.sin(az) * Math.cos(el) * DIST, TARGET[1] + Math.sin(el) * DIST, TARGET[2] + Math.cos(az) * Math.cos(el) * DIST];
    M.perspective(mP, FOV, aspect, 0.5, 60); M.lookAt(mV, eye, TARGET, [0, 1, 0]);
    const unit = S.h / (2 * DIST * Math.tan(FOV / 2));                     // CSS px per world unit at the target, before zoom
    const zoom = S.size / (BOX * unit) * (0.82 + 0.18 * (1 - Math.pow(1 - S.pop, 3)));          // it grows a little as it appears
    const ox = S.cx / S.w * 2 - 1, oy = 1 - (S.cy - S.hopY) / S.h * 2;
    mT.set([zoom, 0, 0, 0, 0, zoom, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]); M.mul(mP, mT, mP);
    mP[8] += ox * mP[11]; mP[9] += oy * mP[11]; mP[12] += ox * mP[15]; mP[13] += oy * mP[15];
    M.mul(mPV, mP, mV);

    const t = S.t, amb = dark ? [0.2, 0.22, 0.24] : [0.5, 0.49, 0.47];
    const baseCol = dark ? [0.13, 0.135, 0.125] : [0.985, 0.975, 0.955], tint = PET_TINT[S.pet] || PET_TINT.cat;
    const turn = S.nextPet ? (S.flip < 0.5 ? S.flip * Math.PI : (S.flip - 1) * Math.PI) : 0;       // 0 → 90°, then -90° → 0
    const yaw = S.yaw + turn + S.wob * 0.4, sq = S.squash, sY = 2.0 * (1 + sq), sX = 1.846 * (1 - sq * 0.6);
    const petY = 0.115 + (S.jumpY || 0);
    const entered = ease(S.entered);

    // floor shadows first, without depth
    gl.disable(gl.DEPTH_TEST); gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.useProgram(P.disc.prog); gl.bindVertexArray(quad);
    gl.uniformMatrix4fv(P.disc.u.uPV, false, mPV); gl.uniform1i(P.disc.u.uBillboard, 0); gl.uniform1f(P.disc.u.uAdd, 0);
    M.trs(mM, 0.12, 0, 0.05, 0, 0, 0, 1.7, 1, 1.3); gl.uniformMatrix4fv(P.disc.u.uM, false, mM);
    gl.uniform3fv(P.disc.u.uColor, [0, 0, 0]); gl.uniform1f(P.disc.u.uAlpha, (dark ? 0.5 : 0.2) * entered); gl.uniform1f(P.disc.u.uPow, 1.7); gl.drawArrays(gl.TRIANGLES, 0, 6);
    if (dark) {                                                               // in the dark the base sits in a pool of its own light
      M.trs(mM, 0, 0, 0, 0, 0, 0, 2.6, 1, 2.2); gl.uniformMatrix4fv(P.disc.u.uM, false, mM); gl.uniform1f(P.disc.u.uAdd, 1);
      gl.uniform3fv(P.disc.u.uColor, tint); gl.uniform1f(P.disc.u.uAlpha, 0.1 * entered); gl.uniform1f(P.disc.u.uPow, 2.2); gl.drawArrays(gl.TRIANGLES, 0, 6);
    }
    const sheet = tex[S.pet], rect = [S.frame * CELL[0] / SHEET[0], ROWS[S.anim] * CELL[1] / SHEET[1], CELL[0] / SHEET[0], CELL[1] / SHEET[1]];
    const sprite = (mode, model, opacity) => {
      gl.uniformMatrix4fv(P.sprite.u.uM, false, model); gl.uniform1i(P.sprite.u.uMode, mode); gl.uniform1f(P.sprite.u.uOpacity, opacity);
      gl.drawArrays(gl.TRIANGLES, 0, 6);
    };
    if (sheet && sheet.ok) {
      gl.useProgram(P.sprite.prog); gl.bindVertexArray(quad);
      gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, sheet.t); gl.uniform1i(P.sprite.u.uTex, 0);
      gl.uniformMatrix4fv(P.sprite.u.uPV, false, mPV); gl.uniform4fv(P.sprite.u.uRect, rect); gl.uniform2f(P.sprite.u.uTexel, 1 / SHEET[0], 1 / SHEET[1]);
      gl.uniform3fv(P.sprite.u.uTint, dark ? [0.75, 0.95, 0.9] : [0.55, 0.62, 0.6]); gl.uniform1f(P.sprite.u.uSheen, 0.75 + yaw * 1.6 + S.camX * 0.5);
      gl.uniform1f(P.sprite.u.uPlate, dark ? 0.5 : 1);
      // the standee laid on the floor along the light: x stays, height becomes depth going back and to the right
      const c = Math.cos(yaw), s = Math.sin(yaw), lift = 1 - clamp((S.jumpY || 0) * 0.7, 0, 0.5);
      mM.set([c * sX, 0, -s * sX, 0, 0.42 * sY, 0, -0.62 * sY, 0, 0, 1, 0, 0, 0.02, 0.001, -0.02, 1]);
      sprite(2, mM, (dark ? 0.42 : 0.3) * entered * lift);
    }

    // solid things, with depth
    gl.enable(gl.DEPTH_TEST); gl.depthMask(true); gl.disable(gl.BLEND);
    gl.useProgram(P.mesh.prog); gl.uniformMatrix4fv(P.mesh.u.uPV, false, mPV); gl.uniform3fv(P.mesh.u.uAmb, amb); gl.uniform3fv(P.mesh.u.uAccent, tint);
    M.trs(mM, 0, 0, 0, 0, yaw * 0.25, 0, 1, 1, 1); setMesh(P.mesh.u, mM, baseCol, { mode: 3, gloss: 0.75 }); drawMesh(G.base);
    if (sheet && sheet.ok) {
      gl.useProgram(P.sprite.prog); gl.bindVertexArray(quad);
      M.trs(mM, 0, petY, 0, 0, yaw, S.wob * 0.25, sX, sY, 1); sprite(0, mM, 1);
    }
    gl.useProgram(P.mesh.prog);
    for (let i = 0; i < 3; i++) {
      const r = S.rings[i], g = RING[i], show = ease(clamp(r.show, 0, 1));
      if (show < 0.01) continue;
      const sway = reduced ? 0 : Math.sin(t / 3100) * 2.5 * RAD, R = g.R * (0.55 + 0.45 * show);
      M.trs(mR[i], 0, 0.92, 0, g.tilt * RAD + (reduced ? 0 : Math.sin(t / 4300) * 2 * RAD), 0, g.roll * RAD + sway, R, R, R);
      mT.set(M.trs(mM, 0, 0, 0, 0, g.phase * RAD, 0, 1, 1, 1)); M.mul(mR[i], mR[i], mT);
      const col = ringColor(r.v), fill = clamp(r.v, 0.004, 0.999) * show;
      setMesh(P.mesh.u, mR[i], col, { mode: 1, fill, emis: [col[0] * 0.55, col[1] * 0.55, col[2] * 0.55], pulse: reduced ? 2 : (t / (2600 - S.burn * 1700) + i * 0.31) % 1 }); drawMesh(G.ring);
      // rounded ends
      for (const a of [0, fill]) {
        const ang = a * TAU; M.point(v4, mR[i], -Math.cos(ang), 0, Math.sin(ang));
        M.trs(mM, v4[0], v4[1], v4[2], 0, 0, 0, 0.036 * R, 0.036 * R, 0.036 * R);
        setMesh(P.mesh.u, mM, col, { emis: [col[0] * 0.5, col[1] * 0.5, col[2] * 0.5], gloss: 0.9 }); drawMesh(G.ball);
      }
    }

    // see-through things, back to front enough: ring tracks, the acrylic plate, glows
    gl.enable(gl.BLEND); gl.depthMask(false);
    for (let i = 0; i < 3; i++) {
      const r = S.rings[i], show = ease(clamp(r.show, 0, 1)); if (show < 0.01) continue;
      setMesh(P.mesh.u, mR[i], dark ? [0.8, 0.84, 0.82] : [0.3, 0.28, 0.25], { mode: 2, fill: clamp(r.v, 0.004, 0.999) * show, alpha: (dark ? 0.34 : 0.3) * show }); drawMesh(G.track);
    }
    if (sheet && sheet.ok) {
      gl.useProgram(P.sprite.prog); gl.bindVertexArray(quad);
      M.trs(mM, 0, petY, 0, 0, yaw, S.wob * 0.25, sX, sY, 1); sprite(1, mM, 1);
    }
    gl.useProgram(P.disc.prog); gl.bindVertexArray(quad); gl.uniform1i(P.disc.u.uBillboard, 1); gl.uniform1f(P.disc.u.uAdd, 1); gl.uniform1f(P.disc.u.uPow, 2.4);
    for (let i = 0; i < 3; i++) {
      const r = S.rings[i], show = ease(clamp(r.show, 0, 1)); if (show < 0.05) continue;
      const fill = clamp(r.v, 0.004, 0.999) * show, ang = fill * TAU, col = ringColor(r.v);
      M.point(v4, mR[i], -Math.cos(ang), 0, Math.sin(ang));
      const gs = (0.26 + S.burn * 0.12 + Math.sin(t / 420 + i) * 0.02) * zoom;
      gl.uniform3f(P.disc.u.uCenter, v4[0], v4[1], v4[2]); gl.uniform2f(P.disc.u.uSize, gs / aspect * 0.4, gs * 0.4);
      gl.uniform3fv(P.disc.u.uColor, col); gl.uniform1f(P.disc.u.uAlpha, (dark ? 0.85 : 0.5) * show); gl.drawArrays(gl.TRIANGLES, 0, 6);
    }
    gl.depthMask(true); gl.bindVertexArray(null);
    place(true);
  }

  // DOM that rides on the rig: the button over the pet, the speech bubble, the ring labels
  function place(on) {
    const hide = el => { if (el && el.style.visibility !== "hidden") el.style.visibility = "hidden"; };
    const show = el => { if (el.style.visibility !== "visible") el.style.visibility = "visible"; };
    if (!on) { hide(overlay.hit); hide(overlay.bubble); (overlay.labels || []).forEach(hide); return; }
    const top = toScreen(sc, 0, 2.2 + (S.jumpY || 0), 0), feet = toScreen(sc2, 0, 0.1, 0), hgt = feet[1] - top[1], wdt = hgt * 0.8;
    if (overlay.hit) { const s = overlay.hit.style; show(overlay.hit); s.transform = "translate3d(" + (top[0] - wdt / 2).toFixed(1) + "px," + top[1].toFixed(1) + "px,0)"; s.width = wdt.toFixed(1) + "px"; s.height = hgt.toFixed(1) + "px"; }
    if (overlay.bubble) {
      // the bubble stays inside the card the pet stands in; its tail keeps pointing at the pet
      let bx = top[0];
      const slot = S.slot && S.slots.get(S.slot), inner = overlay.bubble.firstElementChild;
      if (slot && slot.host && inner && !S.hop && overlay.bubble.classList.contains("show")) {
        const hr = slot.host.getBoundingClientRect(), half = inner.offsetWidth / 2 + 14;
        if (hr.right - hr.left > half * 2) bx = clamp(bx, hr.left + half, hr.right - half);
      }
      show(overlay.bubble); overlay.bubble.style.transform = "translate3d(" + bx.toFixed(1) + "px," + (top[1] - 6).toFixed(1) + "px,0)";
      overlay.bubble.style.setProperty("--tail", (top[0] - bx).toFixed(1) + "px");
    }
    (overlay.labels || []).forEach((el, i) => {
      const r = S.rings[i], shown = r.on && r.show > 0.6 && !S.hop;
      if (!shown) { hide(el); return; }
      const ang = clamp(r.v, 0.004, 0.999) * TAU; M.point(v4, mR[i], -Math.cos(ang) * 1.1, 0, Math.sin(ang) * 1.1);
      const p = toScreen(sc, v4[0], v4[1], v4[2]); show(el);
      el.style.transform = "translate3d(" + p[0].toFixed(1) + "px," + p[1].toFixed(1) + "px,0)";
      el.dataset.side = p[0] < S.cx ? "l" : "r";
    });
  }

  function frame(now) {
    S.raf = 0; if (!S.alive) return;
    const dt = S.last ? Math.min(50, now - S.last) : 16; S.last = now;
    step(dt); draw();
    const idle = !S.has && !S.hop;
    if (!idle && !document.hidden && !(reduced && S.settled > 30)) { S.settled = (S.settled || 0) + 1; S.raf = requestAnimationFrame(frame); }
    else { S.running = false; S.last = 0; }
  }
  function wake() { S.settled = 0; if (!S.alive || S.raf || document.hidden) return; S.running = true; S.raf = requestAnimationFrame(frame); }

  // ── events ──
  const onPointer = e => { if (reduced || e.pointerType === "touch") return; S.px = clamp(e.clientX / innerWidth * 2 - 1, -1, 1); S.py = clamp(e.clientY / innerHeight * 2 - 1, -1, 1); };
  const onLeave = () => { S.px = 0; S.py = 0; };
  const onVis = () => { if (!document.hidden) wake(); };
  const onLost = e => { e.preventDefault(); S.alive = false; if (opts.onError) opts.onError(new Error("context lost")); };
  addEventListener("pointermove", onPointer, { passive: true }); document.addEventListener("pointerleave", onLeave);
  addEventListener("scroll", wake, { passive: true }); addEventListener("resize", () => { resize(); wake(); });
  document.addEventListener("visibilitychange", onVis); canvas.addEventListener("webglcontextlost", onLost);
  if (overlay.hit) {                                   // drag the pet sideways to spin the standee
    const h = overlay.hit;
    h.addEventListener("pointerdown", e => { S.drag = { x: e.clientX, yaw: S.yaw, moved: 0 }; try { h.setPointerCapture(e.pointerId); } catch (err) {} });
    h.addEventListener("pointermove", e => { if (!S.drag) return; const dx = e.clientX - S.drag.x; S.drag.moved = Math.max(S.drag.moved, Math.abs(dx)); S.yawTo = S.drag.yaw + dx * 0.012; wake(); });
    const up = () => { if (S.drag && S.drag.moved > 6) S.yawV += 0; S.drag = null; };
    h.addEventListener("pointerup", up); h.addEventListener("pointercancel", up);
  }
  resize(); loadPet(S.pet);

  return {
    pets: PETS,
    get pet() { return S.nextPet || S.pet; },
    setTheme(dark) { S.dark = !!dark; wake(); },
    // slots: [{key, el, scale?, ax?, ay?}] — elements the rig can stand in
    setSlots(list) { S.slots = new Map(list.map(s => [s.key, s])); wake(); },
    goTo(key, instant) {
      if (!S.slots.has(key) || key === S.slot) return;
      const first = S.slot == null; S.slot = key;
      if (first || instant || reduced || !S.has) { S.hop = null; S.entered = first ? 0 : Math.min(S.entered, 0.45); S.pop = reduced ? 1 : 0; }
      else { S.hop = { cx: S.cx, cy: S.cy, size: S.size, t: 0, dur: 760 }; setAnim("jumping"); }
      wake();
    },
    // values 0..1 per ring, or null to put a ring away
    setRings(values) { values.forEach((v, i) => { const r = S.rings[i]; if (!r) return; if (v == null) r.on = 0; else { r.on = 1; r.to = clamp(v, 0, 1); } }); wake(); },
    setBurn(on) { S.burnTo = on ? 1 : 0; wake(); },
    setPet(name) { if (!PETS.includes(name) || name === (S.nextPet || S.pet)) return; loadPet(name); S.nextPet = name; S.flip = S.flip > 0 ? S.flip : 0; wake(); },
    preload(name) { return loadPet(name); },
    play(name, loopMs) { setAnim(name, loopMs); wake(); },
    // the animation the pet rests in: idle, waiting (half used) or failed (nearly out)
    setMood(name) { if (!(name in ROWS)) name = "idle"; if (name === S.mood) return; const was = S.mood; S.mood = name; if (S.anim === was) setAnim(name); wake(); },
    jump() { if (!S.jump) { S.jump = { t: 0 }; setAnim("jumping"); wake(); } },
    poke() { S.wobV += 0.004 * (Math.random() < 0.5 ? -1 : 1); wake(); },
    wake,
    destroy() { S.alive = false; cancelAnimationFrame(S.raf); removeEventListener("pointermove", onPointer); removeEventListener("scroll", wake); document.removeEventListener("visibilitychange", onVis); const ext = gl.getExtension("WEBGL_lose_context"); if (ext) ext.loseContext(); },
  };
}
