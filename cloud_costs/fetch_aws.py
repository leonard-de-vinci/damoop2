"""Prix AWS (eu-west-3, Paris) via l'AWS Price List Bulk API (publique, sans compte).

[Axe Cloud] Sources testées le 2026-11-13 :
* EC2 :  https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2/current/eu-west-3/index.csv
         (environ 162 Mio : lu en flux, ligne à ligne, sans être stocké) ;
* trafic sortant : .../AWSDataTransfer/current/eu-west-3/index.csv (environ 0,5 Mo).
La Query API (`pricing:GetProducts`) exige un compte AWS : elle n'est pas utilisée.

Le CSV commence par 5 lignes de métadonnées, puis l'en-tête. Prix en USD : la conversion
en EUR est faite par l'appelant, avec le taux BCE documenté dans providers.json.

Usage :
    python -m cloud_costs.fetch_aws t3a.medium m6i.xlarge
    python -m cloud_costs.fetch_aws t3a.medium --ec2-csv /chemin/AmazonEC2.csv   # fichier local
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import sys
import urllib.request
from typing import Any, Iterable, Iterator, TextIO

from cloud_costs import _http

BASE = "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/{offer}/current/{region}/index.csv"
REGION = "eu-west-3"
REGION_PREFIX = "EUW3"
METADATA_LINES = 5


def read_offer_rows(stream: TextIO) -> Iterator[dict[str, str]]:
    """Itère sur les lignes d'un CSV d'offre AWS, métadonnées sautées."""
    for _ in range(METADATA_LINES):
        stream.readline()
    yield from csv.DictReader(stream)


def select_ec2(rows: Iterable[dict[str, str]], instance_types: list[str],
               prefix: str = REGION_PREFIX) -> dict[str, Any]:
    """Prix à la demande Linux, tenancy partagée, sans logiciel préinstallé, + EBS gp3."""
    wanted = {f"{prefix}-BoxUsage:{t}": t for t in instance_types}
    result: dict[str, Any] = {"instances": {}, "ebs_gp3": None, "publication": None}
    for row in rows:
        if row.get("TermType") != "OnDemand":
            continue
        usage = row.get("usageType", "")
        if usage in wanted and row.get("operation") == "RunInstances" \
                and row.get("Tenancy") == "Shared" and row.get("Pre Installed S/W") == "NA" \
                and row.get("CapacityStatus") == "Used":
            result["instances"][wanted[usage]] = {
                "type": wanted[usage],
                "price_usd_hour": float(row["PricePerUnit"]),
                "vcpu": int(row["vCPU"]),
                "memory": row["Memory"],
                "network": row["Network Performance"],
                "processor": row["Physical Processor"],
            }
        elif usage == f"{prefix}-EBS:VolumeUsage.gp3":
            result["ebs_gp3"] = {"price_usd_gb_month": float(row["PricePerUnit"]), "unit": row["Unit"]}
    return result


def select_egress(rows: Iterable[dict[str, str]], prefix: str = REGION_PREFIX) -> list[dict[str, Any]]:
    """Paliers du trafic sortant vers Internet (`<prefix>-DataTransfer-Out-Bytes`)."""
    tiers = []
    for row in rows:
        if row.get("usageType") == f"{prefix}-DataTransfer-Out-Bytes" and row.get("TermType") == "OnDemand":
            end = row["EndingRange"]
            tiers.append({"from_gb": float(row["StartingRange"]),
                          "to_gb": None if end == "Inf" else float(end),
                          "price_usd_gb": float(row["PricePerUnit"])})
    return sorted(tiers, key=lambda t: t["from_gb"])


def _open(offer: str, local_path: str | None) -> TextIO:
    if local_path:
        return open(local_path, encoding="utf-8", newline="")
    url = BASE.format(offer=offer, region=REGION)
    req = urllib.request.Request(url, headers={"User-Agent": _http.USER_AGENT})
    resp = urllib.request.urlopen(req, timeout=600)  # noqa: S310
    return io.TextIOWrapper(resp, encoding="utf-8", newline="")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("types", nargs="+", help="ex. t3a.medium")
    parser.add_argument("--ec2-csv", help="fichier AmazonEC2 déjà téléchargé")
    parser.add_argument("--transfer-csv", help="fichier AWSDataTransfer déjà téléchargé")
    args = parser.parse_args(argv)
    with _open("AmazonEC2", args.ec2_csv) as stream:
        ec2 = select_ec2(read_offer_rows(stream), args.types)
    with _open("AWSDataTransfer", args.transfer_csv) as stream:
        egress = select_egress(read_offer_rows(stream))
    out = {**ec2, "egress_tiers": egress, "currency": "USD", "region": REGION,
           "source": BASE.format(offer="<offre>", region=REGION),
           "date": dt.date.today().isoformat(), "mode": "api"}
    del out["publication"]
    json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 0 if ec2["instances"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
