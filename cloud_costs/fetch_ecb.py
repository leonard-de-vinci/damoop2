"""Taux de change EUR / USD du jour, publié par la Banque centrale européenne (sans clé).

[Axe Cloud] Source : https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml
Le fichier donne le nombre d'USD pour 1 EUR (ex. 1.0704). Le catalogue utilise l'inverse :
le nombre d'EUR pour 1 USD.

Usage :
    python -m cloud_costs.fetch_ecb
"""
from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET

from cloud_costs import _http

ECB_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"


def parse_usd(xml_bytes: bytes) -> dict[str, object]:
    """{'date', 'usd_per_eur', 'eur_per_usd'} à partir du XML de la BCE."""
    root = ET.fromstring(xml_bytes)
    for cube in root.iter():
        if cube.tag.endswith("Cube") and cube.get("time"):
            for child in cube:
                if child.get("currency") == "USD":
                    usd_per_eur = float(child.get("rate"))
                    return {"date": cube.get("time"), "usd_per_eur": usd_per_eur,
                            "eur_per_usd": round(1 / usd_per_eur, 6)}
    raise ValueError("taux USD absent du fichier de la BCE")


def fetch() -> dict[str, object]:
    return {**parse_usd(_http.get_bytes(ECB_URL)), "source": ECB_URL}


def main() -> int:
    json.dump(fetch(), sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
