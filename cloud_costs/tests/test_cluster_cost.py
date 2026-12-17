"""Tests du coût horizontal / vertical (cluster_cost.py)."""
from __future__ import annotations

import unittest

from cloud_costs import cluster_cost as cc
from cloud_costs import vm_catalog


def _vm(size="small", ram=4, price=0.05, disk=0, ssd=0.1):
    return {"provider": "p", "provider_name": "P", "size": size, "name": f"vm-{size}", "vcpu": 2,
            "ram_gb": ram, "price_eur_h": price, "local_disk_gb": disk,
            "block_ssd_eur_gb_month": ssd, "as_of": "2026-12-17", "mode": "api"}


class TestMemory(unittest.TestCase):
    def test_mongodb_wiredtiger_rule(self):
        self.assertEqual(cc.memoire_utilisable(4), 1.5)
        self.assertEqual(cc.memoire_utilisable(16), 7.5)
        self.assertEqual(cc.memoire_utilisable(1), 0.256)

    def test_fraction(self):
        self.assertEqual(cc.memoire_utilisable(16, "fraction", 0.25), 4)
        with self.assertRaises(ValueError):
            cc.memoire_utilisable(16, "fraction", 0)
        with self.assertRaises(ValueError):
            cc.memoire_utilisable(16, "inconnue")


class TestOption(unittest.TestCase):
    def test_cache_drives_node_count(self):
        # 4 Go -> 1,5 Go utilisable × 0,7 = 1,05 Go ; 5 Go de cache -> 5 nœuds
        o = cc.option(_vm(), cc.Besoin(5, 15, 3))
        self.assertEqual((o["noeuds"], o["limite_par"], o["strategie"]), (5, "cache", "horizontal"))
        self.assertAlmostEqual(o["cout_vm_eur_mois"], 5 * 0.05 * 730)

    def test_copies_drive_node_count(self):
        o = cc.option(_vm("large", 16, 0.2), cc.Besoin(5, 15, 3))
        self.assertEqual((o["noeuds"], o["limite_par"], o["strategie"]), (3, "copies", "vertical"))
        self.assertGreater(o["marge_cache_go"], 0)

    def test_exact_fit_does_not_add_a_node(self):
        o = cc.option(_vm(), cc.Besoin(1.05 * 4, 0, 1))
        self.assertEqual(o["noeuds"], 4)

    def test_local_disk_is_used_first(self):
        no_disk = cc.option(_vm(disk=0), cc.Besoin(1, 30, 3))
        with_disk = cc.option(_vm(disk=50), cc.Besoin(1, 30, 3))
        self.assertAlmostEqual(no_disk["ssd_en_plus_go"], 30)
        self.assertAlmostEqual(no_disk["cout_disque_eur_mois"], 3.0)
        self.assertEqual(with_disk["cout_disque_eur_mois"], 0)

    def test_bad_fill_rate(self):
        with self.assertRaises(ValueError):
            cc.option(_vm(), cc.Besoin(), remplissage=1.5)


class TestCompare(unittest.TestCase):
    def test_every_provider_has_both_strategies(self):
        opts = cc.comparer(vm_catalog.load(), cc.Besoin())
        pairs = {(o["provider"], o["strategie"]) for o in opts}
        for pid in ("azure", "aws", "gcp", "scaleway", "ovhcloud"):
            self.assertIn((pid, "horizontal"), pairs)
            self.assertIn((pid, "vertical"), pairs)
        best = cc.meilleure_par_provider(opts)
        self.assertEqual(set(best), {"azure", "aws", "gcp", "scaleway", "ovhcloud"})

    def test_sensitivity_vertical_wins_for_large_caches(self):
        sens = cc.sensibilite(vm_catalog.load(), caches_go=(5, 160))
        small = {r["provider"]: r["moins_cher"] for r in sens if r["cache_go"] == 5}
        big = {r["provider"]: r for r in sens if r["cache_go"] == 160}
        self.assertEqual(set(small.values()), {"horizontal"})
        self.assertEqual(big["ovhcloud"]["moins_cher"], "vertical")
        self.assertEqual(big["ovhcloud"]["disque_go"], 480)


if __name__ == "__main__":
    unittest.main()
