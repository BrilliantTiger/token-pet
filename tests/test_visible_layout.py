"""macOS visible-pet geometry, without creating a GUI or opening an installed pet.

The strip occupies [5/16, 9/16) of an asymmetric canvas. At 384pt the
silhouette spans [120,216), with centre 168, not the canvas centre 192.
Thus a button on the canvas edge, an unscaled offset and a centred-canvas
pill each disagree with the expected geometry. Absolute screen coordinates
also expose a crop offset mistakenly applied twice or only to the artwork.
"""
import ast
from pathlib import Path
import sys
import unittest

if sys.platform == "win32":
    from windows.win_core import import_core
    cp = import_core()
else:
    import claude_pet as cp


class VisibleLayout(unittest.TestCase):
    def layout(self, right, bottom, scale, mode="full", text_w=130, room=None):
        width = int(192 * scale)
        height = int(208 * scale)
        return cp.roam_frame(
            (-900, 670), mode, right, bottom, width + 42, height + 104,
            width, height, 94, scale, text_w, 78,
            (int(60 * scale), 0, int(48 * scale), height), room)

    def test_gap_and_centre_at_multiple_scales_on_both_sides(self):
        for scale in (1, 1.5, 2):
            for right in (False, True):
                for bottom in (False, True):
                    with self.subTest(scale=scale, right=right, bottom=bottom):
                        f = self.layout(right, bottom, scale)
                        sx = f["sprite"][0]
                        bx, _, bw, _ = f["button"]
                        px, _, pw, _ = f["pill"]
                        gap = sx + 60 * scale - (bx + bw) if right else bx - (sx + 108 * scale)
                        self.assertTrue(8 <= gap <= 12, gap)
                        self.assertAlmostEqual(px + pw / 2, sx + 84 * scale, delta=0.5)
                        for x, y, w, h in (f["button"], f["pill"], f["sprite"]):
                            self.assertGreaterEqual(x, 0)
                            self.assertGreaterEqual(y, 0)
                            self.assertLessEqual(x + w, f["size"][0])
                            self.assertLessEqual(y + h, f["size"][1])

    def test_fold_does_not_move_the_button_on_screen(self):
        for right in (False, True):
            for bottom in (False, True):
                positions = set()
                for mode in ("full", "summary", "folded"):
                    f = self.layout(right, bottom, 2, mode, 368)
                    self.assertEqual(f["pill"] is None, mode == "folded")
                    x, y, _, _ = f["button"]
                    positions.add((f["origin"][0] + x, f["origin"][1] + f["size"][1] - y))
                self.assertEqual(len(positions), 1, positions)

    def test_long_pill_clamps_to_nearest_edge_without_cutting_text(self):
        # 234pt logical window, 206pt pill. Ideal x=14. A screen cut at
        # x=55 forces x=55 and one at x=160 forces x=-46 in logical space.
        for right, room, expected in ((False, (55, 600), 55), (True, (-400, 160), -46)):
            f = self.layout(right, False, 1, text_w=180, room=room)
            x, _, w, _ = f["pill"]
            self.assertEqual(w, 206)
            self.assertEqual(x + f["crop"][0], expected)
            self.assertGreaterEqual(x, 0)
            self.assertLessEqual(x + w, f["size"][0])

    def test_button_is_reachable_even_for_a_bottom_aligned_pet(self):
        # Top padding of 180 leaves only 28 points below. Adding a fixed
        # 26pt offset there would cut 20pt off the button in folded mode.
        for bottom in (True, False):
            f = cp.roam_frame((600, 350), "folded", False, bottom, 234, 312,
                              192, 208, 94, 1, visible=(60, 180, 48, 28))
            _, y, _, height = f["button"]
            self.assertGreaterEqual(y, 0)
            self.assertLessEqual(y + height, f["size"][1])

    def test_alpha_bounds_use_the_threshold_and_exclusive_edges(self):
        # Non-zero alone includes both outer columns. Opaque alone gives
        # only (3,2); inspecting just the first occupied row loses x=1.
        alpha = bytes([0, 0, 0, 0, 0,
                       0, 0, 17, 0, 16,
                       1, 128, 0, 255, 0,
                       0, 0, 0, 0, 0])
        self.assertEqual(cp.alpha_bounds(alpha, 5, 4), (1, 1, 4, 3))
        self.assertIsNone(cp.alpha_bounds(bytes(20), 5, 4))
        self.assertIsNone(cp.alpha_bounds(alpha[:-1], 5, 4))

    def test_box_union_uses_each_frames_own_resolution(self):
        a = ((60, 26, 90, 180), 192, 208)
        b = ((140, 16, 216, 370), 384, 416)
        for items in ([a, b], [b, (None, 192, 208), a]):
            box = cp.pet_visible_box(items)
            self.assertEqual(cp.pet_visible_rect(box, 384, 416), (120, 16, 96, 354))
        self.assertEqual(cp.pet_visible_rect(cp.pet_visible_box([(None, 8, 6)]), 90, 75),
                         (0, 0, 90, 75))


    def test_measurement_occurs_at_start_and_switch_only(self):
        # A per-tick or draw-time recomputation would move the control.
        # A startup-only cache would keep the old silhouette on a switch.
        tree = ast.parse(Path(cp.__file__).read_text(encoding="utf-8"))
        parents = {child: node for node in ast.walk(tree)
                   for child in ast.iter_child_nodes(node)}
        owners = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            if node.func.id != "pet_frames_visible_box":
                continue
            self.assertEqual(ast.unparse(node.args[0]), "frames")
            store = parents[node]
            self.assertEqual(ast.unparse(store.targets[0]), "g['vis_box']")
            while not isinstance(store, ast.FunctionDef):
                store = parents[store]
            owners.append(store.name)
        self.assertCountEqual(owners, ["run_gui", "set_pet"])


@unittest.skipUnless(sys.platform == "darwin", "AppKit image adapter is macOS only")
class VisibleImage(unittest.TestCase):
    @staticmethod
    def image(left, right):
        """Retina representation, black artwork. Looking at RGB alone finds nothing."""
        from AppKit import NSBitmapImageRep, NSDeviceRGBColorSpace, NSImage

        bitmap = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
            None, 192, 208, 8, 4, True, False, NSDeviceRGBColorSpace, 768, 32)
        row = bytes(4 * left) + b"\0\0\0\xff" * (right - left) + bytes(4 * (192 - right))
        bitmap.bitmapData()[:] = row * 208
        image = NSImage.alloc().initWithSize_((96, 104))
        image.addRepresentation_(bitmap)
        return image

    @staticmethod
    def adapter():
        """Exercise the two actual nested loader functions without running the app."""
        from AppKit import NSMakeRect, NSZeroRect

        source = Path(cp.__file__)
        tree = ast.parse(source.read_text(encoding="utf-8"))
        gui = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run_gui")
        names = {"_frame_alpha", "pet_frames_visible_box"}
        defs = [n for n in gui.body if isinstance(n, ast.FunctionDef) and n.name in names]
        namespace = dict(vars(cp), NSMakeRect=NSMakeRect, NSZeroRect=NSZeroRect)
        exec(compile(ast.Module(defs, []), str(source), "exec"), namespace)
        return namespace["pet_frames_visible_box"]

    def test_fixed_idle_envelope_and_blank_fallback(self):
        # First-only and last-only each miss an opposite edge. Union over
        # all poses would include the entire 192pt running frame instead.
        measure = self.adapter()
        a, b = self.image(60, 90), self.image(70, 108)
        wide = self.image(0, 192)
        blank = self.image(0, 0)
        for frames in ([a, b], [b, a]):
            box = measure({"idle": frames, "running": [wide]})
            self.assertIsNotNone(box)
            left, top, width, height = cp.pet_visible_rect(box, 192, 208)
            self.assertAlmostEqual(left, 60, delta=2)
            self.assertAlmostEqual(left + width, 108, delta=2)
            self.assertEqual((top, height), (0, 208))
        self.assertIsNone(measure({"idle": [blank]}))
        self.assertEqual(measure({"idle": [blank], "running": [wide]}), (0, 0, 1, 1))
