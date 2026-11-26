# pc-graph scrapers

The price scrapers behind [PC Graph](https://pc-graph.techtrapy.com): they collect GPU, CPU, RAM, SSD, motherboard and PSU prices from shops in Bangladesh, India, the UAE, Malaysia, Thailand and Singapore, and write them as JSON price files.

This repository holds **only the scraper code**. Price data lives in the private `pc-graph` repository, which is what the website reads. Nothing in this repo is price data.

This repo is public so its GitHub Actions runs are free (public repositories get unlimited Actions minutes). The code itself is all rights reserved — see LICENSE.

## Running the tests

```sh
pip install -r scraper/requirements.txt
pip install pytest
cd scraper
python -m pytest tests/ -q
```

## How prices are collected

- **Shops that answer GitHub's servers** run here on GitHub Actions. Each shop in `config/shops.yaml` has a `runner` field; shops with `runner: github` (or no runner field) run here.
- **Shops that block GitHub's servers** run on our own server instead — `scripts/run_home.sh`, started by a cron job, passes `--runner home` and reads the shops marked `runner: home` in `config/shops.yaml`.
- A run that only prints results without saving anything: `python -m pcgraph.run --dry-run` (add `--shops <id>` for one shop). There is also a manual "Scrape dry run" workflow for this.

## Shops

`config/shops.yaml` lists every shop: its region, currency, method (`sitemap`, `listing`, `products`, `shopify`, `pricelist`, `archive`) and runner. `scraper/pcgraph/` holds the readers; `scraper/tests/` holds the tests, with saved example pages under `tests/fixtures/`.

## What is not here yet

The scheduled daily run that publishes fresh prices to the website is not wired up in this repo yet — it needs a token so this repo can push price files back to the private `pc-graph` repo. Until that is decided, the daily run still lives with `pc-graph`.
