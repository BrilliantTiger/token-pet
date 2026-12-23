// The three gauges (session, weekly, model) as rings of light around the pet. They are real tubes in the scene's depth, so
// they pass in front of the pet and behind it; that is most of what makes a flat pet read as standing in the space.
import * as THREE from 'three';
import {TAU, DEG, clamp, damp, band, INK} from './kit.js';

export const RING_R = [0.8, 1.0, 1.2];
const TUBE = 0.03;
const VERT = 'varying vec2 vUv; varying vec3 vN, vV; void main(){ vUv = uv; vec4 mv = modelViewMatrix * vec4(position, 1.0); vN = normalMatrix * normal; vV = -mv.xyz; gl_Position = projectionMatrix * mv; }';
const FRAG = `
  uniform float uFill, uGlow; uniform vec3 uColor; varying vec2 vUv; varying vec3 vN, vV;
  void main(){
    if (vUv.x > uFill) discard;
    float f = pow(max(1.0 - abs(dot(normalize(vN), normalize(vV))), 0.0), 2.5);
    float head = smoothstep(uFill - 0.05, uFill, vUv.x);
    vec3 c = uColor * uGlow * (0.8 + 0.9 * head) + uColor * f * 0.4 + vec3(f) * 0.22;
    gl_FragColor = vec4(c, 1.0);
  }`;
// how the rings are arranged, per mode: tilt (degrees) about a level axis at an azimuth, height, size
const MODES = {
  armillary: [{tilt: 16, az: 25, y: 0.56, s: 1}, {tilt: -27, az: 100, y: 0.56, s: 1}, {tilt: 38, az: 165, y: 0.56, s: 1}],
  dial:      [{tilt: 0, az: 0, y: 0.075, s: 1.12}, {tilt: 0, az: 0, y: 0.075, s: 1.12}, {tilt: 0, az: 0, y: 0.075, s: 1.12}],
  orbit:     [{tilt: 8, az: 40, y: 0.34, s: 1.04}, {tilt: -8, az: 130, y: 0.6, s: 0.92}, {tilt: 6, az: 220, y: 0.86, s: 0.8}],
  halo:      [{face: true, y: 0.62, s: 1.2}, {tilt: 0, az: 0, y: 0.05, s: 0.02}, {tilt: 0, az: 0, y: 0.05, s: 0.02}],
  off:       [{tilt: 0, az: 0, y: 0.3, s: 0.02}, {tilt: 0, az: 0, y: 0.3, s: 0.02}, {tilt: 0, az: 0, y: 0.3, s: 0.02}],
};
// a tube that is lit up to uFill of the way round: the gauges here, the install rings on the medallions
export const arcMaterial = color => new THREE.ShaderMaterial({uniforms: {uFill: {value: 0}, uGlow: {value: 1.2}, uColor: {value: new THREE.Color(color)}}, vertexShader: VERT, fragmentShader: FRAG});
const LEVEL = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), -Math.PI / 2);   // a torus lies in XY; this lays it flat
const _q = new THREE.Quaternion(), _ax = new THREE.Vector3(), _c = new THREE.Color(), _c2 = new THREE.Color();

export class Rings {
  constructor(){
    this.group = new THREE.Group(); this.group.name = 'rings';
    this.mode = 'armillary'; this.yaw = 0; this.spin = 0; this.vals = [0.42, 0.17, 0.12]; this.wake = 1; this.live = true;   // live: the world's to set. Until it is, the gauges wait at nought, and then they fill one after the other
    this.items = RING_R.map((r, i) => {
      const holder = new THREE.Group();
      const track = new THREE.Mesh(new THREE.TorusGeometry(r, TUBE * 0.55, 10, 128),
        new THREE.MeshStandardMaterial({color: INK.day.track, roughness: 0.35, metalness: 0.1, transparent: true, opacity: 0.55}));
      track.renderOrder = 2;
      const u = {uFill: {value: 0}, uGlow: {value: 1.2}, uColor: {value: new THREE.Color(INK.day.ok)}};
      const fill = new THREE.Mesh(new THREE.TorusGeometry(r, TUBE, 14, 200), new THREE.ShaderMaterial({uniforms: u, vertexShader: VERT, fragmentShader: FRAG}));
      const capMat = new THREE.MeshBasicMaterial({color: 0xffffff});
      const capA = new THREE.Mesh(new THREE.SphereGeometry(TUBE, 12, 10), capMat), capB = new THREE.Mesh(new THREE.SphereGeometry(TUBE * 1.5, 14, 12), capMat);
      capA.position.set(r, 0, 0);
      fill.castShadow = true; track.castShadow = true;
      holder.add(track, fill, capA, capB); this.group.add(holder);
      return {r, holder, track, fill, capA, capB, capMat, u, v: 0, show: 0, color: new THREE.Color(INK.day.ok)};
    });
  }
  set(vals){ this.vals = vals.slice(0, 3); }
  setMode(m){ if (MODES[m]) this.mode = m; }
  nudge(v){ this.spin += v; }
  // where ring i's gauge ends, in world space: the page hangs a label there
  end(i, out){ const it = this.items[i], a = it.v * TAU; return it.holder.localToWorld(out.set(Math.cos(a) * it.r, Math.sin(a) * it.r, 0)); }
  shown(i){ return this.items[i].show > 0.5 && this.vals[i] != null; }
  update(dt, t, night, camYaw, snap){
    this.spin = damp(this.spin, 0, 1.6, dt); this.yaw += (this.mode === 'armillary' ? 0.1 : 0) * dt + this.spin * dt;
    const layout = MODES[this.mode], k = snap ? 1 : 1 - Math.exp(-5 * dt);
    this.items.forEach((it, i) => {
      const L = layout[i], val = this.vals[i], on = val != null;
      if (L.face) _q.setFromAxisAngle(_ax.set(0, 1, 0), camYaw);
      else {
        const wob = this.mode === 'armillary' ? Math.sin(t * 0.5 + i * 2.1) * 3 : 0;
        _q.setFromAxisAngle(_ax.set(Math.cos(L.az * DEG + this.yaw), 0, Math.sin(L.az * DEG + this.yaw)), (L.tilt + wob) * DEG).multiply(LEVEL);
      }
      it.holder.quaternion.slerp(_q, k);
      it.holder.position.y += (L.y + (this.mode === 'dial' ? i * 0.004 : 0) - it.holder.position.y) * k;
      const s = on ? L.s : 0.02; it.show += ((on ? 1 : 0) - it.show) * k;
      it.holder.scale.setScalar(Math.max(0.001, it.holder.scale.x + (s - it.holder.scale.x) * k));
      it.holder.visible = it.holder.scale.x > 0.03;
      const go = on && this.live; if (go && !it.was) it.hold = snap ? 0 : 0.12 + i * 0.16; it.was = go; if (it.hold > 0) it.hold -= dt;
      const target = go && !(it.hold > 0) ? clamp(val, 0.004, 0.999) : 0; it.v = snap ? target : damp(it.v, target, 6, dt);
      const b = band(on ? val : 0), P = INK;
      _c.setHex(P.day[b]).lerp(_c2.setHex(P.night[b]), night); it.color.lerp(_c, snap ? 1 : 1 - Math.exp(-8 * dt));
      it.u.uFill.value = it.v; it.u.uColor.value.copy(it.color); it.u.uGlow.value = 1.15 + night * 1.9;
      it.capMat.color.copy(it.color).multiplyScalar(1.5 + night * 2.2);
      const a = it.v * TAU; it.capB.position.set(Math.cos(a) * it.r, Math.sin(a) * it.r, 0);
      it.track.material.color.setHex(P.day.track).lerp(_c2.setHex(P.night.track), night); it.track.material.opacity = 0.5 - night * 0.1;
    });
  }
  dispose(){ for (const it of this.items){ for (const m of [it.track, it.fill, it.capA, it.capB]){ m.geometry.dispose(); } it.track.material.dispose(); it.fill.material.dispose(); it.capMat.dispose(); } }
}
