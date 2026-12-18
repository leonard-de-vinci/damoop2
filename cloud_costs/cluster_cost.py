"""Coût d'un cluster selon le provider : scaling horizontal ou vertical.

[Axe Cloud] Pour un besoin donné (mémoire de cache, disque, nombre minimal de nœuds), calcule
pour chaque provider de `catalogue_vm.csv` :

* **horizontal** : beaucoup de petites VM (`small`, 2 vCPU / 4 Go) ;
* **vertical** : peu de grosses VM (`large`, 4 vCPU / 16 Go).

Règles (hypothèses de travail, à confirmer) :

* le **cache** contient une seule fois les données chaudes + les index, réparties sur le
  cluster ;
* le **disque** contient les données × le nombre de copies ;
* il faut au moins `noeuds_min` nœuds (un par copie).

Nombre de nœuds = max(noeuds_min, ⌈cache / mémoire de cache utile par nœud⌉), avec
mémoire utile = mémoire utilisable par la base × taux de remplissage visé.

Mémoire utilisable par la base :
* `mongodb` : cache WiredTiger par défaut, max(0,256 Go ; 50 % × (RAM − 1 Go)) (doc MongoDB, FAQ Storage) ;
* `fraction` : une part fixe de la RAM (paramètre `fraction`).

Disque : le disque inclus dans la VM (`local_disk_gb`) est utilisé d'abord ; le reste est
facturé au prix du SSD réseau du provider (`block_ssd_eur_gb_month`).

Ces règles sont des **valeurs provisoires** : elles seront remplacées par le filtre mémoire
de Mohamed Ali et les paramètres MongoDB / Cassandra de Geani.

Python standard uniquement.
"""
from __future__ import annotations

import argparse
import csv
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cloud_costs import vm_catalog

HOURS_PER_MONTH = vm_catalog.HOURS_PER_MONTH
STRATEGIES = {"small": "horizontal", "large": "vertical"}
MEMORY_RULES = ("mongodb", "fraction")


@dataclass(frozen=True)
class Besoin:
    """Besoin du cluster. Exemple de référence : 5 Go en cache, 15 Go sur disque, 3 serveurs."""
    cache_go: float = 5.0
    disque_go: float = 15.0
    noeuds_min: int = 3


def memoire_utilisable(ram_go: float, regle: str = "mongodb", fraction: float = 0.5) -> float:
    """Mémoire (Go) que la base peut utiliser comme cache sur une VM de `ram_go` Go."""
    if regle == "mongodb":
        return max(0.256, 0.5 * (ram_go - 1))
    if regle == "fraction":
        if not 0 < fraction <= 1:
            raise ValueError("fraction doit être dans ]0, 1]")
        return ram_go * fraction
    raise ValueError(f"règle inconnue : {regle} {MEMORY_RULES}")


def option(vm: dict[str, Any], besoin: Besoin, regle: str = "mongodb", fraction: float = 0.5,
           remplissage: float = 0.7) -> dict[str, Any]:
    """Nombre de VM et coût mensuel pour une VM du catalogue."""
    if not 0 < remplissage <= 1:
        raise ValueError("remplissage doit être dans ]0, 1]")
    cache_par_noeud = memoire_utilisable(vm["ram_gb"], regle, fraction) * remplissage
    n_cache = math.ceil(besoin.cache_go / cache_par_noeud - 1e-9) if besoin.cache_go > 0 else 0
    n = max(besoin.noeuds_min, n_cache, 1)
    disque_par_noeud = besoin.disque_go / n
    ssd_en_plus_go = max(0.0, disque_par_noeud - (vm.get("local_disk_gb") or 0)) * n
    cout_vm = n * vm["price_eur_h"] * HOURS_PER_MONTH
    cout_disque = ssd_en_plus_go * (vm.get("block_ssd_eur_gb_month") or 0)
    return {
        "provider": vm["provider"],
        "provider_name": vm.get("provider_name", vm["provider"]),
        "strategie": STRATEGIES[vm["size"]],
        "vm": vm["name"],
        "vcpu_par_vm": vm["vcpu"],
        "ram_par_vm_go": vm["ram_gb"],
        "noeuds": n,
        "limite_par": "cache" if n_cache > besoin.noeuds_min else "copies",
        "cache_utile_par_noeud_go": round(cache_par_noeud, 3),
        "cache_total_go": round(cache_par_noeud * n, 2),
        "marge_cache_go": round(cache_par_noeud * n - besoin.cache_go, 2),
        "vcpu_total": n * vm["vcpu"],
        "ram_totale_go": n * vm["ram_gb"],
        "ssd_en_plus_go": round(ssd_en_plus_go, 2),
        "cout_vm_eur_mois": round(cout_vm, 2),
        "cout_disque_eur_mois": round(cout_disque, 2),
        "cout_total_eur_mois": round(cout_vm + cout_disque, 2),
        "cout_total_eur_jour": round((cout_vm + cout_disque) / HOURS_PER_MONTH * 24, 2),
        "prix_date": vm["as_of"],
        "prix_mode": vm["mode"],
    }


def comparer(rows: list[dict[str, Any]], besoin: Besoin, **regles: Any) -> list[dict[str, Any]]:
    """Une ligne par provider et par stratégie, triées par provider puis par stratégie."""
    out = [option(vm, besoin, **regles) for vm in rows if vm["size"] in STRATEGIES]
    return sorted(out, key=lambda o: (o["provider"], o["strategie"]))


def meilleure_par_provider(options: list[dict[str, Any]]) -> dict[str, str]:
    """{provider: stratégie la moins chère}."""
    best: dict[str, dict[str, Any]] = {}
    for o in options:
        if o["provider"] not in best or o["cout_total_eur_mois"] < best[o["provider"]]["cout_total_eur_mois"]:
            best[o["provider"]] = o
    return {p: o["strategie"] for p, o in best.items()}


def sensibilite(rows: list[dict[str, Any]], caches_go: tuple[float, ...] = (5, 10, 20, 40, 80, 160),
                copies: int = 3, **regles: Any) -> list[dict[str, Any]]:
    """Pour chaque taille de cache (disque = cache × copies) : coût horizontal et vertical."""
    out = []
    for cache in caches_go:
        opts = comparer(rows, Besoin(cache_go=cache, disque_go=cache * copies, noeuds_min=copies),
                        **regles)
        for pid in dict.fromkeys(o["provider"] for o in opts):
            h = next(o for o in opts if o["provider"] == pid and o["strategie"] == "horizontal")
            v = next(o for o in opts if o["provider"] == pid and o["strategie"] == "vertical")
            out.append({"cache_go": cache, "disque_go": cache * copies, "provider": pid,
                        "noeuds_horizontal": h["noeuds"], "cout_horizontal_eur_mois": h["cout_total_eur_mois"],
                        "noeuds_vertical": v["noeuds"], "cout_vertical_eur_mois": v["cout_total_eur_mois"],
                        "moins_cher": "horizontal" if h["cout_total_eur_mois"] <= v["cout_total_eur_mois"]
                        else "vertical"})
    return out


def _write_csv(rows: list[dict[str, Any]], path: Path) -> None:
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    """Affiche la comparaison pour l'exemple de référence (5 Go en cache, 15 Go, 3 serveurs)."""
    parser = argparse.ArgumentParser(description="Coût horizontal / vertical par provider")
    parser.add_argument("--out", type=Path, help="dossier où écrire les CSV "
                        "(couts_horizontal_vertical.csv, sensibilite_horizontal_vertical.csv)")
    args = parser.parse_args(argv)
    besoin = Besoin()
    rows = vm_catalog.load()
    opts = comparer(rows, besoin)
    print(f"Besoin : {besoin.cache_go} Go en cache, {besoin.disque_go} Go sur disque, "
          f"au moins {besoin.noeuds_min} nœuds ; règle MongoDB, remplissage 70 %\n")
    print(f"{'provider':<10} {'stratégie':<11} {'VM':<17} {'nœuds':>5} {'limite':<7} {'€/mois':>8}")
    for o in opts:
        print(f"{o['provider']:<10} {o['strategie']:<11} {o['vm']:<17} {o['noeuds']:>5} "
              f"{o['limite_par']:<7} {o['cout_total_eur_mois']:>8.2f}")
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        _write_csv(opts, args.out / "couts_horizontal_vertical.csv")
        _write_csv(sensibilite(rows), args.out / "sensibilite_horizontal_vertical.csv")
        print(f"\nécrit dans {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
