"""Tests du catalogue `providers.json` et des conversions d'unités."""
from __future__ import annotations

import copy
import unittest

from cloud_costs import catalog


def _measure(value, unit="u", mode="api"):
    return {"value": value, "unit": unit, "source": "https://example.org", "date": "2026-11-13",
            "mode": mode}


def _provider(pid="p1", price_h=0.04):
    consts = {name: _measure(1.0) for name in catalog.MODEL_CONSTANTS + catalog.EXTRA_FIELDS}
    consts["vm_price_eur_hour"] = _measure(price_h, "EUR/h")
    consts["cssdF"] = _measure(round(price_h * 24, 6), "EUR/day/server")
    return {"id": pid, "name": pid, "region": "fr", "sovereignty": {},
            "reference_vm": {"type": "x", "vcpu": 2, "ram_gb": 4}, "constants": consts}


def _catalog(*providers):
    return {"conventions": {"currency": "EUR", "hours_per_month": 730},
            "providers": list(providers) or [_provider()]}


class TestConversions(unittest.TestCase):
    def test_hourly_to_daily(self):
        self.assertAlmostEqual(catalog.hourly_to_daily(0.0448), 1.0752)

    def test_monthly_to_daily_uses_730h(self):
        # Azure B2s de serverInfo.json : 32,6861 €/mois
        self.assertAlmostEqual(catalog.monthly_to_daily(32.6861), 32.6861 / 730 * 24)
        self.assertAlmostEqual(catalog.monthly_to_daily(730), 24)

    def test_usd_to_eur(self):
        self.assertAlmostEqual(catalog.usd_to_eur(0.0425, 0.9048), 0.038454)
        with self.assertRaises(ValueError):
            catalog.usd_to_eur(1, 0)


class TestValidate(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(catalog.validate(_catalog()), [])

    def test_cssdf_must_match_hourly_price(self):
        prov = _provider()
        prov["constants"]["cssdF"]["value"] = 2.0
        errors = catalog.validate(_catalog(prov))
        self.assertTrue(any("cssdF" in e for e in errors), errors)

    def test_missing_constant(self):
        prov = _provider()
        del prov["constants"]["ccomF"]
        self.assertTrue(any("ccomF" in e for e in catalog.validate(_catalog(prov))))

    def test_null_value_needs_estimate_and_note(self):
        prov = _provider()
        prov["constants"]["cramT"] = _measure(None, mode="api")
        errors = catalog.validate(_catalog(prov))
        self.assertTrue(any("estimate" in e for e in errors), errors)
        self.assertTrue(any("note" in e for e in errors), errors)

    def test_bad_mode_and_duplicates(self):
        p1 = _provider()
        p1["constants"]["ccomF"]["mode"] = "guess"
        errors = catalog.validate(_catalog(p1, copy.deepcopy(p1)))
        self.assertTrue(any("invalide" in e for e in errors))
        self.assertTrue(any("double" in e for e in errors))

    def test_conventions(self):
        cat = _catalog()
        cat["conventions"]["hours_per_month"] = 720
        self.assertTrue(catalog.validate(cat))


class TestShippedCatalog(unittest.TestCase):
    """Le brouillon livré doit rester valide."""

    def test_providers_json_is_valid(self):
        cat = catalog.load_catalog()
        self.assertEqual(catalog.validate(cat), [])
        ids = {p["id"] for p in cat["providers"]}
        self.assertTrue({"azure", "aws", "gcp", "scaleway", "ovhcloud"} <= ids)

    def test_constants_for(self):
        cat = catalog.load_catalog()
        consts = catalog.constants_for(cat, "scaleway")
        self.assertEqual(set(consts), set(catalog.MODEL_CONSTANTS))
        self.assertEqual(consts["ccomF"], 0)


if __name__ == "__main__":
    unittest.main()
