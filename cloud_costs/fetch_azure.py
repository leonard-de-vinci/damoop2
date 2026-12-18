"""Prix Azure via l'Azure Retail Prices API (publique, sans authentification).

[Axe Cloud] Source testée le 2026-11-13 :
    https://prices.azure.com/api/retail/prices?currencyCode=EUR&$filter=...

Réponse paginée (`Items`, `NextPageLink`). Prix publics en EUR HT, à la demande quand
`type == 'Consumption'`. Les VM Linux se distinguent des VM Windows par un `productName`
qui ne contient pas « Windows » ; les lignes « Spot », « Low Priority » et « Cloud Services »
(ancien modèle de déploiement, tarif Windows) sont exclues.

Usage :
    python -m cloud_costs.fetch_azure Standard_B2s Standard_D4as_v5 --region francecentral
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from typing import Any, Iterator

from cloud_costs import _http

API_URL = "https://prices.azure.com/api/retail/prices"


def iter_items(odata_filter: str, currency: str = "EUR", max_pages: int = 50) -> Iterator[dict[str, Any]]:
    url: str | None = _http.build_url(API_URL, {"currencyCode": currency, "$filter": odata_filter})
    pages = 0
    while url and pages < max_pages:
        data = _http.get_json(url)
        yield from data.get("Items", [])
        url = data.get("NextPageLink")
        pages += 1


def vm_filter(region: str, sku: str) -> str:
    return (f"armRegionName eq '{region}' and armSkuName eq '{sku}' "
            "and priceType eq 'Consumption' and serviceName eq 'Virtual Machines'")


def select_linux_on_demand(items: list[dict[str, Any]], sku: str) -> dict[str, Any]:
    """Ligne VM Linux, à la demande, hors Spot / Low Priority."""
    candidates = [
        i for i in items
        if i.get("armSkuName") == sku and i.get("type") == "Consumption"
        and i.get("unitOfMeasure") == "1 Hour"
        and "Windows" not in i.get("productName", "")
        and "Cloud Services" not in i.get("productName", "")
        and not any(k in i.get("skuName", "") for k in ("Spot", "Low Priority"))
    ]
    if len(candidates) != 1:
        raise ValueError(f"{sku} : {len(candidates)} lignes Linux à la demande (1 attendue)")
    item = candidates[0]
    return {"type": sku, "price_eur_hour": item["retailPrice"], "currency": item["currencyCode"],
            "product": item["productName"], "meter": item["meterName"],
            "region": item["armRegionName"], "effective": item.get("effectiveStartDate")}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("skus", nargs="+", help="ex. Standard_B2s")
    parser.add_argument("--region", default="francecentral")
    args = parser.parse_args(argv)
    meta = {"source": API_URL, "date": dt.date.today().isoformat(), "mode": "api"}
    rows = []
    for sku in args.skus:
        items = list(iter_items(vm_filter(args.region, sku)))
        rows.append({**select_linux_on_demand(items, sku), **meta})
    json.dump(rows, sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
