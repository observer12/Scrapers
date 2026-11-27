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

## Publishing

Update prices is scheduled for 18:17 Bangladesh time. It starts with the current private price archive, collects into a working copy, then checks that earlier dates and retailer observations are preserved before pushing the result. If the private branch advances during collection, the push stops. Run again from the updated baseline.
