"""Run with `make test`. Uses a fake Prodigi API, no network and no key needed."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prodigi_orders as po  # noqa: E402

CSV = ("vorname;nachname;strasse;plz;ort;land;staat\n"
       "Wilhelm;Tell;Bundesplatz 2;3000;Bern;Schweiz;\n"
       "Emma;Smith;1100 Congress Avenue;78701;Austin;USA;TX\n")


class Response:
    headers: dict = {}
    reason = "error"

    def __init__(self, status, body):
        self.status_code, self.body, self.ok = status, body, status < 400

    def json(self):
        return self.body


class FakeProdigi:
    """Implements the documented v5 behaviour that the script relies on."""

    def __init__(self):
        self.orders, self.keys, self.assets, self.log = {}, {}, 0, []
        self.areas = [{"name": "default", "required": True, "widthMm": 518, "heightMm": 183}]
        self.fail_submit = set()
        self.lose_create_response = False

    def request(self, method, url, json=None, headers=None, data=None, timeout=None):
        path = url.removeprefix(po.API)
        self.log.append((method, path, json))
        money = {"amount": "5.10", "currency": "GBP"}
        if path.startswith("/catalogue"):
            return Response(200, {"data": {"printAreas": self.areas}})
        if path == "/quotes/order":
            if json["shippingAddress"]["countryCode"] == "XX":
                return Response(400, {"message": "not available"})
            return Response(200, {"data": {"shippingOptions": [
                {"method": "Standard", "cost": money, "tax": money, "total": money, "items": money}]}})
        if path == "/assets":
            return Response(201, {"data": None, "uploadUrl": po.API + "/assets/uploads/t"})
        if path == "/assets/uploads/t":
            self.assets += 1
            return Response(201, {"data": {"id": f"ast_{self.assets}"}})
        if path == "/orders":
            key = headers["Idempotency-Key"]
            assert len(key) <= 64
            if key not in self.keys:
                self.keys[key] = f"ord_{len(self.orders) + 1}"
                self.orders[self.keys[key]] = {**json, "id": self.keys[key], "status": "draft"}
            if self.lose_create_response:
                self.lose_create_response = False
                raise po.requests.ReadTimeout("lost")
            return Response(202, {"data": self.orders[self.keys[key]]})
        order_id, _, action = path.removeprefix("/orders/").partition(":")
        order = self.orders[order_id]
        if action == "submit":
            if order_id in self.fail_submit:
                return Response(409, {"message": "conflict"})
            assert order["status"] == "draft", "submitted twice"
            order["status"] = "in_production"
        if action == "cancel":
            order["status"] = "cancelled"
        return Response(200, {"data": order})

    def count(self, status):
        return sum(o["status"] == status for o in self.orders.values())


class OrderTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.csv, self.cards = self.dir / "list.csv", self.dir / "karten_test"
        self.csv.write_text(CSV)
        self.config = self.dir / "k.toml"
        self.config.write_text('jahr = 2027\n[absender]\nname = "Anna Muster"\nstrasse = "Weg 1"\n'
                               'plz = "3000"\nort = "Bern"\nland = "Schweiz"\n')
        for name, colour in [("Wilhelm_Tell", "red"), ("Emma_Smith", "green")]:
            self.artwork(name, colour)
        self.api = FakeProdigi()
        env = {"PRODIGI_SANDBOX_KEY": "abc", "PRODIGI_LIVE_KEY": "def"}
        for p in (mock.patch.object(po, "STATE_DIR", self.dir / "state"), mock.patch.dict("os.environ", env),
                  mock.patch.object(po, "HERE", self.dir), mock.patch.object(po.time, "sleep"),
                  mock.patch.object(po.requests.Session, "request", lambda _s, *a, **k: self.api.request(*a, **k))):
            p.start()
            self.addCleanup(p.stop)

    def artwork(self, name, colour):
        (self.cards / name).mkdir(parents=True, exist_ok=True)
        Image.new("RGB", po.ARTWORK_PX, colour).save(self.cards / name / po.ARTWORK)

    def run_cmd(self, *args, fails=False):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                po.main([args[0], str(self.csv), "--cards-dir", str(self.cards), "--config", str(self.config), *args[1:]])
                error = None
            except SystemExit as e:
                error = str(e)
        self.assertEqual(error is not None, fails, f"{error}\n{out.getvalue()}")
        return out.getvalue() + (error or "")

    def test_order_flow_and_payload(self):
        self.run_cmd("draft", "--direct")
        self.assertEqual(self.api.count("draft"), 2)
        us = next(o for o in self.api.orders.values() if o["recipient"]["name"] == "Emma Smith")
        self.assertEqual(us["recipient"]["address"], {
            "line1": "1100 Congress Avenue", "townOrCity": "Austin", "postalOrZipCode": "78701",
            "countryCode": "US", "stateOrCounty": "TX"})
        self.assertIs(us["submit"], False)
        self.assertEqual(us["items"][0]["quantity"], 1)
        self.run_cmd("submit", "--direct")
        self.assertEqual(self.api.count("in_production"), 2)

    def test_nothing_is_ordered_twice(self):
        for _ in range(2):
            self.run_cmd("draft", "--direct")
            self.run_cmd("submit", "--direct")
        self.assertEqual(len(self.api.orders), 2)
        # even after the saved order IDs are lost
        for f in (self.dir / "state").iterdir():
            f.unlink()
        self.run_cmd("draft", "--direct")
        self.assertIn("Nothing to submit", self.run_cmd("submit", "--direct"))
        self.assertEqual(len(self.api.orders), 2)

    def test_changed_card_after_submission_is_not_reordered(self):
        self.run_cmd("draft", "--direct")
        self.run_cmd("submit", "--direct")
        self.artwork("Wilhelm_Tell", "blue")
        self.assertIn("WARNING", self.run_cmd("draft", "--direct"))
        self.assertEqual(len(self.api.orders), 2)

    def test_lost_response_does_not_duplicate(self):
        self.api.lose_create_response = True
        self.run_cmd("draft", "--direct", fails=True)
        self.run_cmd("draft", "--direct")
        self.assertEqual(len(self.api.orders), 2)

    def test_outdated_draft_blocks_submit_and_is_replaced(self):
        self.run_cmd("draft", "--direct")
        self.artwork("Wilhelm_Tell", "blue")
        self.assertIn("changed since the draft", self.run_cmd("submit", "--direct", fails=True))
        self.assertEqual(self.api.count("in_production"), 0)
        self.run_cmd("draft", "--direct")
        self.assertEqual((self.api.count("cancelled"), self.api.count("draft")), (1, 2))

    def test_changed_address_blocks_submit(self):
        self.run_cmd("draft", "--direct")
        self.csv.write_text(CSV.replace("Bundesplatz 2", "Bundesplatz 3"))
        self.assertIn("changed since the draft", self.run_cmd("submit", "--direct", fails=True))

    def test_failed_submission_can_be_repeated(self):
        self.run_cmd("draft", "--direct")
        self.api.fail_submit = {"ord_2"}
        self.run_cmd("submit", "--direct", fails=True)
        self.api.fail_submit = set()
        self.assertIn("1 cards", self.run_cmd("submit", "--direct"))
        self.assertEqual(self.api.count("in_production"), 2)

    def test_cancelled_order_can_be_drafted_again(self):
        self.run_cmd("draft", "--direct")
        self.run_cmd("cancel", "--direct")
        self.run_cmd("draft", "--direct")
        self.assertEqual((self.api.count("cancelled"), self.api.count("draft")), (2, 2))

    def test_live_needs_confirmation(self):
        self.run_cmd("draft", "--direct", "--live")
        with mock.patch.object(sys, "stdin", mock.Mock(isatty=lambda: False)):
            self.run_cmd("submit", "--direct", "--live", fails=True)
        with mock.patch.object(sys, "stdin", mock.Mock(isatty=lambda: True)):
            for answer in ("", "y", "3"):
                with mock.patch("builtins.input", return_value=answer):
                    self.run_cmd("submit", "--direct", "--live", fails=True)
            self.assertEqual(self.api.count("in_production"), 0)
            with mock.patch("builtins.input", return_value="2"):
                self.assertIn("10.20 GBP", self.run_cmd("submit", "--direct", "--live"))
        self.assertEqual(self.api.count("in_production"), 2)

    def test_sandbox_and_live_are_separate(self):
        self.run_cmd("draft", "--direct")
        self.assertIn("no order", self.run_cmd("status", "--direct", "--live"))
        self.assertEqual((po.read_key(False), po.read_key(True)), ("sandbox_abc", "live_def"))
        with mock.patch.dict("os.environ", {"PRODIGI_SANDBOX_KEY": "live_x"}), self.assertRaises(SystemExit):
            po.read_key(False)

    def test_unsuitable_print_area_stops_before_upload(self):
        for areas in ([{"name": "a", "required": True}, {"name": "b", "required": True}],
                      [{"name": "default", "required": True, "widthMm": 178, "heightMm": 127}]):
            self.api.areas = areas
            self.run_cmd("draft", "--direct", fails=True)
        self.assertEqual(self.api.assets, 0)

    def test_parcel(self):
        self.assertIn("2.55 GBP per card", self.run_cmd("quote"))
        self.run_cmd("draft")
        self.assertIn("keep", self.run_cmd("draft"))
        (order,) = self.api.orders.values()
        self.assertEqual(order["recipient"]["address"]["line1"], "Weg 1")
        self.assertEqual([i["merchantReference"] for i in order["items"]], ["Wilhelm_Tell", "Emma_Smith"])
        self.assertEqual({i["sku"] for i in order["items"]}, {po.PARCEL_SKU})
        self.assertEqual(len({i["assets"][0]["assetId"] for i in order["items"]}), 2)
        self.assertIn("parcel with 2 cards", self.run_cmd("submit"))
        self.assertIn("No cards left", self.run_cmd("draft"))
        self.assertIn("Nothing to submit", self.run_cmd("submit"))
        self.assertEqual(len(self.api.orders), 1)

    def test_nobody_is_in_parcel_and_direct_mail(self):
        self.run_cmd("draft", "--countries", "CH")
        self.assertIn("is in the parcel", self.run_cmd("draft", "--direct"))
        self.assertEqual(sorted(len(o["items"]) for o in self.api.orders.values()), [1, 1])
        self.run_cmd("submit", "--direct")  # direct mail only
        self.assertEqual(self.api.count("in_production"), 1)
        self.assertIn("already ordered", self.run_cmd("submit"))
        self.assertEqual(self.api.count("in_production"), 2)
        for extra in (("--direct",), ()):
            self.run_cmd("draft", *extra)
            self.run_cmd("submit", *extra)
        self.assertEqual(len(self.api.orders), 2)

    def test_parcel_skips_direct_drafts(self):
        self.run_cmd("draft", "--direct", "--countries", "US")
        self.assertIn("draft for direct mail", self.run_cmd("draft"))
        parcel = [o for o in self.api.orders.values() if o["merchantReference"].endswith("/parcel")]
        self.assertEqual([len(o["items"]) for o in parcel], [1])

    def test_changed_parcel_is_replaced(self):
        self.run_cmd("draft")
        self.artwork("Wilhelm_Tell", "blue")
        self.assertIn("changed since", self.run_cmd("submit", fails=True))
        self.run_cmd("draft")
        self.config.write_text(self.config.read_text().replace("Weg 1", "Weg 2"))
        self.assertIn("changed since", self.run_cmd("submit", fails=True))
        self.run_cmd("draft")
        self.assertEqual((self.api.count("cancelled"), self.api.count("draft")), (2, 1))

    def test_partial_selection_does_not_touch_whole_parcel(self):
        self.run_cmd("draft")
        self.assertIn("not in this selection", self.run_cmd("submit", "--only", "Tell", fails=True))
        self.assertIn("NOT cancelled", self.run_cmd("cancel", "--only", "Tell", fails=True))
        self.assertIn("No direct orders", self.run_cmd("cancel", "--direct"))
        self.assertEqual(self.api.count("draft"), 1)
        self.run_cmd("cancel")
        self.run_cmd("draft", "--direct")  # now everybody can get direct mail
        self.assertEqual((self.api.count("cancelled"), self.api.count("draft")), (1, 2))

    def test_lost_response_does_not_duplicate_parcel(self):
        self.api.lose_create_response = True
        self.run_cmd("draft", fails=True)
        self.run_cmd("draft")
        self.assertEqual(len(self.api.orders), 1)

    def test_parcel_needs_an_address(self):
        self.config.write_text('jahr = 2027\n[absender]\nname = "A"\nstrasse = ""\n')
        self.assertIn("strasse", self.run_cmd("draft", fails=True))
        self.assertFalse(self.api.orders)

    def test_quote(self):
        self.assertIn("10.20 GBP", self.run_cmd("quote", "--direct"))
        self.csv.write_text(CSV.replace("Schweiz", "XX"))
        self.assertIn("NOT AVAILABLE", self.run_cmd("quote", "--direct", fails=True))
        self.assertFalse(self.api.orders)


if __name__ == "__main__":
    unittest.main()
