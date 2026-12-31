"""The 3D view must show each panel where the print file puts it."""
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import karte_3d as k3
import klappkarte as kk

COLOURS = [(200, 0, 0), (0, 160, 0), (0, 0, 200), (200, 160, 0)]  # front, collage, text, back


def panel(p, colour):
    """Plain colour with a white upper half, so that the orientation is visible."""
    im = Image.new("RGB", p.size, colour)
    im.paste((255, 255, 255), (0, 0, im.width, im.height // 2))
    return im


class FacesTest(unittest.TestCase):
    def check(self, size):
        p = kk.Panel(*kk.SIZES[size], 4)
        front, collage, text, back = (panel(p, c) for c in COLOURS)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "prodigi.jpg").write_bytes(b"left over from another size")
            kk.save_card([front, collage, text], back, p, folder)
            self.assertEqual((folder / "prodigi.jpg").exists(), size == "7x5")
            faces = k3.faces(folder)
            self.assertTrue(k3.write_page(folder))
            self.assertFalse(k3.write_page(folder))
            self.assertNotIn("{{", (folder / k3.PAGE).read_text(encoding="utf-8"))
        # on the flat sheet only the back is upside down
        for name, colour, white_at in [("aussen_unten", COLOURS[0], .25), ("innen_oben", COLOURS[1], .25),
                                       ("innen_unten", COLOURS[2], .25), ("aussen_oben", COLOURS[3], .75)]:
            im = faces[name]
            self.assertAlmostEqual(im.height / im.width, p.h / p.w, delta=.003)
            for at, want in [(white_at, (255, 255, 255)), (1 - white_at, colour)]:
                got = im.getpixel((im.width // 2, round(im.height * at)))
                self.assertTrue(all(abs(g - w) < 8 for g, w in zip(got, want)), (name, at, got, want))

    def test_prodigi_file(self):
        self.check("7x5")

    def test_flat_sheets(self):
        self.check("a6")


if __name__ == "__main__":
    unittest.main()
