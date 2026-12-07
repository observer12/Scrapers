from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from pcgraph.fx import refresh, snapshot
from pcgraph.store import Store


class ExchangeRateTests(unittest.TestCase):
    def test_snapshot_rejects_wrong_date_and_bad_values(self):
        today = date(2026, 11, 17)
        valid = {"date": "2026-11-16", "usd": {"bdt": 125.18, "inr": 94.1, "aed": 3.67, "sgd": 1.29, "myr": 4.12, "thb": 32.4, "aud": 1.53, "cad": 1.41, "jpy": 154.2}}
        self.assertEqual(snapshot(valid, "latest", today),
                         ("2026-11-16", {"BDT": 125.18, "INR": 94.1, "AED": 3.67, "SGD": 1.29, "MYR": 4.12, "THB": 32.4, "AUD": 1.53, "CAD": 1.41, "JPY": 154.2}))
        with self.assertRaises(ValueError):
            snapshot(valid, "2026-11-17", today)
        with self.assertRaises(ValueError):
            snapshot({**valid, "date": "2026-11-18"}, "latest", today)
        for value in (0, -1, "125", True, float("nan"), float("inf")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                snapshot({**valid, "usd": {**valid["usd"], "bdt": value}}, "latest", today)

    def test_refresh_recovers_missing_days_and_skips_unchanged_write(self):
        with TemporaryDirectory() as directory:
            store = Store(Path(directory))
            store.write_fx({"2026-11-13": {"BDT": 124, "INR": 93}})
            replies = {
                "2026-11-14": ("2026-11-14", {"BDT": 124.5, "INR": 93}),
                "latest": ("2026-11-16", {"BDT": 125, "INR": 94}),
            }
            today = date(2026, 11, 17)
            with patch("pcgraph.fx.fetch_snapshot", side_effect=lambda day, _: replies.get(day)):
                self.assertEqual(refresh(store, today, date(2026, 11, 13)), 0)
                self.assertEqual(list(store.fx()), ["2026-11-13", "2026-11-14", "2026-11-16"])
                with patch.object(store, "write_fx") as write:
                    self.assertEqual(refresh(store, today, date(2026, 11, 13)), 0)
                    write.assert_not_called()

    def test_failed_or_old_feed_keeps_the_latest_saved_rate(self):
        with TemporaryDirectory() as directory:
            store = Store(Path(directory))
            valid = {"2026-11-17": {"BDT": 125.25, "INR": 93}}
            store.write_fx(valid)
            today = date(2026, 11, 17)
            with patch("pcgraph.fx.fetch_snapshot", return_value=None), self.assertRaises(ValueError):
                refresh(store, today)
            with patch("pcgraph.fx.fetch_snapshot", return_value=("2026-11-16", {"BDT": 124, "INR": 93})):
                self.assertEqual(refresh(store, today), 0)
            self.assertEqual(store.fx(), valid)
