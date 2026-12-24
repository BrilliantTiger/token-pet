// The page as a ledger: every chapter says where the camera stands, how the three rings behave, which headline stands in the
// room and where each piece of the page (a block of words, a control, a list) is put. A place is given the way the reader will
// see it when the chapter has come to rest — a point of the window — and is turned into a place in the room from that; while the
// camera travels, the piece stays where it stands in the room.
//
// pose   az/el in degrees, fov the lens. cx, cy: where the plinth and its rings sit in the window; sh, sw: how much of the
//        window's height or width they may take. fit: the name of the piece the rings must stay above (narrow windows), top:
//        the fraction of the window left free above them.
// type   key: the page's words for the headline (lines are split at <br>), inks: 'line' (an outline) or 'fill' per line.
//        x: where the foot of the last line is seen (its left end; its middle with align 0), yf: how far down the window, above:
//        the piece it stands just above (whichever is higher). The wall stands on the floor where that line of sight meets it,
//        at most back metres behind the plinth. hpx: letter height as [fraction of the window height, least, most] in pixels,
//        maxW: the widest a line may run as a fraction of the window, yaw: degrees turned (+: its left end comes nearer),
//        xOf: the piece whose left edge and width it takes (narrow windows), mirror: false keeps it out of the floor's reflection,
//        lay: true writes it on the floor instead of standing it up (a chapter the camera looks down on).
// mood   the chapter's light, where it differs from MOOD: tint (the floor's glow and marks), bg (the dark itself), door (how
//        bright the doorway is), sky (the far edge and the standing gauges), pool (the light at the plinth's foot), exp (exposure).
// pieces x, y: the anchor's place in the window; d: metres in front of (-) or behind (+) the plinth; yaw/pitch: degrees turned
//        away from facing the reader; ax, ay: which point of the piece is the anchor (0 0 its top left, 1 1 its bottom right);
//        stack: the piece it sits on top of (y is then taken from that piece), foot: it stands just above the page's footer,
//        k: its size (1: as written).
export const STAGE = {H: 1.05, R: 0.6, cy: 1.95, rings: [1.30, 1.55, 1.80], pet: 1.72, ball: {y: 1.85, r: 1.98}};
export const TRAVEL = 0.8, ARRIVE = 0.16;   // window heights of scrolling: the camera's move between two chapters, and its rest on arrival
// The room beyond the plinth. edge: how far off the week of hours stands. door: the doorway — at: its direction in degrees
// (the download chapter sees it a little to the right of the pet, where the pet points), far: metres off: inside the far edge, in
// the gap the week leaves, and farther than any camera stands. w, h: its opening. It is dark until a chapter's mood lights it.
export const ROOM = {edge: 46, door: {at: 13, far: 38, w: 2.6, h: 7}};
export const MOOD = {tint: [0.7, 0.95, 0.85], bg: 0x050606, door: 0, sky: 1, pool: 1, exp: 1};

const LEFT = 0.055, RIGHT = 0.945;          // the page's margins on a wide window (the ladder of chapters stands beyond the right one)
const copyL = {x: LEFT, y: 0.93, d: -3.4, yaw: 7, ax: 0, ay: 1}, copyTall = {x: 0.5, y: 0.972, d: -3.2, ax: 0.5, ay: 1};
const copyR = x => ({x, y: 0.93, d: -3.2, yaw: -7, ax: 0, ay: 1});
const headTall = (yf, h, xOf) => ({x: 0.06, yf, back: 5, hpx: h, maxW: 0.88, xOf});
export const CHAPTERS = [
  {id: 'top', hold: 0.22, rings: 'gyro',
    pose: {wide: {az: 0, el: 5, fov: 30, cx: 0.765, cy: 0.5, sh: 0.72, sw: 0.44}, tall: {az: 0, el: 7, fov: 36, cx: 0.5, fit: 'hero-copy', top: 0.25, sw: 0.94}},
    type: {key: ['hero.l1', 'hero.l2'], inks: ['line', 'fill'],
      wide: {x: LEFT, yf: 0.64, above: 'hero-copy', hpx: [0.19, 84, 230], maxW: 0.57, yaw: 7}, tall: headTall(0.232, [0.068, 38, 72], 'hero-copy')},
    pieces: {'hero-copy': {wide: copyL, tall: copyTall},
      'hero-pill': {wide: {x: 0.765, y: 0.915, d: -1.6, yaw: -5, pitch: -8, ax: 0.5, ay: 1}, tall: null}}},
  {id: 'providers', hold: 0.3, rings: 'hoops',
    pose: {wide: {az: 62, el: 10, fov: 30, cx: 0.26, cy: 0.52, sh: 0.74, sw: 0.44}, tall: {az: 62, el: 12, fov: 36, cx: 0.5, fit: 'prov-copy', top: 0.27, sw: 0.94}},
    type: {key: ['prov.h'], inks: ['fill', 'line', 'fill'],
      wide: {x: 0.5, yf: 0.6, above: 'prov-copy', hpx: [0.135, 64, 160], maxW: 0.44, yaw: -7}, tall: headTall(0.252, [0.05, 30, 54], 'prov-copy')},
    pieces: {'prov-copy': {wide: copyR(0.5), tall: copyTall}}},
  {id: 'usage', hold: 0.5, rings: 'dial',   // looked down on: the three rings are read as the gauges they are, and the headline is written on the floor
    pose: {wide: {az: 126, el: 40, fov: 28, cx: 0.72, cy: 0.52, sh: 0.8, sw: 0.5}, tall: {az: 126, el: 34, fov: 36, cx: 0.5, fit: 'usage-copy', top: 0.25, sw: 0.96}},
    type: {key: ['usage.h'], inks: ['line', 'fill'],
      wide: {x: LEFT, yf: 0.6, above: 'usage-copy', hpx: [0.2, 90, 250], maxW: 0.45, yaw: -4, lay: true}, tall: headTall(0.232, [0.062, 36, 66], 'usage-copy')},
    pieces: {'usage-copy': {wide: copyL, tall: copyTall}}},
  {id: 'reset', hold: 0.5, rings: 'clock', mood: {tint: [1.0, 0.7, 0.46], bg: 0x080504, sky: 0.55, pool: 1.3},   // from low down and close, through a long lens: the clock stands over the reader
    pose: {wide: {az: 190, el: 2.5, fov: 24, cx: 0.28, cy: 0.49, sh: 0.86, sw: 0.5}, tall: {az: 190, el: 3, fov: 32, cx: 0.5, fit: 'reset-copy', top: 0.25, sw: 0.96}},
    type: {key: ['reset.h'], inks: ['line', 'fill'],
      wide: {x: 0.53, yf: 0.6, above: 'reset-copy', hpx: [0.19, 84, 230], maxW: 0.41, yaw: -7}, tall: headTall(0.232, [0.062, 36, 66], 'reset-copy')},
    pieces: {'reset-copy': {wide: copyR(0.53), tall: copyTall}}},
  {id: 'alerts', hold: 0.6, rings: 'gyro', mood: {tint: [0.95, 0.9, 0.66]},   // stepped back with a wide lens: the sessions hang in the room around the pet
    pose: {wide: {az: 252, el: 12, fov: 38, cx: 0.71, cy: 0.53, sh: 0.56, sw: 0.38}, tall: {az: 252, el: 12, fov: 42, cx: 0.5, fit: 'alerts-copy', top: 0.25, sw: 0.66}},
    type: {key: ['alerts.h'], inks: ['line', 'fill'],
      wide: {x: LEFT, yf: 0.6, above: 'alerts-copy', hpx: [0.17, 76, 210], maxW: 0.43, yaw: 7}, tall: headTall(0.232, [0.06, 34, 64], 'alerts-copy')},
    pieces: {'alerts-copy': {wide: copyL, tall: copyTall},
      'term-0': {wide: {x: 0.575, y: 0.21, d: -0.5, yaw: 16, ax: 0.5, ay: 0.5}, tall: {x: 0.2, y: 0.33, d: -0.4, yaw: 14, ax: 0.5, ay: 0.5, k: 0.62}},
      'term-1': {wide: {x: 0.9, y: 0.33, d: 0.9, yaw: -14, ax: 0.5, ay: 0.5}, tall: {x: 0.78, y: 0.3, d: 0.8, yaw: -14, ax: 0.5, ay: 0.5, k: 0.62}},
      'term-2': {wide: {x: 0.865, y: 0.83, d: -1.7, yaw: -16, ax: 0.5, ay: 0.5}, tall: null}}},
  {id: 'connect', hold: 0.6, rings: 'park',
    pose: {wide: {az: 318, el: 19, fov: 30, cx: 0.5, cy: 0.6, sh: 0.58, sw: 0.4}, tall: {az: 318, el: 14, fov: 36, cx: 0.5, fit: 'conn-panel', top: 0.24, sw: 0.86}},
    type: {key: ['conn.h'], inks: ['line', 'fill'],
      wide: {x: 0.5, align: 0, yf: 0.31, back: 34, hpx: [0.1, 56, 130], maxW: 0.84, mirror: false}, tall: headTall(0.222, [0.052, 30, 56], 'conn-panel')},
    pieces: {'conn-copy': {wide: {x: LEFT, y: 0.93, d: -3.4, yaw: 9, ax: 0, ay: 1}, tall: null},
      'conn-panel': {wide: {x: RIGHT, y: 0.93, d: -3.2, yaw: -9, ax: 1, ay: 1}, tall: copyTall}}},
  {id: 'pets', hold: 0.6, rings: 'arch',
    pose: {wide: {az: 380, el: 7, fov: 30, cx: 0.735, cy: 0.5, sh: 0.72, sw: 0.44}, tall: {az: 380, el: 8, fov: 36, cx: 0.5, fit: 'pets-copy', top: 0.25, sw: 0.92}},
    type: {key: ['pets.h'], inks: ['line', 'fill'],
      wide: {x: LEFT, yf: 0.6, above: 'pets-copy', hpx: [0.17, 76, 210], maxW: 0.47, yaw: 7}, tall: headTall(0.232, [0.058, 34, 62], 'pets-copy')},
    pieces: {'pets-copy': {wide: copyL, tall: copyTall}}},
  {id: 'walk', hold: 0.6, rings: 'gyro',
    pose: {wide: {az: 444, el: 24, fov: 34, cx: 0.26, cy: 0.5, sh: 0.5, sw: 0.34}, tall: {az: 444, el: 22, fov: 38, cx: 0.5, fit: 'walk-copy', top: 0.25, sw: 0.66}},
    type: {key: ['walk.h'], inks: ['line', 'fill'],
      wide: {x: 0.5, yf: 0.6, above: 'walk-copy', hpx: [0.15, 64, 190], maxW: 0.44, yaw: -7}, tall: headTall(0.232, [0.054, 32, 58], 'walk-copy')},
    pieces: {'walk-copy': {wide: copyR(0.5), tall: copyTall}}},
  {id: 'releases', hold: 1.9, rings: 'coil',
    pose: {wide: {az: 506, el: 10, fov: 30, cx: 0.5, cy: 0.585, sh: 0.6, sw: 0.38}, tall: {az: 506, el: 10, fov: 36, cx: 0.5, fit: 'rel-list', top: 0.235, sw: 0.66}},
    type: {key: ['rel.h'], inks: ['line', 'fill'],
      wide: {x: 0.5, align: 0, yf: 0.31, back: 34, hpx: [0.1, 56, 130], maxW: 0.84, mirror: false}, tall: headTall(0.218, [0.05, 30, 54], 'rel-list')},
    pieces: {'rel-copy': {wide: {x: LEFT, y: 0.93, d: -3.4, yaw: 9, ax: 0, ay: 1}, tall: null},
      'rel-list': {wide: {x: RIGHT, y: 0.41, d: -3.0, yaw: -10, ax: 1, ay: 0}, tall: copyTall}}},
  {id: 'download', hold: 0.6, rings: 'portal', mood: {door: 2.3, pool: 1.4, bg: 0x060908, exp: 1.06},   // the doorway is lit: the way out with a new friend
    pose: {wide: {az: 568, el: 5, fov: 30, cx: 0.5, cy: 0.59, sh: 0.6, sw: 0.36}, tall: {az: 575, el: 6, fov: 36, cx: 0.5, fit: 'dl-mac', top: 0.235, sw: 0.7}},   // a narrow window stands a little round, so the doorway is wholly to its side
    type: {key: ['dl.h'], inks: ['line', 'fill'],
      wide: {x: 0.5, align: 0, yf: 0.285, back: 40, hpx: [0.1, 56, 130], maxW: 0.84, mirror: false}, tall: headTall(0.218, [0.052, 30, 56], 'dl-win')},
    pieces: {'dl-win': {wide: {x: RIGHT, y: 0.93, d: -3.0, yaw: -12, ax: 1, ay: 1}, tall: copyTall},
      'dl-mac': {wide: {x: LEFT, y: 0.93, d: -3.0, yaw: 12, ax: 0, ay: 1}, tall: {x: 0.5, y: 0, d: -3.2, ax: 0.5, ay: 1, stack: 'dl-win', gap: 16}}}},
  {id: 'faq', hold: 0.6, rings: 'gyro', mood: {sky: 0.6, pool: 0.7},
    pose: {wide: {az: 632, el: 12, fov: 30, cx: 0.75, cy: 0.5, sh: 0.6, sw: 0.38}, tall: {az: 632, el: 12, fov: 36, cx: 0.5, fit: 'faq-list', top: 0.19, sw: 0.5}},
    type: {key: ['faq.h'], inks: ['fill'],
      wide: {x: LEFT, yf: 0.5, above: 'faq-list', hpx: [0.105, 56, 130], maxW: 0.5, yaw: 7}, tall: headTall(0.175, [0.044, 28, 48], 'faq-list')},
    pieces: {'faq-list': {wide: copyL, tall: copyTall}}},
  {id: 'sponsor', hold: 0.3, rings: 'flat',
    pose: {wide: {az: 700, el: 30, fov: 30, cx: 0.735, cy: 0.47, sh: 0.56, sw: 0.38}, tall: {az: 700, el: 30, fov: 36, cx: 0.5, fit: 'sp-copy', top: 0.25, sw: 0.7}},
    type: {key: ['sp.h'], inks: ['line', 'fill'],
      wide: {x: LEFT, yf: 0.56, above: 'sp-copy', hpx: [0.16, 72, 200], maxW: 0.52, yaw: 7}, tall: headTall(0.232, [0.054, 32, 58], 'sp-copy')},
    pieces: {'sp-copy': {wide: {x: LEFT, y: 0.865, d: -3.4, yaw: 7, ax: 0, ay: 1, foot: true}, tall: {x: 0.5, y: 0.9, d: -3.2, ax: 0.5, ay: 1, foot: true}}}},
];
