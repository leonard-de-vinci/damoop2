"""Tests du modèle CO₂ (valeurs de référence calculées à la main)."""
from __future__ import annotations

import unittest

from cloud_costs import co2

# Azure B2s (Boavizta, France) avec un PUE de 1,185 (CCF) et le mix ADEME 2024.
B2S = co2.Co2Inputs(avg_power_w=8.17, pue=1.185, grid_kg_per_kwh=0.0519,
                    embedded_kg=18.0, lifetime_h=52560, cram_t_gb_per_s=1.25)


class TestCo2(unittest.TestCase):
    def test_csrv_e_use_and_embedded(self):
        use = 8.17 * 24 / 1000 * 1.185 * 0.0519            # 0,01206
        emb = 18.0 / 52560 * 24                              # 0,00822
        self.assertAlmostEqual(co2.server_use_kg_per_day(B2S), use)
        self.assertAlmostEqual(co2.server_embedded_kg_per_day(B2S), emb)
        self.assertAlmostEqual(co2.csrv_e(B2S), use + emb)
        # Ordre de grandeur : ~0,02 kg/jour, soit ~43 fois moins que 0,87671 (article).
        self.assertTrue(0.015 < co2.csrv_e(B2S) < 0.025)

    def test_ccom_e(self):
        self.assertAlmostEqual(co2.ccom_e(B2S), 0.001 * 1.185 * 0.0519)

    def test_cssd_e_per_day(self):
        self.assertAlmostEqual(co2.cssd_e_per_day(B2S), 1.2e-6 * 24 * 1.185 * 0.0519)

    def test_cram_e(self):
        # 1 Go lu à 1,25 Go/s = 0,8 s à 8,17 W
        self.assertAlmostEqual(co2.cram_e(B2S), 8.17 * 0.8 / 3.6e6 * 1.185 * 0.0519)

    def test_pue_scales_use_only(self):
        hi = co2.Co2Inputs(8.17, 2.37, 0.0519, 18.0, 52560, 1.25)
        self.assertAlmostEqual(co2.server_use_kg_per_day(hi), 2 * co2.server_use_kg_per_day(B2S))
        self.assertAlmostEqual(co2.server_embedded_kg_per_day(hi), co2.server_embedded_kg_per_day(B2S))

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            co2.Co2Inputs(8.17, 0.9, 0.0519, 18.0, 52560, 1.25)
        with self.assertRaises(ValueError):
            co2.Co2Inputs(8.17, 1.2, 0.0519, 18.0, 0, 1.25)


if __name__ == "__main__":
    unittest.main()
