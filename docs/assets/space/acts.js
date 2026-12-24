// What each chapter does in the room, and with the page's own controls: the providers' hoops, the gauges that follow the
// sliders, the countdown and the hop, the sessions that ask for the reader, the rings that are plugged in one by one, the five
// friends, the walk around the plinth and the releases that step forward as the page is scrolled.
import * as THREE from 'three';
import {PX, matrixCss} from './rig.js';

const DEG = Math.PI / 180;
export const ACCENT = {cat: 0x3df2ae, dog: 0xffb45e, fox: 0xff8a3d, scorpion: 0xb994ff, elephant: 0x8fc2ff};
const PROV = ['claude', 'codex', 'gemini'], MARK = {claude: 'm-claude', codex: 'm-openai', gemini: 'm-gemini'}, PNAME = {claude: 'Claude Code', codex: 'Codex', gemini: 'Gemini'};
const PVAL = {claude: 42, codex: 38, gemini: 9};
const SAY = {top: 'lines.hero', providers: 'lines.providers', usage: 'lines.usage', reset: 'lines.reset', alerts: 'lines.alerts', connect: 'lines.connect', pets: 'lines.pets', walk: 'lines.walk', download: 'lines.download'};

export function makeActs(X) {
  const {host, S, STAGE, CHAPTERS, INK, RT, pet, rings, camera, clamp, lerp, sstep, damp, reduced} = X, P = pet.state;
  const $ = id => document.getElementById(id), t = host.t, L = host.L;
  const I = {}; CHAPTERS.forEach((c, i) => { I[c.id] = i; });
  const v1 = new THREE.Vector3(), v2 = new THREE.Vector3(), m1 = new THREE.Matrix4(), s1 = new THREE.Vector3(), tmpPose = {q: new THREE.Quaternion(), p: new THREE.Vector3(), s: 1};
  const band = v => (v >= 85 ? 'bad' : v >= 50 ? 'warn' : ''), bandVar = v => (v >= 85 ? 'var(--coral)' : v >= 50 ? 'var(--amber)' : 'var(--mint)');
  const on = (el, ev, fn) => { if (el) el.addEventListener(ev, fn); };
  let cur = 0, accent = new THREE.Color(ACCENT.cat);

  // ── what the pet says ──
  const bubble = $('bubble'), bubbleTx = $('bubbleTx'); let sayT = 0, sayQ = [], sayAct = null;
  const hush = () => { clearTimeout(sayT); sayQ = []; sayAct = null; if (bubble) { bubble.classList.add('mute'); bubble.classList.remove('act'); } };
  function say(lines, opt) { if (!bubble) return; clearTimeout(sayT); opt = opt || {}; sayQ = lines.slice(); sayAct = opt.act || null; bubble.classList.toggle('act', !!sayAct);
    const next = () => { const s = sayQ.shift(); if (s == null) { if (!opt.stay) hush(); return; } bubbleTx.innerHTML = s; bubble.classList.remove('mute'); sayT = setTimeout(next, opt.ms || Math.max(2600, 1400 + s.replace(/<[^>]+>/g, '').length * 70)); };
    next(); }
  const greet = () => { const g = L('greets'); say([g[Math.floor(Math.random() * g.length)]]); pet.play('waving', {times: 2}); };
  if (bubble) { bubble.classList.add('mute'); X.pin(bubble, v => pet.head(v), {keep: () => [34, -10]});
    on(bubble, 'click', () => { if (sayAct) { const f = sayAct; sayAct = null; f(); } else greet(); }); }
  const chapterLines = id => { const k = SAY[id]; return k ? L(k, {ver: host.version ? host.version() : ''}) : []; };

  // ── usage: the page's three numbers. They are the same numbers in every chapter. ──
  const U = [42, 17, 12], RANGE = ['uRangeC', 'uRangeW', 'uRangeM'], OUT = ['uOutC', 'uOutW', 'uOutM']; let spikeT = 0, spikeFrom = 42;
  function mood() { const hi = Math.max(U[0], U[1], U[2]);
    if (cur !== I.usage) return;
    if (hi >= 85) { pet.play('failed', {loop: true}); P.rim.copy(INK.coral); } else if (hi >= 50) { pet.play('waiting', {loop: true}); P.rim.copy(INK.amber); } else { if (P.row !== 'idle') pet.play('idle'); P.rim.copy(accent); } }
  function paintUsage() { U.forEach((v, k) => { const r = $(RANGE[k]), o = $(OUT[k]); if (!r) return; r.value = String(Math.round(v)); o.textContent = Math.round(v) + '%';
      r.style.setProperty('--p', v + '%'); r.style.setProperty('--c', bandVar(v)); o.style.setProperty('--c', bandVar(v)); r.setAttribute('aria-valuetext', Math.round(v) + '%'); });
    const pill = $('heroPill'); if (pill) pill.querySelectorAll('.v').forEach((el, k) => { el.textContent = Math.round(U[k]) + '%'; el.className = 'v num ' + band(U[k]); }); }
  RANGE.forEach((id, k) => on($(id), 'input', e => { U[k] = +e.target.value; spikeT = 0; paintUsage(); mood(); }));
  on($('spikeBtn'), 'click', () => { if (spikeT > 0) return; spikeFrom = U[0]; spikeT = 0.001; say(L('lines.usage').slice(1)); });

  // ── providers ──
  const prov = {claude: true, codex: true, gemini: true}, lift = [1, 1, 1];
  function paintProv() { document.querySelectorAll('#provToggles .tog').forEach(b => b.setAttribute('aria-pressed', String(!!prov[b.dataset.prov]))); }
  on($('provToggles'), 'click', e => { const b = e.target.closest('.tog'); if (!b) return; const k = b.dataset.prov, onNow = prov[k];
    if (onNow && PROV.filter(p => prov[p]).length === 1) { say([t('prov.one')]); return; }   // one always stays
    prov[k] = !onNow; paintProv(); if (!onNow) { RT[PROV.indexOf(k)].flash = 0.5; pet.play('waving', {times: 1}); } });

  // ── reset: five seconds, then the hop ──
  const cd = {n: 5, t: 0, phase: 'idle', fill: 0.87};
  function paintReset() { const el = $('cdLine'); if (el) el.textContent = cd.phase === 'done' ? t('reset.done') : t('reset.in', {n: cd.n}); }
  function startReset() { cd.n = 5; cd.t = 0; cd.phase = 'count'; cd.fill = 0.87; paintReset(); }
  function fireReset() { cd.phase = 'done'; cd.t = 0; cd.fill = 0; X.flashAll(1); X.shock(1); pet.play('jumping', {times: 1}); pet.hop(4.6); paintReset(); }

  // ── session alerts ──
  const terms = ['alerts.work', 'alerts.work2', 'alerts.work3'].map((work, k) => ({d: {work}, k, el: (X.pieces['term-' + k] || {}).el, state: 'work', front: 0}));
  let alertT = 0, alertStep = 0, alertOn = false;
  function termText(T) { if (!T.el) return; const st = T.el.querySelector('.t-state'), ln = T.el.querySelector('.t-line');
    st.textContent = t(T.state === 'wait' ? 'alerts.sWait' : T.state === 'done' ? 'alerts.sDone' : 'alerts.sWork');
    ln.textContent = (T.state === 'wait' ? '? ' + t('alerts.ask') : T.state === 'done' ? '✓ ' + t('alerts.fin') : '› ' + t(T.d.work));
    T.el.classList.toggle('wait', T.state === 'wait'); T.el.classList.toggle('done', T.state === 'done'); T.el.classList.toggle('front', T.front > 0);
    T.el.setAttribute('aria-label', T.el.querySelector('.t-bar b').textContent + ' — ' + st.textContent); }
  function bringFront(T) { terms.forEach(o => { o.front = 0; }); T.front = 3.2; hush(); pet.play('jumping', {times: 1}); pet.hop(2.4); terms.forEach(termText); }
  function setTerm(T, state) { T.state = state; termText(T);
    if (state === 'wait') { pet.play('waving', {loop: true}); say([t('alerts.wait') + ' · ' + t('alerts.go')], {act: () => bringFront(T), stay: true}); }
    else if (state === 'done') { pet.play('jumping', {times: 1}); pet.hop(2.2); say([t('alerts.done') + ' · ' + t('alerts.go')], {act: () => bringFront(T), ms: 5200}); }
    else if (!terms.some(o => o.state === 'wait')) { if (P.row === 'waving') pet.play('idle'); } }
  terms.forEach(T => on(T.el, 'click', () => bringFront(T)));
  const ALERT_PLAN = [[1.6, 0, 'wait'], [8.5, 0, 'work'], [10.5, 1, 'done'], [16.5, 1, 'work'], [18.5, 2, 'wait'], [25.5, 2, 'work'], [27.5, 0, 'done'], [33.5, 0, 'work'], [35.5, -1, 'loop']];

  // ── AI connections: tick, start, and each ring is plugged in ──
  const ai = PROV.map((k, n) => ({k, n, st: 0, pct: 0, t: 0, on: true, lift: 0})); let aiBusy = false;
  const aiRow = a => document.querySelector('#aiList li[data-ai="' + a.k + '"]');
  function paintAI() { ai.forEach(a => { const li = aiRow(a); if (!li) return; li.querySelector('.ai-state').textContent = a.st === 1 ? t('conn.s1', {pct: Math.round(a.pct)}) : t('conn.s' + a.st);
      li.classList.toggle('ok', a.st === 4); li.classList.toggle('busy', a.st > 0 && a.st < 4); li.querySelector('.ai-bar').style.setProperty('--p', (a.st === 4 ? 100 : a.st === 0 ? 0 : a.st === 1 ? a.pct * 0.7 : a.st === 2 ? 82 : 94) + '%');
      li.querySelector('input').checked = a.on; li.querySelector('input').disabled = aiBusy || a.st === 4; });
    const b = $('aiStart'); if (b) b.disabled = aiBusy || !ai.some(a => a.on && a.st < 4); }
  on($('aiList'), 'change', e => { const li = e.target.closest('li'); if (!li) return; const a = ai.find(x => x.k === li.dataset.ai); a.on = e.target.checked; paintAI(); });
  on($('aiStart'), 'click', () => { if (aiBusy) return; const first = ai.find(a => a.on && a.st < 4); if (!first) return; aiBusy = true; first.st = 1; first.pct = 0; first.t = 0; paintAI(); });
  on($('aiLater'), 'click', () => { aiBusy = false; ai.forEach(a => { a.st = 0; a.pct = 0; }); paintAI(); });
  function stepAI(dt) { const a = ai.find(x => x.st > 0 && x.st < 4);
    if (a) { a.t += dt;
      if (a.st === 1) { a.pct = Math.min(100, a.pct + dt * 62); if (a.pct >= 100) { a.st = 2; a.t = 0; } paintAI(); }
      else if (a.st === 2 && a.t > 0.8) { a.st = 3; a.t = 0; paintAI(); }
      else if (a.st === 3 && a.t > 1.1) { a.st = 4; RT[a.n].flash = 0.7; pet.play('jumping', {times: 1}); pet.hop(2.2);
        const next = ai.find(x => x.on && x.st === 0); if (next) { next.st = 1; next.pct = 0; next.t = 0; } else aiBusy = false; paintAI(); } }
    ai.forEach(x => { x.lift = damp(x.lift, x.st > 0 ? (x.st === 4 ? 1 : 0.5) : 0, 3.2, dt); }); }

  // ── friends ──
  function pickPet(name) { accent = new THREE.Color(ACCENT[name] || ACCENT.cat);
    document.querySelectorAll('#gallery .petbtn').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.pet === name)));
    document.documentElement.style.setProperty('--acc', '#' + accent.getHexString());
    pet.swap(name, accent).then(() => { const nm = t('pet.' + name); say([nm + '!']); }); host.onPetPick && host.onPetPick(name); }
  on($('gallery'), 'click', e => { const b = e.target.closest('.petbtn'); if (b) pickPet(b.dataset.pet); });

  // ── the walk ──
  const walk = {a: 0, on: true, hi: 0, r: 2.05};
  on($('roam'), 'change', e => { walk.on = e.target.checked; });
  on($('petSize'), 'input', e => { const v = +e.target.value; P.scaleTo = v / 100; $('petSizeOut').textContent = v + '%'; e.target.style.setProperty('--p', ((v - 60) / 90 * 100) + '%'); });
  { const ps = $('petSize'); if (ps) ps.style.setProperty('--p', ((100 - 60) / 90 * 100) + '%'); }
  function stepWalk(dt) {
    const b = pet.box(), cx = (b[0] + b[2]) / 2, cy = (b[1] + b[3]) / 2, near = X.pointer.on && Math.hypot(X.pointer.x - cx, X.pointer.y - cy) < Math.max(110, (b[3] - b[1]) * 0.9);
    if (near) { walk.hi = 1.2; if (P.row !== 'waving') pet.play('waving', {loop: true}); }
    else if (walk.hi > 0) { walk.hi -= dt; if (walk.hi <= 0 && P.row === 'waving') pet.play('idle'); }
    else if (walk.on && !reduced) { if (P.row !== 'running') pet.play('running', {loop: true});
      const before = v1.set(Math.sin(walk.a) * walk.r, 0, Math.cos(walk.a) * walk.r).project(camera).x;
      walk.a += dt * 0.62; P.to.set(Math.sin(walk.a) * walk.r, 0.0, Math.cos(walk.a) * walk.r);
      P.flip = v2.copy(P.to).project(camera).x < before ? 1 : 0; }
    else if (P.row === 'running') pet.play('idle');
  }

  // ── releases: the one in front follows the scrolling ──
  const relList = $('relList'); let relF = -1, relN = 0;
  const relItems = () => relList ? [...relList.querySelectorAll('.rel')] : [];
  function paintRel(f) { const items = relItems(); relN = items.length; if (!relN) return; f = clamp(Math.round(f), 0, relN - 1); relF = f;
    items.forEach((li, k) => { const d = k - f; li.style.setProperty('--k', String(Math.max(0, d))); li.classList.toggle('gone', d < 0); li.classList.toggle('cur', d === 0);
      li.querySelectorAll('a').forEach(a => { a.tabIndex = d === 0 ? 0 : -1; }); });
    relList.style.setProperty('--relH', items[f].offsetHeight + 'px');
    const c = $('relCount'); if (c) c.textContent = (f + 1) + ' / ' + relN; const p = $('relPrev'), nx = $('relNext'); if (p) p.disabled = f <= 0; if (nx) nx.disabled = f >= relN - 1; }
  const relSeek = f => { if (relN > 1) X.seek(I.releases, clamp(f, 0, relN - 1) / (relN - 1) * 0.94 + 0.03); };
  on($('relPrev'), 'click', () => relSeek(relF - 1)); on($('relNext'), 'click', () => relSeek(relF + 1));
  on(relList, 'click', e => { const li = e.target.closest('.rel'); if (!li || li.classList.contains('cur') || e.target.closest('a')) return; relSeek(relItems().indexOf(li)); });

  // ── the rings' labels ──
  const labs = [0, 1, 2].map(k => $('rlab' + k)); let labKey = '';
  const headOf = (k, v) => { const R = STAGE.rings[k], a = RT[k].fill * Math.PI * 2; return v.set(Math.cos(a) * (R + 0.05), 0, Math.sin(a) * (R + 0.05)).applyMatrix4(rings[k].matrixWorld); };
  const labOn = k => S.intro >= 1 && ((cur === I.usage && Math.abs(S.c - I.usage) < 0.25) || (cur === I.providers && Math.abs(S.c - I.providers) < 0.25 && prov[PROV[k]]));
  labs.forEach((el, k) => { if (el) X.pin(el, v => (labOn(k) ? headOf(k, v) : null), {out: 12, apart: 'ring', keep: S => [0, S.variant === 'tall' ? 22 : 74]}); });
  function paintLabs() { const key = cur + '|' + host.lang() + '|' + U.map(Math.round).join(',');
    if (key === labKey) return; labKey = key;
    labs.forEach((el, k) => { if (!el) return;
      if (cur === I.providers) { const p = PROV[k]; el.innerHTML = '<svg aria-hidden="true"><use href="#' + MARK[p] + '"/></svg>' + PNAME[p] + '<b>' + PVAL[p] + '%</b>'; el.style.setProperty('--c', bandVar(PVAL[p])); }
      else { el.innerHTML = [t('pill.session'), t('pill.weekly'), t('usage.s3')][k] + '<b>' + Math.round(U[k]) + '%</b>'; el.style.setProperty('--c', bandVar(U[k])); } }); }

  const base = () => [U[0] / 100, U[1] / 100, U[2] / 100];
  const WARM = new THREE.Color(1.0, 0.78, 0.45), HOT = new THREE.Color(1.0, 0.52, 0.44), PALE = new THREE.Color(0.7, 0.95, 0.85), FRIEND = new THREE.Color();
  const api = {
    fills(i) { const id = CHAPTERS[i].id;
      if (id === 'providers') return PROV.map(p => (prov[p] ? PVAL[p] / 100 : 0));
      if (id === 'reset') return [U[2] / 100, U[1] / 100, cd.fill];
      if (id === 'connect') return ai.map(a => (a.st === 4 ? 1 : a.st === 1 ? a.pct / 100 * 0.7 : a.st === 2 ? 0.82 : a.st === 3 ? 0.94 : 0));
      if (id === 'download') return [1, 1, 1];
      return base(); },
    color(i, k, f) { const id = CHAPTERS[i].id; return id === 'connect' || id === 'download' ? INK.mint : X.levelColor(f); },
    // the room's own light while a chapter is played with: the usage chapter warms as the fullest of its three gauges passes half,
    // and goes to coral past 85% — the same two steps the gauges take
    tint(i) { const c = CHAPTERS[i]; if (!c) return null;
      if (c.id === 'pets') return FRIEND.copy(accent).lerp(PALE, 0.5);                    // the friends' chapter is lit in the colour of the one who is picked
      if (c.id !== 'usage') return null; const m = Math.max(U[0], U[1], U[2]); return m >= 85 ? HOT : m >= 50 ? WARM : null; },
    ring(i, k, o) { const id = CHAPTERS[i].id;
      if (id === 'providers') { lift[k] = lift[k] + ((prov[PROV[k]] ? 1 : 0) - lift[k]) * 0.08; if (lift[k] < 0.999) { X.ringPose('park', k, i, tmpPose); o.q.slerp(tmpPose.q, 1 - lift[k]); o.p.lerp(tmpPose.p, 1 - lift[k]); o.s = lerp(tmpPose.s, o.s, lift[k]); } }
      else if (id === 'connect') { const a = ai[k]; if (a.lift > 0.001) { X.ringPose('hoops', k, i, tmpPose); const e = sstep(0, 1, a.lift); o.q.slerp(tmpPose.q, e); o.p.lerp(tmpPose.p, e); o.s = lerp(o.s, tmpPose.s, e); } } },
    types(i) { if (i !== I.reset) return null;
      const big = {stage: true, size: 4.3, back: 3.6, align: 0};   // the seconds left, as tall as the room, behind the plinth
      return [['n', {lines: [cd.phase === 'done' ? '0' : String(cd.n)], inks: ['line'], gain: 0.5, weight: 800, wide: big, tall: big}, cd.phase + cd.n]]; },
    // before the page is measured: the list at the height of its longest release, so what stands above it never has to move
    prepare() { const items = relItems(); if (!items.length) return; let h = 0;
      for (const cur of items) { items.forEach(li => li.classList.toggle('cur', li === cur)); h = Math.max(h, cur.offsetHeight); }
      relList.style.transition = 'none'; relList.style.setProperty('--relH', h + 'px'); },
    layout() { paintRel(relF < 0 ? 0 : relF); relList && relList.offsetHeight; if (relList) relList.style.transition = ''; },
    enter(i) { cur = i; const id = CHAPTERS[i].id; document.documentElement.dataset.ch = id; hush();
      P.rim.copy(accent); P.flip = 0; P.to.set(0, STAGE.H, 0);
      if (id !== 'walk' && P.scaleTo !== 1) { P.scaleTo = 1; const ps = $('petSize'); if (ps) { ps.value = '100'; ps.style.setProperty('--p', '44.4%'); $('petSizeOut').textContent = '100%'; } }
      RT.forEach(r => { r.dim = id === 'faq' ? 0.55 : 1; });
      if (id === 'usage') mood(); else if (id === 'download') pet.play('waving', {loop: true}); else if (id === 'walk') { walk.a = X.poses[i].az * DEG + 0.5; } else pet.play('idle');
      if (id === 'reset') startReset(); else cd.phase = 'idle';
      if (id === 'alerts') { alertOn = true; alertT = 0; alertStep = 0; terms.forEach(T => { T.state = 'work'; T.front = 0; termText(T); }); } else alertOn = false;
      if (id === 'pets') ['dog', 'fox', 'scorpion', 'elephant'].forEach(n => pet.load(n).catch(() => {}));
      const lines = chapterLines(id); if (lines.length && id !== 'alerts' && S.intro >= 1) { clearTimeout(sayT); sayT = setTimeout(() => { if (cur === i) say(lines); }, 900); }
      paintLabs(); },
    leave(i) { const id = CHAPTERS[i].id; if (id === 'walk') { P.to.set(0, STAGE.H, 0); pet.play('jumping', {times: 1}); pet.hop(3); } },
    update(dt) {
      // a spike: the session number runs up, stays a moment, and comes back
      if (spikeT > 0) { spikeT += dt; const k = spikeT < 1.3 ? sstep(0, 1.3, spikeT) : spikeT < 4.6 ? 1 : 1 - sstep(4.6, 6, spikeT); U[0] = lerp(spikeFrom, 96, k); if (spikeT >= 6) { spikeT = 0; U[0] = spikeFrom; } paintUsage(); mood(); paintLabs(); }
      else paintLabs();
      if (cd.phase === 'count') { cd.t += dt; if (cd.t >= 1) { cd.t -= 1; cd.n--; if (cd.n <= 0) fireReset(); else paintReset(); } }
      else if (cd.phase === 'done') { cd.t += dt; if (cd.t > 2.8 && cur === I.reset) startReset(); }
      if (alertOn) { alertT += dt; const step = ALERT_PLAN[alertStep];
        if (step && alertT >= step[0]) { alertStep++; if (step[2] === 'loop') { alertT = 0; alertStep = 0; } else if (terms[step[1]].state !== step[2]) setTerm(terms[step[1]], step[2]); } }
      stepAI(dt);
      if (cur === I.walk && Math.abs(S.c - I.walk) < 0.3) stepWalk(dt);
      if (cur === I.releases || relF < 0) { const f = S.ui < I.releases ? 0 : S.ui > I.releases ? relN - 1 : S.u * (relN - 1); if (Math.round(f) !== relF) paintRel(f); }
      for (const T of terms) if (T.front > 0) { T.front -= dt; if (T.front <= 0) { T.front = 0; if (T.state !== 'work') setTerm(T, 'work'); else termText(T); } }
    },
    press(what) { if (what === 'pet2') { RT.forEach(r => { r.fill = 0; r.flash = 0.6; }); pet.play('jumping', {times: 1}); pet.hop(3.6); if (cur === I.reset) startReset(); return; }
      const w = terms.find(T => T.state === 'wait'); if (cur === I.alerts && w) { bringFront(w); return; } greet(); },
    repaint() { labKey = ''; paintUsage(); paintReset(); paintAI(); terms.forEach(termText); paintRel(relF < 0 ? 0 : relF); paintLabs(); hush(); },
    act(name, data) { if (name === 'cheer') { pet.play('jumping', {times: 1}); pet.hop(3.4); } else if (name === 'wave') pet.play('waving', {times: 2}); else if (name === 'rels') { relF = -1; paintRel(0); } else if (name === 'say') say(data); },
  };
  paintUsage(); paintProv(); paintAI(); terms.forEach(termText);
  return api;
}
