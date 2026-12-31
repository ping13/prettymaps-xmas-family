"""Both homes must be visible on the map, whatever the distance (no network needed)."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import klappkarte as kk
import verbindungskarte as vk

BERN = (46.9468, 7.4442)
SAFE = (300, 250, 1896, 1000)


class ViewTest(unittest.TestCase):
    def test_both_homes_and_the_way_fit(self):
        places = {"next door": (46.9469, 7.4445), "same house": BERN, "Köniz": (46.9244, 7.4146),
                  "Thun": (46.758, 7.628), "Hamburg": (53.55, 9.99), "Austin": (30.267, -97.743),
                  "Sydney": (-33.87, 151.2), "Auckland": (-36.85, 174.76)}
        for name, there in places.items():
            for a, b in ((BERN, there), (there, BERN)):
                with self.subTest(name):
                    view = vk.fit_view(a, b, 2196, 1233, SAFE)
                    x, y = view.pixel(*vk.great_circle(a, b).T)
                    self.assertTrue(np.all((x >= SAFE[0] - 1) & (x <= SAFE[2] + 1)))
                    self.assertTrue(np.all((y >= 100) & (y <= SAFE[3] + 200)), (y.min(), y.max()))

    def test_scale_follows_distance(self):
        near = vk.fit_view(BERN, (46.9244, 7.4146), 2196, 1233, SAFE)
        far = vk.fit_view(BERN, (53.55, 9.99), 2196, 1233, SAFE)
        self.assertTrue(near.streets)
        self.assertFalse(far.streets)
        self.assertGreater(far.scale, 50 * near.scale)

    def test_equal_earth_keeps_areas_and_crosses_the_date_line(self):
        fiji, samoa = (-18.14, 178.44), (-13.83, -171.76)
        view = vk.fit_view(fiji, samoa, 2196, 1233, SAFE)
        self.assertIn("eqearth", view.crs)
        self.assertLess(view.width, 3_000_000)
        self.assertAlmostEqual(abs(view.lon_0), 176.66, places=1)

    def test_distance(self):
        self.assertEqual(vk.format_km(vk.distance_km(BERN, BERN)), "unter 1")
        self.assertAlmostEqual(vk.distance_km(BERN, (53.55, 9.99)), 757, delta=3)


class HomeTest(unittest.TestCase):
    sender = {"strasse": "Musterstrasse 1", "plz": "3000", "ort": "Bern"}

    def test_home_is_the_parcel_address_unless_set(self):
        self.assertEqual(kk.home_address({"absender": self.sender})["adresse"], "Musterstrasse 1, 3000 Bern, Schweiz")
        home = kk.home_address({"absender": self.sender, "karte": {"zuhause": "Bahnhofplatz, 3920 Zermatt, Schweiz"}})
        self.assertEqual((home["strasse"], home["ort"]), ("Bahnhofplatz", "Zermatt"))

    def test_missing_home_and_unknown_kind_are_reported(self):
        with self.assertRaises(SystemExit):
            kk.home_address({})
        with self.assertRaises(SystemExit):
            kk.map_kind({"karte": {"art": "globus"}})


if __name__ == "__main__":
    unittest.main()
