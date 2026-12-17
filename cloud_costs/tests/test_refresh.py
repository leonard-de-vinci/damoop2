"""Tests hors ligne du catalogue de VM et du rafraîchissement des prix.

Lancer : python -m unittest discover -s cloud_costs/tests -t .
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cloud_costs import build_providers, fetch_ecb, refresh, vm_catalog

FIXTURES = Path(__file__).with_name("fixtures")


def _rows():
    return vm_catalog.load()


class TestVmCatalog(unittest.TestCase):
    def test_shipped_csv_is_valid(self):
        rows = _rows()
        self.assertEqual(vm_catalog.validate(rows), [])
        sizes = vm_catalog.by_provider(rows)
        for pid in ("azure", "aws", "gcp", "scaleway", "ovhcloud"):
            self.assertEqual(set(sizes[pid]), {"small", "large"}, pid)

    def test_roundtrip(self):
        rows = _rows()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "c.csv"
            vm_catalog.save(rows, path)
            self.assertEqual(vm_catalog.load(path), rows)

    def test_to_eur(self):
        self.assertEqual(vm_catalog.to_eur(0.1, "EUR", None), 0.1)
        self.assertAlmostEqual(vm_catalog.to_eur(0.0425, "USD", 0.904814), 0.038455)
        with self.assertRaises(ValueError):
            vm_catalog.to_eur(0.1, "USD", None)

    def test_validate_detects_errors(self):
        rows = _rows()
        rows[0]["price_eur_h"] = 9.0          # incohérent avec price_h
        rows[1]["size"] = "small"             # deux « small » pour azure
        rows[2]["mode"] = "magic"
        errors = "\n".join(vm_catalog.validate(rows))
        self.assertIn("conversion", errors)
        self.assertIn("deux VM", errors)
        self.assertIn("mode", errors)


class TestEcb(unittest.TestCase):
    def test_parse_usd(self):
        xml = (b"<?xml version='1.0'?><gesmes:Envelope xmlns:gesmes='http://www.gesmes.org/xml/2002-08-01' "
               b"xmlns='http://www.ecb.int/vocabulary/2002-08-01/eurofxref'><Cube><Cube time='2026-12-16'>"
               b"<Cube currency='USD' rate='1.0704'/><Cube currency='JPY' rate='160.1'/></Cube></Cube>"
               b"</gesmes:Envelope>")
        got = fetch_ecb.parse_usd(xml)
        self.assertEqual(got["date"], "2026-12-16")
        self.assertAlmostEqual(got["eur_per_usd"], round(1 / 1.0704, 6))


def _fx():
    return {"eur_per_usd": 0.9, "usd_per_eur": 1.1111, "date": "2026-12-16"}


def _fixed(prices: dict[str, float], currency: str = "EUR", **extra):
    def fetcher(names, region):
        return {n: {"price_h": prices[n], "currency": currency, "source": "test://api", **extra}
                for n in names if n in prices}
    return fetcher


class TestRefresh(unittest.TestCase):
    def setUp(self):
        self.rows = _rows()
        self.fetchers = {
            "azure": _fixed({"Standard_B2s": 0.05, "Standard_D4as_v5": 0.1813}),
            "aws": _fixed({"t3a.medium": 0.05, "m6i.xlarge": 0.25}, currency="USD"),
            "scaleway": _fixed({"BASIC3-X2C-4G": 0.039449}),            # large introuvable
            "ovhcloud": mock.Mock(side_effect=TimeoutError("API muette")),
        }

    def _run(self, **kw):
        return refresh.refresh(self.rows, fetchers=self.fetchers, fx_fetcher=_fx,
                               today="2026-12-17", **kw)

    def _change(self, report, name):
        return next(c for c in report["changes"] if c["name"] == name)

    def test_statuses(self):
        new, report = self._run()
        st = {c["name"]: c["status"] for c in report["changes"]}
        self.assertEqual(st["Standard_B2s"], "updated")
        self.assertEqual(st["Standard_D4as_v5"], "unchanged")
        self.assertEqual(st["BASIC3-X4C-16G"], "missing")
        self.assertEqual(st["c3-4"], "failed")
        self.assertEqual(st["e2-medium"], "manual")
        self.assertIn("API muette", self._change(report, "c3-4")["detail"])
        self.assertEqual(vm_catalog.validate(new), [])

    def test_updated_row_gets_price_date_and_source(self):
        new, _ = self._run()
        b2s = next(r for r in new if r["name"] == "Standard_B2s")
        self.assertEqual((b2s["price_h"], b2s["price_eur_h"], b2s["as_of"], b2s["source"]),
                         (0.05, 0.05, "2026-12-17", "test://api"))

    def test_failed_provider_keeps_old_values(self):
        new, _ = self._run()
        for old, cur in zip(self.rows, new):
            if cur["provider"] == "ovhcloud":
                self.assertEqual(old, cur)

    def test_usd_converted_with_new_rate(self):
        new, report = self._run()
        aws = next(r for r in new if r["name"] == "m6i.xlarge")
        self.assertEqual(aws["eur_per_usd"], 0.9)
        self.assertAlmostEqual(aws["price_eur_h"], 0.225)
        gcp = next(r for r in new if r["name"] == "e2-medium")       # manuel, mais reconverti
        self.assertAlmostEqual(gcp["price_eur_h"], round(0.038866 * 0.9, 6))
        self.assertEqual(gcp["as_of"], "2026-11-13")
        self.assertIn("taux de change", self._change(report, "e2-medium")["detail"])

    def test_skip(self):
        new, report = self._run(skip=["aws"])
        self.assertEqual(self._change(report, "t3a.medium")["status"], "skipped")
        self.fetchers["aws"] = mock.Mock()
        self._run(skip=["aws"])
        self.fetchers["aws"].assert_not_called()

    def test_fx_failure_keeps_old_rate(self):
        def boom():
            raise OSError("BCE indisponible")
        _, report = refresh.refresh(self.rows, fetchers=self.fetchers, fx_fetcher=boom,
                                    today="2026-12-17")
        self.assertEqual(report["fx"]["status"], "failed")
        self.assertEqual(report["fx"]["eur_per_usd"], 0.904814)

    def test_input_rows_not_modified(self):
        before = json.dumps(self.rows, sort_keys=True)
        self._run()
        self.assertEqual(json.dumps(self.rows, sort_keys=True), before)

    def test_run_writes_files_consistently(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            csv_path, report_path, json_path = tmp / "c.csv", tmp / "r.json", tmp / "p.json"
            vm_catalog.save(self.rows, csv_path)
            with mock.patch.object(build_providers, "write",
                                   side_effect=lambda rows: build_providers.build(rows)) as w:
                report = refresh.run(csv_path=csv_path, report_path=report_path,
                                     fetchers=self.fetchers, fx_fetcher=_fx, today="2026-12-17")
                w.assert_called_once()
            self.assertEqual(json.loads(report_path.read_text())["date"], "2026-12-17")
            saved = vm_catalog.load(csv_path)
            self.assertEqual(next(r for r in saved if r["name"] == "Standard_B2s")["price_h"], 0.05)
            self.assertEqual(report["summary"]["failed"], 2)
            self.assertFalse(json_path.exists())

    def test_format_report(self):
        _, report = self._run()
        text = refresh.format_report(report)
        self.assertIn("Standard_B2s", text)
        self.assertIn("échec", text)


class TestFetcherAdapters(unittest.TestCase):
    """Les adaptateurs lisent les extraits réels d'API enregistrés dans fixtures/."""

    def test_azure(self):
        data = json.loads((FIXTURES / "azure_b2s.json").read_text())
        with mock.patch.object(refresh.fetch_azure, "iter_items", return_value=iter(data["Items"])):
            got = refresh.fetch_azure_prices(["Standard_B2s"], "francecentral")
        self.assertEqual(got["Standard_B2s"]["currency"], "EUR")
        self.assertGreater(got["Standard_B2s"]["price_h"], 0)

    def test_ovh(self):
        data = json.loads((FIXTURES / "ovh_catalog.json").read_text())
        with mock.patch.object(refresh.fetch_ovh, "fetch_catalog", return_value=data):
            got = refresh.fetch_ovh_prices(["c3-4", "b3-16", "inexistante"], "GRA11")
        self.assertEqual(got["c3-4"]["price_h"], 0.0457)
        self.assertEqual(got["b3-16"]["local_disk_gb"], 100)
        self.assertNotIn("inexistante", got)

    def test_scaleway(self):
        data = json.loads((FIXTURES / "scaleway_instances.json").read_text())
        with mock.patch.object(refresh.fetch_scaleway, "iter_products",
                               return_value=iter(data["products"])):
            got = refresh.fetch_scaleway_prices(["BASIC3-X2C-4G"], "fr-par-1")
        self.assertEqual(got["BASIC3-X2C-4G"]["price_h"], 0.039449)

    def test_aws(self):
        path = FIXTURES / "aws_ec2_sample.csv"
        with mock.patch.object(refresh.fetch_aws, "_open",
                               side_effect=lambda offer, local: open(path, encoding="utf-8", newline="")):
            got = refresh.fetch_aws_prices(["t3a.medium"], "eu-west-3")
        self.assertEqual(got["t3a.medium"]["currency"], "USD")
        with self.assertRaises(ValueError):
            refresh.fetch_aws_prices(["t3a.medium"], "us-east-1")


class TestBuildFromCsv(unittest.TestCase):
    def test_prices_come_from_csv(self):
        rows = _rows()
        rows[0]["price_h"] = rows[0]["price_eur_h"] = 0.05     # azure small
        data = build_providers.build(rows)
        az = next(p for p in data["providers"] if p["id"] == "azure")
        self.assertEqual(az["constants"]["vm_price_eur_hour"]["value"], 0.05)
        self.assertAlmostEqual(az["constants"]["cssdF"]["value"], 1.2)
        self.assertEqual(az["nosql_vm"]["type"], "Standard_D4as_v5")

    def test_missing_size_is_an_error(self):
        rows = [r for r in _rows() if not (r["provider"] == "gcp" and r["size"] == "large")]
        with self.assertRaises(ValueError):
            build_providers.build(rows)


if __name__ == "__main__":
    unittest.main()
