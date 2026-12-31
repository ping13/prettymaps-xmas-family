.DELETE_ON_ERROR:
SHELL := bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help
# Same input gives byte-identical cards, so that existing drafts at Prodigi stay valid after re-rendering
export PYTHONHASHSEED := 0

# Override on the command line, e.g. `make cards SIZE=a5` or `make card NAME="Heidi Meier"`
# TEST=1 uses a second list (e.g. only yourself) and its own output folder
TEST     ?=
CSV      ?= $(if $(TEST),empfaenger_test.csv,empfaenger.csv)
CONFIG   ?= klappkarte.toml
YEAR     ?= $(shell sed -n 's/^jahr *= *\([0-9]*\).*/\1/p' $(CONFIG) 2>/dev/null)
# PLATZHALTER=1 uses the drawn snowman family instead of your two images, into a separate folder
PLATZHALTER ?=
OUT      ?= karten_$(YEAR)$(if $(TEST),_test)$(if $(PLATZHALTER),_platzhalter)
SIZE     ?= 7x5
BLEED    ?= 4
RADIUS   ?= 650
JOBS     ?= 3
NAME     ?= Wilhelm Tell
ANREDE   ?=
ADDRESS  ?= Bundesplatz 2, 3000 Bern, Schweiz
SHIPPING ?= standard
ONLY     ?=
# Cards go in one parcel to [absender] in CONFIG. DIREKT=1 mails each card to its recipient (expensive).
# LAND=CH,DE limits to these countries
DIREKT   ?=
LAND     ?=
# LIVE=1 uses the real Prodigi account; without it everything runs in the free sandbox
LIVE     ?=

VENV     := .venv-pm
PY       := $(VENV)/bin/python
READY    := $(VENV)/.installed
LAYOUT   := --size $(SIZE) --bleed $(BLEED) --radius $(RADIUS)
DUMMY    := $(if $(PLATZHALTER),--platzhalter)
# every image in fotos/, with spaces in file names escaped for make
PHOTOS   := $(shell find fotos -type f ! -name '*_vorschau*' ! -name '.*' 2>/dev/null | sed 's/ /\\ /g')
CODE     := klappkarte.py verbindungskarte.py weihnachtskarte.py xmas_card.py
SHEET    := $(OUT)/uebersicht.jpg

.PHONY: help
help: ## show help for all targets
	@echo "Christmas cards: photo, collage, text and a personal map"
	@awk 'BEGIN {FS = ":.*## "}; \
		/^### / {printf "\n\033[1;33m%s\033[0m\n", substr($$0, 5)}; \
		/^[a-zA-Z0-9_.-]+:.*## / {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}' \
		$(MAKEFILE_LIST)
	@echo
	@echo "Settings: CSV=$(CSV) CONFIG=$(CONFIG) OUT=$(OUT) SIZE=$(SIZE) BLEED=$(BLEED) RADIUS=$(RADIUS) JOBS=$(JOBS)"

### Setup
.PHONY: setup init
setup: $(READY) ## install Python packages into .venv-pm

$(READY): requirements.txt
	test -x $(PY) || uv venv $(VENV) --python 3.12
	uv pip install --python $(PY) -r requirements.txt
	touch $@

init: ## create your private address list, config and fotos/ (never overwrites)
	mkdir -p fotos
	test -e empfaenger.csv || cp empfaenger.example.csv empfaenger.csv
	test -e klappkarte.toml || cp klappkarte.example.toml klappkarte.toml

### Check
.PHONY: demo validate layout card
demo: $(READY) ## render the example card (drawn images, invented names)
	$(PY) klappkarte.py --config examples/klappkarte/beispiel.toml $(LAYOUT) --anrede "Lieber Wilhelm" --out out_klappkarte_demo
	$(PY) karte_3d.py out_klappkarte_demo

validate: $(READY) $(CSV) ## check the address list, renders nothing
	$(PY) batch_cards.py "$(CSV)" --validate-only

layout: $(READY) $(CONFIG) ## test the layout with the snowman family instead of your images
	$(PY) klappkarte.py --config "$(CONFIG)" $(LAYOUT) --platzhalter --out out_klappkarte_layout

card: $(READY) $(CONFIG) ## render one card: NAME="..." ANREDE="Liebe ..." ADDRESS="street, zip town, country"
	$(PY) klappkarte.py --config "$(CONFIG)" $(LAYOUT) $(DUMMY) --name "$(NAME)" $(if $(ANREDE),--anrede "$(ANREDE)") --address "$(ADDRESS)" --out out_klappkarte
	$(PY) karte_3d.py out_klappkarte

### Cards
.PHONY: cards show 3d FORCE
cards: $(SHEET) ## render all missing or outdated cards (PLATZHALTER=1: snowman images)
	@echo "All cards are up to date: $(SHEET)"

show: $(SHEET) ## render if needed, then open the overview of all maps
	open $(SHEET)

3d: $(SHEET) ## write a 3D view (HTML) of each card as printed, then open the list
	$(PY) karte_3d.py $(OUT) --index
	open $(OUT)/karten_3d.html

# Always runs, but batch_cards.py skips finished cards, so this only renders what is missing.
# (Relying on file times is not safe here: macOS make 3.81 compares whole seconds only.)
$(SHEET): $(OUT)/.inputs FORCE
	$(PY) batch_cards.py "$(CSV)" --format klappkarte --config "$(CONFIG)" $(LAYOUT) $(DUMMY) --out $(OUT) --jobs $(JOBS)

# Addresses, texts, images, code or settings changed: mark every existing card as outdated.
$(OUT)/.inputs: $(CSV) $(CONFIG) $(PHOTOS) $(CODE) $(OUT)/.settings | $(READY)
	$(PY) batch_cards.py "$(CSV)" --validate-only
	rm -f $(OUT)/*/karte.pdf $(OUT)/*/seite4.jpg
	touch $@

$(OUT)/.settings: FORCE
	@mkdir -p $(OUT)
	@echo '$(CSV) $(CONFIG) $(LAYOUT) $(DUMMY)' | cmp -s - $@ || echo '$(CSV) $(CONFIG) $(LAYOUT) $(DUMMY)' > $@

$(CSV) $(CONFIG):
	@echo "$@ not found. Run 'make init' first, then edit the file." >&2; exit 1

### Order at Prodigi (sandbox unless LIVE=1; one parcel to you, DIREKT=1: direct mail)
.PHONY: quote draft submit status cancel
ORDER = $(PY) prodigi_orders.py $(1) "$(CSV)" --cards-dir $(OUT) --shipping $(SHIPPING) \
	$(if $(ONLY),--only "$(ONLY)") $(if $(LAND),--countries "$(LAND)") \
	--config "$(CONFIG)" $(if $(DIREKT),--direct) $(if $(LIVE),--live)

quote: $(READY) $(CSV) ## 1. show the price, orders nothing
	$(call ORDER,quote)

draft: $(SHEET) ## 2. upload the cards and create a draft order (free)
	$(call ORDER,draft)

submit: $(READY) $(CSV) ## 3. submit the draft; LIVE=1 asks first, then costs money
	$(call ORDER,submit)

status: $(READY) $(CSV) ## show the state of all orders
	$(call ORDER,status)

cancel: $(READY) $(CSV) ## cancel drafts and orders that are not printed yet
	$(call ORDER,cancel)

### Other designs
.PHONY: folded a6
folded: $(READY) $(CSV) ## 20 x 10 cm card with the map on the front
	$(PY) batch_cards.py "$(CSV)" --format folded --out karten_folded --jobs $(JOBS)

a6: $(READY) $(CSV) ## A6 postcard with the map in a bauble
	$(PY) batch_cards.py "$(CSV)" --format a6 --out karten_a6 --jobs $(JOBS)

### Maintenance
.PHONY: test clean
test: $(READY) ## run the automated tests
	$(PY) -m unittest discover -s tests

clean: ## delete the rendered cards in OUT and the test cards
	rm -rf out_klappkarte out_klappkarte_layout out_klappkarte_demo
	if [ -e "$(OUT)/.settings" ]; then rm -rf "$(OUT)"; fi
