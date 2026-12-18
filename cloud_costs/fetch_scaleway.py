"""Prix et caractéristiques des Instances Scaleway via le catalogue public (sans clé).

[Axe Cloud] Source testée le 2026-11-13 :
    https://api.scaleway.com/product-catalog/v2alpha1/public-catalog/products
    ?product_types=instance&zone=fr-par-1&page=N&page_size=100

Prix en EUR HT, encodés en `units` + `nanos` (1e-9 €). Le catalogue donne aussi une
estimation d'empreinte `environmental_impact_estimation.kg_co2_equivalent`, que nous
supposons exprimée par unité du SKU, soit par heure pour une Instance (à confirmer).
L'API `instance/v1/.../products/servers` renvoie des prix à 0 : ne pas l'utiliser.

Usage :
    python -m cloud_costs.fetch_scaleway BASIC3-X2C-4G BASIC3-X4C-16G
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from typing import Any, Iterator

from cloud_costs import _http

CATALOG_URL = "https://api.scaleway.com/product-catalog/v2alpha1/public-catalog/products"
GIB = 1024 ** 3


def money_to_float(price: dict[str, Any]) -> float:
    """Convertit un montant {units, nanos} en float."""
    return int(price.get("units", 0)) + int(price.get("nanos", 0)) / 1e9


def parse_instance(product: dict[str, Any]) -> dict[str, Any]:
    retail = product["price"]["retail_price"]
    if retail.get("currency_code") != "EUR":
        raise ValueError(f"devise inattendue : {retail.get('currency_code')}")
    if product.get("unit_of_measure", {}).get("unit") != "hour":
        raise ValueError(f"{product.get('sku')} : prix non horaire")
    hw = product.get("properties", {}).get("hardware", {})
    cpu, ram, net = hw.get("cpu", {}), hw.get("ram", {}), hw.get("network", {})
    env = product.get("environmental_impact_estimation") or {}
    return {
        "type": product["product"],
        "zone": product.get("locality", {}).get("zone"),
        "price_eur_hour": money_to_float(retail),
        "vcpu": cpu.get("virtual", {}).get("count"),
        "vcpu_shared": cpu.get("shared"),
        "cpu_model": cpu.get("type"),
        "ram_gib": round(ram["size"] / GIB, 2) if ram.get("size") else None,
        "public_bandwidth_gbps": (net["public_bandwidth"] / 1e9) if net.get("public_bandwidth") else None,
        "scaleway_kgco2e_per_hour": env.get("kg_co2_equivalent"),
        "status": product.get("status"),
    }


def iter_products(zone: str = "fr-par-1", product_type: str = "instance",
                  page_size: int = 100) -> Iterator[dict[str, Any]]:
    page = 1
    while True:
        data = _http.get_json(CATALOG_URL, {"product_types": product_type, "zone": zone,
                                            "page": page, "page_size": page_size})
        products = data.get("products", [])
        yield from products
        if not products or page * page_size >= int(data.get("total_count", 0)):
            return
        page += 1


def select_instances(products: list[dict[str, Any]], types: list[str]) -> list[dict[str, Any]]:
    wanted = {t.upper() for t in types}
    return [parse_instance(p) for p in products
            if p.get("product_category") == "Instance" and p.get("product", "").upper() in wanted]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("types", nargs="+", help="ex. BASIC3-X2C-4G")
    parser.add_argument("--zone", default="fr-par-1")
    args = parser.parse_args(argv)
    rows = select_instances(list(iter_products(args.zone)), args.types)
    meta = {"source": CATALOG_URL, "date": dt.date.today().isoformat(), "mode": "api"}
    json.dump([{**r, **meta} for r in rows], sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 0 if rows else 1


if __name__ == "__main__":
    raise SystemExit(main())
