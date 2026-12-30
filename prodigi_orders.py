#!/usr/bin/env python
"""Order the rendered family photo cards at Prodigi (Print API v5).

    prodigi_orders.py quote  LIST.csv --cards-dir karten_2027    prices per country, creates nothing
    prodigi_orders.py draft  LIST.csv --cards-dir karten_2027    upload artwork, create drafts (free)
    prodigi_orders.py submit LIST.csv --cards-dir karten_2027    submit the drafts for printing
    prodigi_orders.py status LIST.csv --cards-dir karten_2027    show the state of all orders
    prodigi_orders.py cancel LIST.csv --cards-dir karten_2027    cancel what can still be cancelled

All selected cards go into one parcel to the address in [absender] of the config, with blank envelopes.
With --direct every recipient gets their own order instead, mailed to them; that costs several times more
because of the shipping. Both can be mixed; a card in one kind of order is skipped by the other:

    ... draft LIST.csv --cards-dir karten_2027 --direct --countries US
    ... draft LIST.csv --cards-dir karten_2027                            (everybody else, parcel)

Everything runs in Prodigi's sandbox (nothing printed, shipped or charged) unless --live is given.
`submit --live` shows the total and asks for confirmation. Keys come from .env or the environment:

    PRODIGI_SANDBOX_KEY=...     https://sandbox-beta-dashboard.pwinty.com
    PRODIGI_LIVE_KEY=...        https://dashboard.prodigi.com  (Settings > Integrations > API)

Order IDs are kept in bestellungen/ so that nobody gets two cards. Do not delete that folder.
API reference: https://www.prodigi.com/print-api/docs/reference/
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

import requests

from batch_cards import filter_rows, load_recipients, recipient_folder_name
from ordering.base import Recipient, _to_iso_country

HERE = Path(__file__).resolve().parent
API = "https://api.prodigi.com/v5"
SKU = "GLOBAL-GRE-MOH-7X5-DIR"  # mailed to the recipient in an addressed envelope
PARCEL_SKU = "GLOBAL-GRE-MOH-7X5-BLA"  # same card with a blank envelope
MAX_ITEMS = 100  # per order, API limit
OPEN, GONE = ("draft",), ("cancelled", "failed")
ARTWORK = "prodigi.jpg"
ARTWORK_PX = (6117, 2161)
STATE_DIR = HERE / "bestellungen"


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------
def read_key(live: bool) -> str:
    env = dict(os.environ)
    if (HERE / ".env").exists():
        for line in (HERE / ".env").read_text(encoding="utf-8").splitlines():
            name, sep, value = line.strip().partition("=")
            if sep and not name.startswith("#"):
                env.setdefault(name.strip(), value.strip().strip("\"'"))
    mode, name = ("live", "PRODIGI_LIVE_KEY") if live else ("sandbox", "PRODIGI_SANDBOX_KEY")
    key = env.get(name, "")
    if not key:
        raise SystemExit(f"{name} is missing. Add a line {name}=... to {HERE / '.env'}")
    if key.startswith("sandbox_" if live else "live_"):
        raise SystemExit(f"{name} contains a key for the wrong environment")
    return key if key.startswith(f"{mode}_") else f"{mode}_{key}"


class Prodigi:
    def __init__(self, key: str):
        self.http = requests.Session()
        self.http.headers["X-API-Key"] = key

    def call(self, method: str, path: str, *, retry: bool = True, **kw) -> dict:
        url = path if path.startswith("https://") else API + path
        for attempt in range(5):
            try:
                r = self.http.request(method, url, timeout=120, **kw)
            except requests.ConnectionError:
                if not retry or attempt == 4:
                    raise
                time.sleep(2 ** attempt)
                continue
            if attempt < 4 and (r.status_code == 429 or (retry and r.status_code >= 500)):
                time.sleep(min(int(r.headers.get("Retry-After") or 2 ** attempt), 1200))
                continue
            break
        try:
            body = r.json()
        except ValueError:
            body = {}
        if not r.ok:
            issues = "; ".join(f"{i.get('field', '')}: {i.get('message', '')}" for i in body.get("issues") or [])
            raise ApiError(r.status_code, f"{r.status_code} {body.get('message', r.reason)} {issues}".strip())
        return body

    def print_area(self, sku: str) -> str:
        """Name of the single print area that takes the whole artwork."""
        v = self.call("GET", f"/catalogue/variants/{sku}")["data"]
        areas = v.get("printAreas") or []
        required = [a for a in areas if a.get("required")] or areas
        if len(required) != 1:
            raise SystemExit(f"{sku} has the print areas {json.dumps(areas)}, but {ARTWORK} is made for a single one.")
        a = required[0]
        if a.get("widthMm") and a.get("heightMm"):
            want, have = a["widthMm"] / a["heightMm"], ARTWORK_PX[0] / ARTWORK_PX[1]
            if abs(want / have - 1) > 0.02:
                raise SystemExit(f"Print area {a['name']} is {a['widthMm']} x {a['heightMm']} mm; {ARTWORK} has "
                                 "other proportions and would be cropped.")
        return a["name"]

    def upload(self, path: Path, name: str) -> str:
        data = path.read_bytes()
        up = self.call("POST", "/assets", json={"filename": name, "mimeType": "image/jpeg", "sizeBytes": len(data)})
        if not up["uploadUrl"].startswith("https://"):
            raise SystemExit("Unexpected upload address, stopping.")
        return self.call("PUT", up["uploadUrl"], data=data,
                         headers={"Content-Type": "application/octet-stream"})["data"]["id"]

    def order(self, order_id: str) -> dict:
        for attempt in range(6):  # a new order can take a few seconds to become readable
            try:
                return self.call("GET", f"/orders/{order_id}")["data"]
            except ApiError as e:
                if e.status != 404 or attempt == 5:
                    raise
                time.sleep(2)
        raise AssertionError


# ---------------------------------------------------------------------------
# Cards and saved state
# ---------------------------------------------------------------------------
def address(r: Recipient) -> dict:
    out = {"line1": r.street, "townOrCity": r.city, "postalOrZipCode": r.postal_code, "countryCode": r.country_code}
    if r.state:
        out["stateOrCounty"] = r.state
    return out


class Card:
    def __init__(self, row: dict, cards_dir: Path):
        self.folder = recipient_folder_name(row)
        self.recipient = Recipient.from_csv_row(row)
        self.path = cards_dir / self.folder / ARTWORK

    def fingerprint(self, sender: Recipient | None = None) -> str:
        """Changes when the artwork, name or delivery address changes. `sender` is set for a parcel."""
        to = sender or self.recipient
        who = json.dumps([PARCEL_SKU if sender else SKU, to.full_name, address(to)], sort_keys=True)
        return hashlib.sha256(who.encode() + self.path.read_bytes()).hexdigest()

    def problem(self) -> str | None:
        if not self.path.exists():
            return f"{self.folder}: {ARTWORK} not found, render the cards in size 7x5 first"
        from PIL import Image

        with Image.open(self.path) as im:
            return None if im.size == ARTWORK_PX else f"{self.folder}: {ARTWORK} has the size {im.size}"


class State:
    def __init__(self, cards_dir: Path, live: bool):
        self.batch = cards_dir.resolve().name
        self.path = STATE_DIR / f"{self.batch}_{'live' if live else 'sandbox'}.json"
        self.orders: dict[str, dict] = json.loads(self.path.read_text("utf-8")) if self.path.exists() else {}

    def members(self, order_id: str) -> dict[str, dict]:
        return {f: o for f, o in self.orders.items() if o["id"] == order_id}

    def save(self) -> None:
        self.path.parent.mkdir(exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.orders, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(self.path)


def load_sender(config: str) -> Recipient:
    from klappkarte import load_config

    a = {k: str(v).strip() for k, v in load_config(config).get("absender", {}).items()}
    missing = [k for k in ("name", "strasse", "plz", "ort", "land") if not a.get(k)]
    if missing:
        raise SystemExit(f"Parcel address incomplete: fill in {', '.join(missing)} under [absender] in {config}")
    country = _to_iso_country(a["land"])
    if country == "US" and not a.get("staat"):
        raise SystemExit(f"US addresses need the state: staat = \"TX\" under [absender] in {config}")
    return Recipient(a["name"], "", a["strasse"], a["plz"], a["ort"], country, a.get("email", ""),
                     a.get("telefon", ""), a.get("staat", ""))


def money(m: dict | None) -> str:
    return f"{m['amount']} {m['currency']}" if m else "?"


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------
def estimate(api: Prodigi, cards: list[Card], method: str, show: bool = True) -> tuple[dict[str, Decimal], bool]:
    """Total per currency for one order per card, and whether every destination has a price."""
    area = api.print_area(SKU)
    groups: dict[tuple, list[Card]] = defaultdict(list)
    for c in cards:
        groups[c.recipient.country_code, c.recipient.state].append(c)
    totals: dict[str, Decimal] = defaultdict(Decimal)
    failed = False
    for (country, state), group in sorted(groups.items()):
        label = f"{country}{'-' + state if state else ''}"
        try:
            q = api.call("POST", "/quotes/order", json={
                "items": [{"catalogueVariantId": SKU, "quantity": 1, "assets": [{"printArea": area}]}],
                "shippingAddress": address(group[0].recipient)})["data"]
        except ApiError as e:
            failed = True
            print(f"  {label:6} {len(group):3} cards  NOT AVAILABLE: {e}")
            continue
        options = {o["method"].lower(): o for o in q.get("shippingOptions") or []}
        for name, o in options.items() if show else ():
            print(f"  {label:6} {len(group):3} cards  {name:13} {money(o.get('total')):>12} each"
                  f"  (shipping {money(o.get('cost'))}, tax {money(o.get('tax'))})")
        for w in (q.get("warnings") or []) if show else ():
            print(f"  {label:6} note: {w.get('message')}")
        if method in options and options[method].get("total"):
            t = options[method]["total"]
            totals[t["currency"]] += Decimal(t["amount"]) * len(group)
        else:
            failed = True
            print(f"  {label:6} shipping method {method!r} is not offered here")
    return totals, not failed


def total_text(totals: dict[str, Decimal]) -> str:
    return " + ".join(f"{v} {k}" for k, v in totals.items()) or "-"


def quote(api: Prodigi, cards: list[Card], method: str) -> None:
    print(f"{SKU}, one card per order, prices from Prodigi:")
    totals, complete = estimate(api, cards, method)
    print(f"Total with {method!r}: {total_text(totals)}" + ("" if complete else "  (incomplete, see above)"))
    if not complete:
        raise SystemExit(1)


def estimate_parcel(api: Prodigi, count: int, sender: Recipient, method: str, show: bool = True) -> dict[str, Decimal]:
    area = api.print_area(PARCEL_SKU)
    item = {"catalogueVariantId": PARCEL_SKU, "quantity": 1, "assets": [{"printArea": area}]}  # all cards differ
    q = api.call("POST", "/quotes/order", json={"items": [item] * count, "shippingAddress": address(sender)})["data"]
    options = {o["method"].lower(): o for o in q.get("shippingOptions") or []}
    for name, o in options.items() if show else ():
        print(f"  {name:13} {money(o.get('total')):>12}  (cards {money(o.get('items'))}, "
              f"shipping {money(o.get('cost'))}, tax {money(o.get('tax'))})")
    total = options.get(method, {}).get("total")
    if not total:
        raise SystemExit(f"Shipping method {method!r} is not offered to {sender.country_code}.")
    return {total["currency"]: Decimal(total["amount"])}


def quote_parcel(api: Prodigi, cards: list[Card], sender: Recipient, method: str) -> None:
    print(f"{PARCEL_SKU}, one parcel with {len(cards)} cards to {sender.full_name}, {sender.city}:")
    totals = estimate_parcel(api, len(cards), sender, method)
    each = " + ".join(f"{v / len(cards):.2f} {k}" for k, v in totals.items())
    print(f"Total with {method!r}: {total_text(totals)} ({each} per card), plus stamps and any import tax")


def draft_parcel(api: Prodigi, cards: list[Card], state: State, method: str, sender: Recipient) -> None:
    problems = [p for c in cards if (p := c.problem())]
    if problems:
        raise SystemExit("\n".join(problems))
    area = api.print_area(PARCEL_SKU)
    status: dict[str, str] = {}
    todo, attempt = [], 0
    for c in cards:
        if saved := state.orders.get(c.folder):
            if saved["id"] not in status:
                status[saved["id"]] = api.order(saved["id"])["status"]
            now = status[saved["id"]]
            if now not in OPEN + GONE:
                print(f"  skip   {c.folder}: already ordered ({now})")
                continue
            if now in OPEN and not saved.get("parcel"):
                print(f"  skip   {c.folder}: has a draft for direct mail (cancel it first to change that)")
                continue
            attempt = max(attempt, saved["attempt"] + 1)
        todo.append(c)
    if not todo:
        print("No cards left for a parcel.")
        return
    if len(todo) > MAX_ITEMS:
        raise SystemExit(f"{len(todo)} cards, but an order can hold only {MAX_ITEMS}. Split them with --countries.")

    prints = {c.folder: c.fingerprint(sender) for c in todo}
    drafts = {state.orders[c.folder]["id"] for c in todo if c.folder in state.orders
              and status[state.orders[c.folder]["id"]] in OPEN}
    if len(drafts) == 1:
        members = state.members(next(iter(drafts)))
        if {f: m["fingerprint"] for f, m in members.items()} == prints and all(
                m["shipping"] == method for m in members.values()):
            print(f"  keep   parcel with {len(todo)} cards: draft {next(iter(drafts))}")
            return
    for order_id in drafts:
        for folder in sorted(set(state.members(order_id)) - set(prints)):
            print(f"  note   {folder} was in the old parcel draft and is not in the new one")
        api.call("POST", f"/orders/{order_id}:cancel", json={"reason": "replaced"})

    items = []
    for i, c in enumerate(todo, start=1):
        print(f"  upload {i}/{len(todo)} {c.folder}", flush=True)
        items.append({"merchantReference": c.folder[:100], "sku": PARCEL_SKU, "quantity": 1, "sizing": "fillPrintArea",
                      "assets": [{"printArea": area, "assetId": api.upload(c.path, f"{c.folder}.jpg")}]})
    to = {"name": sender.full_name, "address": address(sender)}
    if sender.email:
        to["email"] = sender.email
    if sender.phone:
        to["phoneNumber"] = sender.phone
    key = hashlib.sha256(json.dumps([state.batch, "parcel", prints, method, attempt], sort_keys=True).encode()).hexdigest()
    order = api.call("POST", "/orders", headers={"Idempotency-Key": key}, json={
        "merchantReference": f"{state.batch}/parcel", "shippingMethod": method, "recipient": to, "items": items,
        "submit": False})["data"]
    for folder, fp in prints.items():
        state.orders[folder] = {"id": order["id"], "fingerprint": fp, "shipping": method, "attempt": attempt, "parcel": True}
    state.save()
    print(f"  draft  parcel with {len(todo)} cards: {order['id']}")


def draft(api: Prodigi, cards: list[Card], state: State, method: str) -> None:
    problems = [p for c in cards if (p := c.problem())]
    if problems:
        raise SystemExit("\n".join(problems))
    area = api.print_area(SKU)
    failed = 0
    for c in cards:
        fp = c.fingerprint()
        old = state.orders.get(c.folder)
        try:
            if old:
                status = api.order(old["id"])["status"]
                if old.get("parcel") and status not in GONE:
                    print(f"  skip   {c.folder}: is in the parcel ({status})")
                    continue
                if status not in OPEN + GONE:
                    changed = "" if old["fingerprint"] == fp else "  WARNING: card or address changed since then"
                    print(f"  keep   {c.folder}: already ordered ({status}){changed}")
                    continue
                if status == "draft":
                    if old["fingerprint"] == fp and old["shipping"] == method:
                        print(f"  keep   {c.folder}: draft {old['id']}")
                        continue
                    api.call("POST", f"/orders/{old['id']}:cancel", json={"reason": "replaced"})
            attempt = old["attempt"] + 1 if old else 0
            asset = api.upload(c.path, f"{c.folder}.jpg")
            key = hashlib.sha256(f"{state.batch}|{c.folder}|{fp}|{method}|{attempt}".encode()).hexdigest()
            order = api.call("POST", "/orders", headers={"Idempotency-Key": key}, json={
                "merchantReference": f"{state.batch}/{c.folder}"[:100],
                "shippingMethod": method,
                "recipient": {"name": c.recipient.full_name, "address": address(c.recipient)},
                "items": [{"sku": SKU, "quantity": 1, "sizing": "fillPrintArea",
                           "assets": [{"printArea": area, "assetId": asset}]}],
                "submit": False})["data"]
            state.orders[c.folder] = {"id": order["id"], "fingerprint": fp, "shipping": method, "attempt": attempt}
            state.save()
            print(f"  draft  {c.folder}: {order['id']}")
        except (ApiError, requests.RequestException) as e:
            failed += 1
            print(f"  FAILED {c.folder}: {e}")
    print(f"{len(cards) - failed} of {len(cards)} ready")
    if failed:
        raise SystemExit("Fix the problem and run the same command again; finished drafts are kept.")


def submit(api: Prodigi, cards: list[Card], state: State, live: bool, sender: Recipient | None) -> None:
    """Submit the direct drafts, or the parcel if `sender` is given."""
    selected = {c.folder: c for c in cards}
    todo: dict[str, list[Card]] = {}  # order ID -> cards
    problems = []
    fetched: dict[str, dict] = {}
    for c in cards:
        saved = state.orders.get(c.folder)
        if not saved:
            problems.append(f"{c.folder}: no draft yet")
            continue
        if saved["id"] not in fetched:
            fetched[saved["id"]] = api.order(saved["id"])
        order = fetched[saved["id"]]
        parcel = bool(saved.get("parcel"))
        if order["status"] in GONE:
            problems.append(f"{c.folder}: order is {order['status']}")
        elif order["status"] not in OPEN:
            print(f"  already ordered  {c.folder} ({order['status']}{', parcel' if parcel else ''})")
        elif parcel != bool(sender):
            print(f"  skipped          {c.folder} (draft for {'the parcel' if parcel else 'direct mail'})")
        elif c.problem() or c.fingerprint(sender) != saved["fingerprint"]:
            problems.append(f"{c.folder}: card or address changed since the draft")
        else:
            todo.setdefault(saved["id"], []).append(c)
    for order_id in todo:
        problems += [f"{f}: is in the parcel draft but not in this selection"
                     for f in sorted(set(state.members(order_id)) - set(selected))]
    if problems:
        raise SystemExit("\n".join([*problems, "Nothing submitted. Create the drafts again first."]))
    if not todo:
        print("Nothing to submit.")
        return
    count = sum(map(len, todo.values()))
    totals: dict[str, Decimal] = defaultdict(Decimal)  # drafts carry no price, so ask for a fresh quote
    if sender:
        parts = [estimate_parcel(api, len(group), sender, state.orders[group[0].folder]["shipping"], show=False)
                 for group in todo.values()]
    else:
        parts = []
        by_method = defaultdict(list)
        for group in todo.values():
            by_method[state.orders[group[0].folder]["shipping"]] += group
        for method, group in sorted(by_method.items()):
            part, complete = estimate(api, group, method, show=False)
            if not complete:
                raise SystemExit("Prodigi gives no price for some cards. Nothing submitted.")
            parts.append(part)
    for part in parts:
        for currency, amount in part.items():
            totals[currency] += amount
    print(f"{count} cards, estimated cost: {total_text(totals)}")
    if live:
        where = (f"in {len(todo)} parcel(s) to {sender.full_name}, {sender.street}, {sender.postal_code} {sender.city}"
                 if sender else "mailed directly, countries: " + ", ".join(
                     f"{k} {v}" for k, v in Counter(c.recipient.country_code for g in todo.values() for c in g).items()))
        print(f"These are REAL orders, they are charged and printed: {where}")
        if not sys.stdin.isatty():
            raise SystemExit("Live orders need a confirmation in an interactive terminal.")
        if input(f"Type the number of cards ({count}) to order them: ").strip() != str(count):
            raise SystemExit("Stopped, nothing ordered.")
    failed = 0
    for order_id, group in todo.items():
        label = f"parcel with {len(group)} cards" if sender else group[0].folder
        try:
            # no automatic retry: re-running this command checks the status first
            status = api.call("POST", f"/orders/{order_id}:submit", retry=False)["data"]["status"]
            print(f"  {status:14} {label}")
        except (ApiError, requests.RequestException) as e:
            failed += 1
            print(f"  FAILED         {label}: {e}")
    if failed:
        raise SystemExit(f"{failed} not submitted. Run the same command again to retry only those.")


def show_status(api: Prodigi, cards: list[Card], state: State) -> None:
    fetched: dict[str, dict] = {}
    for c in cards:
        saved = state.orders.get(c.folder)
        if not saved:
            print(f"  {'no order':18} {c.folder}")
            continue
        first = saved["id"] not in fetched
        if first:
            fetched[saved["id"]] = api.order(saved["id"])
        o = fetched[saved["id"]]
        print(f"  {o['status']:18} {'parcel' if saved.get('parcel') else 'direct'}  {c.folder}  {saved['id']}")
        for i in (o.get("issues") or []) if first else ():
            print(f"  {'':18} {i.get('severity', 'issue')}: {i.get('message')}")
    for folder in sorted(set(state.orders) - {c.folder for c in cards}):
        print(f"  {'not in selection':18} {folder}  {state.orders[folder]['id']}")


def cancel(api: Prodigi, cards: list[Card], state: State, parcel: bool) -> None:
    """Cancel the whole parcel, or the direct orders."""
    selected = {c.folder for c in cards}
    orders = {o["id"] for f, o in state.orders.items() if f in selected and bool(o.get("parcel")) == parcel}
    if not orders:
        print(f"No {'parcel' if parcel else 'direct orders'} to cancel.")
    failed = 0
    for order_id in sorted(orders):
        members = sorted(state.members(order_id))
        label = f"parcel with {len(members)} cards" if parcel else members[0]
        if not set(members) <= selected:
            failed += 1
            print(f"  NOT cancelled {label}: it also holds cards outside this selection")
            continue
        try:
            if api.order(order_id)["status"] != "cancelled":
                api.call("POST", f"/orders/{order_id}:cancel", json={})
            print(f"  cancelled {label}")
        except (ApiError, requests.RequestException) as e:
            failed += 1
            print(f"  NOT cancelled {label}: {e}")
    if failed:
        raise SystemExit(1)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=("quote", "draft", "submit", "status", "cancel"))
    p.add_argument("csv")
    p.add_argument("--cards-dir", required=True)
    p.add_argument("--only", help="only rows matching name, folder or city")
    p.add_argument("--countries", help="only recipients in these countries, e.g. CH,DE")
    p.add_argument("--direct", action="store_true", help="mail every card to its recipient (expensive shipping)")
    p.add_argument("--config", default="klappkarte.toml", help="TOML file with [absender], the parcel address")
    p.add_argument("--shipping", default="standard", choices=("budget", "standard", "standardplus", "express", "overnight"))
    p.add_argument("--live", action="store_true", help="real account instead of the sandbox")
    a = p.parse_args(argv)

    rows, errors = load_recipients(Path(a.csv))
    if errors:
        raise SystemExit("\n".join(errors))
    cards = [Card(r, Path(a.cards_dir)) for r in filter_rows(rows, a.only, None)]
    if a.countries:
        wanted = {_to_iso_country(c) for c in a.countries.split(",") if c.strip()}
        cards = [c for c in cards if c.recipient.country_code in wanted]
    if not cards:
        raise SystemExit("No recipient matches --only / --countries.")
    sender = load_sender(a.config) if not a.direct and a.command in ("quote", "draft", "submit") else None
    api, state = Prodigi(read_key(a.live)), State(Path(a.cards_dir), a.live)
    print(f"{'LIVE' if a.live else 'Sandbox (nothing is printed or charged)'}: {a.command}, {len(cards)} recipient(s)")
    try:
        if a.command == "quote" and sender:
            quote_parcel(api, cards, sender, a.shipping)
        elif a.command == "draft" and sender:
            draft_parcel(api, cards, state, a.shipping, sender)
        elif a.command == "quote":
            quote(api, cards, a.shipping)
        elif a.command == "draft":
            draft(api, cards, state, a.shipping)
        elif a.command == "submit":
            submit(api, cards, state, a.live, sender)
        elif a.command == "status":
            show_status(api, cards, state)
        else:
            cancel(api, cards, state, not a.direct)
    except ApiError as e:
        raise SystemExit(f"Prodigi: {e}")
    except requests.RequestException as e:
        raise SystemExit(f"Connection problem ({type(e).__name__}). Run the same command again, nothing is ordered twice.")


if __name__ == "__main__":
    main()
