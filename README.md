# pc-graph price collection

Price collection for [PC Graph](https://pc-graph.techtrapy.com). Prices are collected for GPU, CPU, RAM, SSD, motherboard, PSU and Mac products, then written as JSON price files.

This repository holds **only the collection code**. Price data lives in the private `pc-graph` repository, which is what the website reads. Nothing in this repo is price data.

This repo is public so its GitHub Actions runs are free (public repositories get unlimited Actions minutes). The code itself is all rights reserved. See LICENSE.

## Running the tests

```sh
pip install -r scraper/requirements.txt
pip install pytest
cd scraper
python -m pytest tests/ -q
```

## Collection

Prices are collected daily. Update prices is scheduled for 18:17 Bangladesh time.

`config/shops.yaml` lists every shop. `scraper/pcgraph/` holds the collection code. `scraper/tests/` holds the tests.
