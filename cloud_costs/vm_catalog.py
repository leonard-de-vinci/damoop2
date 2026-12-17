"""Catalogue des machines virtuelles (`catalogue_vm.csv`) : lecture, écriture, conversions.

[Axe Cloud] `catalogue_vm.csv` est la **source** de la liste des VM comparées : deux tailles
par provider (`small` = 2 vCPU / 4 Go, `large` = 4 vCPU / 16 Go), pour le scaling
horizontal (beaucoup de petites VM) ou vertical (peu de grosses VM).

* `python -m cloud_costs.refresh` met à jour les prix depuis les API des providers ;
* `python -m cloud_costs.build_providers` en déduit `providers.json` (constantes du modèle).

Colonnes :

| Colonne | Contenu |
|---|---|
| provider, provider_name, region | identifiant, nom, région |
| size | `small` ou `large` |
| name, vcpu, ram_gb | type de VM et ses ressources |
| local_disk_gb | disque inclus dans le prix de la VM (0 : il faut un disque réseau) |
| block_ssd_eur_gb_month | prix du disque SSD réseau du provider, € / Go / mois |
| price_h, currency | prix horaire tel que publié (EUR ou USD) |
| eur_per_usd | taux BCE utilisé pour convertir (vide si le prix est en EUR) |
| price_eur_h | prix horaire en € HT, à la demande, Linux |
| as_of | date du relevé du prix de la VM |
| source, mode | URL de la source ; `api` (rafraîchi automatiquement) ou `page` (saisi à la main) |
| note | remarque libre |

Python standard uniquement.
"""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

CSV_PATH = Path(__file__).with_name("catalogue_vm.csv")

COLUMNS = ("provider", "provider_name", "region", "size", "name", "vcpu", "ram_gb",
           "local_disk_gb", "block_ssd_eur_gb_month", "price_h", "currency", "eur_per_usd",
           "price_eur_h", "as_of", "source", "mode", "note")
INT_COLUMNS = ("vcpu",)
FLOAT_COLUMNS = ("ram_gb", "local_disk_gb", "block_ssd_eur_gb_month", "price_h",
                 "eur_per_usd", "price_eur_h")
SIZES = ("small", "large")
CURRENCIES = ("EUR", "USD")
MODES = ("api", "page")
HOURS_PER_MONTH = 730


def _parse(row: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for col in COLUMNS:
        raw = (row.get(col) or "").strip()
        if col in INT_COLUMNS:
            out[col] = int(raw) if raw else None
        elif col in FLOAT_COLUMNS:
            out[col] = float(raw) if raw else None
        else:
            out[col] = raw
    return out


def _fmt(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.6f}".rstrip("0").rstrip(".") if value else "0"
    return str(value)


def load(path: Path | str = CSV_PATH) -> list[dict[str, Any]]:
    with open(path, encoding="utf-8", newline="") as fh:
        return [_parse(r) for r in csv.DictReader(fh)]


def save(rows: list[dict[str, Any]], path: Path | str = CSV_PATH) -> None:
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({c: _fmt(row.get(c)) for c in COLUMNS})


def to_eur(price: float, currency: str, eur_per_usd: float | None) -> float:
    """Convertit un prix publié en € (taux exprimé en € pour 1 USD)."""
    if currency == "EUR":
        return price
    if currency == "USD":
        if not eur_per_usd or eur_per_usd <= 0:
            raise ValueError("prix en USD sans taux de change valide")
        return round(price * eur_per_usd, 6)
    raise ValueError(f"devise non gérée : {currency}")


def validate(rows: list[dict[str, Any]]) -> list[str]:
    """Erreurs de structure (liste vide si le catalogue est valide)."""
    errors: list[str] = []
    seen: set[tuple[str, str]] = set()
    for i, r in enumerate(rows, start=2):  # ligne 1 = en-tête
        where = f"ligne {i} ({r.get('provider')}/{r.get('name')})"
        for col in ("provider", "region", "size", "name", "currency", "as_of", "source", "mode"):
            if not r.get(col):
                errors.append(f"{where}: '{col}' vide")
        for col in ("vcpu", "ram_gb", "price_h", "price_eur_h"):
            if r.get(col) is None or r[col] <= 0:
                errors.append(f"{where}: '{col}' doit être > 0")
        if r.get("size") not in SIZES:
            errors.append(f"{where}: size '{r.get('size')}' invalide {SIZES}")
        if r.get("currency") not in CURRENCIES:
            errors.append(f"{where}: devise '{r.get('currency')}' invalide {CURRENCIES}")
        if r.get("mode") not in MODES:
            errors.append(f"{where}: mode '{r.get('mode')}' invalide {MODES}")
        key = (r.get("provider"), r.get("size"))
        if key in seen:
            errors.append(f"{where}: deux VM '{r.get('size')}' pour {r.get('provider')}")
        seen.add(key)
        if r.get("currency") in CURRENCIES and r.get("price_h") and r.get("price_eur_h"):
            try:
                expected = to_eur(r["price_h"], r["currency"], r.get("eur_per_usd"))
            except ValueError as exc:
                errors.append(f"{where}: {exc}")
            else:
                if abs(expected - r["price_eur_h"]) > 1e-5:
                    errors.append(f"{where}: price_eur_h={r['price_eur_h']} ≠ conversion {expected}")
    return errors


def by_provider(rows: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    """{provider: {size: ligne}}."""
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for r in rows:
        out.setdefault(r["provider"], {})[r["size"]] = r
    return out
