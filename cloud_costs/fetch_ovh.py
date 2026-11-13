"""Prix OVHcloud Public Cloud via le catalogue de commande public (sans authentification).

[Axe Cloud] Source testée le 2026-11-13 (réponse d'environ 7,9 Mo) :
    https://eu.api.ovh.com/v1/order/catalog/public/cloud?ovhSubsidiary=FR

Structure utile : `addons[]`, identifiés par `planCode` :
* instances : `<flavor>.consumption` (ex. `c3-4.consumption`), prix par heure ;
* stockage bloc : `volume.<classe>.consumption`, prix par GiB·h ;
* trafic sortant : `bandwidth_instance_out.consumption` (0 = inclus).
Les prix `pricings[].price` sont des entiers en 1e-8 € HT (5120000 -> 0,0512 €/h),
vérifiés contre la page de tarifs. `formattedPrice` est arrondi : ne pas l'utiliser.

Usage :
    python -m cloud_costs.fetch_ovh c3-4 b3-16 --volume high-speed-gen2
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from typing import Any

from cloud_costs import _http

CATALOG_URL = "https://eu.api.ovh.com/v1/order/catalog/public/cloud"
PRICE_FACTOR = 1e8
HOURS_PER_MONTH = 730


def _hourly_price(addon: dict[str, Any]) -> float:
    for pricing in addon.get("pricings", []):
        if pricing.get("type") == "consumption" and pricing.get("commitment", 0) == 0:
            return pricing["price"] / PRICE_FACTOR
    raise ValueError(f"{addon.get('planCode')} : aucun prix à la consommation")


def index_addons(catalog: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {a["planCode"]: a for a in catalog.get("addons", [])}


def parse_instance(addons: dict[str, dict[str, Any]], flavor: str) -> dict[str, Any]:
    addon = addons[f"{flavor}.consumption"]
    tech = addon.get("blobs", {}).get("technical", {})
    disks = tech.get("storage", {}).get("disks", [])
    return {
        "type": flavor,
        "price_eur_hour": _hourly_price(addon),
        "vcpu": tech.get("cpu", {}).get("cores"),
        "ram_gb": tech.get("memory", {}).get("size"),
        "range": addon.get("blobs", {}).get("commercial", {}).get("brickSubtype"),
        "public_bandwidth_mbps": tech.get("bandwidth", {}).get("level"),
        "local_disk_gb": sum(d.get("capacity", 0) * d.get("number", 1) for d in disks) or None,
    }


def parse_volume(addons: dict[str, dict[str, Any]], volume_class: str) -> dict[str, Any]:
    addon = addons[f"volume.{volume_class}.consumption"]
    per_gib_hour = _hourly_price(addon)
    tech = addon.get("blobs", {}).get("technical", {})
    return {
        "class": volume_class,
        "eur_per_gib_hour": per_gib_hour,
        "eur_per_gib_month": round(per_gib_hour * HOURS_PER_MONTH, 6),
        "iops_per_gb": tech.get("volume", {}).get("iops", {}).get("level"),
        "iops_max": tech.get("volume", {}).get("iops", {}).get("max"),
    }


def parse_egress(addons: dict[str, dict[str, Any]]) -> dict[str, Any]:
    addon = addons["bandwidth_instance_out.consumption"]
    display = addon.get("blobs", {}).get("commercial", {}).get("price", {}).get("display", {})
    return {"eur_per_gib": _hourly_price(addon), "display": display.get("value")}


def fetch_catalog(subsidiary: str = "FR") -> dict[str, Any]:
    return _http.get_json(CATALOG_URL, {"ovhSubsidiary": subsidiary}, timeout=300)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("flavors", nargs="+", help="ex. c3-4 b3-16")
    parser.add_argument("--volume", default="high-speed-gen2")
    args = parser.parse_args(argv)
    addons = index_addons(fetch_catalog())
    meta = {"source": f"{CATALOG_URL}?ovhSubsidiary=FR", "date": dt.date.today().isoformat(), "mode": "api"}
    result = {
        "instances": [{**parse_instance(addons, f), **meta} for f in args.flavors],
        "volume": {**parse_volume(addons, args.volume), **meta},
        "egress": {**parse_egress(addons), **meta},
    }
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
