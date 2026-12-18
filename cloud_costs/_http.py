"""Accès HTTP minimal (bibliothèque standard) pour les scripts `fetch_*`.

[Axe Cloud] Lecture seule d'API publiques gratuites. Aucune authentification ici :
une clé éventuelle passe par une variable d'environnement, lue par le script concerné.
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any

USER_AGENT = "damoop-cloud-costs/0.1 (python-urllib)"
DEFAULT_TIMEOUT = 60


def build_url(base: str, params: dict[str, Any] | None = None) -> str:
    if not params:
        return base
    return f"{base}?{urllib.parse.urlencode(params)}"


def get_bytes(url: str, timeout: int = DEFAULT_TIMEOUT, headers: dict[str, str] | None = None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (URL https fixe)
        return resp.read()


def get_json(url: str, params: dict[str, Any] | None = None, timeout: int = DEFAULT_TIMEOUT,
             headers: dict[str, str] | None = None) -> Any:
    return json.loads(get_bytes(build_url(url, params), timeout=timeout, headers=headers))
