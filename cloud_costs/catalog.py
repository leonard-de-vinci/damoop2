"""Catalogue d'hébergeurs (`providers.json`) : chargement, validation, accès aux constantes.

[Axe Cloud] Le catalogue donne, pour chaque hébergeur, les constantes du modèle de coût
de DaMoOp (`cssdF`, `ccomF`, `cramE`…). Chaque valeur est une « mesure » sourcée :

    {"value": 0.0448, "unit": "EUR/h", "source": "https://…", "date": "2026-11-13",
     "mode": "api" | "page" | "estimate"}

Conventions (voir documentation/04-axe-cloud/methodologie.md) : € HT, à la demande,
un mois = 730 h, conversion USD -> EUR au taux BCE indiqué dans `conventions`.
Python standard uniquement.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

CATALOG_PATH = Path(__file__).with_name("providers.json")

HOURS_PER_MONTH = 730
HOURS_PER_DAY = 24
VALID_MODES = {"api", "page", "estimate"}

# Constantes du modèle de coût que chaque hébergeur doit renseigner (value peut être null
# si la donnée n'existe pas encore ; la mesure doit alors avoir mode "estimate" et une note).
MODEL_CONSTANTS = (
    "cssdF",   # €/jour/serveur : prix de la VM de référence × 24
    "ccomF",   # €/Go de trafic sortant
    "cramT",   # Go/s
    "ccomT",   # Go/s
    "cssdT",   # Go/s
    "cramE",   # kgCO2e/Go
    "ccomE",   # kgCO2e/Go
    "cssdE",   # kgCO2e/Go
    "csrvE",   # kgCO2e/jour/serveur
)
# Données complémentaires (hors formules actuelles).
EXTRA_FIELDS = ("vm_price_eur_hour", "ssd_eur_gb_month", "pue", "grid_gco2e_kwh")


def hourly_to_daily(price_per_hour: float) -> float:
    """Prix horaire -> prix journalier (24 h)."""
    return price_per_hour * HOURS_PER_DAY


def monthly_to_daily(price_per_month: float) -> float:
    """Prix mensuel (convention 730 h) -> prix journalier."""
    return price_per_month / HOURS_PER_MONTH * HOURS_PER_DAY


def usd_to_eur(amount_usd: float, eur_per_usd: float) -> float:
    """Convertit un montant USD en EUR avec un taux exprimé en EUR pour 1 USD."""
    if eur_per_usd <= 0:
        raise ValueError("le taux de change doit être strictement positif")
    return amount_usd * eur_per_usd


def load_catalog(path: Path | str = CATALOG_PATH) -> dict[str, Any]:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _check_measure(where: str, measure: Any, errors: list[str]) -> None:
    if not isinstance(measure, dict):
        errors.append(f"{where}: une mesure doit être un objet")
        return
    for key in ("value", "unit", "source", "date", "mode"):
        if key not in measure:
            errors.append(f"{where}: champ '{key}' manquant")
    value = measure.get("value")
    if value is not None and not isinstance(value, (int, float)):
        errors.append(f"{where}: 'value' doit être un nombre ou null")
    if isinstance(value, (int, float)) and value < 0:
        errors.append(f"{where}: 'value' négative")
    mode = measure.get("mode")
    if mode is not None and mode not in VALID_MODES:
        errors.append(f"{where}: mode '{mode}' invalide (attendu : {sorted(VALID_MODES)})")
    if value is None and mode != "estimate":
        errors.append(f"{where}: une valeur absente doit avoir le mode 'estimate'")
    if value is None and not measure.get("note"):
        errors.append(f"{where}: une valeur absente doit être expliquée dans 'note'")


def validate(catalog: dict[str, Any]) -> list[str]:
    """Retourne la liste des erreurs de structure (vide si le catalogue est valide)."""
    errors: list[str] = []
    conv = catalog.get("conventions", {})
    if conv.get("hours_per_month") != HOURS_PER_MONTH:
        errors.append("conventions.hours_per_month doit valoir 730")
    if conv.get("currency") != "EUR":
        errors.append("conventions.currency doit valoir 'EUR'")
    providers = catalog.get("providers")
    if not isinstance(providers, list) or not providers:
        return errors + ["'providers' doit être une liste non vide"]
    seen: set[str] = set()
    for i, prov in enumerate(providers):
        pid = prov.get("id") or f"#{i}"
        if pid in seen:
            errors.append(f"{pid}: identifiant en double")
        seen.add(pid)
        for key in ("name", "region", "reference_vm", "constants", "sovereignty"):
            if key not in prov:
                errors.append(f"{pid}: champ '{key}' manquant")
        vm = prov.get("reference_vm", {})
        for key in ("type", "vcpu", "ram_gb"):
            if key not in vm:
                errors.append(f"{pid}.reference_vm: champ '{key}' manquant")
        consts = prov.get("constants", {})
        for name in MODEL_CONSTANTS + EXTRA_FIELDS:
            if name not in consts:
                errors.append(f"{pid}.constants: '{name}' manquant")
            else:
                _check_measure(f"{pid}.constants.{name}", consts[name], errors)
        # Cohérence cssdF = prix horaire × 24 (tolérance d'arrondi 0,1 %).
        price_h = consts.get("vm_price_eur_hour", {}).get("value")
        cssdf = consts.get("cssdF", {}).get("value")
        if isinstance(price_h, (int, float)) and isinstance(cssdf, (int, float)):
            expected = hourly_to_daily(price_h)
            if abs(cssdf - expected) > 1e-3 * max(expected, 1e-9):
                errors.append(f"{pid}: cssdF={cssdf} incohérent avec 24 × {price_h} = {expected:.4f}")
    return errors


def get_provider(catalog: dict[str, Any], provider_id: str) -> dict[str, Any]:
    for prov in catalog["providers"]:
        if prov["id"] == provider_id:
            return prov
    raise KeyError(f"hébergeur inconnu : {provider_id}")


def constants_for(catalog: dict[str, Any], provider_id: str) -> dict[str, float | None]:
    """Valeurs numériques des constantes du modèle de coût pour un hébergeur."""
    consts = get_provider(catalog, provider_id)["constants"]
    return {name: consts[name]["value"] for name in MODEL_CONSTANTS}
