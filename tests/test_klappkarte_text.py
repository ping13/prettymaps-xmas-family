"""The text panel addresses the recipient."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import klappkarte as kk


def config(text="{anrede},\n\nHallo", **more):
    return {"jahr": 2027, "texte": {"ueberschrift": "Frohes {folgejahr}", "text": text, "unterschrift": "Wir", **more}}


class SalutationTest(unittest.TestCase):
    def test_own_salutation_wins(self):
        self.assertEqual(kk.salutation(config(), {"vorname": "Heidi", "anrede": "Liebe Heidi"}), "Liebe Heidi")

    def test_general_salutation(self):
        for missing in ({}, {"anrede": ""}, {"anrede": None}):
            self.assertEqual(kk.salutation(config(), {"vorname": "Heidi", **missing}), "Hallo Heidi")
        cfg = config(anrede="Liebe Freunde")
        self.assertEqual(kk.salutation(cfg, {"vorname": "Heidi"}), "Liebe Freunde")

    def test_panel_differs_only_if_the_text_is_personal(self):
        p = kk.Panel(*kk.SIZES["7x5"], 4)
        a, b = {"vorname": "Heidi"}, {"vorname": "Wilhelm"}
        draw = lambda text, who: kk.panel_text(config(text), p, who).tobytes()
        self.assertNotEqual(draw("{anrede},", a), draw("{anrede},", b))
        self.assertEqual(draw("Liebe alle,", a), draw("Liebe alle,", b))


if __name__ == "__main__":
    unittest.main()
