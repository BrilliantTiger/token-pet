"""The 3D site's canvas-drawn textures can be drawn again and stay the same picture.

docs/assets/world/kit.js draws floor dials, numerals, terminal windows and labels on 2D canvases and, when a typeface arrives
after the first drawing, draws the ones that hold words again.  Some drawings move the origin (translate) or thin their ink
(globalAlpha) and do not undo it.  If a redraw started from what the last drawing left behind, the second picture would be
shifted and partly erased — that shipped once on a branch and only a person looking at the page caught it.

The real drawing code is run under node against a 2D context that records where each mark lands.
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "docs" / "assets" / "world" / "kit.js"

HARNESS = r"""
const fs = require("fs");
const code = fs.readFileSync(process.argv[2], "utf8").replace(/^export /gm, "");
function canvas(){
  let st = {x: 0, y: 0, alpha: 1, font: "10px sans-serif"}; const stack = [], marks = [];
  const g = {
    save(){ stack.push(Object.assign({}, st)); }, restore(){ if (stack.length) st = stack.pop(); },
    translate(x, y){ st.x += x; st.y += y; }, setTransform(a, b, c, d, e, f){ st.x = e; st.y = f; },
    beginPath(){}, stroke(){}, fill(){}, arc(){}, moveTo(){}, lineTo(){},
    clearRect(x, y, w, h){ marks.push(["clear", st.x + x, st.y + y, w, h]); },
    fillRect(x, y, w, h){ marks.push(["rect", st.x + x, st.y + y, w, h, st.alpha]); },
    fillText(s, x, y){ marks.push(["text", s, st.x + x, st.y + y, st.alpha, st.font]); },
    strokeText(s, x, y){ marks.push(["text", s, st.x + x, st.y + y, st.alpha, st.font]); },
    get globalAlpha(){ return st.alpha; }, set globalAlpha(v){ st.alpha = v; },
    get font(){ return st.font; }, set font(v){ st.font = v; },
  };
  return {width: 0, height: 0, getContext(){ return g; }, marks};
}
const document = {createElement(){ return canvas(); }};
const THREE = {SRGBColorSpace: "srgb", NoColorSpace: "", LinearMipmapLinearFilter: 1, LinearFilter: 2,
  CanvasTexture: class { constructor(c){ this.image = c; this.userData = {}; this.gone = []; } addEventListener(ev, fn){ this.gone.push(fn); } }};
const {drawn, repaint} = new Function("document", "THREE", code + "\nreturn {drawn, repaint};")(document, THREE);
const picture = t => { const m = t.image.marks, at = m.map(x => x[0]).lastIndexOf("clear"); return m.slice(at); };
const out = {};
// a dial as the page draws one: the origin goes to the middle, the last ring is drawn at half strength, nothing is undone
const dial = drawn(1024, 1024, (g, w) => { g.translate(w / 2, w / 2); g.font = "600 30px mono"; g.fillRect(-10, -10, 20, 20); g.fillText("85", 0, -366); g.globalAlpha = 0.5; g.fillRect(-250, 0, 500, 2); });
const plain = drawn(64, 64, (g, w) => { g.translate(w / 2, w / 2); g.fillRect(-4, -4, 8, 8); });
out.first = picture(dial); out.plainFirst = picture(plain).length;
out.repainted = repaint(); out.second = picture(dial);
repaint(); out.third = picture(dial);
out.plainDrawings = plain.image.marks.filter(m => m[0] === "clear").length;
out.dialDrawings = dial.image.marks.filter(m => m[0] === "clear").length;
// a drawing that is replaced is the one drawn again
dial.userData.redraw((g, w) => { g.fillText("v9.9.9", 10, 20); }); repaint(); out.replaced = picture(dial);
// a texture that is thrown away is not drawn again
const before = dial.image.marks.length; for (const fn of dial.gone) fn(); out.afterGone = repaint(); out.goneUntouched = dial.image.marks.length === before;
process.stdout.write(JSON.stringify(out));
"""


class DrawnTexturesStayTheSame(unittest.TestCase):
    def _run(self):
        node = shutil.which("node")
        if not node:
            sys.stderr.write("\nSKIP test_site_world_textures: node is not installed — the page's texture drawing "
                             "was NOT run; this is not coverage.\n")
            self.skipTest("node is not installed; the drawing code was not run")
        m = re.search(r"// ── drawn textures ──\n(.*?)// ── drawn textures: end ──", KIT.read_text(encoding="utf-8"), re.S)
        self.assertTrue(m, "kit.js keeps its texture drawing between its two comments")
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            (tmp / "code.js").write_text(m.group(1), encoding="utf-8")
            (tmp / "harness.js").write_text(HARNESS, encoding="utf-8")
            done = subprocess.run([node, str(tmp / "harness.js"), str(tmp / "code.js")], capture_output=True, text=True,
                                  timeout=30, cwd=d)
        self.assertEqual(done.returncode, 0, "kit.js texture drawing failed under node:\n" + done.stderr[-800:])
        return json.loads(done.stdout)

    def test_a_redraw_is_the_same_picture(self):
        got = self._run()
        first = got["first"]
        self.assertEqual(first[0], ["clear", 0, 0, 1024, 1024], "a drawing clears the whole canvas from its own corner")
        self.assertIn(["text", "85", 512, 146, 1, "600 30px mono"], first)
        self.assertIn(["rect", 262, 512, 500, 2, 0.5], first)
        self.assertEqual(got["second"], first, "drawn again after a typeface arrived, the dial moved or lost marks")
        self.assertEqual(got["third"], first, "drawn a third time, the dial moved or lost marks")

    def test_only_drawings_with_words_are_drawn_again(self):
        got = self._run()
        self.assertEqual(got["repainted"], 1, "one of the two drawings holds words")
        self.assertEqual(got["dialDrawings"], 3)
        self.assertEqual(got["plainDrawings"], 1, "a drawing without words has nothing a typeface could change")
        self.assertEqual(got["plainFirst"], 2)

    def test_the_last_drawing_is_the_one_kept(self):
        got = self._run()
        self.assertEqual(got["replaced"], [["clear", 0, 0, 1024, 1024], ["text", "v9.9.9", 10, 20, 1, "10px sans-serif"]],
                         "a replaced drawing starts clean: no origin, ink or typeface left over from the one before")
        self.assertEqual(got["afterGone"], 0, "a disposed texture is forgotten")
        self.assertTrue(got["goneUntouched"])


if __name__ == "__main__":
    unittest.main()
