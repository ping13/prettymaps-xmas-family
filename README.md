# prettymaps-xmas — Personalized Map Christmas Cards

Generate print-ready, personalized Christmas cards centered on any recipient's home address using OpenStreetMap data and [`prettymaps`](https://github.com/marceloprates/prettymaps).

![Example folded Christmas card for Wilhelm Tell, Bundesplatz 2, 3000 Bern](examples/Wilhelm_Tell/vorschau.png)

*Example output generated for **Wilhelm Tell, Bundesplatz 2, 3000 Bern** (`examples/Wilhelm_Tell/`).*

## Features

- **Folded greeting card (`weihnachtskarte.py`)**: Landscape folded greeting card (`200 × 100 mm` closed, `200 × 200 mm` opened flat, `300 DPI`, sRGB).
  - **Front**: Illustrated teal winter night sky, personalized island map with golden home star, coordinates, snowy village foreground, and recipient greeting.
  - **Inside**: Cartographic border with real DMS coordinates, sleigh route, compass rose, snowy Alps, signpost with distance to the North Pole, and open space for a handwritten message.
  - **Generic city mode (`--stadt`)**: Render a recipient-free card centered on a city (e.g. *"Herzliche Grüsse aus Bern"*).
- **Family photo Klappkarte (`klappkarte.py`)**: Landscape card with top fold: cover photo, collage, greeting text, and a personal map on the back.
- **Batch rendering (`batch_cards.py`)**: Render individualized folded cards or A6 postcards for an entire CSV list in parallel and build a contact sheet (`uebersicht.jpg`).
- **A6 postcard variant (`xmas_card.py`)**: Portrait A6 (`105 × 148 mm` + `3 mm` bleed) bauble-map postcard with print-ready front & back PDF/PNG.
- **Extensible print-ordering layer (`ordering/`, `order_cards.py`)**: Dry-run-safe adapters showing where to connect print-on-demand APIs (**Gelato**; for **Prodigi** see `prodigi_orders.py`) or validate/export order manifests for photo print labs (`print-lab`).

## Setup

Requires Python 3.10+ and internet access when rendering (to geocode addresses via Nominatim and fetch OpenStreetMap geometries via Overpass).

```bash
cd prettymaps-xmas

# Option A: using uv
uv venv .venv-pm --python 3.12
uv pip install --python .venv-pm/bin/python -r requirements.txt

# Option B: using standard venv + pip
python3 -m venv .venv-pm
.venv-pm/bin/pip install -r requirements.txt
```

## Usage

`make help` lists shortcuts for the family photo card: `make setup`, `make init`, `make validate`, `make cards`, `make show`. `make cards` re-renders all cards when addresses, texts, images or settings change, and only the missing ones after a failed run. `make cards PLATZHALTER=1` uses the drawn snowman family instead of your images and writes to `karten_<year>_platzhalter/`.

### 1. Single folded card (20 × 10 cm landscape)

```bash
.venv-pm/bin/python weihnachtskarte.py \
  --name "Wilhelm Tell" \
  --address "Bundesplatz 2, 3000 Bern, Schweiz" \
  --out out_card
```

Outputs in `out_card/`:
- `vorderseite.jpg` / `vorderseite.png` — `200 × 100 mm` (`2362 × 1181 px` at 300 DPI)
- `innenseite.jpg` / `innenseite.png` — `200 × 200 mm` (`2362 × 2362 px` at 300 DPI, fold at `y = 100 mm`)
- `vorschau.png` — side-by-side preview with dashed fold guide

### 2. Generic city card (no recipient name)

```bash
.venv-pm/bin/python weihnachtskarte.py --stadt Bern
```

### 3. Batch rendering from a CSV address list

Use [`batch_cards.py`](batch_cards.py) to generate personalized cards for an entire list of recipients stored in a CSV file (semicolon `;` or comma `,` separated, UTF-8).

#### CSV format

Required columns: `vorname`, `nachname`, `strasse`, `plz`, `ort`  
Optional per-row columns: `land` (defaults to `Schweiz`), `staat` (two-letter state, required for US addresses), `gruss` (custom greeting), `wunsch` (custom bottom line), `radius` (custom map radius in metres).

See [`empfaenger.example.csv`](empfaenger.example.csv) for a ready-to-run Swiss sample list:

```csv
vorname;nachname;strasse;plz;ort;land
Wilhelm;Tell;Bundesplatz 2;3000;Bern;Schweiz
Heidi;Meier;Bahnhofstrasse 1;8001;Zürich;Schweiz
Globi;Vogel;Kapellplatz 1;6004;Luzern;Schweiz
Schellen;Ursli;Marktplatz 9;4001;Basel;Schweiz
Papa;Moll;Rue du Rhône 1;1204;Genève;Schweiz
Pingu;Antarktis;Piazza della Riforma 1;6900;Lugano;Schweiz
```

#### Step-by-step batch workflow

```bash
# 1. Copy the sample file to your private (gitignored) list and edit it
cp empfaenger.example.csv empfaenger.csv

# 2. Validate headers, required fields, and output folder names (offline, fast)
.venv-pm/bin/python batch_cards.py empfaenger.csv --validate-only

# 3. Smoke-test a single recipient before rendering the full list
.venv-pm/bin/python batch_cards.py empfaenger.csv --only "Wilhelm Tell" --out karten

# 4. Render all recipients in parallel (creates karten/<Vorname>_<Nachname>/ + uebersicht.jpg)
.venv-pm/bin/python batch_cards.py empfaenger.csv --out karten --jobs 3

# 5. Optional: batch-render A6 portrait postcards instead of folded cards
.venv-pm/bin/python batch_cards.py empfaenger.csv --format a6 --out karten_a6 --jobs 3
```

**Tips for large lists:**
- **Resumable by default:** Existing recipient folders are skipped automatically; simply re-run the same command to retry any failed geocoding/Overpass requests, or pass `--force` to overwrite.
- **Respect OpenStreetMap rate limits:** Keep `--jobs` at `2`–`3` so Nominatim and Overpass don't throttle your requests.
- **Overview sheet:** After rendering, open `karten/uebersicht.jpg` to visually inspect all card fronts on a single contact sheet before ordering.
- **Privacy:** `empfaenger.csv` and `karten/` are listed in `.gitignore` so personal addresses and generated cards are not accidentally committed.

### 4. A6 portrait postcard (optional variant)

```bash
.venv-pm/bin/python xmas_card.py \
  --name "Wilhelm Tell" \
  --address "Bundesplatz 2, 3000 Bern, Schweiz" \
  --out out
```

### 5. Family photo Klappkarte (photo, collage, text + personal map)

![Example card with drawn images and invented names](examples/klappkarte/vorschau.jpg)

*`make demo` renders this example from [`examples/klappkarte/`](examples/klappkarte/).*

**3D view:** `make 3d` writes `karte_3d.html` into every card folder and opens a list of all cards (`karten_<year>/karten_3d.html`). Open and close the card with the slider, drag to turn it, scroll to zoom. The faces are cut from the print file, so a panel that would be printed upside down also looks wrong here. The pages work offline. `make demo` and `make card` write one too. They contain the recipient's name and map, so treat them like the cards.

| Panel | Content | Source |
| --- | --- | --- |
| 1 front | full-bleed photo with "Weihnachten 2027" | `titelbild` |
| 2 inside, upper half | finished collage | `collage` |
| 3 inside, lower half | greeting text on red | `[texte]` |
| 4 back | map around the recipient's home | CSV row |

```bash
# 1. Create the private config (gitignored), edit the texts, add the two images to fotos/
cp klappkarte.example.toml klappkarte.toml

# 2. Check one card (add --platzhalter to test without images)
.venv-pm/bin/python klappkarte.py --name "Wilhelm Tell" --address "Bundesplatz 2, 3000 Bern, Schweiz"

# 3. Render everybody, then check all maps in karten_2027/uebersicht.jpg
.venv-pm/bin/python batch_cards.py empfaenger.csv --format klappkarte --out karten_2027
```

- `--size 7x5` (default, 178 × 127 mm), `a5` or `a6`; `--bleed` in mm (default 4).
- Export the collage at 2102 × 1500 px (7x5). You get a warning if it would be cropped or prints below 200 dpi.
- `karte.pdf` holds two flat sheets: outside (back upside down above the front) and inside (collage above text). Compare them with the printer's template; `--innen-drehen` rotates the inside sheet if the printer turns the sheet the other way.
- Optional: `unterschriften` in the config adds scanned or photographed signatures in white above the names.
- After changing texts or images, re-render with `--force`.

**Which printer?** Every card is different, so it must be sold as a *single copy*:

- **Gelato** sells folded cards [only in packs of 10 with the same design](https://support.gelato.com/en/articles/8996275-is-it-possible-to-sell-individual-cards-or-variable-card-decks). It does not fit personal maps, only 10 or more identical cards.
- **Prodigi** [fine art greetings cards](https://www.prodigi.com/products/cards-and-stationery/greetings-cards/fine-art-greetings-cards/) come as singles in 7x5", personalised inside and out, shipped worldwide. SKU `GLOBAL-GRE-MOH-7X5-DIR` is mailed from the UK straight to the recipient in an addressed envelope, `...-BLA` comes with a blank envelope. Each 7x5 card gets a `prodigi.jpg` in the layout of [their template](https://www.prodigi.com/download/templates/prodigi-greetings-card-landscape-7x5.psd): all four panels in one image, including the outside back. Upload it in their manual order form.

### 6. Order the Klappkarten at Prodigi

`prodigi_orders.py` orders one parcel with all cards and blank envelopes to your own address (`[absender]` in `klappkarte.toml`). With `DIREKT=1` Prodigi mails each card to its recipient instead; with one shipment per card that is several times more expensive (December 2026: about EUR 6.50-7.70 per card instead of EUR 1.50). Everything runs in Prodigi's sandbox (nothing printed or charged) until you add `LIVE=1`. Put the API keys into `.env` (gitignored):

```
PRODIGI_SANDBOX_KEY=...
PRODIGI_LIVE_KEY=...
```

```bash
make quote     # price; also try it with DIREKT=1
make draft     # upload the cards, create drafts
make submit    # submit the drafts; with LIVE=1 it asks for confirmation first
make status
make cancel
```

- Mix both, e.g. direct mail for the US and the parcel for everybody else: `make draft DIREKT=1 LAND=US`, then `make draft`. Cards that are in the parcel are skipped by direct mail and vice versa. Use the same options for `submit`.
- `TEST=1` uses `empfaenger_test.csv` and `karten_<year>_test/`, e.g. for one real card to yourself. `ONLY="Name"` limits any command to one recipient.
- Nobody is ordered twice: order IDs are stored in `bestellungen/` (do not delete it), and repeated commands skip finished orders.
- If a card or address changes after `draft`, `submit` refuses until you run `draft` again.

## Ordering Cards via API (Expansion Guide)

This repository includes an extensible ordering package (`ordering/`) and a CLI (`order_cards.py`) that runs in **safe dry-run mode by default** so you can inspect payloads and validate print specs before placing real orders.

### Provider Landscape (Switzerland & Europe)

| Provider | Public Self-Serve REST API? | Fulfillment / Notes | Adapter in `ordering/` |
| --- | --- | --- | --- |
| **Prodigi** | **Yes** (`v5` REST API + sandbox) | Single greeting cards mailed to the recipient, ships worldwide | [`prodigi_orders.py`](prodigi_orders.py), see section 6 |
| **Gelato** | **Yes** (`v4` Orders REST API + `orderType: "draft"`) | Folded cards only in packs of 10 identical copies; expects print-ready PDF URL | `GelatoProvider` (drafts by default) |
| **Consumer Photo Labs** (e.g. local Swiss/EU photo printers) | No (web / desktop / mobile editors; B2B partner APIs are contract-based) | Matches standard `200 × 100 mm` / `200 × 200 mm` @ 300 DPI folded-card specs | `PrintLabExportProvider` (`--provider print-lab`; validates px dimensions & writes manifest) |

*Other developer-friendly alternatives worth considering for direct-mail automation in Europe include **Stannp** (direct mail postcards/cards) and **Print.one** (automated personalized greeting cards).*

### Trying the Ordering CLI (Dry-Run)

```bash
# 1. Validate 300 DPI folded-card dimensions & inspect the export manifest
.venv-pm/bin/python order_cards.py empfaenger.example.csv \
  --cards-dir examples --skip-missing --provider print-lab

# 2. Preview the Gelato v4 draft order payload
.venv-pm/bin/python order_cards.py empfaenger.example.csv \
  --cards-dir examples --skip-missing --provider gelato \
  --asset-base-url https://cdn.example.com/cards
```

Once you have batch-rendered your own list into `karten/`, drop `--skip-missing` and point `--cards-dir karten` at your full `empfaenger.csv`.

To submit live (or sandbox) API calls, set `GELATO_API_KEY`, host the rendered artwork on a public or presigned HTTPS URL (passed via `--asset-base-url`), verify your product SKU/UID against the provider's catalog endpoint, and add `--live`.

### Where to Expand

1. **Add a new print or direct-mail service** (e.g. Stannp, Print.one, Cloudprinter, or a custom B2B lab endpoint):
   - Subclass `CardOrderProvider` in [`ordering/providers.py`](ordering/providers.py) (interface defined in [`ordering/base.py`](ordering/base.py)).
   - Implement `build_payload()` and `submit_order()`.
   - Register the class in the `PROVIDERS` dict in `ordering/providers.py` — `order_cards.py` will pick it up automatically.
2. **Add automatic artwork upload**:
   - Look for `# EXPAND HERE` in `GelatoProvider.build_payload()` to upload local JPG/PDF files to S3, Cloudflare R2, or the provider's upload endpoint and inject presigned URLs automatically.
3. **Adapt print dimensions / bleed for your chosen printer**:
   - Adjust `W, H` in `weihnachtskarte.py` (or add a PDF export helper combining `vorderseite` + `innenseite` for Gelato's single-PDF workflow).

## Project Structure

```text
prettymaps-xmas/
├── weihnachtskarte.py         # Folded 20x10 cm Christmas card generator
├── klappkarte.py              # Family photo card with personal map on the back
├── klappkarte.example.toml    # Texts and image paths for klappkarte.py
├── batch_cards.py             # Parallel CSV batch renderer (folded, A6 & Klappkarte) + validation + overview sheet
├── xmas_card.py               # A6 postcard generator + shared typography/map helpers
├── prodigi_orders.py          # Quote, draft, submit and track orders at Prodigi (sandbox by default)
├── order_cards.py             # CLI to validate specs or submit orders (dry-run by default)
├── ordering/
│   ├── __init__.py
│   ├── base.py                # Recipient, CardAssets, OrderResult, CardOrderProvider ABC
│   └── providers.py           # Gelato and generic print-lab export adapters
├── empfaenger.example.csv     # Sample Swiss recipient list (6 fictional characters at Swiss landmarks)
├── examples/
│   └── Wilhelm_Tell/          # Example rendered card (front, inside, preview)
├── fonts/                     # Bundled SIL OFL fonts (Cinzel, Cormorant Garamond, Great Vibes, Lato)
├── requirements.txt
└── .gitignore
```

## Credits & Licensing

- Map data: **© OpenStreetMap contributors** (ODbL), rendered with [`prettymaps`](https://github.com/marceloprates/prettymaps) and [`OSMnx`](https://github.com/gboeing/osmnx).
- Fonts in `fonts/` (`Cinzel`, `Cormorant Garamond`, `Great Vibes`, `Lato`): Google Fonts, licensed under the **SIL Open Font License 1.1**.
