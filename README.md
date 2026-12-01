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

Update prices is scheduled for 18:17 Bangladesh time. It starts with the current private price archive, collects into a working copy, then checks that earlier dates and retailer observations are preserved. It then hands the result to the private repository in one of two ways, chosen by the repository variable `PUBLISH_MODE`.

**`bundle` (the design to run).** The scrape job has **no credential that can write anywhere**. It packages only the files that changed (`scripts/make_bundle.py`), a second job that runs no scraper code encrypts the bundle to the private repository's public key and signs an attestation of where it came from, and publishes it as a release. The private repository pulls it (`Ingest prices`), checks the attestation, decrypts it and merges it with its own validation (`scripts/ingest_prices.py` there). A compromised dependency, shop page or workflow here can no longer write into production, and the encrypted releases are useless to anyone without the private key.

**legacy (default while `PUBLISH_MODE` is unset).** The scrape job pushes straight into the private repository with the secret `PC_GRAPH_PUSH_TOKEN`. The token is only handed to the push step, and is no longer left on disk while the scraper runs. This path exists only until the switch-over below is verified, then it is deleted.

### Switch-over (owner steps, once)

1. Make a key pair for the bundles: `age-keygen -o key.txt`. Keep `key.txt` off every repository.
2. In **Scrapers** → Settings → Secrets and variables → Actions: add the *variable* `PC_GRAPH_AGE_RECIPIENT` = the public key (`age1...`, printed by `age-keygen`).
3. In **pc-graph** → Settings → Secrets: add `PRICE_BUNDLE_AGE_KEY` = the full contents of `key.txt`.
4. Make a read-only deploy key: `ssh-keygen -t ed25519 -f deploy -N ""`. In **pc-graph** → Settings → Deploy keys add `deploy.pub` with **write access left unticked**; in **Scrapers** add the secret `PC_GRAPH_READ_KEY` = the contents of `deploy`.
5. In **Scrapers** set the variable `PUBLISH_MODE` = `bundle`, then run "Update prices" by hand and check that pc-graph's "Ingest prices" commits `Prices (ingested prices-…)`.
6. After one good scheduled day, delete the secret `PC_GRAPH_PUSH_TOKEN` (and revoke that token), then delete the legacy steps from `update-prices.yml`.
7. Protect `main` in Scrapers (Settings → Branches): require a pull request and Code Owner review, no force pushes. The attestation proves a bundle came from the workflow on `main`; this makes sure nobody can change that workflow unreviewed.
