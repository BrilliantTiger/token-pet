// The machine: twelve cabinets stacked into one tower. Each cabinet is a chapter — a sign on top, a mechanism in the bay, a console below.
import {THREE, plastic, gloss, rbox, put, makeGlass, bayTex, softShadowTex, spring, lerp, clamp, INK, CREAM, WHITE} from './core.js';
import {makePet} from './pet.js';

export const MW = 2.5, MH = 4.0, PITCH = 4.12, XW = 1.95;
const CW = 2.3, WW = 3.4, WX = 1.57;   // how wide the paper card is; on a wide screen, how wide the words on the wall run and where their middle is, right of the machine (they stop short of the dots of the place list)
export const IDS = ['top', 'providers', 'usage', 'reset', 'alerts', 'connect', 'pets', 'walk', 'releases', 'download', 'faq', 'sponsor'];
export const TINT = {top: '#ffc93c', providers: '#8fc7ff', usage: '#7fdcc0', reset: '#ffa27f', alerts: '#b9a6ff', connect: '#ffd66b', pets: '#ff9fc6', walk: '#a4dc6e', releases: '#72d4d8', download: '#ffc93c', faq: '#a9c1ff', sponsor: '#ff9292', base: '#f3e7cf'};
const OK = 0x4fd69b, WARN = 0xffc93c, BAD = 0xff6b5e, DARKWALL = ['#4b4139', '#2a2522'];
export const level = v => v >= 0.85 ? 'bad' : v >= 0.5 ? 'warn' : 'ok';
const PETN = ['cat', 'dog', 'fox', 'scorpion', 'elephant'];
const COLS = [OK, WARN, BAD].map(c => new THREE.Color(c)), colOf = v => COLS[v >= 0.85 ? 2 : v >= 0.5 ? 1 : 0];

export async function buildMachine(stage, env) {
  const {scene} = stage, root = new THREE.Group(); scene.add(root);
  const cream = plastic(CREAM), ink = plastic(INK, {roughness: 0.55, clearcoat: 0.15}), white = plastic(WHITE, {roughness: 0.32}), dark = plastic(0x24211f, {roughness: 0.4, clearcoat: 0.5});
  const M = {root, A: {}, ticks: [], cards: {}, mods: [], pets: [], petName: PETN.includes(env.pet) ? env.pet : 'cat', enters: {}, langs: [], acts: {}};
  const yOf = i => -i * PITCH, baseY = yOf(IDS.length - 1) - MH / 2;
  M.pose = (i, wide) => i >= IDS.length ? {x: 0, y: wide ? baseY - 1.45 : baseY - 1.96} : {x: 0, y: yOf(i)};
  M.wall = new THREE.Mesh(new THREE.PlaneGeometry(44, 30), new THREE.ShadowMaterial({opacity: 0.2, color: 0x4a3312})); M.wall.position.z = -0.72; M.wall.receiveShadow = true; scene.add(M.wall);
  M.cull = c => { for (const m of M.mods) m.g.visible = Math.abs(c - m.i) < 1.6; M.base.visible = c > IDS.length - 2.6; };
  M.layouts = [];
  M.layout = wide => { M.wide = wide; if (wide) for (const id in M.cards) env.more(id, false); for (const f of M.layouts) f(wide); };
  M.enter = i => { const f = M.enters[IDS[i] || 'base']; if (f) f(); };
  M.onLang = () => { for (const f of M.langs) f(); };

  // ── kit ──
  const anchor = (name, parent, w, h, x = 0, y = 0, z = 0, extra) => { const n = new THREE.Object3D(); n.position.set(x, y, z); parent.add(n); return (M.A[name] = Object.assign({o: n, w, h, press: 0, hover: 0}, extra)); };
  function cabinet(id, o = {}) {
    const i = IDS.indexOf(id), hs = o.hs ?? 0.92, hc = o.hc ?? 0.66, g = new THREE.Group(); g.position.y = yOf(i); root.add(g);
    const top = MH / 2 - hs, bot = -MH / 2 + hc;
    put(g, rbox(MW, MH, 0.3, 0.14), cream, 0, 0, -0.5);
    put(g, rbox(0.24, MH, 1.3, 0.1), cream, -1.13, 0, 0); put(g, rbox(0.24, MH, 1.3, 0.1), cream, 1.13, 0, 0);
    put(g, rbox(MW, hs, 1.38, 0.16), cream, 0, MH / 2 - hs / 2, 0.04);
    put(g, rbox(MW, hc, 1.56, 0.16), cream, 0, -MH / 2 + hc / 2, 0.13);
    put(g, rbox(MW - 0.26, hs - 0.22, 0.07, 0.12, 0.025), ink, 0, MH / 2 - hs / 2, 0.745);
    anchor(id + '.sign', g, MW - 0.5, hs - 0.36, 0, MH / 2 - hs / 2, 0.786);
    if (o.wall !== false) put(g, new THREE.PlaneGeometry(2.04, top - bot + 0.2), new THREE.MeshBasicMaterial({map: bayTex(...(o.wall || ['#d6f8ec', '#8fdfc7'])), toneMapped: false}), 0, (top + bot) / 2, -0.345, {cast: false, recv: false});
    const mod = {id, i, g, top, bot, bh: top - bot, mid: (top + bot) / 2, zc: 0.915, hs, hc}; M.mods[i] = mod; return mod;
  }
  const oneLine = (m, y = m.bot - 0.3, h = 0.4) => anchor(m.id + '.one', m.g, 2.28, h, 0, y, m.zc);
  function card(m) {   // the sheet that rises out of the console with the longer text; on wide screens the same text stands on the wall
    // It is cut to three lengths, for however much a language has to say: over the bay, over the bay and the sign, over the whole face of the cabinet.
    const y0 = m.bot + 0.01, CUT = [[y0, m.bh - 0.05, 0.66], [y0, MH / 2 - 0.05 - y0, 0.84], [-MH / 2 + 0.05, MH - 0.1, 1.1]];
    const geos = CUT.map(c => { const geo = rbox(CW, c[1], 0.03, 0.07, 0.012); geo.translate(0, c[1] / 2, 0); return geo; });
    const paper = put(m.g, geos[0], plastic(0xfffdf6, {roughness: 0.92, clearcoat: 0}), 0, y0, 0.66); paper.visible = false;
    const a = anchor(m.id + '.more', m.g, CW, CUT[0][1], 0, y0 + CUT[0][1] / 2, 0.68, {show: 0}); anchor(m.id + '.more@wide', m.g, WW, 3.5, XW + WX, 0, -0.6);
    const cut = n => { const [y, h, z] = CUT[n]; paper.geometry = geos[n]; paper.position.set(0, y, z); a.h = h; a.o.position.set(0, y + h / 2, z + 0.02); };
    const open = spring(0, 190, 24); M.cards[m.id] = {open, paper, cut, i: m.i, lengths: CUT.map(c => c[1])}; M.ticks.push(dt => { const v = Math.max(0, open.step(dt)); paper.visible = v > 0.004; paper.scale.y = Math.max(0.001, v); a.show = Math.min(1, v); });
  }
  function button(g, name, w, h, x, y, z, color, d = 0.2) { const m = put(g, rbox(w, h, d, h / 2, Math.min(0.06, d * 0.32)), gloss(color), x, y, z), a = anchor(name, m, w, h, 0, 0, d / 2 + 0.006), s = spring(0, 520, 30);
    M.ticks.push(dt => { s.t = a.press ? 1 : (a.hover ? -0.22 : 0); m.position.z = z - s.step(dt) * d * 0.36; }); a.mesh = m; return a; }
  async function petAt(parent, h, x, y, z, o) { const p = await makePet(M.petName, h, o); p.position.set(x, y, z); parent.add(p); M.pets.push(p); return p; }
  M.setPet = async name => { if (name === M.petName) return; M.petName = name; await Promise.all(M.pets.map(p => p.userData.set(name))); for (const f of M.petHooks) f(); };
  function hopper(p, y0) { const st = {y: 0, vy: 0, n: 0, sq: spring(0, 300, 13)};
    M.ticks.push(dt => { if (st.y > 0 || st.vy > 0) { st.vy -= 19 * dt; st.y += st.vy * dt; if (st.y <= 0) { st.y = 0; st.sq.vel = -3.6; if (st.n > 0) { st.n--; st.vy = 2.9; } else st.vy = 0; } } p.position.y = y0 + st.y; p.userData.uni('uSquash', clamp(st.sq.step(dt) + st.vy * 0.012, -0.16, 0.12)); });
    return (n = 1, v = 3.3) => { if (st.y > 0 || env.reduced) return; st.vy = v; st.n = n - 1; st.sq.vel = 2.4; }; }
  M.petHooks = [];
  function wallShadow(g, pet, x, y, z, color = 0x0d4435) { const h = pet.userData.height * 1.06, mat = new THREE.MeshBasicMaterial({color, transparent: true, opacity: 0.3, depthWrite: false, toneMapped: false}), mesh = put(g, new THREE.PlaneGeometry(1, 1), mat, x, y + h / 2, z, {cast: false, recv: false});
    const paint = () => { const img = pet.userData.mats[0].uniforms.uColor.value.image; if (mat.map) mat.map.dispose(); mat.map = softShadowTex(img); mat.needsUpdate = true; mesh.scale.set(h * img.width / img.height, h, 1); }; paint(); M.petHooks.push(paint); return mesh; }
  M.ticks.push((dt, now) => { const b = env.reduced ? 0 : Math.sin(now / 900); for (const p of M.pets) if (p.parent && p.userData.mats) p.userData.uni('uBreath', b); });
  const setText = (key, s) => { const el = env.el(key); if (el && el.textContent !== s) el.textContent = s; };
  const coinGeo = new THREE.CylinderGeometry(0.212, 0.212, 0.044, 36), dummy = new THREE.Object3D(), glass = makeGlass();
  function tube(g, x, y0, z, H, NC) {   // a clear tube of coins: fill(n) lets coins drop in, out = true opens the bottom
    const t = put(g, new THREE.CylinderGeometry(0.262, 0.262, H, 44, 1, true), glass, x, y0 + H / 2, z, {cast: false, recv: false}); t.renderOrder = 5;
    put(g, new THREE.CylinderGeometry(0.31, 0.33, 0.1, 44), ink, x, y0 - 0.05, z); put(g, new THREE.CylinderGeometry(0.3, 0.3, 0.05, 44), ink, x, y0 + H + 0.025, z);
    for (const [f, c] of [[0.5, WARN], [0.85, BAD]]) put(g, new THREE.TorusGeometry(0.266, 0.009, 6, 44).rotateX(Math.PI / 2), new THREE.MeshBasicMaterial({color: c}), x, y0 + 0.03 + f * NC * 0.0545, z, {cast: false, recv: false});
    const mat = gloss(OK, {roughness: 0.3, metalness: 0.15}), inst = new THREE.InstancedMesh(coinGeo, mat, NC); inst.castShadow = true; inst.receiveShadow = true; inst.frustumCulled = false; g.add(inst);
    const T = {NC, n: 0, out: false, ys: new Float32Array(NC), vs: new Float32Array(NC), col: new THREE.Color(OK),
      fill(n) { n = clamp(Math.round(n), 0, NC); for (let j = T.n; j < n; j++) { T.ys[j] = H + 0.2 + (j - T.n) * 0.16; T.vs[j] = 0; } T.n = n; },
      step(dt) { for (let j = 0; j < NC; j++) { const rest = 0.03 + j * 0.0545; let s = 1;
          if (j < T.n) { if (T.out) { T.vs[j] -= 15 * dt; T.ys[j] += T.vs[j] * dt; if (T.ys[j] < -0.12) s = 0.0001; } else if (T.ys[j] > rest) { T.vs[j] -= 15 * dt; T.ys[j] += T.vs[j] * dt; if (T.ys[j] <= rest) { T.ys[j] = rest; T.vs[j] = 0; } } else T.ys[j] = rest; } else s = 0.0001;
          dummy.position.set(x + Math.sin(j * 12.9898 + x * 3) * 0.012, y0 + T.ys[j], z + Math.cos(j * 4.1 + x * 3) * 0.012); dummy.rotation.set(0, j * 0.7, 0); dummy.scale.setScalar(s); dummy.updateMatrix(); inst.setMatrixAt(j, dummy.matrix); }
        inst.instanceMatrix.needsUpdate = true; if (T.out && (T.n === 0 || T.ys[T.n - 1] < -0.12)) { T.out = false; T.n = 0; } T.col.lerp(colOf(T.n / NC), Math.min(1, dt * 8)); mat.color.copy(T.col); }};
    return T; }

  // ── 01 top: the showcase ──
  async function buildTop() {
    const m = cabinet('top', {hs: 0.92, hc: 1.06}), g = m.g;
    const tt = new THREE.Group(); tt.position.set(0, m.bot, 0.12); g.add(tt);
    put(tt, new THREE.CylinderGeometry(0.8, 0.84, 0.08, 64), white, 0, 0.04, 0);
    put(tt, new THREE.CylinderGeometry(0.842, 0.848, 0.03, 64), gloss(0xffc93c), 0, 0.016, 0, {cast: false});
    const pet = await petAt(tt, 1.44, 0, 0.08, 0.06), hop = hopper(pet, 0.08), turn = spring(0, 90, 12); M.ticks.push(dt => { tt.rotation.y = turn.step(dt); });
    wallShadow(g, pet, 0.2, m.bot + 0.02, -0.33);
    const st = anchor('top.stage', g, 2.02, m.bh - 0.52, 0, m.mid - 0.26, 0.64); let d0 = 0;
    st.onDrag = (dx, ph, moved) => { if (ph === 'start') d0 = turn.t; else if (ph === 'move') turn.t = clamp(d0 + dx * 0.95, -0.64, 0.64); else { turn.t = 0; if (moved) env.onPet('drag'); } };
    st.onClick = () => { hop(2); env.onPet('poke'); }; const pop = spring(env.reduced ? 1 : 0, 150, 13); pop.t = env.reduced ? 1 : 0; M.ticks.push(dt => { const s = Math.max(0.001, pop.step(dt)); pet.scale.set(s, s, s); });
    M.enters.top = () => { if (pop.t < 1) { pop.t = 1; setTimeout(() => hop(1, 2.9), 260); } else hop(1, 2.6); };
    const pill = put(g, rbox(1.92, 0.46, 0.07, 0.2, 0.03), dark, 0, m.top - 0.27, 0.52); anchor('top.pill', pill, 1.84, 0.42, 0, 0, 0.04);
    oneLine(m, m.bot - 0.21, 0.36);
    // two buttons under one plate: the page's two download links lie side by side on it. The first is this computer's (or the Mac's): the wide yellow one,
    // with room for the whole phrase; the other names its system only (the widths are in the style sheet too: .cta)
    const b1 = button(g, 'top.b1', 1.36, 0.42, -0.44, m.bot - 0.63, m.zc + 0.015, 0xffc93c), b2 = button(g, 'top.b2', 0.82, 0.42, 0.71, m.bot - 0.63, m.zc + 0.015, INK);
    const cta = anchor('top.cta', g, 2.24, 0.42, 0, m.bot - 0.63, m.zc + 0.121), fn = anchor('top.fine', g, 2.26, 0.16, 0, m.bot - 0.95, m.zc);
    M.layouts.push(wide => { const dy = wide ? 0.2 : 0; b1.mesh.position.y = b2.mesh.position.y = cta.o.position.y = m.bot - 0.63 + dy; fn.o.position.y = m.bot - 0.95 + dy * 0.6; }); anchor('top.more@wide', g, WW, 3.2, XW + WX, 0, -0.6);
  }

  // ── 02 providers: three cartridges, one pill ──
  function buildProviders() {
    const m = cabinet('providers', {wall: ['#fff7da', '#ffe394']}), g = m.g, list = [['claude', 0xd97757], ['codex', 0x2b2725], ['gemini', 0x4f8ff7]], on = {claude: true, codex: true, gemini: false};
    const screen = put(g, rbox(2.0, 0.96, 0.09, 0.14, 0.03), dark, 0, m.top - 0.56, 0.2); screen.rotation.x = -0.1; anchor('providers.screen', screen, 1.9, 0.86, 0, 0, 0.05);
    put(g, rbox(2.04, 0.22, 0.86, 0.08, 0.03), ink, 0, m.bot + 0.11, 0.2);
    const carts = list.map(([k, c], i) => { const x = (i - 1) * 0.67, grp = new THREE.Group(); grp.position.set(x, 0, 0.2); g.add(grp);
      put(grp, rbox(0.6, 0.86, 0.3, 0.09, 0.04), gloss(c, {roughness: 0.42}), 0, 0, 0); put(grp, rbox(0.4, 0.07, 0.31, 0.03, 0.01), plastic(c, {roughness: 0.7}), 0, 0.47, 0);
      const led = put(g, new THREE.CylinderGeometry(0.035, 0.035, 0.02, 20).rotateX(Math.PI / 2), new THREE.MeshBasicMaterial({color: 0x555049}), x, m.bot + 0.11, 0.64, {cast: false});
      const a = anchor('providers.' + k, grp, 0.6, 0.86, 0, 0, 0.157), s = spring(on[k] ? 1 : 0, 260, 17), shake = spring(0, 500, 12);
      M.ticks.push(dt => { s.t = on[k] ? 1 : 0; const v = s.step(dt); grp.position.y = m.bot + 0.22 + 0.43 + (1 - v) * 0.17 - (a.press ? 0.03 : 0); grp.position.x = x + shake.step(dt); led.material.color.setHex(v > 0.6 ? 0x54e08c : 0x555049); });
      a.onClick = () => { if (on[k] && Object.values(on).filter(Boolean).length === 1) { shake.vel = 2.2; say(env.t('prov.last')); return; } on[k] = !on[k]; paint(); };
      return {k, a}; });
    let sayT = 0; const say = s => { const el = env.el('providers.screen'); if (!el) return; el.dataset.say = s; el.classList.add('say'); clearTimeout(sayT); sayT = setTimeout(() => el.classList.remove('say'), 1700); };
    const paint = () => { const el = env.el('providers.screen'); for (const {k, a} of carts) { if (a.el) a.el.setAttribute('aria-checked', on[k] ? 'true' : 'false'); const row = el && el.querySelector('[data-prov="' + k + '"]'); if (row) row.classList.toggle('off', !on[k]); } };
    M.langs.push(paint); oneLine(m); card(m);
  }

  // ── 03 usage: three tubes of tokens ──
  function buildUsage() {
    const m = cabinet('usage', {hc: 1.1, wall: DARKWALL}), g = m.g, NC = 22, base = [0.42, 0.17, 0.12], gain = [0.5, 0.42, 0.8]; let v = 0, vT = 0, spike = 0;
    const tubes = base.map((b, k) => { const x = (k - 1) * 0.68, T = tube(g, x, m.bot + 0.16, 0.28, 1.26, NC); T.lv = -1; anchor('usage.v' + k, g, 0.64, 0.36, x, m.top - 0.23, -0.335); return T; });
    const range = anchor('usage.range', g, 1.36, 0.4, -0.45, m.bot - 0.73, m.zc + 0.02); put(g, rbox(1.3, 0.1, 0.05, 0.05, 0.015), ink, -0.45, m.bot - 0.73, m.zc);
    const knob = put(g, new THREE.CylinderGeometry(0.15, 0.17, 0.14, 36).rotateX(Math.PI / 2), gloss(0xffc93c), -1.03, m.bot - 0.73, m.zc + 0.07);
    range.onInput = val => { vT = clamp(val / 100); spike = 0; };
    button(g, 'usage.spike', 0.82, 0.4, 0.72, m.bot - 0.73, m.zc + 0.015, 0xff7f6e, 0.18).onClick = () => { spike = 2.6; };
    M.ticks.push(dt => { if (spike > 0) { spike -= dt; vT = spike > 0 ? 1 : 0; const el = env.el('usage.range'), inp = el && el.querySelector('input'); if (inp) inp.value = Math.round(v * 100); }
      v += (vT - v) * Math.min(1, dt * (spike > 0 ? 5 : 9)); knob.position.x = -1.03 + v * 1.16;
      tubes.forEach((T, k) => { const lv = Math.min(0.99, base[k] + gain[k] * v), want = Math.round(lv * NC); if (want > T.n) T.fill(want); else T.n = want; T.step(dt);
        const pc = Math.round(lv * 100); if (pc !== T.lv) { T.lv = pc; const el = env.el('usage.v' + k), b = el && el.querySelector('b'); if (b) { b.textContent = pc + '%'; b.className = level(lv); } } }); });
    oneLine(m, m.bot - 0.24, 0.4); card(m);
  }

  // ── 04 reset: the count runs out, the tube empties, the pet hops ──
  async function buildReset() {
    const m = cabinet('reset', {hc: 1.1, wall: DARKWALL}), g = m.g, NC = 22, T = tube(g, 0.62, m.bot + 0.16, 0.28, 1.26, NC);
    const pad = new THREE.Group(); pad.position.set(-0.5, m.bot, 0.2); g.add(pad); put(pad, new THREE.CylinderGeometry(0.5, 0.54, 0.07, 48), white, 0, 0.035, 0);
    const pet = await petAt(pad, 1.3, 0, 0.07, 0.04), hop = hopper(pet, 0.07);
    anchor('reset.count', g, 1.96, 0.36, 0, m.top - 0.23, -0.335); const hit = anchor('reset.pet', g, 1.0, 1.4, -0.5, m.bot + 0.75, 0.62);
    let left = 5, phase = 'idle';
    const paint = () => { const el = env.el('reset.count'); if (!el) return; el.textContent = phase === 'done' ? env.t('reset.done') : env.t('reset.in', {n: Math.max(0, Math.ceil(left))}); el.classList.toggle('done', phase === 'done'); };
    const run = () => { phase = 'count'; left = 5; T.out = false; T.n = 0; T.fill(Math.round(0.78 * NC)); paint(); };
    M.ticks.push(dt => { T.step(dt); if (phase === 'count') { const b = Math.ceil(left); left -= dt; if (Math.ceil(left) !== b) paint(); if (left <= 0) { phase = 'done'; T.out = true; hop(3); paint(); } } });
    M.enters.reset = run; hit.onClick = run; M.langs.push(paint);
    oneLine(m, m.bot - 0.24, 0.4); button(g, 'reset.again', 1.2, 0.4, 0, m.bot - 0.73, m.zc + 0.015, 0xffc93c, 0.18).onClick = run; card(m);
  }

  // ── 05 alerts: three sessions, one pet that speaks up ──
  async function buildAlerts() {
    const m = cabinet('alerts', {wall: ['#fff7da', '#ffe394']}), g = m.g;
    const rows = [0, 1, 2].map(k => { const y = m.top - 0.27 - k * 0.37, bar = put(g, rbox(1.98, 0.31, 0.12, 0.09, 0.03), dark, 0, y, -0.2), pop = spring(0, 240, 15); anchor('alerts.t' + k, bar, 1.86, 0.27, 0, 0, 0.065); return {bar, pop, y, state: 'work'}; });
    const pad = new THREE.Group(); pad.position.set(-0.52, m.bot, 0.2); g.add(pad); put(pad, new THREE.CylinderGeometry(0.46, 0.5, 0.07, 48), white, 0, 0.035, 0);
    const pet = await petAt(pad, 1.12, 0, 0.07, 0.04), hop = hopper(pet, 0.07);
    const bub = new THREE.Group(); bub.position.set(0.44, m.bot + 0.74, 0.5); g.add(bub); const paperMat = plastic(0xfffdf6, {roughness: 0.7, clearcoat: 0.2});
    put(bub, rbox(1.12, 0.78, 0.07, 0.17, 0.03), paperMat, 0, 0, 0); const tail = put(bub, rbox(0.2, 0.2, 0.07, 0.03, 0.02), paperMat, -0.5, -0.3, 0); tail.rotation.z = Math.PI / 4;
    const ba = anchor('alerts.bubble', bub, 1.0, 0.68, 0, 0, 0.04, {show: 0}), show = spring(0, 300, 17);
    let k = 0, kind = 'wait', phase = 'work', clock = 0;
    const paint = () => { rows.forEach((r, i) => { const el = env.el('alerts.t' + i); if (!el) return; el.dataset.state = r.state; const s = el.querySelector('span'); if (s) s.textContent = r.state === 'here' ? env.t('alerts.here') : r.state === 'wait' ? env.t('alerts.sWait') : r.state === 'done' ? env.t('alerts.sDone') : env.t(['alerts.work', 'alerts.work2', 'alerts.work3'][i]); });
      const b = env.el('alerts.bubble'); if (b) { const p = b.querySelector('p'); if (p) p.textContent = env.t(kind === 'wait' ? 'alerts.wait' : 'alerts.done'); } };
    const go = () => { if (phase !== 'alert') return; phase = 'here'; clock = 0; rows[k].state = 'here'; paint(); };
    ba.onClick = go;
    M.ticks.push(dt => { clock += dt;
      if (phase === 'work' && clock > 2.2) { phase = 'alert'; clock = 0; rows[k].state = kind; hop(kind === 'wait' ? 2 : 1, 2.7); paint(); }
      else if (phase === 'alert' && clock > 6) go();
      else if (phase === 'here' && clock > 1.9) { rows[k].state = 'work'; phase = 'work'; clock = 0; k = (k + 1) % 3; kind = kind === 'wait' ? 'done' : 'wait'; paint(); }
      show.t = phase === 'alert' ? 1 : 0; const sv = Math.max(0, show.step(dt)); bub.scale.setScalar(Math.max(0.001, sv)); bub.visible = sv > 0.01; ba.show = Math.min(1, sv);
      rows.forEach((r, i) => { r.pop.t = (phase === 'here' && i === k) ? 1 : 0; const p = r.pop.step(dt); r.bar.position.z = -0.2 + p * 0.5; r.bar.scale.setScalar(1 + p * 0.05); }); });
    M.enters.alerts = () => { phase = 'work'; clock = 1.2; rows.forEach(r => { r.state = 'work'; }); paint(); }; M.langs.push(paint); oneLine(m); card(m);
  }

  // ── 06 connect: pick an AI, the cartridge plugs itself in ──
  function buildConnect() {
    const m = cabinet('connect', {wall: ['#dcefff', '#a3d2ff']}), g = m.g, list = [['claude', 0xd97757, 'Claude'], ['chatgpt', 0x2b2725, 'ChatGPT'], ['gemini', 0x4f8ff7, 'Gemini']];
    const plate = put(g, rbox(2.0, 0.44, 0.09, 0.14, 0.03), dark, 0, m.top - 0.3, 0.2); plate.rotation.x = -0.1; anchor('connect.title', plate, 1.9, 0.38, 0, 0, 0.05);
    put(g, rbox(2.04, 0.22, 0.86, 0.08, 0.03), ink, 0, m.bot + 0.11, 0.2); let busy = -1;
    const carts = list.map(([key, c, name], i) => { const x = (i - 1) * 0.67, grp = new THREE.Group(); grp.position.set(x, 0, 0.2); g.add(grp);
      put(grp, rbox(0.6, 0.86, 0.3, 0.09, 0.04), gloss(c, {roughness: 0.42}), 0, 0, 0); put(grp, rbox(0.4, 0.07, 0.31, 0.03, 0.01), plastic(c, {roughness: 0.7}), 0, 0.47, 0);
      const led = put(g, new THREE.CylinderGeometry(0.035, 0.035, 0.02, 20).rotateX(Math.PI / 2), new THREE.MeshBasicMaterial({color: 0x555049}), x, m.bot + 0.11, 0.64, {cast: false});
      const a = anchor('connect.' + key, grp, 0.6, 0.86, 0, 0, 0.157), s = spring(0, 210, 15), C = {key, name, a, st: 0, t: 0, pct: 0};
      M.ticks.push((dt, now) => { if (C.st > 0 && C.st < 4) { C.t += dt; if (C.st === 1) { C.pct = Math.min(100, C.t / 1.5 * 100); if (C.t > 1.5) { C.st = 2; C.t = 0; } paint(); } else if (C.st === 2 && C.t > 0.8) { C.st = 3; C.t = 0; paint(); } else if (C.st === 3 && C.t > 1.3) { C.st = 4; C.t = 0; busy = -1; paint(); } }
        s.t = C.st > 0 ? 1 : 0; const v = s.step(dt); grp.position.y = m.bot + 0.22 + 0.43 + (1 - v) * 0.46 + (C.st === 0 && !env.reduced ? Math.sin(now / 700 + i * 1.7) * 0.025 : 0) - (a.press ? 0.03 : 0);
        led.material.color.setHex(C.st === 4 ? 0x54e08c : C.st > 0 ? (Math.sin(now / 110) > 0 ? 0xffc93c : 0x6b5a2a) : 0x555049); });
      a.onClick = () => { if (C.st === 4) { C.st = 0; paint(); return; } if (C.st > 0 || busy >= 0) return; C.st = 1; C.t = 0; C.pct = 0; busy = i; paint(); }; return C; });
    const paint = () => { const el = env.el('connect.title'); const C = busy >= 0 ? carts[busy] : null; if (el) el.textContent = C ? C.name + ' · ' + (C.st === 1 ? env.t('conn.s1', {pct: Math.round(C.pct)}) : env.t('conn.s' + C.st)) : env.t('conn.title');
      for (const c of carts) if (c.a.el) { c.a.el.setAttribute('aria-pressed', c.st === 4 ? 'true' : 'false'); const s = c.a.el.querySelector('small'); if (s) s.textContent = c.st === 1 ? Math.round(c.pct) + '%' : env.t(c.st === 3 ? 'conn.c3' : 'conn.s' + c.st); } };   // on the cartridge only what fits it; the plate above says it in full
    let seen = false; M.enters.connect = () => { if (!seen) { seen = true; setTimeout(() => carts[0].a.onClick(), 700); } }; M.langs.push(paint); oneLine(m); card(m);
  }

  // ── 07 pets: a globe of capsules ──
  const PETC = {cat: 0x4fd9b0, dog: 0xffb347, fox: 0xff7a3d, scorpion: 0xa77bff, elephant: 0x7db7ff};
  async function buildPets() {
    const m = cabinet('pets', {hc: 1.12, wall: ['#ffffff', '#ffe1ee']}), g = m.g, y0 = m.bot + 0.1, cz = 0.1;
    const base = put(g, new THREE.CylinderGeometry(0.97, 0.99, 0.1, 64), ink, 0, m.bot + 0.05, cz); base.scale.z = 0.7;
    const wallG = put(g, new THREE.CylinderGeometry(0.95, 0.95, 0.72, 64, 1, true), glass, 0, y0 + 0.36, cz, {cast: false, recv: false}), cap = put(g, new THREE.SphereGeometry(0.95, 48, 24, 0, Math.PI * 2, 0, Math.PI / 2), glass, 0, y0 + 0.72, cz, {cast: false, recv: false});
    wallG.scale.z = cap.scale.z = 0.7; wallG.renderOrder = cap.renderOrder = 6;
    const hold = new THREE.Group(); hold.position.set(0, y0, cz); g.add(hold); const pet = await petAt(hold, 1.28, 0, 0, 0), hop = hopper(pet, 0), grow = spring(1, 260, 17);
    const spots = [[-0.66, 0.26], [0.66, 0.26], [-0.44, -0.2], [0.44, -0.2]], caps = [];
    for (let j = 0; j < 4; j++) { const c = new THREE.Group(); c.position.set(spots[j][0], y0 + 0.2, cz + spots[j][1]); g.add(c);
      const bowl = put(c, new THREE.SphereGeometry(0.2, 28, 14, 0, Math.PI * 2, Math.PI / 2, Math.PI / 2), gloss(0xffffff), 0, 0, 0), lid = put(c, new THREE.SphereGeometry(0.2, 28, 14, 0, Math.PI * 2, 0, Math.PI / 2), glass, 0, 0, 0, {cast: false, recv: false}); lid.renderOrder = 4;
      const mini = await makePet(PETN[j + 1], 0.3, {rows: 36, cast: false, small: true}); mini.position.set(0, -0.12, 0); c.add(mini); c.rotation.z = (j % 2 ? -1 : 1) * 0.12; caps.push({c, bowl, mini, y: 0, vy: 0, by: y0 + 0.2}); }
    const fill = () => { const rest = PETN.filter(n => n !== M.petName); caps.forEach((k, j) => { k.mini.userData.set(rest[j]); k.bowl.material.color.setHex(PETC[rest[j]]); k.vy = 1.6 + j * 0.35; }); };
    put(g, rbox(1.3, 0.24, 0.06, 0.12, 0.02), dark, 0, m.bot + 0.14, 0.82); anchor('pets.name', g, 1.22, 0.2, 0, m.bot + 0.14, 0.855);
    const knob = new THREE.Group(); knob.position.set(0.95, m.bot - 0.78, m.zc); g.add(knob); put(knob, new THREE.CylinderGeometry(0.16, 0.175, 0.12, 40).rotateX(Math.PI / 2), gloss(0xffc93c), 0, 0, 0.06); put(knob, rbox(0.3, 0.075, 0.07, 0.035, 0.015), ink, 0, 0, 0.14);
    const spin = spring(0, 120, 12); let busy = false;
    const paint = () => { const el = env.el('pets.name'); if (el) el.textContent = env.t('pet.' + M.petName) + ' · ' + env.t(M.petName === 'cat' ? 'note.builtin' : 'note.bundled'); PETN.forEach(n => { const a = M.A['pets.' + n]; if (a && a.el) a.el.setAttribute('aria-pressed', n === M.petName ? 'true' : 'false'); }); };
    const pick = async name => { if (busy) return; if (name === M.petName) { hop(2); return; } busy = true; spin.t += Math.PI * 2 / 5 * 2; grow.t = 0; await new Promise(r => setTimeout(r, env.reduced ? 0 : 170)); await M.setPet(name); env.onPick(name); fill(); paint(); grow.t = 1; hop(1, 2.8); busy = false; };
    PETN.forEach((n, i) => { const b = button(g, 'pets.' + n, 0.34, 0.34, -1.02 + i * 0.385, m.bot - 0.78, m.zc + 0.01, PETC[n], 0.14); b.onClick = () => pick(n); });
    anchor('pets.knob', knob, 0.4, 0.4, 0, 0, 0.18).onClick = () => pick(PETN[(PETN.indexOf(M.petName) + 1) % 5]);
    M.ticks.push(dt => { knob.rotation.z = -spin.step(dt); const s = Math.max(0.001, grow.step(dt)); hold.scale.set(s, s, s);
      for (const k of caps) { if (k.y > 0 || k.vy > 0) { k.vy -= 13 * dt; k.y += k.vy * dt; if (k.y <= 0) { k.y = 0; k.vy = 0; } } k.c.position.y = k.by + k.y; } });
    fill(); M.langs.push(paint); M.enters.pets = () => hop(1, 2.6); oneLine(m, m.bot - 0.26, 0.4); card(m);
  }

  // ── 08 walk: the pet strolling a little desktop ──
  function buildWalk() {
    const m = cabinet('walk', {hc: 1.12, wall: DARKWALL}), g = m.g, W = 728, H = 480, cv = document.createElement('canvas'); cv.width = W; cv.height = H;
    const x = cv.getContext('2d'), tex = new THREE.CanvasTexture(cv); tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = 8; const cy = m.bot + 0.36 + 0.68;
    put(g, rbox(1.98, 1.36, 0.16, 0.11, 0.04), ink, 0, cy, 0.12); put(g, new THREE.PlaneGeometry(1.82, 1.2), new THREE.MeshBasicMaterial({map: tex, toneMapped: false}), 0, cy, 0.206, {cast: false, recv: false});
    put(g, rbox(0.34, 0.4, 0.14, 0.05, 0.03), cream, 0, m.bot + 0.2, 0.06); put(g, rbox(1.0, 0.08, 0.56, 0.04, 0.02), cream, 0, m.bot + 0.04, 0.15);
    const scr = anchor('walk.screen', g, 1.82, 1.2, 0, cy, 0.21), sheets = {}, sheet = n => sheets[n] || (sheets[n] = Object.assign(new Image(), {src: 'assets/sprites/' + n + '.webp'}));
    // which row of a pet's sheet is which, and how many frames it has, is written by make_site_sprites.py into sprites.json; until that is read, the frames every sheet has
    const MSF = {idle: 170, waving: 130, running: 85}, ROW = {idle: 0, waving: 1, running: 5}, NF = {idle: 6, waving: 4, running: 8}; let sprites = null;
    fetch('assets/sprites/sprites.json').then(r => r.json()).then(j => { for (const k in ROW) if (j.rows.includes(k)) ROW[k] = j.rows.indexOf(k); sprites = j; }).catch(() => {});
    const frames = row => (sprites && sprites.pets[M.petName] && sprites.pets[M.petName][row]) || NF[row];
    const P = {x: 220, dir: 1, row: 'running', f: 0, ft: 0, scale: 1, sT: 1, roam: true, near: 0, cx: -99, cy: -99, live: false, ghost: 0};
    const rr = (a, b, w, h, r) => { x.beginPath(); x.roundRect(a, b, w, h, r); x.fill(); };
    function draw(dt, now) {
      const gr = x.createLinearGradient(0, 0, W, H); gr.addColorStop(0, '#a9d8ff'); gr.addColorStop(1, '#cbbcff'); x.fillStyle = gr; x.fillRect(0, 0, W, H);
      x.fillStyle = 'rgba(255,255,255,.5)'; x.fillRect(0, 0, W, 24); x.fillStyle = '#23201c'; rr(14, 8, 46, 8, 4);
      x.fillStyle = '#24211f'; rr(44, 52, 330, 236, 14); x.fillStyle = '#3a3531'; rr(44, 52, 330, 30, 14); for (let i = 0; i < 3; i++) { x.fillStyle = ['#ff6b5e', '#ffc93c', '#4fd69b'][i]; x.beginPath(); x.arc(64 + i * 20, 67, 6, 0, 7); x.fill(); }
      const lines = [[120, '#8fc7ff'], [210, '#f3ecdf'], [160, '#4fd69b'], [240, '#f3ecdf'], [90, '#ffc93c'], [190, '#f3ecdf'], [140, '#ff9fc6']]; lines.forEach(([w, c], i) => { x.fillStyle = c; rr(66 + (i % 3 === 1 ? 22 : 0), 100 + i * 25, w, 9, 4); });
      x.fillStyle = '#fffdf6'; rr(410, 96, 272, 190, 14); x.fillStyle = '#e9dfcb'; rr(410, 96, 272, 30, 14); x.fillStyle = '#d8ccb4'; for (let i = 0; i < 5; i++) rr(430, 146 + i * 24, i === 4 ? 120 : 232 - (i % 2) * 40, 9, 4);
      x.fillStyle = 'rgba(255,255,255,.62)'; rr(W / 2 - 170, H - 54, 340, 44, 16); for (let i = 0; i < 6; i++) { x.fillStyle = ['#ff7f6e', '#ffc93c', '#4fd69b', '#8fc7ff', '#b9a6ff', '#23201c'][i]; rr(W / 2 - 152 + i * 52, H - 47, 30, 30, 9); }
      // the pet: strolls, stops, and waves when the cursor comes close
      P.scale += (P.sT - P.scale) * Math.min(1, dt * 10); const ph = 168 * P.scale, pw = ph * 192 / 208, gy = H - 8;
      if (!P.live && !env.reduced) { P.ghost += dt; const k = (P.ghost % 9) / 9; if (k > 0.55 && k < 0.9) { P.cx = P.x + 150 * P.dir * (1 - (k - 0.55) / 0.2); P.cy = gy - ph * 0.55; if (k > 0.75) P.cx = P.x + 26 * P.dir; } else { P.cx = -99; P.cy = -99; } }
      const near = Math.hypot(P.cx - P.x, P.cy - (gy - ph * 0.5)) < 120 * Math.max(1, P.scale); if (near) P.near = 1.1; else P.near = Math.max(0, P.near - dt);
      const row = P.near > 0 ? 'waving' : (P.roam && !env.reduced ? 'running' : 'idle'); if (row !== P.row) { P.row = row; P.f = 0; P.ft = 0; }
      P.ft += dt * 1000; while (P.ft > MSF[P.row]) { P.ft -= MSF[P.row]; P.f = (P.f + 1) % frames(P.row); }
      if (P.row === 'running') { P.x += P.dir * 74 * dt; if (P.x > W - pw * 0.4) P.dir = -1; if (P.x < pw * 0.4) P.dir = 1; }
      const img = sheet(M.petName); if (img.complete && img.naturalWidth) { x.save(); x.translate(P.x, gy); x.scale(P.dir, 1); x.imageSmoothingQuality = 'high'; x.drawImage(img, P.f * 192, ROW[P.row] * 208, 192, 208, -pw / 2, -ph, pw, ph); x.restore(); }
      if (P.cx > -50) { x.save(); x.translate(P.cx, P.cy); x.fillStyle = '#fff'; x.strokeStyle = '#23201c'; x.lineWidth = 2.2; x.lineJoin = 'round'; x.beginPath(); x.moveTo(0, 0); x.lineTo(0, 22); x.lineTo(6, 16.5); x.lineTo(10.5, 26); x.lineTo(14, 24.5); x.lineTo(9.6, 15.2); x.lineTo(17, 15); x.closePath(); x.fill(); x.stroke(); x.restore(); }
      tex.needsUpdate = true; }
    scr.onMove = (u, v) => { P.live = true; P.cx = u * W; P.cy = v * H; }; scr.onLeave = () => { P.live = false; P.cx = -99; P.cy = -99; P.ghost = 0; };
    const sw = new THREE.Group(); sw.position.set(-0.96, m.bot - 0.78, m.zc); g.add(sw); put(sw, rbox(0.4, 0.21, 0.06, 0.105, 0.02), ink, 0, 0, 0.03); const dot = put(sw, new THREE.CylinderGeometry(0.085, 0.085, 0.06, 28).rotateX(Math.PI / 2), gloss(0x4fd69b), 0.09, 0, 0.08), sws = spring(1, 300, 22);
    anchor('walk.roam', g, 1.02, 0.4, -0.65, m.bot - 0.78, m.zc + 0.01).onInput = (v, el) => { P.roam = el.checked; };
    put(g, rbox(0.9, 0.1, 0.05, 0.05, 0.015), ink, 0.62, m.bot - 0.78, m.zc); const kn = put(g, new THREE.CylinderGeometry(0.13, 0.15, 0.13, 32).rotateX(Math.PI / 2), gloss(0xffc93c), 0.62, m.bot - 0.78, m.zc + 0.065);
    anchor('walk.size', g, 1.02, 0.4, 0.62, m.bot - 0.78, m.zc + 0.02).onInput = v => { P.sT = clamp(v / 100, 0.6, 1.6); };
    M.ticks.push((dt, now, S) => { if (Math.abs(S.c - m.i) > 1.05) return; draw(dt, now); sws.t = P.roam ? 1 : 0; const s = sws.step(dt); dot.position.x = -0.09 + s * 0.18; dot.material.color.setHex(s > 0.5 ? 0x4fd69b : 0x8a8178); kn.position.x = 0.62 - 0.38 + (P.sT - 0.6) * 0.76; });
    oneLine(m, m.bot - 0.26, 0.4); card(m);
  }

  // ── 09 releases: the notes come off the printer ──
  function buildReleases() {
    const m = cabinet('releases', {wall: DARKWALL}), g = m.g, w = 2.0, h = m.bh - 0.28, n = 20, sh = new THREE.Shape(); sh.moveTo(-w / 2, h / 2); sh.lineTo(w / 2, h / 2); sh.lineTo(w / 2, -h / 2);
    for (let i = 1; i <= n; i++) sh.lineTo(w / 2 - i * w / n, -h / 2 + (i % 2 ? 0.05 : 0)); sh.lineTo(-w / 2, h / 2);
    put(g, new THREE.ShapeGeometry(sh), plastic(0xfffdf6, {roughness: 0.95, clearcoat: 0, side: THREE.DoubleSide}), 0, m.top - 0.2 - h / 2, 0.3);
    put(g, rbox(2.04, 0.26, 0.62, 0.08, 0.03), ink, 0, m.top - 0.1, 0.22); put(g, rbox(1.9, 0.03, 0.02, 0.01, 0.005), plastic(0x0d0c0b), 0, m.top - 0.215, 0.535, {cast: false});
    anchor('releases.paper', g, w - 0.12, h - 0.16, 0, m.top - 0.25 - (h - 0.16) / 2, 0.305); oneLine(m); card(m);
  }

  // ── 10 download: the capsule opens ──
  async function buildDownload() {
    const m = cabinet('download', {hc: 1.56}), g = m.g, c = new THREE.Group(); c.position.set(0, m.bot + 0.06, 0.15); g.add(c);
    put(c, new THREE.CylinderGeometry(0.62, 0.66, 0.06, 48), white, 0, -0.03, 0); put(c, new THREE.SphereGeometry(0.5, 40, 20, 0, Math.PI * 2, Math.PI / 2, Math.PI / 2), gloss(0xffc93c), 0, 0.5, 0);
    const lid = put(c, new THREE.SphereGeometry(0.5, 40, 20, 0, Math.PI * 2, 0, Math.PI / 2), glass, 0.62, 0.42, -0.2, {cast: false, recv: false}); lid.rotation.z = -1.1; lid.renderOrder = 5;
    const pet = await petAt(c, 1.06, 0, 0.26, 0), hop = hopper(pet, 0.26); M.enters.download = () => hop(2, 2.9);
    const ver = put(g, rbox(1.84, 0.3, 0.06, 0.15, 0.02), dark, 0, m.top - 0.24, 0.55); anchor('download.ver', ver, 1.76, 0.26, 0, 0, 0.035);
    oneLine(m, m.bot - 0.2, 0.34);
    const B = [['arm', -0.575, 0.62], ['intel', 0.575, 0.62], ['win', -0.575, 1.1], ['zip', 0.575, 1.1]].map(([k, bx, dy]) => { const a = button(g, 'download.' + k, 1.09, 0.42, bx, m.bot - dy, m.zc + 0.015, 0xe6dbc5); a.key = k; return a; });
    // the file that fits this computer is marked by the page (class "mine"); its button is the yellow one
    M.layouts.push(() => { for (const a of B) { const el = env.el('download.' + a.key); a.mesh.material.color.setHex(el && el.classList.contains('mine') ? 0xffc93c : 0xe6dbc5); } });
    card(m);
  }

  // ── 11 faq: eight drawers ──
  function buildFaq() {
    const m = cabinet('faq', {hs: 0.74, hc: 0.3, wall: ['#ffffff', '#e3eaff']}), g = m.g, paperMat = plastic(0xfffdf6, {roughness: 0.8, clearcoat: 0.15});
    let sel = 1; const mark = () => { for (let j = 1; j <= 8; j++) { const el = env.el('faq.q' + j); if (!el) continue; if (j === sel) el.setAttribute('aria-current', 'true'); else el.removeAttribute('aria-current'); } };   // the question whose answer is up
    for (let k = 0; k < 8; k++) { const y = m.top - 0.25 - k * 0.357, bar = put(g, rbox(1.98, 0.31, 0.16, 0.09, 0.03), paperMat, 0, y, -0.14), a = anchor('faq.q' + (k + 1), bar, 1.84, 0.27, 0, 0, 0.085), s = spring(0, 420, 26);
      M.ticks.push(dt => { s.t = a.press ? -0.5 : a.hover || (M.wide && sel === k + 1) ? 1 : 0; bar.position.z = -0.14 + s.step(dt) * 0.12; });
      a.onClick = () => { sel = k + 1; mark(); const sec = document.getElementById('faq'); if (sec) for (const qa of sec.querySelectorAll('.qa')) qa.classList.toggle('on', qa.dataset.q === String(k + 1)); env.more('faq', true); }; }
    M.layouts.push(mark); card(m);
  }

  // ── 12 sponsor: a coin for the next friend ──
  async function buildSponsor() {
    const m = cabinet('sponsor', {hc: 1.56, wall: ['#fff4e8', '#ffd9c4']}), g = m.g, sx = 0.52, sy = m.bot + 0.52;
    put(g, rbox(0.66, 0.9, 0.16, 0.12, 0.04), ink, sx, sy, 0.0); put(g, rbox(0.08, 0.5, 0.02, 0.03, 0.006), plastic(0x0d0c0b), sx, sy, 0.083, {cast: false});
    const coin = new THREE.Group(); g.add(coin); put(coin, new THREE.CylinderGeometry(0.27, 0.27, 0.055, 48).rotateX(Math.PI / 2), gloss(0xffc93c, {metalness: 0.35, roughness: 0.28}), 0, 0, 0);
    const hs = new THREE.Shape(); hs.moveTo(0, -0.42); hs.bezierCurveTo(-0.95, 0.12, -0.45, 0.78, 0, 0.3); hs.bezierCurveTo(0.45, 0.78, 0.95, 0.12, 0, -0.42);
    const hg = new THREE.ExtrudeGeometry(hs, {depth: 0.08, bevelEnabled: false, curveSegments: 16}); hg.scale(0.27, 0.27, 0.27); for (const s of [1, -1]) { const h = put(coin, hg, gloss(0xff5d73), 0, -0.02, s > 0 ? 0.022 : -0.022, {cast: false}); if (s < 0) h.rotation.y = Math.PI; }
    const pad = new THREE.Group(); pad.position.set(-0.52, m.bot, 0.2); g.add(pad); put(pad, new THREE.CylinderGeometry(0.46, 0.5, 0.07, 48), white, 0, 0.035, 0);
    const pet = await petAt(pad, 1.1, 0, 0.07, 0.04), hop = hopper(pet, 0.07); let drop = -1, spin = 0;
    const go = () => { if (drop < 0) drop = 0; };
    oneLine(m, m.bot - 0.2, 0.34);
    const b1 = button(g, 'sponsor.give', 2.26, 0.42, 0, m.bot - 0.62, m.zc + 0.015, 0xff6f86), b2 = button(g, 'sponsor.star', 2.26, 0.42, 0, m.bot - 1.1, m.zc + 0.015, INK); let was = 0;
    M.ticks.push((dt, now) => { const h = b1.hover || b1.press || b2.hover || b2.press ? 1 : 0; if (h && !was) go(); was = h;
      if (drop < 0) { spin += dt * 1.5; coin.position.set(sx, sy + 0.74 + (env.reduced ? 0 : Math.sin(now / 600) * 0.03), 0.42); coin.rotation.y = env.reduced ? 0.4 : spin; coin.scale.setScalar(1); }
      else { drop += dt; const k = clamp(drop / 0.55), e = k * k; coin.rotation.y = lerp(coin.rotation.y % Math.PI, Math.PI / 2, Math.min(1, k * 3)); coin.position.set(sx, lerp(sy + 0.74, sy + 0.1, Math.min(1, k * 1.6)), lerp(0.42, -0.12, e)); coin.scale.setScalar(k > 0.86 ? Math.max(0.001, 1 - (k - 0.86) / 0.14) : 1);
        if (drop > 0.55 && drop - dt <= 0.55) hop(2, 2.8); if (drop > 1.7) { drop = -1; spin = 0; } } });
    M.enters.sponsor = () => { setTimeout(go, 500); }; M.acts.cheer = go; M.acts.wave = () => hop(1, 2.6); card(m);
  }

  // ── the base the tower stands on: what the machine gives comes out here ──
  async function buildBase() { const g = new THREE.Group(); g.position.y = baseY; root.add(g); M.base = g;
    const body = plastic(0xe7dcc6), top = -0.32, H = 2.5, hs = 0.92, hc = 0.62, y1 = top - hs, y0 = top - H + hc, zc = 0.915, bot = top - H;   // y1 down to y0: the opening the capsules lie in
    put(g, rbox(2.86, 0.32, 1.9, 0.12, 0.05), body, 0, top / 2, 0.1);   // the collar the tower stands in
    put(g, rbox(MW, H, 0.3, 0.14), cream, 0, top - H / 2, -0.5); for (const x of [-1.13, 1.13]) put(g, rbox(0.24, H, 1.3, 0.1), cream, x, top - H / 2, 0);
    put(g, rbox(MW, hs, 1.38, 0.16), cream, 0, top - hs / 2, 0.04); put(g, rbox(MW, hc, 1.56, 0.16), cream, 0, bot + hc / 2, 0.13);
    put(g, rbox(MW - 0.26, hs - 0.22, 0.07, 0.12, 0.025), ink, 0, top - hs / 2, 0.745); anchor('base.sign', g, MW - 0.5, hs - 0.36, 0, top - hs / 2, 0.786);
    put(g, new THREE.PlaneGeometry(2.04, y1 - y0 + 0.2), new THREE.MeshBasicMaterial({map: bayTex('#4a4038', '#231d19'), toneMapped: false}), 0, (y1 + y0) / 2, -0.345, {cast: false, recv: false});
    put(g, rbox(2.04, 0.07, 0.07, 0.03, 0.012), ink, 0, y0 + 0.035, 0.62);   // the rail that keeps them in
    for (const x of [-0.9, 0.9]) put(g, rbox(0.5, 0.14, 1.3, 0.05, 0.03), ink, x, bot - 0.07, 0.1);
    put(g, rbox(18, 2.4, 2.2, 0.06, 0.03), ink, 2, bot - 0.14 - 1.2, 0.07);   // the shelf it all stands on: the page's last lines are on its edge
    // one capsule in front with the pet you chose in it, two behind with others
    const capsule = async (r, x, z, tilt, big) => { const c = new THREE.Group(); c.position.set(x, y0 + r, z); c.rotation.z = tilt; g.add(c);
      const bowl = put(c, new THREE.SphereGeometry(r, 40, 20, 0, Math.PI * 2, Math.PI / 2, Math.PI / 2), gloss(0xffffff), 0, 0, 0), lid = put(c, new THREE.SphereGeometry(r, 40, 20, 0, Math.PI * 2, 0, Math.PI / 2), glass, 0, 0, 0, {cast: false, recv: false}); lid.renderOrder = 4;
      put(c, new THREE.TorusGeometry(r, r * 0.05, 10, 48).rotateX(Math.PI / 2), gloss(0xffffff), 0, 0, 0, {cast: false});
      const mini = await makePet(M.petName, r * 1.5, {rows: 36, cast: false, small: !big}); mini.position.set(0, -r * 0.62, 0); c.add(mini); return {c, bowl, mini, r}; };
    const front = await capsule(0.36, -0.04, 0.24, 0, true), back = [await capsule(0.25, -0.7, -0.04, 0.16), await capsule(0.25, 0.68, 0, -0.12)];
    M.pets.push(front.mini);   // it follows the pet that is chosen, like every other
    const fill = () => { const rest = PETN.filter(n => n !== M.petName); front.bowl.material.color.setHex(PETC[M.petName]); back.forEach((k, j) => { k.mini.userData.set(rest[j * 2 + 1]); k.bowl.material.color.setHex(PETC[rest[j * 2 + 1]]); }); }; fill(); M.petHooks.push(fill);
    const st = {y: 0, vy: 0, rock: spring(0, 70, 5)};
    M.ticks.push(dt => { if (st.y > 0 || st.vy > 0) { st.vy -= 17 * dt; st.y += st.vy * dt; if (st.y <= 0) { st.y = 0; st.vy = st.vy < -1.1 ? -st.vy * 0.36 : 0; } } front.c.position.y = y0 + front.r + st.y; front.c.rotation.z = st.rock.step(dt); });
    const toss = (v = 2.5) => { if (env.reduced || st.y > 0) return; st.vy = v; st.rock.vel = (front.c.rotation.z > 0 ? -1 : 1) * 2.4; };
    anchor('base.tray', g, 2.0, y1 - y0 - 0.12, 0, (y1 + y0) / 2, 0.66).onClick = () => { toss(3); env.onPet('poke'); };
    button(g, 'base.get', 2.26, 0.42, 0, bot + hc / 2, zc + 0.015, 0xffc93c);
    M.enters.base = () => { setTimeout(toss, 380); };
    anchor('base.foot', g, 2.5, 0.84, 0, bot - 0.14 - 0.08 - 0.42, 1.18); anchor('base.foot@wide', g, WW, 1.7, XW + WX, -1.55, -0.6); }

  await buildTop(); buildProviders(); buildUsage(); await buildReset(); await buildAlerts(); buildConnect(); await buildPets(); buildWalk(); buildReleases(); await buildDownload(); buildFaq(); await buildSponsor();
  await buildBase();
  return M;
}
