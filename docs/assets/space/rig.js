// One camera, two renderers. The WebGL canvas draws the objects; the page's own elements (headlines, buttons, lists) stand in
// the same space through CSS 3D transforms that follow the same camera. A layer under the canvas holds what the objects may
// pass in front of, a layer over it holds what stays in front. World units are metres; an element is laid out in CSS pixels
// at PX pixels to the metre.
import * as THREE from 'three';

export const PX = 100;
const f = v => (Math.abs(v) < 1e-10 ? 0 : v);

export function cameraCss(camera, fovPx) {
  const e = camera.matrixWorldInverse.elements;
  return 'translateZ(' + fovPx + 'px) matrix3d(' + f(e[0]) + ',' + f(-e[1]) + ',' + f(e[2]) + ',' + f(e[3]) + ',' + f(e[4]) + ',' + f(-e[5]) + ',' + f(e[6]) + ',' + f(e[7]) + ',' +
    f(e[8]) + ',' + f(-e[9]) + ',' + f(e[10]) + ',' + f(e[11]) + ',' + f(e[12] * PX) + ',' + f(-e[13] * PX) + ',' + f(e[14] * PX) + ',' + f(e[15]) + ')';
}
const _m = new THREE.Matrix4(), _q = new THREE.Quaternion(), _e = new THREE.Euler(), _p = new THREE.Vector3(), _s = new THREE.Vector3();
// pos in metres, rot in degrees (x, y, z applied in YXZ order: turn, then tilt, then roll), scale a factor on the element's own size
export function objectCss(pos, rot, scale) {
  _e.set(THREE.MathUtils.degToRad(rot[0] || 0), THREE.MathUtils.degToRad(rot[1] || 0), THREE.MathUtils.degToRad(rot[2] || 0), 'YXZ');
  _q.setFromEuler(_e); _p.set(pos[0] * PX, pos[1] * PX, pos[2] * PX); _s.setScalar(scale == null ? 1 : scale);
  const e = _m.compose(_p, _q, _s).elements;
  return 'translate(-50%,-50%) matrix3d(' + f(e[0]) + ',' + f(e[1]) + ',' + f(e[2]) + ',' + f(e[3]) + ',' + f(-e[4]) + ',' + f(-e[5]) + ',' + f(-e[6]) + ',' + f(-e[7]) + ',' +
    f(e[8]) + ',' + f(e[9]) + ',' + f(e[10]) + ',' + f(e[11]) + ',' + f(e[12]) + ',' + f(e[13]) + ',' + f(e[14]) + ',' + f(e[15]) + ')';
}

// a whole matrix (metres) with the element's anchor point (ax, ay as fractions of its box) pinned to the matrix's place;
// the element's transform-origin must be the same point
export function matrixCss(m, ax, ay) {
  const e = m.elements;
  return 'translate(' + (-ax * 100) + '%,' + (-ay * 100) + '%) matrix3d(' + f(e[0]) + ',' + f(e[1]) + ',' + f(e[2]) + ',' + f(e[3]) + ',' + f(-e[4]) + ',' + f(-e[5]) + ',' + f(-e[6]) + ',' + f(-e[7]) + ',' +
    f(e[8]) + ',' + f(e[9]) + ',' + f(e[10]) + ',' + f(e[11]) + ',' + f(e[12] * PX) + ',' + f(e[13] * PX) + ',' + f(e[14] * PX) + ',' + f(e[15]) + ')';
}

// layers: elements with a single child (the camera element) that holds the placed pieces
export function makeCss3d(layers) {
  const cams = layers.map(l => l.firstElementChild);
  let last = '';
  return {
    sync(camera, w, h) {
      const fovPx = camera.projectionMatrix.elements[5] * h / 2;
      const t = cameraCss(camera, fovPx) + ' translate(' + w / 2 + 'px,' + h / 2 + 'px)';
      if (t === last) return; last = t;
      for (let i = 0; i < layers.length; i++) { layers[i].style.perspective = fovPx + 'px'; cams[i].style.transform = t; }
    },
  };
}

// a camera pose around a point: az and el in degrees, r in metres
export function poseToCamera(camera, pose, out) {
  const az = THREE.MathUtils.degToRad(pose.az), el = THREE.MathUtils.degToRad(pose.el), c = Math.cos(el);
  camera.position.set(pose.at[0] + pose.r * Math.sin(az) * c, pose.at[1] + pose.r * Math.sin(el), pose.at[2] + pose.r * Math.cos(az) * c);
  (out || _p).set(pose.at[0], pose.at[1], pose.at[2]); camera.lookAt(out || _p);
  if (camera.fov !== pose.fov) { camera.fov = pose.fov; camera.updateProjectionMatrix(); }
  camera.updateMatrixWorld(true);
}
export const mixPose = (a, b, t, o) => { o.az = a.az + (b.az - a.az) * t; o.el = a.el + (b.el - a.el) * t; o.r = a.r + (b.r - a.r) * t; o.fov = a.fov + (b.fov - a.fov) * t;
  for (let i = 0; i < 3; i++) o.at[i] = a.at[i] + (b.at[i] - a.at[i]) * t; return o; };
