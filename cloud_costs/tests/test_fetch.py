"""Tests hors ligne des analyseurs de réponses d'API (fixtures relevées le 2026-11-13).

Lancer : python -m unittest discover -s cloud_costs/tests -t .
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from cloud_costs import fetch_aws, fetch_azure, fetch_carbon, fetch_ovh, fetch_scaleway

FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class TestAdeme(unittest.TestCase):
    def test_latest_valid_consumption_mix(self):
        result = fetch_carbon.parse_ademe_mix(_load("ademe_mix.json"))
        self.assertEqual(result["year"], 2024)
        self.assertAlmostEqual(result["kgco2e_per_kwh"], 0.0519)
        self.assertAlmostEqual(result["gco2e_per_kwh"], 51.9)

    def test_archived_and_other_lines_ignored(self):
        payload = {"results": [line for line in _load("ademe_mix.json")["results"]
                               if line["Statut_de_l'élément"] != "Valide générique"]}
        with self.assertRaises(ValueError):
            fetch_carbon.parse_ademe_mix(payload)


class TestBoavizta(unittest.TestCase):
    def test_b2s(self):
        result = fetch_carbon.parse_boavizta_instance(_load("boavizta_b2s.json"))
        self.assertAlmostEqual(result["avg_power_w"], 8.167, places=3)
        self.assertEqual(result["embedded_kgco2e_lifetime"], 18.0)
        self.assertEqual(result["lifetime_hours"], 52560.0)
        # 18 kg sur 6 ans -> environ 8,2 g par jour
        self.assertAlmostEqual(result["embedded_kgco2e_per_day"], 18 / 52560 * 24)
        self.assertEqual(result["vcpu"], 2.0)


class TestGcpRegionCarbon(unittest.TestCase):
    def test_paris(self):
        text = (FIXTURES / "gcp_region_carbon_2025.csv").read_text(encoding="utf-8")
        result = fetch_carbon.parse_gcp_region_carbon(text, "europe-west9")
        self.assertEqual(result["location"], "Paris")
        self.assertAlmostEqual(result["google_cfe"], 0.96)
        self.assertAlmostEqual(result["grid_gco2e_per_kwh"], 15.83)

    def test_unknown_region(self):
        text = (FIXTURES / "gcp_region_carbon_2025.csv").read_text(encoding="utf-8")
        with self.assertRaises(ValueError):
            fetch_carbon.parse_gcp_region_carbon(text, "mars-north1")


class TestScaleway(unittest.TestCase):
    def test_money(self):
        self.assertAlmostEqual(fetch_scaleway.money_to_float({"units": 1, "nanos": 500000000}), 1.5)
        self.assertAlmostEqual(fetch_scaleway.money_to_float({"nanos": 39449000}), 0.039449)

    def test_select_reference_vm(self):
        rows = fetch_scaleway.select_instances(_load("scaleway_instances.json")["products"],
                                               ["basic3-x2c-4g"])
        self.assertEqual(len(rows), 1)
        vm = rows[0]
        self.assertEqual(vm["type"], "BASIC3-X2C-4G")
        self.assertAlmostEqual(vm["price_eur_hour"], 0.039449)
        self.assertEqual(vm["vcpu"], 2)
        self.assertEqual(vm["ram_gib"], 4.0)
        self.assertAlmostEqual(vm["public_bandwidth_gbps"], 0.35)


class TestAzure(unittest.TestCase):
    def test_linux_line_selected(self):
        items = _load("azure_b2s.json")["Items"]   # une ligne Windows + une ligne Linux
        vm = fetch_azure.select_linux_on_demand(items, "Standard_B2s")
        self.assertAlmostEqual(vm["price_eur_hour"], 0.0424)
        self.assertEqual(vm["currency"], "EUR")

    def test_ambiguous_raises(self):
        items = _load("azure_b2s.json")["Items"]
        with self.assertRaises(ValueError):
            fetch_azure.select_linux_on_demand(items + items, "Standard_B2s")

    def test_filter(self):
        self.assertIn("armSkuName eq 'Standard_B2s'", fetch_azure.vm_filter("francecentral", "Standard_B2s"))


class TestAws(unittest.TestCase):
    def _rows(self, name):
        with open(FIXTURES / name, encoding="utf-8", newline="") as fh:
            return list(fetch_aws.read_offer_rows(fh))

    def test_linux_on_demand_only(self):
        # La fixture contient aussi les lignes Windows, RHEL, réservées, dédiées… de t3a.medium.
        result = fetch_aws.select_ec2(self._rows("aws_ec2_sample.csv"), ["t3a.medium"])
        vm = result["instances"]["t3a.medium"]
        self.assertAlmostEqual(vm["price_usd_hour"], 0.0425)
        self.assertEqual(vm["vcpu"], 2)
        self.assertAlmostEqual(result["ebs_gp3"]["price_usd_gb_month"], 0.0928)

    def test_egress_tiers(self):
        tiers = fetch_aws.select_egress(self._rows("aws_transfer_sample.csv"))
        self.assertEqual([t["price_usd_gb"] for t in tiers], [0.09, 0.085, 0.07, 0.05])
        self.assertIsNone(tiers[-1]["to_gb"])


class TestOvh(unittest.TestCase):
    def setUp(self):
        self.addons = fetch_ovh.index_addons(_load("ovh_catalog.json"))

    def test_instance_price_factor(self):
        vm = fetch_ovh.parse_instance(self.addons, "c3-4")
        self.assertAlmostEqual(vm["price_eur_hour"], 0.0457)  # 4570000 / 1e8
        self.assertEqual((vm["vcpu"], vm["ram_gb"]), (2, 4))
        self.assertEqual(vm["local_disk_gb"], 50)

    def test_volume_monthly(self):
        vol = fetch_ovh.parse_volume(self.addons, "high-speed-gen2")
        self.assertAlmostEqual(vol["eur_per_gib_month"], 0.08687)

    def test_egress_included(self):
        self.assertEqual(fetch_ovh.parse_egress(self.addons),
                         {"eur_per_gib": 0.0, "display": "included"})


if __name__ == "__main__":
    unittest.main()
