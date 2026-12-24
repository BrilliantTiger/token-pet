// What the page's parts each bring to the desk, all of it standing there from the start but the last: a three-key pad for the three AIs, a
// puck that weighs the usage, a clock that counts down to the reset, the three sessions on the monitor, a switch box that
// connects the AIs, the five pets as acrylic stand-ups, a little printer for the newest release, and the box it all comes in,
// which comes down onto the desk when the cat goes to fetch it.
import * as THREE from 'three';
import {TAU, clamp, lerp, damp, ease, drawn, roundRect, roundedPlane, FONT, slab, panel, lit, contact, arrived} from './kit.js';
import {MAT, MONITOR} from './room.js';
import {arcMaterial} from './rings.js';

export const PAD = {x: -2.45, z: 1.0, turn: 0.04}, PUCK = {x: -6.6, z: 2.0, r: 1.45, h: 0.16}, CLOCK = {x: -9.45, z: -1.9, turn: 0.75}, SWITCH = {x: 6.4, z: 1.45, turn: -0.14},
  SHELF = {x: 8.05, z: -0.75, turn: -0.12, h: 0.3, h2: 1.05, w: 3.5, d: 1.5, gap: 1.1, s: 1.4, fan: 0.09}, CARD = {x: 4.1, z: -1.9, turn: -0.06}, BOX = {x: 9.35, z: 3.0, w: 1.7, h: 0.8, d: 1.4, turn: 0.16};   // (the box is turned a little away from where the last part looks from: two of its sides are seen, and it is a box and not a brown square)
export const PETS = ['cat', 'dog', 'fox', 'scorpion', 'elephant'];
const ASK_BOX = {kind: 'box'};   // what a download row asks the cat to look at
const PROVIDERS = [['claude', 'm-claude', '#D97757'], ['codex', 'm-openai', '#18160F'], ['gemini', 'm-gemini', '#3B7DF0']];
const TERM_W = 2.62, TERM_H = 1.7;

// one of the page's own inline marks (a provider's logo, the download arrow) as a texture
export function markTexture(id, color, size = 256){
  const tex = drawn(size, size, () => {}), sym = document.getElementById(id);
  if (!sym) return tex;
  const svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="' + (sym.getAttribute('viewBox') || '0 0 24 24') + '" width="' + size + '" height="' + size + '" fill="' + color + '" color="' + color + '">' + sym.innerHTML + '</svg>';
  const img = new Image(); img.onload = () => { tex.userData.redraw(g => { const p = size * 0.14; g.drawImage(img, p, p, size - 2 * p, size - 2 * p); }); arrived(); };
  img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg); return tex;
}
function drawTerm(g, w, h, d){
  g.clearRect(0, 0, w, h); roundRect(g, 1, 1, w - 2, h - 2, 22); g.fillStyle = d.front ? '#1B1A13' : '#15140F'; g.fill();
  g.lineWidth = 2; g.strokeStyle = d.wait ? 'rgba(255,197,61,.75)' : d.done ? 'rgba(59,224,166,.7)' : 'rgba(255,255,255,.16)'; g.stroke();
  for (let i = 0; i < 3; i++){ g.beginPath(); g.arc(28 + i * 20, 30, 6, 0, TAU); g.fillStyle = '#56544a'; g.fill(); }
  g.font = '600 20px ' + FONT.mono + ',' + FONT.body; g.textBaseline = 'middle'; g.textAlign = 'left'; g.fillStyle = '#F3EFE6'; g.fillText(d.name || '', 98, 31);
  if (d.state){ g.font = '600 16px ' + FONT.body; const tw = g.measureText(d.state).width + 22; roundRect(g, w - tw - 18, 16, tw, 30, 15);
    g.fillStyle = d.wait ? '#FFC53D' : '#3BE0A6'; g.fill(); g.fillStyle = '#16150F'; g.fillText(d.state, w - tw - 7, 32); }
  g.fillStyle = 'rgba(255,255,255,.1)'; g.fillRect(1, 58, w - 2, 1.5);
  let y = 92; g.font = '500 19px ' + FONT.mono + ',' + FONT.body;
  for (const [cls, text] of d.lines || []){ g.fillStyle = cls === 'p' ? '#50C878' : cls === 'q' ? '#FFC53D' : cls === 't' ? '#D8D2C4' : '#A39D8F'; g.fillText(text, 26, y, w - 52); y += 31; }
}
// The puck's printed scale, white so it can be tinted. It starts at the right and runs anticlockwise seen from above, as the gauges fill.
function dialTexture(){
  return drawn(1024, 1024, (g, w) => { const A = v => -v * TAU; g.translate(w / 2, w / 2); g.strokeStyle = '#fff'; g.fillStyle = '#fff';
    for (let i = 0; i < 100; i++){ const a = A(i / 100), long = i % 10 === 0, r0 = long ? 404 : 424, r1 = 446;
      g.lineWidth = long ? 4 : 2; g.beginPath(); g.moveTo(Math.cos(a) * r0, Math.sin(a) * r0); g.lineTo(Math.cos(a) * r1, Math.sin(a) * r1); g.stroke(); }
    g.font = '600 28px ' + FONT.mono; g.textAlign = 'center'; g.textBaseline = 'middle';
    for (let i = 0; i < 4; i++){ if (i === 2) continue; const a = A(i / 4); g.fillText(String(i * 25), Math.cos(a) * 484, Math.sin(a) * 484); } });   // 50 is one of the marked limits
}
// where a gauge changes colour, as in the app: amber from 50%, red from 85%
function limitsTexture(){
  return drawn(1024, 1024, (g, w) => { g.translate(w / 2, w / 2); g.lineCap = 'round'; g.font = '700 28px ' + FONT.mono; g.textAlign = 'center'; g.textBaseline = 'middle';
    for (const [v, col] of [[0.5, '#D48A00'], [0.85, '#E2432F']]){ const a = -v * TAU; g.strokeStyle = col; g.fillStyle = col; g.lineWidth = 9;
      g.beginPath(); g.moveTo(Math.cos(a) * 398, Math.sin(a) * 398); g.lineTo(Math.cos(a) * 452, Math.sin(a) * 452); g.stroke(); g.fillText(String(Math.round(v * 100)), Math.cos(a) * 484, Math.sin(a) * 484); } });
}

export class Props {
  constructor({room, base, tweens, reduced}){
    const g = this.group = new THREE.Group(); g.name = 'props'; this.room = room; this.tweens = tweens; this.reduced = reduced; this.base = base; this.pickable = []; this.t = 0; this.attendT = 0; this.pollT = 2.4; this.pollKey = null;   // (the first asking round comes when the cat has turned round and waved: the three keys light one after another, and it looks at them)
    const add = (parent, geo, mat, x = 0, y = 0, z = 0) => { const m = lit(new THREE.Mesh(geo, mat)); m.position.set(x, y, z); parent.add(m); return m; };
    const grp = (parent, x = 0, y = 0, z = 0, ry = 0) => { const o = new THREE.Group(); o.position.set(x, y, z); o.rotation.y = ry; parent.add(o); return o; };
    const lathe = (pts, seg = 64) => new THREE.LatheGeometry(pts.map(p => new THREE.Vector2(p[0], p[1])), seg);
    const std = o => new THREE.MeshStandardMaterial(o), phys = o => new THREE.MeshPhysicalMaterial(o);
    const decal = (tex, w, h, more) => new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial(Object.assign({map: tex, transparent: true, depthWrite: false}, more)));
    const flat = (m, y) => { m.rotation.x = -Math.PI / 2; m.position.y = y; return m; };
    const shade = (w, d, r, soft, a, x, y, z, ry = 0) => { const m = contact(w, d, r, soft, a); m.position.set(x, y + 0.006, z); m.rotation.z = ry; g.add(m); return m; };
    // the pets' step is cut from the desk's own oak, one board of it; the box is corrugated board, whose flutes show through
    // its liner as faint bands and whose paper has fibres in it
    const grain = t => { const c = t.clone(); c.repeat.set(1 / 10.5, 0.1); c.offset.set(0.31, 0.3905); c.needsUpdate = true; return c; };
    const board = (relief, turn) => {
      const t = drawn(256, 256, (g, w, h) => { let s = 7; const R = () => (s = (s * 16807) % 2147483647) / 2147483647;   // the same fibres each time it is drawn
        g.fillStyle = relief ? '#808080' : '#C59F72'; g.fillRect(0, 0, w, h);
        for (let x = 0; x < w; x++){ const k = Math.sin(x / w * 16 * TAU); g.fillStyle = relief ? 'rgba(' + (k > 0 ? '255,255,255,' : '0,0,0,') + (Math.abs(k) * 0.16).toFixed(3) + ')' : 'rgba(255,238,208,' + (Math.max(0, k) * 0.05).toFixed(3) + ')'; g.fillRect(x, 0, 1, h); }
        for (let i = 0; i < 900; i++){ const x = R() * w, y = R() * h, l = 2 + R() * 9, a = R() * TAU, pale = R() < 0.5; g.strokeStyle = relief ? 'rgba(' + (pale ? '255,255,255,' : '0,0,0,') + '0.1)' : pale ? 'rgba(250,232,200,' + (0.05 + R() * 0.12).toFixed(3) + ')' : 'rgba(96,66,34,' + (0.05 + R() * 0.1).toFixed(3) + ')';
          g.lineWidth = 0.6 + R() * 0.7; g.beginPath(); g.moveTo(x, y); g.lineTo(x + Math.cos(a) * l, y + Math.sin(a) * l); g.stroke(); } }, relief ? {srgb: false, aniso: 8} : {aniso: 8});
      t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(1 / 1.2, 1 / 1.2); if (turn){ t.center.set(0.5, 0.5); t.rotation = Math.PI / 2; } return t; };
    const M = this.mats = {
      cream: phys({color: 0xF1EBDD, roughness: 0.5, clearcoat: 0.35, clearcoatRoughness: 0.3}), white: phys({color: 0xF7F3EA, roughness: 0.46, clearcoat: 0.12, clearcoatRoughness: 0.48}), graphite: std({color: 0x232427, roughness: 0.45, metalness: 0.15}),
      alu: std({color: 0xD2D3D2, roughness: 0.32, metalness: 1}), brass: std({color: 0xC09A5E, roughness: 0.3, metalness: 1}), oak: std({color: 0xEDE6D9, roughness: 0.55, map: grain(room.mats.oak.map), bumpMap: grain(room.mats.oak.bumpMap), bumpScale: 1.1}),
      glass: std({color: 0x060606, roughness: 0.32}), kraft: std({map: board(false), bumpMap: board(true), bumpScale: 0.45, roughness: 0.92}), kraftTurn: std({map: board(false, true), bumpMap: board(true, true), bumpScale: 0.45, roughness: 0.92}), kraftIn: std({color: 0xE2DDD7, map: board(false), roughness: 0.95}), paper: std({color: 0xFBF8F1, roughness: 0.8}),
      acrylic: phys({color: 0xffffff, roughness: 0.05, transparent: true, opacity: 0.22, clearcoat: 1, clearcoatRoughness: 0.05, envMapIntensity: 1.7}),
    };

    // providers: a three-key pad; each key is one AI and can be pressed
    { const p = this.padGroup = grp(g, PAD.x, MAT.h, PAD.z, PAD.turn); add(p, slab(2.36, 0.18, 1.0, 0.16, 0.04), M.graphite); shade(2.36, 1.0, 0.16, 0.26, 0.5, PAD.x, MAT.h, PAD.z, PAD.turn);
      const capG = slab(0.66, 0.26, 0.68, 0.13, 0.05), P = capG.attributes.position; for (let i = 0; i < P.count; i++) if (P.getY(i) > 0.13){ P.setX(i, P.getX(i) * 0.9); P.setZ(i, P.getZ(i) * 0.9); } capG.computeVertexNormals();
      this.keys = PROVIDERS.map(([key, id, color], i) => { const k = grp(p, (i - 1) * 0.74, 0.16, -0.06), cap = add(k, capG, M.cream.clone());
        k.add(flat(decal(markTexture(id, color), 0.42, 0.42), 0.262));
        const led = flat(new THREE.Mesh(new THREE.PlaneGeometry(0.46, 0.04), new THREE.MeshBasicMaterial({color: 0x3BE0A6, toneMapped: false})), 0.184); led.position.x = (i - 1) * 0.74; led.position.z = 0.4; p.add(led);
        cap.userData.pick = {kind: 'provider', key}; this.pickable.push(cap); return {key, k, cap, led, on: true, down: 0}; }); }

    // usage: a puck with a printed scale; the cat stands on it and the gauges lie round its feet
    { const p = grp(g, PUCK.x, 0, PUCK.z); add(p, lathe([[0, 0], [PUCK.r - 0.04, 0], [PUCK.r, 0.03], [PUCK.r, 0.11], [PUCK.r - 0.05, PUCK.h], [0, PUCK.h]], 96), this.puckMat = M.white.clone()); shade(PUCK.r * 2, PUCK.r * 2, PUCK.r, 0.42, 0.5, PUCK.x, 0, PUCK.z);
      this.usageDial = flat(decal(dialTexture(), 2.8, 2.8, {opacity: 0.5, color: 0x18160F}), PUCK.h + 0.002); this.usageLimits = flat(decal(limitsTexture(), 2.8, 2.8), PUCK.h + 0.003); p.add(this.usageDial, this.usageLimits);
      room.rises.push({disc: [PUCK.x, PUCK.z, PUCK.r - 0.06], h: PUCK.h}); }

    // reset: a clock under the lamp that counts down to the moment the limit comes back
    { const c = grp(g, CLOCK.x, 0, CLOCK.z, CLOCK.turn), body = this.clockBody = grp(c, 0, 0.05, 0); body.rotation.x = -0.14; const hitC = add(body, slab(2.3, 0.98, 0.6, 0.22, 0.05), M.graphite); hitC.userData.pick = {kind: 'clock'}; this.pickable.push(hitC);
      for (const s of [-1, 1]) add(c, slab(0.18, 0.07, 0.56, 0.04, 0.02), M.brass, s * 0.78, 0, 0.02);
      // the bar on its head is what a hand goes for: pressed, it goes down into the body and the count starts again
      const bar = this.clockBar = add(body, slab(0.7, 0.07, 0.2, 0.03, 0.015), M.brass, 0, 0.965, -0.02); bar.userData.pick = {kind: 'clock'}; this.pickable.push(bar);
      const gl = new THREE.Mesh(roundedPlane(2.04, 0.78, 0.13), M.glass); gl.position.set(0, 0.5, 0.3005); body.add(gl);
      this.cdTex = drawn(768, 300, () => {}, {mip: false}); this.cd = decal(this.cdTex, 1.9, 0.742, {toneMapped: false}); this.cd.position.set(0, 0.5, 0.303); body.add(this.cd); this.cdText = ''; this.cdZero = false;
      shade(2.3, 0.72, 0.2, 0.3, 0.5, CLOCK.x, 0, CLOCK.z, CLOCK.turn);
      this.wave = flat(new THREE.Mesh(new THREE.RingGeometry(0.96, 1, 96), new THREE.MeshBasicMaterial({color: 0x3BE0A6, transparent: true, opacity: 0, depthWrite: false, toneMapped: false})), 0.03); this.wave.visible = false; g.add(this.wave);
      // (and a broad one for what is said from close by, on something pale: the thin one is a hairline there, and by day it is not seen at all)
      this.waveB = flat(new THREE.Mesh(new THREE.RingGeometry(0.82, 1, 96), new THREE.MeshBasicMaterial({color: 0x3BE0A6, transparent: true, opacity: 0, depthWrite: false, toneMapped: false})), 0.03); this.waveB.visible = false; g.add(this.waveB); }

    // alerts: the three sessions, as windows on the monitor's own desktop
    { const head = room.screenHead, spots = [[-1.62, 0.44, 0], [1.4, 0.74, 0.012], [0.28, -0.56, 0.024]];
      this.terms = spots.map(([x, y, z], i) => { const tex = drawn(512, 332, () => {}, {aniso: 8});
        const m = new THREE.Mesh(roundedPlane(TERM_W, TERM_H, 0.1), new THREE.MeshBasicMaterial({map: tex, transparent: true, depthWrite: false, toneMapped: false})); m.position.set(x, y, 0.1 + z); m.renderOrder = 2 + i; head.add(m);
        m.userData.pick = {kind: 'term', i}; this.pickable.push(m); return {m, tex, home: m.position.clone(), order: 2 + i, front: 0, data: {name: '', lines: []}}; }); }

    // connect: a switch for each AI, a ring that fills while it installs, and a cable from each to the computer
    { const b = grp(g, SWITCH.x, 0, SWITCH.z, SWITCH.turn); add(b, slab(2.1, 0.3, 1.1, 0.14, 0.04), M.cream); shade(2.1, 1.1, 0.14, 0.28, 0.5, SWITCH.x, 0, SWITCH.z, SWITCH.turn); g.updateMatrixWorld(true);
      this.links = PROVIDERS.map(([key, id, color], i) => { const x = (i - 1) * 0.66, s = grp(b, x, 0.3, 0), mark = flat(decal(markTexture(id, color), 0.36, 0.36), 0.004); mark.position.z = 0.27; s.add(mark);
        add(s, new THREE.CylinderGeometry(0.15, 0.17, 0.05, 32), M.alu, 0, 0.025, -0.17);
        const lever = grp(s, 0, 0.05, -0.17); add(lever, new THREE.CylinderGeometry(0.038, 0.05, 0.34, 16), M.alu, 0, 0.17, 0); add(lever, new THREE.SphereGeometry(0.078, 20, 14), M.alu, 0, 0.37, 0); lever.rotation.x = 0.55;
        const ring = new THREE.Mesh(new THREE.TorusGeometry(0.245, 0.022, 10, 72), arcMaterial(0x3BE0A6)); ring.rotation.x = -Math.PI / 2; ring.position.set(0, 0.014, -0.17); s.add(ring);
        // the groove the ring lies in: all three have it, lit or not, and it warms under the pointer
        const track = new THREE.Mesh(new THREE.TorusGeometry(0.245, 0.016, 8, 72), new THREE.MeshStandardMaterial({color: 0x8E8779, roughness: 0.48, metalness: 0.22, emissive: 0xFFC53D, emissiveIntensity: 0})); track.rotation.x = -Math.PI / 2; track.position.set(0, 0.004, -0.17); s.add(track);
        const p0 = b.localToWorld(new THREE.Vector3(x, 0.08, -0.52)), p1 = b.localToWorld(new THREE.Vector3(x, 0.036, -1.0));
        // (they keep to the lane between where the cat stands for the pets and the corner of the pets' riser, and turn for the computer behind both. There they go
        // round the foot of its stand and up the back of it, as a computer's cables do: none of them ends where it can be seen)
        const lane = (px, pz) => new THREE.Vector3(px, 0.036, pz), o = (1 - i) * 0.08, MX = MONITOR.x, MZ = MONITOR.z, hid = lane(MX + 1.55 - 0.94 * o, MZ - 0.65 + 0.35 * o);
        const curve = new THREE.CatmullRomCurve3([p0, p1, lane(5.9 + i * 0.34, 0.16 + i * 0.07), lane(5.88 + i * 0.1, -0.02), lane(5.84 + i * 0.085, -0.5), lane(5.8 + i * 0.085, -1.02 - i * 0.07), lane(5.3 - i * 0.05, -1.3 - i * 0.12), new THREE.Vector3(3.4 - i * 0.1, 0.036, -1.26 - i * 0.11), lane(MX + 2.12 - 0.8 * o, MZ + 0.95 + 0.6 * o), lane(MX + 1.72 - o, MZ + 0.05), hid, lane(MX + 1.05, MZ - 1.05 + o), lane(MX + 0.48, MZ - 1.07 + o),
          new THREE.Vector3(MX + 0.12 + 0.8 * o, 0.11, MZ - 0.91 + 0.6 * o), new THREE.Vector3(MX + o, 0.134, MZ - 0.65), new THREE.Vector3(MX + o, 0.134, MZ - 0.47), new THREE.Vector3(MX + o, 0.42, MZ - 0.34), new THREE.Vector3(MX + o, 1.2, MZ - 0.387), new THREE.Vector3(MX + o, 2.05, MZ - 0.44)], false, 'catmullrom', 0.5);
        let end = 1, near = 1e9; for (let k = 120; k <= 400; k++){ const d = curve.getPointAt(k / 400).distanceTo(hid); if (d < near){ near = d; end = k / 400; } }   // (how far along it is still in sight: what runs down it goes that far)
        add(g, new THREE.TubeGeometry(curve, 220, 0.034, 12), std({color: key === 'codex' ? new THREE.Color(0x3E4046) : new THREE.Color(color).lerp(new THREE.Color(0x2B2C2F), 0.12), roughness: 0.62}));
        const dot = new THREE.Mesh(new THREE.SphereGeometry(0.052, 16, 12), new THREE.MeshBasicMaterial({color: 0x3BE0A6, toneMapped: false})); dot.visible = false; g.add(dot);
        const press = new THREE.Mesh(new THREE.BoxGeometry(0.6, 0.6, 0.9), new THREE.MeshBasicMaterial({colorWrite: false, depthWrite: false})); press.position.set(0, 0.26, -0.02); press.renderOrder = -1; s.add(press);   // the lever is thin: this is what the pointer finds
        press.userData.pick = {kind: 'link', key}; this.pickable.push(press);
        return {key, lever, ring, track, curve, dot, end, state: 0, pct: 0, shown: 0, hov: 0, held: false, u: i * 0.33}; }); this.linkBusy = false; }

    // pets: the five as acrylic stand-ups on a riser of two steps, three on the upper and two on the lower before the gaps between
    // them, so each is seen whole and large; the one in use stands a little higher. They are fanned toward the middle (fan: how much each is turned from
    // the next), so each plate has the light its own way, and the one pointed at or in use turns to face the front
    { const sh = grp(g, SHELF.x, 0, SHELF.z, SHELF.turn), W = SHELF.w, D = SHELF.d; add(sh, slab(W, SHELF.h, D, 0.09, 0.03), M.oak); add(sh, slab(W - 0.03, SHELF.h2 - SHELF.h + 0.03, D / 2, 0.09, 0.03), M.oak, 0, SHELF.h - 0.03, -D / 4);
      shade(W, D, 0.09, 0.3, 0.5, SHELF.x, 0, SHELF.z, SHELF.turn);
      const plate = panel(0.68, 0.76, 0.05, 0.09, 0.014), foot = new THREE.CylinderGeometry(0.27, 0.29, 0.035, 36);
      // by night each plate is lit from its foot, as such stands are, so a black cat on a dark desk still has an outline
      const glowG = new THREE.PlaneGeometry(0.6, 0.68), glowM = this.standGlow = new THREE.MeshBasicMaterial({map: drawn(96, 128, (gx, w, h) => { roundRect(gx, 3, 3, w - 6, h - 6, 13); gx.clip(); const lg = gx.createLinearGradient(0, h, 0, 0); lg.addColorStop(0, 'rgba(196,255,232,.95)'); lg.addColorStop(0.4, 'rgba(196,255,232,.32)'); lg.addColorStop(0.85, 'rgba(196,255,232,.05)'); lg.addColorStop(1, 'rgba(196,255,232,0)'); gx.fillStyle = lg; gx.fillRect(0, 0, w, h); }), transparent: true, opacity: 0, depthWrite: false, toneMapped: false});
      this.stands = PETS.map((key, i) => { const back = i % 2 === 0, s = grp(sh, (i - 2) * SHELF.gap / 2, back ? SHELF.h2 : SHELF.h, back ? -D / 4 : D / 4); add(s, foot, M.acrylic, 0, 0.018, 0).castShadow = false; const up = grp(s, 0, 0.035, 0), pl = add(up, plate, M.acrylic, 0, 0.38, 0); pl.castShadow = false; up.scale.setScalar(SHELF.s);
        const art = new THREE.Mesh(new THREE.PlaneGeometry(0.6, 0.65), std({roughness: 0.45, alphaTest: 0.42, alphaToCoverage: true})); art.position.set(0, 0.385, 0.027); art.castShadow = true; art.visible = false; up.add(art); const lit2 = new THREE.Mesh(glowG, glowM); lit2.position.set(0, 0.375, 0.0258); up.add(lit2);
        const ring = flat(new THREE.Mesh(new THREE.RingGeometry(0.285, 0.345, 48), new THREE.MeshBasicMaterial({color: 0x17B383, transparent: true, opacity: 0, depthWrite: false, toneMapped: false})), 0.004); s.add(ring);
        pl.userData.pick = {kind: 'pet', key}; this.pickable.push(pl); return {key, up, art, ring, lift: 0, back, turn: (2 - i) * SHELF.fan}; }); this.chosen = 'cat'; }

    // releases: a little printer. It keeps a stub of paper until you come to it, and then feeds out the newest version, since
    // the list on the page is fed the same way, from the project's releases.
    { const c = grp(g, CARD.x, 0, CARD.z, CARD.turn), W = 1.5, H = 0.46, D = 1.0; const hitP = add(c, slab(W, H, D, 0.2, 0.05), M.cream); hitP.userData.pick = {kind: 'printer'}; this.pickable.push(hitP); shade(W, D, 0.2, 0.3, 0.55, CARD.x, 0, CARD.z, CARD.turn);
      add(c, slab(1.16, 0.03, 0.09, 0.03, 0.008), M.graphite, 0, H - 0.014, -0.1);                 // the slot
      add(c, slab(W - 0.34, 0.016, 0.012, 0.005, 0.004), M.graphite, 0, 0.17, D / 2 + 0.001);     // the seam of its lid
      const led = this.relLed = new THREE.Mesh(new THREE.CircleGeometry(0.032, 16), new THREE.MeshBasicMaterial({color: 0x3BE0A6, toneMapped: false})); led.position.set(W / 2 - 0.2, 0.3, D / 2 + 0.004); c.add(led);
      const PW = 1.05, PH = 1.25, pg = new THREE.PlaneGeometry(PW, PH, 1, 18); pg.translate(0, PH / 2, 0);
      { const P = pg.attributes.position; for (let i = 0; i < P.count; i++){ const k = P.getY(i) / PH; P.setZ(i, -0.26 * k * k); } pg.computeVertexNormals(); }     // it leans back as it gets longer
      this.relTex = drawn(512, 610, () => {}, {aniso: 8}); const up = this.relPaper = grp(c, 0, H - 0.012, -0.1); up.rotation.x = -0.1;
      const face = this.relFace = lit(new THREE.Mesh(pg, std({color: 0xE4DDCD, roughness: 0.94, map: this.relTex, emissive: 0xF6F2E8, emissiveMap: this.relTex, emissiveIntensity: 0}))); up.add(face); face.userData.pick = {kind: 'printer'}; this.pickable.push(face);   // by night the slip keeps a little of its own white, as paper does in a dark room
      up.add(lit(new THREE.Mesh(pg, std({color: 0xF4F0E7, roughness: 0.85, side: THREE.BackSide}))));
      this.relOut = 0.12; this.relH = PH; this.relW = PW; this.version = null; }

    // download: the box it comes in, open, with room for a cat. It is not on the desk before the cat comes for it: it comes down as the cat
    // gets near (boxDrop, 0: away, 1: landed and still), so the parts before have the desk's corner to themselves
    { const b = this.box = grp(g, BOX.x, 0, BOX.z, BOX.turn), W = BOX.w, H = BOX.h, D = BOX.d, T = 0.045; add(b, slab(W, T, D, 0.03, 0.01), M.kraftIn);
      for (const s of [-1, 1]){ add(b, slab(T, H, D, 0.015, 0.01), M.kraft, s * (W - T) / 2, 0, 0); add(b, slab(W, H, T, 0.015, 0.01), M.kraft, 0, 0, s * (D - T) / 2);
        const fx = grp(b, s * W / 2, H, 0); fx.rotation.z = -s * 0.9; fx.userData.s = s; (this.boxFlaps = this.boxFlaps || []).push(fx); const fm = add(fx, slab(W * 0.44, T * 0.8, D - 0.05, 0.02, 0.008), M.kraftTurn, s * W * 0.22, -T * 0.4, 0); fm.userData.pick = {kind: 'box'}; this.pickable.push(fm);   // its flutes run on from the wall's, across the fold
        if (s < 0){ const fz = grp(b, 0, H, s * D / 2); fz.rotation.x = s * 0.4; add(fz, slab(W - 0.05, T * 0.8, D * 0.44, 0.02, 0.008), M.kraft, 0, -T * 0.4, s * D * 0.22); } }   // the front flap is folded in, so the label shows
      this.boxTex = drawn(512, 352, () => {}, {aniso: 8}); const label = new THREE.Mesh(roundedPlane(0.86, 0.59, 0.04), std({color: 0xffffff, roughness: 0.6, map: this.boxTex, emissive: 0xF6F2E8, emissiveMap: this.boxTex, emissiveIntensity: 0})); label.position.set(-0.22, 0.36, D / 2 + 0.004); label.receiveShadow = true; b.add(label); this.boxLabel = label;
      const hitB = new THREE.Mesh(new THREE.BoxGeometry(W, H, D), new THREE.MeshBasicMaterial({visible: false})); hitB.position.y = H / 2; hitB.userData.pick = {kind: 'box'}; b.add(hitB); this.pickable.push(hitB); this.boxKick = 0;
      this.boxShade = shade(W, D, 0.03, 0.32, 0.55, BOX.x, 0, BOX.z, BOX.turn); this.boxDrop = 0; room.rises.push({disc: [BOX.x, BOX.z, 0.55], h: T}); }

    // a burst of tokens for the moment a limit resets
    { const n = 44; this.bits = new THREE.InstancedMesh(new THREE.PlaneGeometry(0.07, 0.07), new THREE.MeshBasicMaterial({color: 0xffffff, side: THREE.DoubleSide, transparent: true, toneMapped: false}), n);
      this.bits.frustumCulled = false; this.bits.visible = false; this.bits.renderOrder = 3; g.add(this.bits);
      this.bitState = Array.from({length: n}, () => ({p: new THREE.Vector3(), v: new THREE.Vector3(), r: Math.random() * TAU, w: (Math.random() - 0.5) * 14, floor: 0}));
      const cols = [0x3BE0A6, 0xFFC53D, 0xFF6B5E, 0xFBF8F1], c = new THREE.Color();
      for (let i = 0; i < n; i++){ c.setHex(cols[i % 4]).multiplyScalar(1.5); this.bits.setColorAt(i, c); } this.bits.instanceColor.needsUpdate = true; this.bitLife = 0; }
    this._m = new THREE.Matrix4(); this._q = new THREE.Quaternion(); this._s = new THREE.Vector3(1, 1, 1); this._e = new THREE.Euler();
    this.setVersion(''); this.setCountdown('0:05', false);   // the page says which version is out as soon as it has the world
  }
  // ── what the page tells the props ──
  // The five drawings are asked for together and put on the graphics card one at a time, a few frames apart: five uploads in
  // one frame is a stutter on a phone.
  loadStands(renderer){ if (this.asked) return; this.asked = true; const L = new THREE.TextureLoader(); let p = Promise.resolve();
    const got = this.stands.map(s => new Promise(ok => L.load(this.base + 'portraits/' + s.key + '.webp', ok, undefined, () => ok(null))));
    this.stands.forEach((s, i) => { p = p.then(() => got[i]).then(t => { if (!t) return; t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; try { renderer.initTexture(t); } catch (e) {} s.art.material.map = t; s.art.material.emissiveMap = t; s.art.material.emissive.setScalar(1); s.art.material.emissiveIntensity = 0; s.art.material.needsUpdate = true; s.art.visible = true; arrived(); }).then(() => new Promise(r => setTimeout(r, 80))); }); return p; }
  setProviders(state){ for (const k of this.keys) if (k.key in state) k.on = !!state[k.key]; }
  pressKey(key){ const k = this.keys.find(x => x.key === key); if (!k) return; this.lastKey = {k, t: this.t}; if (this.reduced) return; k.flash = 1; this.tweens.add(0.28, e => { k.down = Math.sin(e * Math.PI) * 0.09; }, ease.lin, () => { k.down = 0; }); }
  // where the thing a part of the page is about stands, in the world: what the cat looks at there
  spot(name, out){
    const o = name === 'hero' ? (this.pollKey && this.t < this.attendT ? this.pollKey.k : null) : name === 'providers' ? (this.lastKey && this.t - this.lastKey.t < 2.6 ? this.lastKey.k.k : this.keys[1].k) : name === 'reset' ? this.cd : name === 'connect' ? (this.links.find(c => c.state > 0 && c.state < 4) || this.links[1]).lever
      : name === 'alerts' ? (this.terms.find(x => x.wantFront) || this.terms.find(x => x.data && x.data.wait) || this.terms[0]).m : name === 'pets' ? this.stand().art : name === 'releases' ? this.relFace : null;
    if (!o) return null; o.getWorldPosition(out); if (name === 'releases') out.y += this.relH * this.relOut * 0.6; return out; }
  stand(){ return this.stands.find(s => s.key === this.chosen) || this.stands[0]; }
  // where the app's pill goes when it is not under the cat's feet: in front of the thing the part is about
  // where the cat's line goes when its head is no place for it (seen from above)
  // Once, as its part of the page is reached, a thing on the desk shows that it is live: the three keys go down one after
  // the other, as each AI answers; the five pets stand up along the shelf like a roll call; a switch that is off stirs.
  arrive(key){ if (this.reduced) return; const after = (s, fn) => this.tweens.add(s, () => {}, ease.lin, fn);
    if (key === 'providers'){ this.keys.filter(k => k.on).forEach((k, i) => after(0.35 + i * 0.22, () => this.pressKey(k.key))); this.attendT = this.t + 1.9; }
    else if (key === 'pets'){ this.stands.forEach((s, i) => after(0.12 + i * 0.09, () => this.tweens.add(0.46, e => { s.hop = Math.sin(e * Math.PI) * 0.14; }, ease.lin, () => { s.hop = 0; }))); this.attendT = this.t + 1.4; }
    else if (key === 'connect'){ const c = this.links.find(c => c.state === 0); if (c) after(0.25, () => this.tweens.add(0.9, e => { c.nudge = Math.sin(e * Math.PI * 3) * (1 - e) * 0.28; c.warm = Math.sin(e * Math.PI); }, ease.lin, () => { c.nudge = 0; c.warm = 0; })); } }
  hold(key){ const c = this.links.find(c => c.key === key); if (c) c.held = true; }   // a switch has just been thrown by hand
  // a press on a thing that is only a thing: the clock is knocked on its head, the printer takes its slip back and prints it again, the box's flaps shake
  tap(kind){ if (this.reduced) return;
    if (kind === 'clock'){ const b = this.clockBody, bar = this.clockBar; this.tweens.add(0.42, e => { const s = Math.sin(Math.min(1, e * 1.6) * Math.PI), s2 = Math.sin(e * Math.PI); bar.position.y = 0.965 - s2 * 0.045; b.position.y = 0.05 - s * 0.045; b.rotation.x = -0.14 - s * 0.05; }, ease.lin, () => { bar.position.y = 0.965; b.position.y = 0.05; b.rotation.x = -0.14; }); }
    else if (kind === 'printer') this.relPull = this.relFast = true;
    else if (kind === 'box') this.tweens.add(0.8, e => { this.boxKick = Math.sin(e * Math.PI * 3) * (1 - e); }, ease.lin, () => { this.boxKick = 0; }); }
  over(name, out){ return name === 'usage' ? out.set(PUCK.x, PUCK.h, PUCK.z - PUCK.r - 0.12) : name === 'releases' ? out.set(2.55, lerp(1.56, 1.9, clamp((this.narrow || 0) * 2.2, 0, 1)), -0.95) : null; }   // releases: over the cat, and in a narrow window, where the slip the printer has put out comes close, as high as that slip's top
  // what the cat's line must leave to be read: the near top corner of the slip, where it will be when it is all out; and of the
  // pets on their steps, the top corner of the one that stands nearest the cat (and of its nameplate, when that is the one in use)
  clear(name, out){ if (name === 'pets') return this.stands[0].ring.parent.localToWorld(this.stand() === this.stands[0] ? out.set(-0.34 * SHELF.s - 0.26, 0.035 + 0.76 * SHELF.s + 0.36, 0) : out.set(-0.34 * SHELF.s - 0.03, 0.035 + 0.76 * SHELF.s + 0.12, 0));
    if (name !== 'releases') return null; const p = this.relPaper, a = p.rotation.x, y = this.relH * Math.max(0.35, this.relOut), z = -0.26;   // over as much of the slip as is out
    return p.parent.localToWorld(out.set(-this.relW / 2, p.position.y + y * Math.cos(a) - z * Math.sin(a), p.position.z + y * Math.sin(a) + z * Math.cos(a))); }
  under(name, out){ return name === 'providers' ? this.padGroup.localToWorld(out.set(0, 0.02, 0.6)) : name === 'usage' ? out.set(PUCK.x, PUCK.h, PUCK.z + PUCK.r * 0.86) : name === 'pets' ? this.nameAt(this.stand(), out) : null; }
  // the pets' nameplate is on the face of the lower step under the one in use, and over the one in use where that one stands on the upper step (before its face stand the two of the lower)
  nameAt(s, out){ return s.ring.parent.localToWorld(s.back ? out.set(0, 0.035 + 0.76 * SHELF.s + 0.27, 0) : out.set(0, -SHELF.h * 0.26, SHELF.d / 4 + 0.012)); }
  standFoot(out){ return this.stand().ring.getWorldPosition(out); }
  // where the thing under the pointer is, for the cat to look at
  hoverSpot(out){ const h = this.hover || this.uiHover || (this.boxAsk ? ASK_BOX : null); if (!h) return null;
    if (h.kind === 'provider'){ const k = this.keys.find(x => x.key === h.key); return k ? k.k.getWorldPosition(out) : null; }
    if (h.kind === 'pet'){ const s = this.stands.find(x => x.key === h.key); if (!s) return null; s.up.getWorldPosition(out); out.y += 0.4; return out; }
    if (h.kind === 'term'){ const tm = this.terms[h.i]; return tm ? tm.m.getWorldPosition(out) : null; }
    if (h.kind === 'link'){ const c = this.links.find(x => x.key === h.key); if (!c) return null; c.lever.getWorldPosition(out); out.y += 0.3; return out; }
    if (h.kind === 'clock') return this.cd.getWorldPosition(out);
    if (h.kind === 'box') return this.boxLabel.localToWorld(out.set(0, 0.55, 1.7));   // out in front of its label, so the one sitting in it looks over the edge and not straight down
    if (h.kind === 'printer'){ this.relPaper.getWorldPosition(out); out.y += 0.45; return out; }
    return null; }
  // (left: the seconds still to go. In the last two the cat keeps its eyes on the clock, as it does on anything that is about to happen)
  setCountdown(text, zero, left){ if (left === 2 || left === 1) this.attendT = this.t + 1.2; if (text === this.cdText && zero === this.cdZero) return; this.cdText = text; this.cdZero = zero;
    this.cdTex.userData.redraw((g, w, h) => { g.font = '700 236px ' + FONT.mono; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillStyle = '#fff'; g.fillText(text, w / 2, h / 2 + 12); }); }
  setTerms(list){ list.forEach((d, i) => { const t = this.terms[i]; if (!t) return; if (!this.reduced && ((d.wait && !t.data.wait) || (d.done && !t.data.done))) t.ping = 1; t.data = d; t.tex.userData.redraw((g, w, h) => drawTerm(g, w, h, d)); t.wantFront = d.front ? 1 : 0; }); }
  termWorld(i, out){ return this.terms[i].m.getWorldPosition(out); }
  termNormal(out){ return out.set(0, 0, 1).transformDirection(this.room.screen.matrixWorld); }
  // (the moment one is connected, a ring goes out from its lever over the top of the box: not the first time, when the page only says how things stand)
  setAI(state){ for (const c of this.links) if (state[c.key]){ const was = c.state; c.state = state[c.key].s; c.pct = state[c.key].pct;
      if (was !== 4 && c.state === 4 && this.aiSeen){ const day = (this.nightK || 0) < 0.5; c.flash = 1; this.pulse(c.ring.getWorldPosition(new THREE.Vector3()), day ? 0x0A9968 : 0x3BE0A6, 0.24, 0.4, 0.33, {bold: true, dur: 0.8, gain: day ? 1 : 1.5}); } }   // (by day a deeper green: the box is pale, and mint on it is not seen)
    this.aiSeen = true; }
  setVersion(tag, date){ if (tag === this.version && date === this.versionDate) return; this.version = tag; this.versionDate = date;
    // the box's label: what is inside, which version, a bar code
    this.boxTex.userData.redraw((g, w, h) => { g.fillStyle = '#FBF8F1'; g.fillRect(0, 0, w, h); g.fillStyle = '#0A8A5F'; roundRect(g, 30, 30, 92, 92, 20); g.fill();
      g.strokeStyle = '#FBF8F1'; g.lineWidth = 11; g.lineCap = 'round'; g.lineJoin = 'round'; g.beginPath(); g.moveTo(76, 52); g.lineTo(76, 96); g.moveTo(56, 78); g.lineTo(76, 98); g.lineTo(96, 78); g.stroke();
      g.fillStyle = '#18160F'; g.textBaseline = 'alphabetic'; g.textAlign = 'left'; g.font = '700 52px ' + FONT.display; g.fillText('Token Pet', 146, 82); g.font = '600 26px ' + FONT.mono; g.fillStyle = '#48443A'; g.fillText(tag, 148, 120);
      g.fillStyle = 'rgba(24,22,15,.16)'; g.fillRect(30, 152, w - 60, 2); g.fillStyle = '#48443A'; g.font = '500 22px ' + FONT.mono; g.fillText('macOS  /  Windows', 30, 196);
      g.fillStyle = '#18160F'; let x = 30; for (let i = 0; x < w - 34; i++){ const bw = [3, 6, 2, 9, 4, 2, 7, 3, 5, 2, 8][i % 11]; g.fillRect(x, 226, bw, 96); x += bw + [4, 3, 6, 3, 5, 7, 3, 4][i % 8]; } });
    this.slip(tag, date, true); }
  // What the printer prints: whose it is, the version, the day, where it came from. In the part about the releases that is the
  // release being read: for another one the slip goes back in first and comes out again as that one (now: at once, as it is).
  slip(tag, date, now){ if (tag === this.slipTag && date === this.slipDate){ this.slipNext = null; return; }
    if (!now && !this.reduced && this.relOut > 0.2){ this.slipNext = [tag, date]; this.relPull = this.relFast = true; this.attendT = this.t + 1.6; return; }
    this.slipNext = null; this.slipTag = tag; this.slipDate = date;
    this.relTex.userData.redraw((g, w, h) => { g.fillStyle = '#FDFBF6'; g.fillRect(0, 0, w, h); g.textBaseline = 'alphabetic';
      g.textAlign = 'left'; g.fillStyle = '#18160F'; g.font = '700 30px ' + FONT.display; g.fillText('Token Pet', 44, 70); g.textAlign = 'right'; g.fillStyle = '#6B6559'; g.font = '500 20px ' + FONT.mono; g.fillText('RELEASE', w - 44, 68);
      g.fillStyle = 'rgba(24,22,15,.18)'; g.fillRect(44, 94, w - 88, 2); g.textAlign = 'left'; g.fillStyle = '#18160F'; g.font = '700 124px ' + FONT.display; g.fillText(tag, 38, 228, w - 80);
      g.fillStyle = '#12B07E'; g.beginPath(); g.arc(56, 284, 9, 0, TAU); g.fill(); g.fillStyle = '#38342C'; g.font = '500 24px ' + FONT.mono; g.fillText(date || 'latest', 80, 293);
      g.fillStyle = 'rgba(24,22,15,.22)'; for (let x = 44; x < w - 44; x += 16) g.fillRect(x, 336, 9, 2);
      g.fillStyle = '#38342C'; g.font = '500 21px ' + FONT.mono; g.fillText('github.com/BrilliantTiger', 44, 388); g.fillText('/token-pet/releases', 44, 418); g.fillStyle = '#6B6559'; g.fillText('macOS  /  Windows', 44, 476); }); }
  // chosen: its stand hops once, as each did when the shelf was first come to, and the cat looks at it for a moment
  choose(key){ if (!PETS.includes(key) || key === this.chosen) return; this.chosen = key; const s = this.stands && this.stands.find(x => x.key === key);
    if (s && !this.reduced){ this.tweens.add(0.5, e => { s.hop = Math.sin(e * Math.PI) * 0.2; }, ease.lin, () => { s.hop = 0; }); this.tweens.add(0.65, e => { s.swing = Math.sin(e * TAU) * (1 - e) * 0.11; }, ease.lin, () => { s.swing = 0; }); this.attendT = this.t + 1.6; } }   // it is picked up and set down again: it hops, and wobbles on its foot before it is still
  pulse(center, color, r0 = 0.4, span = 5.5, y = 0.03, o = {}){ if (this.reduced) return; const wv = o.bold ? this.waveB : this.wave; wv.position.set(center.x, y, center.z); wv.material.color.setHex(color).multiplyScalar(o.gain || 1.5); wv.visible = true;
    this.tweens.add(o.dur || 1.2, e => { wv.scale.setScalar(r0 + e * span); wv.material.opacity = o.bold ? 0.95 * Math.sqrt(1 - e) : 0.9 * (1 - e); }, ease.out3, () => { wv.visible = false; }); }
  alarm(){ this.pulse({x: PUCK.x, z: PUCK.z}, 0xFF6B5E, PUCK.r * 0.96, 1.05, PUCK.h + 0.008); }   // the usage has run away: a red ring goes out from the gauge's rim, no further than the picture has room for
  burst(center, floor = 0){ if (this.reduced) return; this.bitLife = 1.8; this.bits.visible = true;
    for (const b of this.bitState){ const a = Math.random() * TAU, sp = 0.6 + Math.random() * 1.5; b.floor = floor + 0.03; b.p.set(center.x, center.y + 0.7 + Math.random() * 0.4, center.z); b.v.set(Math.cos(a) * sp, 2.6 + Math.random() * 2.6, Math.sin(a) * sp * 0.7); } }
  // w: how near each part of the page is (0..1)
  update(dt, t, w, night){ this.nightK = night;
    this.t = t; const R = this.reduced;
    const hv = this.hover || this.uiHover, eas = (v, on) => R ? (on ? 1 : 0) : damp(v || 0, on ? 1 : 0, 12, dt);   // what the pointer is over answers before it is pressed: a key gives a little, a session's window comes forward a little, a pet stands up a little
    // by the first screen the app is at work: every few seconds it asks each AI in turn, and the key of the one it asks lights
    if (!R && (w.hero || 0) > 0.9){ this.pollT += dt; if (this.pollT > 5){ this.pollT = 0; const asked = this.keys.filter(k => k.on); asked.forEach((k, i) => this.tweens.add(0.05 + i * 0.24, () => {}, ease.lin, () => { k.flash = 1; this.pollKey = k; })); this.tweens.add(0.2 + asked.length * 0.24, () => {}, ease.lin, () => { this.room.pillFlash = 1; }); this.attendT = this.t + 1.1; } } else this.pollT = 3;
    for (const k of this.keys){ k.hov = eas(k.hov, hv && hv.kind === 'provider' && hv.key === k.key); k.flash = R ? 0 : damp(k.flash || 0, 0, 3.6, dt); k.k.position.y = 0.16 - k.down - (k.on ? 0 : 0.05) - k.hov * 0.03 - (k.on ? k.flash * 0.045 : 0); k.cap.material.emissive.setHex(0xFFF3DC); k.cap.material.emissiveIntensity = Math.max(k.hov * 0.09, k.on ? k.flash * 0.1 : 0); k.led.material.color.setHex(k.on ? 0x3BE0A6 : 0x3A3C38).multiplyScalar((k.on ? 1.35 + night : 1) * (1 + k.hov * 0.5 + (k.on ? k.flash * 1.6 : 0))); }
    this.clockHov = eas(this.clockHov, hv && hv.kind === 'clock'); this.cd.material.color.setHex(this.cdZero ? 0x3BE0A6 : 0xFF6B5E).multiplyScalar(lerp(0.1, lerp(0.04, 1.7, clamp(((w.reset || 0) - 0.2) / 0.6, 0, 1)), night) * (1 + 0.45 * this.clockHov));   // red while it counts, green at nought; faint by day, as they are on a real one, and bright only where the page is about it
    const any = this.terms.some(x => x.wantFront);
    // the session asked for comes to the front, a size bigger, and stays on the screen as a window does
    for (const term of this.terms){ term.hov = eas(term.hov, hv && hv.kind === 'term' && this.terms[hv.i] === term); const f = term.front = damp(term.front, term.wantFront || 0, 7, dt), pg = term.ping = R ? 0 : damp(term.ping || 0, 0, 3.2, dt), s = (1 + f * 0.2 + term.hov * 0.05 * (1 - f)) * (1 + 0.075 * Math.sin(pg * Math.PI)), hx = MONITOR.w / 2 - TERM_W * s / 2 - 0.14, hy = MONITOR.h / 2 - TERM_H * s / 2 - 0.2, h = term.home;
      term.m.position.set(lerp(h.x, clamp(h.x, -hx, hx), f), lerp(h.y, clamp(h.y, -hy, hy), f), h.z + f * 0.06 + term.hov * 0.02 * (1 - f)); term.m.scale.setScalar(s); term.m.renderOrder = term.wantFront ? 5 : term.order;
      term.m.material.color.setScalar(damp(term.m.material.color.r, (any && !term.wantFront ? 0.55 : 1) * lerp(0.96, 0.84, night), 8, dt)); }
    const busy = this.linkBusy = this.links.some(c => c.state > 0 && c.state < 4);
    for (const c of this.links){ const on = c.state === 4, thrown = c.state > 0, want = on ? 1 : c.state === 1 ? c.pct / 100 * 0.9 : c.state > 1 ? 0.95 : 0; c.shown = damp(c.shown, want, 8, dt);
      // Under the pointer a lever gives a little toward its other side and its groove warms. The ring itself is left to say what
      // is so: how far the setting up has come, and nothing once it is let go. A lever just thrown (hold) stays as thrown until
      // the pointer has left it, and none of them gives while one is being set up.
      const hot = !!hv && hv.kind === 'link' && hv.key === c.key; if (!hot && !busy) c.held = false;
      c.hov = eas(c.hov, hot && !c.held && !busy); const lean = (thrown ? -0.55 : 0.55) * (1 - c.hov * 0.3) - (c.nudge || 0);
      c.lever.rotation.x = R ? lean : damp(c.lever.rotation.x, lean, 16, dt); c.track.material.emissiveIntensity = Math.max(c.hov * lerp(1.2, 0.75, night), (c.warm || 0) * lerp(0.95, 0.55, night));
      const u = c.ring.material.uniforms; u.uFill.value = c.shown; u.uColor.value.setHex(on ? 0x3BE0A6 : 0xFFC53D); c.flash = R ? 0 : damp(c.flash || 0, 0, 5, dt); u.uGlow.value = (1.1 + night * 0.65) * lerp(0.45, 1, w.connect || 0) + c.flash * 2;   // brightest where the page is about them
      // from the moment its lever is thrown something goes down the cable, from the switch to the computer: quick and amber while it is being set up, slower and
      // green once it is connected
      c.dot.visible = thrown && !R && (w.connect || 0) > 0.25; if (c.dot.visible){ c.u = (c.u + dt * (on ? 0.3 : 0.6)) % (on ? 1.5 : 1.15); const k = Math.min(1, c.u); c.curve.getPointAt(k * c.end, c.dot.position); c.dot.position.y += 0.006;
        c.dot.material.color.setHex(on ? 0x3BE0A6 : 0xFFC53D).multiplyScalar(1.7); c.dot.scale.setScalar(Math.sin(k * Math.PI) * 0.75 + 0.25); c.dot.visible = c.u < 1; } }
    for (const s of this.stands){ const on = s.key === this.chosen; s.lift = R ? (on ? 1 : 0) : damp(s.lift, on ? 1 : 0, 9, dt); s.hov = eas(s.hov, hv && hv.kind === 'pet' && hv.key === s.key); s.up.position.y = 0.035 + Math.max(s.lift, s.hov * 0.45) * 0.1 + (s.hop || 0); s.up.rotation.y = s.turn * (1 - 0.85 * Math.max(s.lift, s.hov)) + (s.swing || 0); s.art.material.emissiveIntensity = night * (0.24 + s.lift * 0.16); s.ring.material.opacity = Math.max(s.lift * 0.95 * lerp(0.35, 1, w.pets || 0), s.hov * 0.4); s.ring.material.color.setHex(0x17B383).multiplyScalar(1.2 + night); }
    if (this.bitLife > 0){ this.bitLife -= dt; const m = this._m;
      this.bitState.forEach((b, i) => { b.v.y -= 6.4 * dt; b.p.addScaledVector(b.v, dt); if (b.p.y < b.floor){ b.p.y = b.floor; b.v.set(0, 0, 0); } b.r += b.w * dt;
        this._q.setFromEuler(this._e.set(b.r, b.r * 0.7, b.r * 1.3)); this._s.setScalar(clamp(this.bitLife / 0.5, 0, 1)); m.compose(b.p, this._q, this._s); this.bits.setMatrixAt(i, m); });
      this.bits.instanceMatrix.needsUpdate = true; if (this.bitLife <= 0) this.bits.visible = false; }
    { const dn = night * 0.7; this.usageDial.material.opacity = lerp(0.5, 0.52, night); this.usageDial.material.color.setRGB(lerp(0.094, 0.918, dn), lerp(0.086, 0.902, dn), lerp(0.059, 0.863, dn), THREE.SRGBColorSpace); }   // dark marks on the pale puck by day, pale marks on the dark one by night
    // under the lamp of the next part the puck is out of its light: it is left in the dark, as a white thing is not by itself
    this.usageLimits.material.color.setScalar(lerp(1, 0.85, night) * (1 - 0.6 * (w.reset || 0))); this.puckMat.color.copy(this.mats.white.color).multiplyScalar(1 - 0.62 * (w.reset || 0));
    this.relFace.material.emissiveIntensity = night * 0.28; this.standGlow.opacity = night * lerp(0.12, 0.5, Math.max(w.pets || 0, (w.connect || 0) * 0.15)); this.boxHov = eas(this.boxHov, (hv && hv.kind === 'box') || this.boxAsk || (this.petOver && (w.download || 0) > 0.6)); this.boxLabel.material.emissiveIntensity = night * 0.22 + this.boxHov * 0.16;
    // the box: up out of sight, then down onto the desk with a squash as it lands, and its flaps fall open and settle
    { const p = R ? Math.round(this.boxDrop) : this.boxDrop, b = this.box; b.visible = p > 0.002;
      if (b.visible){ const f = Math.min(1, p / 0.62), q = clamp((p - 0.62) / 0.38, 0, 1), y = 4.5 * (1 - f * f) + 0.14 * Math.sin(q * Math.PI) * (1 - q), hit = Math.exp(-Math.pow((p - 0.66) / 0.05, 2)), near = clamp(1 - y / 2.4, 0, 1);
        const kick = this.boxKick || 0; b.position.y = y; b.rotation.z = 0.12 * (1 - f) + 0.03 * kick; b.scale.set(1 + 0.05 * hit, 1 - 0.1 * hit - 0.05 * Math.max(0, kick), 1 + 0.05 * hit);
        const a = lerp(-0.5, 0.9, 1 - Math.pow(1 - q, 3)) + 0.3 * Math.sin(q * Math.PI * 3) * (1 - q) + 0.34 * kick - 0.26 * (this.boxHov || 0); for (const fx of this.boxFlaps) fx.rotation.z = -fx.userData.s * a;
        this.boxShade.visible = near > 0.01; this.boxShade.material.uniforms.uA.value = 0.55 * near; }
      else this.boxShade.visible = false; }
    // the printer feeds at one speed, a line at a time, and takes its paper back when you leave (a slip changed while it is out, because
    // another release is being read or the printer was pressed, is drawn in and fed again briskly: the reader is waiting for that one)
    { const want = this.relPull ? 0.12 : (w.releases || 0) > 0.45 ? 1 : 0.12, was = this.relOut, fast = this.relFast; this.relOut = R ? want : was + clamp(want - was, -dt * (fast ? 2.5 : 1.5), dt * (fast ? 1.05 : 0.62)); if (fast && !this.relPull && (want < 1 || this.relOut > 0.995)) this.relFast = false; if (this.relPull && this.relOut < 0.125){ this.relPull = false; const n = this.slipNext; if (n) this.slip(n[0], n[1], true); }
      const s = Math.max(0.12, Math.round(this.relOut * 34) / 34); this.relPaper.scale.set(1, s, s * s); this.relTex.repeat.y = s; this.relTex.offset.y = 1 - s;
      this.relHov = eas(this.relHov, hv && hv.kind === 'printer'); this.relLed.material.color.setHex(this.relOut !== was && (t * 9 % 1) < 0.5 ? 0xFFC53D : 0x3BE0A6).multiplyScalar((1 + night * 0.6) * (1 + this.relHov * 0.9)); this.relLed.scale.setScalar(1 + this.relHov * 0.5); }
  }
  dispose(){}
}
