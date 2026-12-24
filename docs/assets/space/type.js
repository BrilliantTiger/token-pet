// The page's headlines as things in the room: each line is drawn once into a one-channel picture and stretched over a wall that
// bends around the plinth. A line comes up out of its own bottom edge when its chapter is reached, and sinks back when it is left.
import * as THREE from 'three';

const VS = 'varying vec2 vUv; varying vec3 vW; void main(){ vUv = uv; vec4 w = modelMatrix * vec4(position, 1.0); vW = w.xyz; gl_Position = projectionMatrix * viewMatrix * w; }';
const FS = `
uniform sampler2D uMap; uniform vec3 uCol; uniform float uShift; uniform float uAlpha; uniform float uGain; uniform float uK; uniform float uMirror; uniform vec2 uFoot; uniform float uBlur; uniform float uSoft; varying vec2 vUv; varying vec3 vW;
void main(){ float y = vUv.y - uShift; if (y < 0.0) discard; float b = uBlur + uSoft;
  // out of focus: the smaller copies of the picture, two of them so that the blur has no steps
  float a = b < 0.01 ? texture2D(uMap, vec2(vUv.x, y)).r : mix(texture2D(uMap, vec2(vUv.x, y), b).r, texture2D(uMap, vec2(vUv.x, y), b + 1.0).r, 0.5);
  a *= uAlpha * smoothstep(0.0, 0.06, y);
  a *= mix(1.0, 1.0 - smoothstep(0.0, uFoot.y, vW.y - uFoot.x), uMirror);          // in the floor's mirror only what is near the floor is seen
  if (a < 0.004) discard;
  gl_FragColor = vec4(uCol * uGain * uK * a, a * mix(0.55, 1.0, uK)); }`;

// every headline at once: the picture the floor mirrors is drawn with its brightness turned down (TYPE_K), out of focus
// (TYPE_SOFT) and with the letters fading out upward from the floor (TYPE_MIRROR 1), the way a polished floor loses a thing
// that stands away from it
export const TYPE_K = {value: 1}, TYPE_MIRROR = {value: 0}, TYPE_SOFT = {value: 0};
export const FAMILY = {display: '"Bricolage Grotesque Variable", "Pretendard Variable", "Pretendard JP Variable", system-ui, sans-serif'};
let meter = null;
// one line of type as a picture of its coverage; ink: 'fill' or 'line' (an outline)
function drawLine(text, px, weight, ink, maxTex) {
  meter = meter || document.createElement('canvas').getContext('2d');
  const font = p => weight + ' ' + p + 'px ' + FAMILY.display;
  meter.font = font(100); try { meter.letterSpacing = '-3px'; } catch (e) {}
  const met = meter.measureText(text), w100 = Math.max(10, met.width), desc = Math.min(0.3, Math.max(0, (met.actualBoundingBoxDescent || 0) / 100));
  const pad = 0.12; let p = px; if ((w100 / 100 + pad * 2) * p > maxTex) p = Math.floor(maxTex / (w100 / 100 + pad * 2));
  const c = document.createElement('canvas'); c.width = Math.ceil((w100 / 100 + pad * 2) * p); c.height = Math.ceil(p * 1.3);
  const g = c.getContext('2d'); g.font = font(p); try { g.letterSpacing = (-0.03 * p) + 'px'; } catch (e) {}
  g.textBaseline = 'alphabetic'; g.fillStyle = '#fff'; g.strokeStyle = '#fff'; g.lineJoin = 'round';
  g.fillText(text, pad * p, p * 0.98);
  // an outline: the letter grown by the line's width, minus the letter. Stroking alone would also draw the seams inside a letter
  // whose parts overlap (most Hangul in a variable face).
  if (ink === 'line') { g.lineWidth = Math.max(3, p * 0.03); g.strokeText(text, pad * p, p * 0.98); g.globalCompositeOperation = 'destination-out'; g.fillText(text, pad * p, p * 0.98); g.globalCompositeOperation = 'source-over'; }
  const src = g.getImageData(0, 0, c.width, c.height).data, a = new Uint8Array(c.width * c.height);
  for (let y = 0; y < c.height; y++) { const row = (c.height - 1 - y) * c.width * 4, o = y * c.width; for (let x = 0; x < c.width; x++) a[o + x] = src[row + x * 4 + 3]; }
  const t = new THREE.DataTexture(a, c.width, c.height, THREE.RedFormat, THREE.UnsignedByteType);
  t.minFilter = THREE.LinearMipmapLinearFilter; t.magFilter = THREE.LinearFilter; t.generateMipmaps = true; t.anisotropy = 8; t.unpackAlignment = 1; t.needsUpdate = true;
  return {tex: t, em: c.width / p, pad, desc};
}
// lines: [{text, ink}], size: the height of a line's letters in metres, maxW: the widest a line may run along the wall,
// bend: the wall's radius (0: flat), align: -1 left, 0 centre, 1 right, lead: line advance in sizes
export function makeType(opt) {
  const g = new THREE.Group(), lines = [], maxTex = opt.maxTex || 4096, weight = opt.weight || 800;
  const drawn = opt.lines.map(l => drawLine(l.text, opt.px || 420, l.weight || weight, l.ink || 'fill', maxTex));
  let size = opt.size; const widest = Math.max(...drawn.map(d => d.em - d.pad * 2));
  if (opt.maxW && widest * size > opt.maxW) size = opt.maxW / widest;
  const lead = (opt.lead || 0.98) * size, n = drawn.length, bend = opt.bend || 0, align = opt.align == null ? -1 : opt.align, W = widest * size;
  const foot = {value: new THREE.Vector2(0, size * 1.25)}, blur = {value: 0};   // blur: how far out of focus the whole headline is (0: sharp)   // x: the height the wall stands at, y: the height above it at which its mirror image is gone
  const drop = drawn[n - 1].desc * size;            // the last line's tails (g, p, y, a comma) reach below its feet: the wall stands on them
  drawn.forEach((d, i) => {
    const w = d.em * size, h = 1.3 * size, inner = (d.em - d.pad * 2) * size;
    const x0 = (align < 0 ? -W / 2 : align > 0 ? W / 2 - inner : -inner / 2) - d.pad * size;   // where the picture's left edge sits along the wall
    const seg = Math.max(8, Math.ceil(w / 0.35)), geo = new THREE.PlaneGeometry(w, h, seg, 1), pos = geo.attributes.position;
    const yb = (n - 1 - i) * lead - 0.32 * size + drop;                                       // the picture's bottom edge: the letters' feet stand at (n-1-i)*lead above the tails
    for (let k = 0; k < pos.count; k++) { const u = pos.getX(k) + w / 2 + x0, y = pos.getY(k) + h / 2 + yb;
      if (bend) pos.setXYZ(k, Math.sin(u / bend) * bend, y, (1 - Math.cos(u / bend)) * bend); else pos.setXYZ(k, u, y, 0); }
    pos.needsUpdate = true; geo.computeBoundingSphere();
    const u = {uMap: {value: d.tex}, uCol: {value: new THREE.Color(opt.color == null ? 0xf2f4ee : opt.color)}, uShift: {value: 1}, uAlpha: {value: 1}, uK: TYPE_K, uMirror: TYPE_MIRROR, uSoft: TYPE_SOFT, uBlur: blur, uFoot: foot, uGain: {value: opt.gain == null ? 1.5 : opt.gain}};
    const m = new THREE.Mesh(geo, new THREE.ShaderMaterial({uniforms: u, vertexShader: VS, fragmentShader: FS, transparent: true, depthWrite: false, side: THREE.DoubleSide,
      blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor}));
    m.renderOrder = 2; m.frustumCulled = false; g.add(m); lines.push({m, u, tex: d.tex});
  });
  g.userData = {size, width: W, height: (n - 1) * lead + size + drop, lines, foot, blur};
  // v: 0 hidden … 1 standing; the lines follow one another
  g.userData.reveal = (v, alpha) => { lines.forEach((l, i) => { const s = Math.min(1, Math.max(0, v * (1 + 0.22 * (n - 1)) - 0.22 * i)), e = 1 - Math.pow(1 - s, 3);
    l.u.uShift.value = (1 - e) * 0.86; l.u.uAlpha.value = (alpha == null ? 1 : alpha) * Math.min(1, s * 3); l.m.visible = s > 0.001; }); };
  g.userData.dispose = () => { lines.forEach(l => { l.m.geometry.dispose(); l.m.material.dispose(); l.tex.dispose(); }); };
  g.userData.reveal(0);
  return g;
}
