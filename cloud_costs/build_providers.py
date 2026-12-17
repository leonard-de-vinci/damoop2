"""Construit `providers.json` à partir de `catalogue_vm.csv` et des valeurs relevées.

[Axe Cloud] Deux sources :
* les **VM et leurs prix** viennent de `catalogue_vm.csv`, mis à jour par
  `python -m cloud_costs.refresh` (API des providers) ;
* les **autres valeurs** (trafic sortant, SSD, débits, PUE, CO₂, souveraineté) sont dans
  PROVIDERS ci-dessous, relevées le 2026-11-13 d'après les fiches
  documentation/04-axe-cloud/hebergeurs/<hebergeur>.md.

Ce script :
* convertit les prix USD en EUR au taux BCE du catalogue ;
* calcule `cssdF` = prix horaire de la petite VM × 24 ;
* calcule les constantes CO₂ avec `co2.py` (ADR 0003) ;
* écrit `providers.json` et vérifie qu'il est valide.

Usage :
    python -m cloud_costs.build_providers
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from cloud_costs import catalog, co2, vm_catalog

DATE = "2026-11-13"  # date du relevé des valeurs saisies dans PROVIDERS
EUR_PER_USD = round(1 / 1.1052, 6)  # BCE, 2026-11-13 : 1 EUR = 1,1052 USD (si le CSV n'en donne pas)
ECB_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
REPORT_PATH = Path(__file__).with_name("last_refresh.json")  # écrit par refresh.py

ADEME = {"value": 0.0519, "url": "https://data.ademe.fr/data-fair/api/v1/datasets/base-carboner/lines",
         "note": "ADEME Base Carbone, id 43642, « 2024 - mix moyen », consommation, ACV ; "
                 "identique pour les 5 régions (toutes en France)"}
BOAVIZTA_URL = "https://api.boavizta.org/v1/cloud/instance"
LIFETIME_H = 52560  # Boavizta, 6 ans
CCF_URL = "https://github.com/cloud-carbon-footprint/cloud-carbon-footprint"
CRAM_T = 1.25  # Go/s : aucune mesure par hébergeur, valeur de l'article conservée

# Constantes de l'article (DataModelCost.java), gardées pour le mode « article ».
LEGACY = {"cramT": 1.25, "ccomT": 1, "cssdT": 0.325, "cramE": 0.028, "ccomE": 0.011,
          "cssdE": 0.0031, "csrvE": 0.87671, "ccomF": 0.019, "cssdF": 0.8543}

AZ = "https://prices.azure.com/api/retail/prices"
AWS = "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/{}/current/eu-west-3/index.csv"
SCW = "https://api.scaleway.com/product-catalog/v2alpha1/public-catalog/products"
OVH = "https://eu.api.ovh.com/v1/order/catalog/public/cloud?ovhSubsidiary=FR"
GCP_VM = "https://cloud.google.com/products/compute/pricing/general-purpose"

# Chaque valeur : (valeur, source, mode[, note]). Prix en EUR sauf clé *_usd.
PROVIDERS: list[dict[str, Any]] = [
    {
        "id": "azure", "name": "Microsoft Azure", "region": "francecentral",
        "vm": {"class": "burstable",
               "note": "Même VM que serverInfo.json. Variante vCPU dédiés : Standard_D2als_v6, 0,0847 €/h"},
        "egress_eur_gb": (0.0781, AZ, "api", "après 100 Go/mois gratuits ; 0,087 USD"),
        "ssd_eur_gb_month": (0.0741, AZ, "api", "Standard SSD (E4 32 Gio = 2,3699 €)"),
        "ccom_t": (None, None, "estimate", "bande passante de la B2s non publiée dans la doc consultée"),
        "cssd_t": (None, None, "estimate", "plafonds du disque E4 non vérifiés"),
        "pue": (1.16, "https://datacenters.microsoft.com/sustainability/efficiency/", "page",
                "zone EMEA, exercice FY25 ; pas de valeur France"),
        "boavizta": ("azure", "standard_b2s", 8.17, 18.0),
        "sovereignty": {"hq": "États-Unis (Microsoft Corp.)", "cloud_act": True, "secnumcloud": False,
                        "note": "Bleu (Orange/Capgemini) en cours de qualification, objectif fin 2026"},
    },
    {
        "id": "aws", "name": "Amazon Web Services", "region": "eu-west-3",
        "vm": {"class": "burstable"},
        "egress_usd_gb": (0.09, AWS.format("AWSDataTransfer"), "api", "après 100 Go/mois gratuits"),
        "ssd_usd_gb_month": (0.0928, AWS.format("AmazonEC2"), "api", "EBS gp3, 3000 IOPS / 125 Mio/s inclus"),
        "ccom_t": (5 / 8, AWS.format("AmazonEC2"), "api", "« Up to 5 Gigabit » : plafond en rafale"),
        "cssd_t": (125 * 1.048576 / 1000, "https://docs.aws.amazon.com/ebs/latest/userguide/general-purpose.html",
                   "page", "gp3 de base : 125 Mio/s"),
        "pue": (1.35, "https://sustainability.aboutamazon.com/products-services/aws-cloud", "page",
                "région Paris, 2025"),
        "boavizta": ("aws", "t3a.medium", 6.89, 14.0),
        "sovereignty": {"hq": "États-Unis (Amazon.com, Inc.)", "cloud_act": True, "secnumcloud": False,
                        "note": "AWS European Sovereign Cloud en Allemagne, pas en France"},
    },
    {
        "id": "gcp", "name": "Google Cloud", "region": "europe-west9",
        "vm": {"class": "shared-core",
               "note": "2 vCPU partagés, 1 vCPU soutenu au total"},
        "egress_usd_gb": (0.12, "https://cloud.google.com/vpc/network-pricing", "page",
                          "niveau Premium, sans franchise depuis Paris ; Standard : 0,085 USD après 200 Gio"),
        "ssd_usd_gb_month": (0.116, GCP_VM, "page", "pd-balanced (SSD) ; pd-ssd : 0,197 USD"),
        "ccom_t": (2 / 8, "https://cloud.google.com/compute/docs/general-purpose-machines", "page",
                   "jusqu'à 2 Gbit/s en sortie"),
        "cssd_t": (146 * 1.048576 / 1000, "https://cloud.google.com/compute/docs/disks/performance", "page",
                   "pd-balanced 20 Gio : ~146 Mio/s"),
        "pue": (1.09, "https://datacenters.google/efficiency/", "page",
                "moyenne flotte 2025 ; aucun PUE publié pour Paris"),
        "boavizta": ("gcp", "e2-medium", 6.54, 26.0),
        "sovereignty": {"hq": "États-Unis (Alphabet Inc.)", "cloud_act": True, "secnumcloud": False,
                        "note": "S3NS (Thales) : offre PREMI3NS qualifiée SecNumCloud 3.2, distincte de GCP"},
    },
    {
        "id": "scaleway", "name": "Scaleway", "region": "fr-par-1",
        "vm": {"class": "shared-vcpu"},
        "egress_eur_gb": (0.0, "https://www.scaleway.com/en/pricing/virtual-instances/", "page",
                          "trafic sortant des Instances inclus, illimité"),
        "ssd_eur_gb_month": (0.0949, SCW, "api", "Block Storage 5K : 0,000130 €/Go/h"),
        "ccom_t": (0.35 / 8, SCW, "api", "350 Mbit/s, public comme interne"),
        "cssd_t": (0.131, "https://api.scaleway.com/instance/v1/zones/fr-par-1/products/servers", "api",
                   "block_bandwidth de l'instance : 131 072 000 o/s"),
        "pue": (1.45, "https://www.scaleway.com/en/environmental-leadership/", "page",
                "DC2 (fr-par-1), 2024 ; DC5 : 1,25"),
        "boavizta": ("scaleway", "play2-nano", 7.84, 12.0),
        "boavizta_note": "Hypothèse : BASIC3 absent de Boavizta, proxy play2-nano (2 vCPU / 4 Go)",
        "sovereignty": {"hq": "France (groupe iliad)", "cloud_act": False, "secnumcloud": False,
                        "note": "qualification SecNumCloud en cours (jalon J0)"},
    },
    {
        "id": "ovhcloud", "name": "OVHcloud", "region": "GRA11",
        "vm": {"class": "compute",
               "note": "plus petite Gen 3 en 2 vCPU / 4 Go ; usage général équivalent : b3-8 (8 Go)"},
        "egress_eur_gb": (0.0, OVH, "api", "trafic sortant inclus et illimité (hors Asie-Pacifique)"),
        "ssd_eur_gb_month": (0.08687, OVH, "api", "High Speed Gen2 : 0,000119 €/Go/h"),
        "ccom_t": (4 / 8, OVH, "api", "réseau privé vRack jusqu'à 4 Gbit/s ; public 250 Mbit/s non garanti"),
        "cssd_t": (50 * 1.048576 / 1000, "https://www.ovhcloud.com/fr/public-cloud/prices/", "page",
                   "Block High Speed Gen2, 50 Mio/s entre 10 et 100 Go"),
        "pue": (1.21, "https://www.ovhcloud.com/sites/default/files/external_files/kpis_fy25.pdf", "page",
                "Gravelines, exercice 2025"),
        "boavizta": ("ovhcloud", "c3-4", 6.03, 15.0),
        "sovereignty": {"hq": "France (Roubaix)", "cloud_act": False, "secnumcloud": False,
                        "note": "Public Cloud non qualifié ; offres qualifiées : Hosted Private Cloud "
                                "VMware, Bare Metal Pod, SNC Cloud Platform"},
    },
]


def _m(value, unit, source, mode, note=None, date=DATE):
    out = {"value": value, "unit": unit, "source": source, "date": date, "mode": mode}
    if note:
        out["note"] = note
    return out


def _price(p: dict[str, Any], key: str, unit: str, fx: tuple[float, str] = (EUR_PER_USD, DATE)):
    """Mesure en EUR à partir de `<key>_eur...` ou `<key>_usd...` (conversion BCE `fx`)."""
    rate, rate_date = fx
    for k, v in p.items():
        if k.startswith(key + "_eur"):
            value, src, mode, *note = v
            return _m(value, unit, src, mode, *note)
        if k.startswith(key + "_usd"):
            value, src, mode, *note = v
            conv = f"{value} USD × {rate} (BCE {rate_date})"
            return _m(round(value * rate, 6), unit, src, mode,
                      "; ".join([conv, *note]))
    raise KeyError(key)


def _vm_price(row: dict[str, Any]) -> dict[str, Any]:
    """Mesure « prix horaire » d'une ligne de catalogue_vm.csv."""
    note = f"{row['name']} ; catalogue_vm.csv"
    if row["currency"] == "USD":
        note = f"{row['price_h']} USD × {row['eur_per_usd']} (BCE) ; " + note
    return _m(row["price_eur_h"], "EUR/h", row["source"], row["mode"], note, date=row["as_of"])


def _vm(row: dict[str, Any]) -> dict[str, Any]:
    return {"type": row["name"], "vcpu": row["vcpu"], "ram_gb": row["ram_gb"]}


def fx_from_rows(rows: list[dict[str, Any]], report_path: Path = REPORT_PATH) -> tuple[float, str]:
    """Taux € pour 1 USD du catalogue et sa date de publication par la BCE.

    La date vient du dernier rafraîchissement (`last_refresh.json`) si son taux est celui du
    catalogue ; sinon, c'est la date de relevé la plus récente des VM en USD.
    """
    usd = [r for r in rows if r.get("currency") == "USD" and r.get("eur_per_usd")]
    if not usd:
        return EUR_PER_USD, DATE
    latest = max(usd, key=lambda r: r["as_of"])
    rate = latest["eur_per_usd"]
    try:
        with open(report_path, encoding="utf-8") as fh:
            fx = json.load(fh)["fx"]
        if abs(fx["eur_per_usd"] - rate) < 1e-9:
            return rate, fx["date"]
    except (OSError, KeyError, ValueError):
        pass
    return rate, latest["as_of"]


def build_provider(p: dict[str, Any], vms: dict[str, dict[str, Any]],
                   fx: tuple[float, str] = (EUR_PER_USD, DATE)) -> dict[str, Any]:
    if "small" not in vms or "large" not in vms:
        raise ValueError(f"catalogue_vm.csv : il manque la VM small ou large de {p['id']}")
    small, large = vms["small"], vms["large"]
    price_h = _vm_price(small)
    _, inst, power, embedded = p["boavizta"]
    pue_val, pue_src, pue_mode, pue_note = p["pue"]
    inputs = co2.Co2Inputs(avg_power_w=power, pue=pue_val, grid_kg_per_kwh=ADEME["value"],
                           embedded_kg=embedded, lifetime_h=LIFETIME_H, cram_t_gb_per_s=CRAM_T)
    c = co2.all_constants(inputs)
    co2_note = (f"co2.py (ADR 0003) : P={power} W, F={embedded} kg ({inst}, Boavizta), "
                f"PUE={pue_val}, I={ADEME['value']} kg/kWh, L={LIFETIME_H} h")
    if p.get("boavizta_note"):
        co2_note += ". " + p["boavizta_note"]

    def perf(key, unit):
        value, src, mode, note = p[key]
        return _m(round(value, 6) if value is not None else None, unit, src, mode, note)

    consts = {
        "vm_price_eur_hour": price_h,
        "cssdF": _m(round(catalog.hourly_to_daily(price_h["value"]), 6), "EUR/day/server",
                    price_h["source"], price_h["mode"], "prix horaire × 24", date=price_h["date"]),
        "ccomF": _price(p, "egress", "EUR/GB", fx),
        "ssd_eur_gb_month": _price(p, "ssd", "EUR/GB/month", fx),
        "cramT": _m(CRAM_T, "GB/s", "DataModelCost.java (valeur de l'article)", "estimate",
                    "aucun banc d'essai par hébergeur : valeur commune conservée"),
        "ccomT": perf("ccom_t", "GB/s"),
        "cssdT": perf("cssd_t", "GB/s"),
        "pue": _m(pue_val, "-", pue_src, pue_mode, pue_note),
        "grid_gco2e_kwh": _m(ADEME["value"] * 1000, "gCO2e/kWh", ADEME["url"], "api", ADEME["note"]),
        "csrvE": _m(round(c["csrvE"], 6), "kgCO2e/day/server", BOAVIZTA_URL, "estimate",
                    f"usage {c['csrvE_use']:.5f} + fabrication {c['csrvE_embedded']:.5f}. " + co2_note),
        "ccomE": _m(round(c["ccomE"], 9), "kgCO2e/GB", CCF_URL, "estimate",
                    "0,001 kWh/Go (CCF) × PUE × I"),
        "cssdE": _m(round(c["cssdE"], 10), "kgCO2e/GB/day", CCF_URL, "estimate",
                    "1,2 Wh/To·h (CCF) × 24 h × PUE × I. ATTENTION : unité par jour, "
                    "l'article applique cssdE sans durée (ADR 0003)"),
        "cramE": _m(round(c["cramE"], 12), "kgCO2e/GB", BOAVIZTA_URL, "estimate",
                    "P × (1/cramT) × PUE × I : majorant (ADR 0003)"),
    }
    vm = {**_vm(small), **p["vm"]}
    nosql_vm = {**_vm(large), "price_eur_h": large["price_eur_h"], "mode": large["mode"],
                "date": large["as_of"]}
    return {"id": p["id"], "name": p["name"], "region": p["region"], "reference_vm": vm,
            "nosql_vm": nosql_vm, "sovereignty": p["sovereignty"], "constants": consts}


def build(rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if rows is None:
        rows = vm_catalog.load()
    errors = vm_catalog.validate(rows)
    if errors:
        raise ValueError("catalogue_vm.csv invalide :\n" + "\n".join(errors))
    vms = vm_catalog.by_provider(rows)
    fx = fx_from_rows(rows)
    return {
        "schema_version": 1,
        "status": "brouillon",
        "generated": max(r["as_of"] for r in rows),
        "doc": "documentation/04-axe-cloud/ (fiches, methodologie.md, ADR 0002 à 0004)",
        "conventions": {"currency": "EUR", "vat": "HT", "pricing": "on-demand",
                        "hours_per_month": catalog.HOURS_PER_MONTH,
                        "eur_per_usd": {"value": fx[0], "source": ECB_URL, "date": fx[1]},
                        "reference_vm_class": "2 vCPU / 4 Go, burstable ou vCPU partagés (ADR 0002)"},
        "legacy_constants": {"source": "DataModelCost.java ; arXiv:2311.15406 Table 1",
                             "note": "mode « article » ; cssdF = 4,3512 dans CostLauncher (damoop2) "
                                     "= Azure Standard_D4as_v5 France Central × 24",
                             "values": LEGACY},
        "providers": [build_provider(p, vms.get(p["id"], {}), fx) for p in PROVIDERS],
    }


def write(rows: list[dict[str, Any]] | None = None, path=catalog.CATALOG_PATH) -> dict[str, Any]:
    """Construit, valide et écrit `providers.json` ; renvoie le catalogue écrit."""
    data = build(rows)
    errors = catalog.validate(data)
    if errors:
        raise ValueError("catalogue invalide :\n" + "\n".join(errors))
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    return data


def main() -> int:
    write()
    print(f"écrit : {catalog.CATALOG_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
