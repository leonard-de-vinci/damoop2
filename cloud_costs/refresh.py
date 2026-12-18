"""Rafraîchit les prix du catalogue de VM depuis les API publiques des providers.

[Axe Cloud] Objectif : pouvoir mettre à jour le catalogue de machines à partir des
API des cloud providers. Étapes :

1. lit `catalogue_vm.csv` ;
2. récupère le taux EUR / USD du jour (BCE) ;
3. pour chaque provider dont les VM sont en mode `api`, appelle son API de prix
   (Azure, AWS, Scaleway, OVHcloud ; les providers sont interrogés en parallèle) ;
4. met à jour prix, date et source ; reconvertit les prix en USD au taux du jour ;
5. réécrit `catalogue_vm.csv`, régénère `providers.json` et enregistre le rapport
   dans `last_refresh.json`.

Si une API ne répond pas, les anciennes valeurs sont gardées et l'échec est signalé ;
les autres providers sont quand même mis à jour. Google Cloud est en mode `page` : son API
de prix demande une clé, ses prix sont saisis à la main (non rafraîchis).

Usage (depuis la racine de damoop2) :
    python -m cloud_costs.refresh                 # tout (AWS lit ~160 Mo en flux)
    python -m cloud_costs.refresh --skip aws      # plus rapide, pour une démo
    python -m cloud_costs.refresh --dry-run       # affiche sans rien écrire
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from cloud_costs import (build_providers, fetch_aws, fetch_azure, fetch_ecb, fetch_ovh,
                         fetch_scaleway, vm_catalog)

REPORT_PATH = build_providers.REPORT_PATH

# Un « fetcher » reçoit les noms de VM et la région, et renvoie {nom: devis}.
# Devis : {"price_h": float, "currency": "EUR" | "USD", "source": str, + champs optionnels
# "local_disk_gb"}. Un nom absent du résultat est signalé comme introuvable.
Quote = dict[str, Any]
Fetcher = Callable[[list[str], str], dict[str, Quote]]


def fetch_azure_prices(names: list[str], region: str) -> dict[str, Quote]:
    out = {}
    for name in names:
        items = list(fetch_azure.iter_items(fetch_azure.vm_filter(region, name)))
        item = fetch_azure.select_linux_on_demand(items, name)
        out[name] = {"price_h": item["price_eur_hour"], "currency": item["currency"],
                     "source": fetch_azure.API_URL}
    return out


def fetch_aws_prices(names: list[str], region: str) -> dict[str, Quote]:
    if region != fetch_aws.REGION:
        raise ValueError(f"région AWS non gérée : {region} (seule {fetch_aws.REGION} l'est)")
    with fetch_aws._open("AmazonEC2", None) as stream:
        ec2 = fetch_aws.select_ec2(fetch_aws.read_offer_rows(stream), names)
    source = fetch_aws.BASE.format(offer="AmazonEC2", region=region)
    return {name: {"price_h": inst["price_usd_hour"], "currency": "USD", "source": source}
            for name, inst in ec2["instances"].items()}


def fetch_scaleway_prices(names: list[str], region: str) -> dict[str, Quote]:
    rows = fetch_scaleway.select_instances(list(fetch_scaleway.iter_products(zone=region)), names)
    by_upper = {n.upper(): n for n in names}
    return {by_upper[r["type"].upper()]: {"price_h": r["price_eur_hour"], "currency": "EUR",
                                          "source": fetch_scaleway.CATALOG_URL}
            for r in rows}


def fetch_ovh_prices(names: list[str], region: str) -> dict[str, Quote]:
    addons = fetch_ovh.index_addons(fetch_ovh.fetch_catalog())
    source = f"{fetch_ovh.CATALOG_URL}?ovhSubsidiary=FR"
    out = {}
    for name in names:
        if f"{name}.consumption" not in addons:
            continue
        inst = fetch_ovh.parse_instance(addons, name)
        out[name] = {"price_h": inst["price_eur_hour"], "currency": "EUR", "source": source,
                     "local_disk_gb": inst["local_disk_gb"] or 0}
    return out


FETCHERS: dict[str, Fetcher] = {
    "azure": fetch_azure_prices,
    "aws": fetch_aws_prices,
    "scaleway": fetch_scaleway_prices,
    "ovhcloud": fetch_ovh_prices,
}

# Libellés des statuts, affichés dans le terminal et dans la page Streamlit.
STATUS_LABELS = {
    "updated": "mis à jour",
    "unchanged": "inchangé",
    "manual": "saisie manuelle",
    "skipped": "ignoré",
    "failed": "échec",
    "missing": "introuvable",
}


def _call(fetcher: Fetcher, names: list[str], region: str) -> tuple[dict[str, Quote] | None, str | None]:
    try:
        return fetcher(names, region), None
    except Exception as exc:  # noqa: BLE001 — une panne d'API ne doit pas tout arrêter
        return None, f"{type(exc).__name__}: {exc}"[:300]


def refresh(rows: list[dict[str, Any]], fetchers: dict[str, Fetcher] | None = None,
            fx_fetcher: Callable[[], dict[str, Any]] | None = fetch_ecb.fetch,
            skip: tuple[str, ...] | list[str] = (), today: str | None = None,
            ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Renvoie (nouvelles lignes, rapport). Ne lit ni n'écrit aucun fichier."""
    fetchers = FETCHERS if fetchers is None else fetchers
    today = today or dt.date.today().isoformat()
    new_rows = copy.deepcopy(rows)

    # 1. Taux de change.
    old_rate, old_rate_date = build_providers.fx_from_rows(rows)
    fx = {"eur_per_usd": old_rate, "date": old_rate_date, "status": "unchanged", "detail": ""}
    if fx_fetcher is not None:
        try:
            got = fx_fetcher()
            fx.update(eur_per_usd=got["eur_per_usd"], date=got["date"], status="updated",
                      detail=f"BCE : 1 EUR = {got['usd_per_eur']} USD")
        except Exception as exc:  # noqa: BLE001
            fx.update(status="failed", detail=f"{type(exc).__name__}: {exc}"[:300])
    else:
        fx.update(status="skipped", detail="taux non rafraîchi")

    # 2. Appels aux API, un provider par fil d'exécution.
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in new_rows:
        if r["mode"] == "api":
            groups.setdefault(r["provider"], []).append(r)
    calls = {pid: g for pid, g in groups.items() if pid not in skip and pid in fetchers}
    results: dict[str, tuple[dict[str, Quote] | None, str | None]] = {}
    if calls:
        with ThreadPoolExecutor(max_workers=len(calls)) as pool:
            futures = {pid: pool.submit(_call, fetchers[pid], [r["name"] for r in g], g[0]["region"])
                       for pid, g in calls.items()}
            results = {pid: f.result() for pid, f in futures.items()}

    # 3. Mise à jour des lignes.
    changes = []
    for old, new in zip(rows, new_rows):
        status, detail = "unchanged", ""
        pid = new["provider"]
        if new["mode"] != "api":
            status, detail = "manual", "API de prix avec clé : prix saisi à la main"
        elif pid in skip:
            status, detail = "skipped", "ignoré à la demande"
        elif pid not in fetchers:
            status, detail = "failed", "aucun script de relevé pour ce provider"
        else:
            quotes, error = results[pid]
            if error is not None:
                status, detail = "failed", error
            elif new["name"] not in quotes:
                status, detail = "missing", "VM absente de la réponse de l'API"
            else:
                q = quotes[new["name"]]
                new.update(price_h=q["price_h"], currency=q["currency"], source=q["source"],
                           as_of=today)
                if q.get("local_disk_gb") is not None:
                    new["local_disk_gb"] = float(q["local_disk_gb"])
                status = "updated" if abs(q["price_h"] - old["price_h"]) > 1e-9 else "unchanged"
        # Conversion en euros au taux retenu (prix en USD seulement).
        if new["currency"] == "USD":
            new["eur_per_usd"] = fx["eur_per_usd"]
        else:
            new["eur_per_usd"] = None
        new["price_eur_h"] = vm_catalog.to_eur(new["price_h"], new["currency"], new["eur_per_usd"])
        if new["currency"] == "USD" and status != "updated" and \
                abs(new["price_eur_h"] - old["price_eur_h"]) > 1e-9:
            detail += " ; prix en USD inchangé, écart dû au taux de change"
        delta = (new["price_eur_h"] - old["price_eur_h"]) / old["price_eur_h"] * 100
        changes.append({"provider": pid, "size": new["size"], "name": new["name"],
                        "old_price_eur_h": old["price_eur_h"], "new_price_eur_h": new["price_eur_h"],
                        "delta_pct": round(delta, 2), "as_of": new["as_of"],
                        "status": status, "detail": detail.strip(" ;")})

    report = {"date": today, "fx": fx, "changes": changes,
              "summary": {s: sum(c["status"] == s for c in changes) for s in STATUS_LABELS}}
    return new_rows, report


def run(skip: tuple[str, ...] | list[str] = (), dry_run: bool = False,
        csv_path: Path | str = vm_catalog.CSV_PATH, report_path: Path | str = REPORT_PATH,
        **kwargs: Any) -> dict[str, Any]:
    """Rafraîchit et écrit les fichiers (sauf `dry_run`). Renvoie le rapport."""
    rows = vm_catalog.load(csv_path)
    new_rows, report = refresh(rows, skip=skip, **kwargs)
    errors = vm_catalog.validate(new_rows)
    if errors:
        raise ValueError("catalogue rafraîchi invalide :\n" + "\n".join(errors))
    if not dry_run:
        build_providers.build(new_rows)  # valide avant d'écrire quoi que ce soit
        with open(report_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        vm_catalog.save(new_rows, csv_path)
        build_providers.write(new_rows)
    return report


def load_last_report(path: Path | str = REPORT_PATH) -> dict[str, Any] | None:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return None


def format_report(report: dict[str, Any]) -> str:
    fx = report["fx"]
    lines = [f"Rafraîchissement du {report['date']}",
             f"Taux : 1 USD = {fx['eur_per_usd']} EUR (BCE {fx['date']}, "
             f"{STATUS_LABELS.get(fx['status'], fx['status'])}) {fx['detail']}".rstrip(), "",
             f"{'provider':<10} {'taille':<6} {'VM':<17} {'avant €/h':>10} {'après €/h':>10} "
             f"{'écart':>8}  statut"]
    for c in report["changes"]:
        lines.append(f"{c['provider']:<10} {c['size']:<6} {c['name']:<17} "
                     f"{c['old_price_eur_h']:>10.6f} {c['new_price_eur_h']:>10.6f} "
                     f"{c['delta_pct']:>+7.2f}%  {STATUS_LABELS[c['status']]}"
                     + (f" ({c['detail']})" if c["detail"] else ""))
    s = report["summary"]
    lines += ["", ", ".join(f"{n} {STATUS_LABELS[k]}" for k, n in s.items() if n)]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--skip", nargs="*", default=[], choices=sorted(FETCHERS),
                        help="providers à ne pas interroger (ex. aws, long à télécharger)")
    parser.add_argument("--dry-run", action="store_true", help="affiche sans rien écrire")
    args = parser.parse_args(argv)
    report = run(skip=args.skip, dry_run=args.dry_run)
    print(format_report(report))
    if not args.dry_run:
        print(f"\nécrit : {vm_catalog.CSV_PATH.name}, providers.json, {REPORT_PATH.name}")
    return 1 if report["summary"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
