"""Modèle CO₂ « énergie × PUE × intensité carbone + fabrication amortie ».

[Axe Cloud] Formules de l'ADR 0003 (documentation/decisions/0003-modele-co2.md),
détaillées dans documentation/04-axe-cloud/methodologie.md. Unités :

    P   puissance moyenne de la VM (W), source Boavizta (charge 50 %, sans PUE)
    PUE indicateur d'efficacité énergétique du datacenter (sans unité), source hébergeur
    I   intensité carbone du réseau (kgCO2e/kWh), ADEME, location-based, identique en France
    F   fabrication imputée à la VM sur sa durée de vie (kgCO2e), source Boavizta
    L   durée de vie (h), Boavizta : 52 560 h (6 ans)

Constantes produites (mêmes noms que DataModelCost.java) :

    csrvE = P·24/1000·PUE·I + F·24/L                 kgCO2e / jour / serveur
    ccomE = E_net·PUE·I                               kgCO2e / Go transféré  (E_net = 0,001 kWh/Go, CCF)
    cssdE = E_ssd·24·PUE·I                            kgCO2e / Go stocké / jour (E_ssd = 1,2 Wh/To·h, CCF)
    cramE = P·(1/cramT)/3,6e6·PUE·I                   kgCO2e / Go lu (énergie de la VM pendant la lecture)

`cssdE` change d'unité (par jour) et `cramE` est un majorant : voir l'ADR 0003.
"""
from __future__ import annotations

from dataclasses import dataclass

NETWORK_KWH_PER_GB = 0.001          # CCF, NETWORKING_COEFFICIENT
SSD_KWH_PER_GB_HOUR = 1.2e-3 / 1000  # CCF, SSDCOEFFICIENT = 1,2 Wh/To·h -> 1,2e-3 Wh/Go·h -> kWh
SECONDS_PER_HOUR = 3600


@dataclass(frozen=True)
class Co2Inputs:
    avg_power_w: float
    pue: float
    grid_kg_per_kwh: float
    embedded_kg: float
    lifetime_h: float
    cram_t_gb_per_s: float

    def __post_init__(self):
        for name in ("avg_power_w", "grid_kg_per_kwh", "embedded_kg", "lifetime_h", "cram_t_gb_per_s"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} doit être positif")
        if self.pue < 1:
            raise ValueError("un PUE est toujours >= 1")
        if self.lifetime_h == 0 or self.cram_t_gb_per_s == 0:
            raise ValueError("durée de vie et débit doivent être non nuls")


def server_use_kg_per_day(x: Co2Inputs) -> float:
    return x.avg_power_w * 24 / 1000 * x.pue * x.grid_kg_per_kwh


def server_embedded_kg_per_day(x: Co2Inputs) -> float:
    return x.embedded_kg / x.lifetime_h * 24


def csrv_e(x: Co2Inputs) -> float:
    return server_use_kg_per_day(x) + server_embedded_kg_per_day(x)


def ccom_e(x: Co2Inputs) -> float:
    return NETWORK_KWH_PER_GB * x.pue * x.grid_kg_per_kwh


def cssd_e_per_day(x: Co2Inputs) -> float:
    return SSD_KWH_PER_GB_HOUR * 24 * x.pue * x.grid_kg_per_kwh


def cram_e(x: Co2Inputs) -> float:
    seconds_per_gb = 1 / x.cram_t_gb_per_s
    kwh = x.avg_power_w * seconds_per_gb / SECONDS_PER_HOUR / 1000
    return kwh * x.pue * x.grid_kg_per_kwh


def all_constants(x: Co2Inputs) -> dict[str, float]:
    return {"csrvE": csrv_e(x), "ccomE": ccom_e(x), "cssdE": cssd_e_per_day(x), "cramE": cram_e(x),
            "csrvE_use": server_use_kg_per_day(x), "csrvE_embedded": server_embedded_kg_per_day(x)}
