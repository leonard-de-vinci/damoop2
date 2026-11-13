"""Collecte des données carbone depuis des API publiques gratuites, sans clé.

[Axe Cloud] Deux sources, testées le 2026-11-13 :

* ADEME Base Carbone (data.ademe.fr, Licence Ouverte) : intensité carbone du mix
  électrique français, « AAAA - mix moyen », consommation, en kgCO2e/kWh (ACV).
* Boavizta API (api.boavizta.org) : pour un type d'instance cloud, puissance moyenne (W),
  empreinte de fabrication sur la durée de vie (kgCO2e) et durée de vie (h).
  Boavizta n'applique pas de PUE : il faut le multiplier soi-même.

Usage :
    python -m cloud_costs.fetch_carbon ademe
    python -m cloud_costs.fetch_carbon boavizta azure standard_b2s
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import urllib.request
from typing import Any

from cloud_costs import _http

ADEME_URL = "https://data.ademe.fr/data-fair/api/v1/datasets/base-carboner/lines"
ADEME_QUERY = "mix moyen électricité France continentale"
BOAVIZTA_URL = "https://api.boavizta.org/v1/cloud/instance"

_MIX_RE = re.compile(r"^(\d{4}) - mix moyen$")


# --------------------------------------------------------------------------- ADEME
def parse_ademe_mix(payload: dict[str, Any]) -> dict[str, Any]:
    """Retourne la ligne « mix moyen, consommation » valide la plus récente.

    Lève ValueError si aucune ligne ne correspond.
    """
    best: dict[str, Any] | None = None
    best_year = -1
    for line in payload.get("results", []):
        if not str(line.get("Nom_base_français", "")).lower().startswith("electricit"):
            continue
        match = _MIX_RE.match(str(line.get("Nom_attribut_français", "")).strip())
        if not match or line.get("Nom_frontière_français") != "consommation":
            continue
        if line.get("Statut_de_l'élément") != "Valide générique":
            continue
        year = int(match.group(1))
        if year > best_year:
            best, best_year = line, year
    if best is None:
        raise ValueError("aucune ligne ADEME « mix moyen, consommation » valide")
    unit = best.get("Unité_français")
    if unit != "kgCO2e/kWh":
        raise ValueError(f"unité ADEME inattendue : {unit}")
    return {
        "year": best_year,
        "kgco2e_per_kwh": float(best["Total_poste_non_décomposé"]),
        "gco2e_per_kwh": round(float(best["Total_poste_non_décomposé"]) * 1000, 3),
        "ademe_id": best.get("Identifiant_de_l'élément"),
        "source": ADEME_URL,
    }


def fetch_ademe_mix() -> dict[str, Any]:
    payload = _http.get_json(ADEME_URL, {"q": ADEME_QUERY, "size": 100})
    return {**parse_ademe_mix(payload), "date": dt.date.today().isoformat(), "mode": "api"}


# ------------------------------------------------------------- Google region-carbon
GCP_CARBON_URL = ("https://raw.githubusercontent.com/GoogleCloudPlatform/region-carbon-info/"
                  "main/data/yearly/{year}.csv")


def parse_gcp_region_carbon(csv_text: str, region: str) -> dict[str, Any]:
    """Lit la ligne d'une région dans le CSV annuel de Google (CFE %, gCO2eq/kWh du réseau)."""
    import csv
    import io
    for row in csv.DictReader(io.StringIO(csv_text)):
        if row.get("Google Cloud Region") == region:
            return {
                "region": region,
                "location": row.get("Location"),
                "google_cfe": float(row["Google CFE"]),
                "grid_gco2e_per_kwh": float(row["Grid carbon intensity (gCO2eq / kWh)"]),
            }
    raise ValueError(f"région {region} absente du CSV")


def fetch_gcp_region_carbon(region: str = "europe-west9", year: int = 2025) -> dict[str, Any]:
    url = GCP_CARBON_URL.format(year=year)
    text = _http.get_bytes(url).decode("utf-8")
    return {**parse_gcp_region_carbon(text, region), "year": year, "source": url,
            "date": dt.date.today().isoformat(), "mode": "api"}


# ------------------------------------------------------------------------ Boavizta
def parse_boavizta_instance(payload: dict[str, Any]) -> dict[str, Any]:
    """Extrait puissance moyenne, fabrication (vie entière) et durée de vie.

    `payload` est la réponse de POST /v1/cloud/instance?verbose=true&criteria=gwp
    **sans** paramètre `duration` (la fabrication couvre alors toute la durée de vie).
    """
    verbose = payload["verbose"]
    gwp = payload["impacts"]["gwp"]
    hours = float(verbose["hours_life_time"]["value"])
    embedded = float(gwp["embedded"]["value"])
    return {
        "vcpu": verbose.get("vcpu", {}).get("value"),
        "memory_gb": verbose.get("memory", {}).get("value"),
        "avg_power_w": float(verbose["avg_power"]["value"]),
        "embedded_kgco2e_lifetime": embedded,
        "lifetime_hours": hours,
        "embedded_kgco2e_per_day": embedded / hours * 24,
        "boavizta_gwp_factor_kg_per_kwh": verbose.get("gwp_factor", {}).get("value"),
    }


def fetch_boavizta_instance(provider: str, instance_type: str, location: str = "FRA") -> dict[str, Any]:
    body = json.dumps({"provider": provider, "instance_type": instance_type,
                       "usage": {"usage_location": location}}).encode()
    url = _http.build_url(BOAVIZTA_URL, {"verbose": "true", "criteria": "gwp"})
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": _http.USER_AGENT})
    with urllib.request.urlopen(req, timeout=_http.DEFAULT_TIMEOUT) as resp:  # noqa: S310
        payload = json.loads(resp.read())
    return {"provider": provider, "instance_type": instance_type,
            **parse_boavizta_instance(payload),
            "source": BOAVIZTA_URL, "date": dt.date.today().isoformat(), "mode": "api"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ademe", help="intensité carbone du mix électrique français")
    boa = sub.add_parser("boavizta", help="puissance et fabrication d'une instance")
    boa.add_argument("provider")
    boa.add_argument("instance_type")
    boa.add_argument("--location", default="FRA")
    args = parser.parse_args(argv)
    if args.cmd == "ademe":
        result = fetch_ademe_mix()
    else:
        result = fetch_boavizta_instance(args.provider, args.instance_type, args.location)
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
