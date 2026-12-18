"""
tailles_modeles.py - Taille des données et des index, modèle par modèle.

Tâche 4 (Abderraouf) du découpage « Prochaine réunion ».
Alimente le filtre mémoire et disque (lib/filtre_memoire.py, Mohamed Ali)
et le moteur de dimensionnement (Sacha).

Ce que fait le simulateur aujourd'hui
-------------------------------------
- « Data Model Size » (costs.txt) = somme, pour chaque ligne (row) du modèle,
  de (taille de la ligne × nombre de documents). Les index n'y sont PAS.
- `indexSize` (3e champ de chaque clé dans conf/index.txt) n'est pas une
  empreinte : c'est le nombre d'octets lus dans l'index à chaque accès
  (Vram = indexSize + rowSize × ..., DataModelCost.filterCost()). Le
  simulateur n'a donc aucune taille totale d'index.
- Le drapeau « indexé » est posé par nom de clé, où que la clé se trouve dans
  le modèle (y compris dans un sous-document imbriqué).

Estimation retenue
------------------
Règle A (principale) : chaque clé marquée « yes » dans conf/index.txt est
indexée à chaque endroit où elle apparaît dans le modèle ; c'est l'hypothèse
implicite du simulateur, rendue explicite. Une clé imbriquée donne un index
multiclé, avec une entrée par élément du tableau.
Plancher : seul l'index de clé primaire (_id) de chaque collection.

Taille d'un index = nombre d'entrées × (taille de la clé + pointeur),
pointeur = 8 octets (RecordId WiredTiger). Ni compression de préfixe ni
remplissage partiel des pages : facteur 1, comme pour les données (Geani).

Usage
-----
    python -m lib.tailles_modeles                # volume 1000, top 10
    python -m lib.tailles_modeles --volume 1000 --top 10 --pointeur 8

Lit Input/signatures_TPC_C.txt, conf/keys.txt, conf/index.txt,
conf/config.txt et les costs.txt de Output/GeneratedDMs (à régénérer avec
les deux JAR s'ils sont absents). Écrit dans Phase2_Analyse/.
Bibliothèque standard uniquement.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import math
import re
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
GO = 1e9  # même convention que l'équipe (« le modèle de base fait environ 3 Go »)
METRIQUES = ("total_time_cost", "total_environmental_cost", "total_financial_cost")


# ---------------------------------------------------------------------------
# Lecture de la configuration
# ---------------------------------------------------------------------------

def lire_keys(path: Path) -> dict[str, int]:
    """conf/keys.txt : nom, taille (octets), sélectivité, type -> {clé: taille}."""
    tailles: dict[str, int] = {}
    for ligne in path.read_text(encoding="utf-8").splitlines():
        parts = [p.strip() for p in ligne.split(",")]
        if len(parts) >= 2 and parts[1].isdigit():
            tailles[parts[0]] = int(parts[1])
    return tailles


@dataclass
class InfoIndex:
    concept: str
    indexe: bool
    octets_acces: int       # « indexSize » du simulateur : octets lus par accès
    sharding: bool
    octets_sharding: int


def lire_index(path: Path) -> dict[str, InfoIndex]:
    """conf/index.txt : Concept,(clé, indexé, indexSize, sharding, shardingSize)*"""
    infos: dict[str, InfoIndex] = {}
    for ligne in path.read_text(encoding="utf-8").splitlines():
        t = [x.strip() for x in ligne.split(",")]
        if len(t) < 6:
            continue
        for i in range(1, len(t) - 4, 5):
            infos[t[i]] = InfoIndex(t[0], t[i + 1] == "yes", int(t[i + 2]),
                                    t[i + 3] == "yes", int(t[i + 4]))
    return infos


def lire_config(path: Path) -> tuple[int, dict[str, int]]:
    """conf/config.txt -> (volume de référence, {concept: effectif au volume de référence})."""
    effectifs: dict[str, int] = {}
    vol_ref = None
    dans_data = False
    for ligne in path.read_text(encoding="utf-8").splitlines():
        t = ligne.split()
        if not t:
            continue
        if t[0] == "Data":
            dans_data = True
            continue
        if dans_data and len(t) >= 2:
            effectifs[t[0]] = int(t[1])
            if vol_ref is None:          # 1re ligne = concept racine (Warehouse min max)
                vol_ref = int(t[1])
    return vol_ref, effectifs


def effectifs_au_volume(vol_ref: int, eff_ref: dict[str, int], volume: int) -> dict[str, int]:
    """Les effectifs croissent linéairement avec le nombre d'entrepôts."""
    return {c: n * volume // vol_ref for c, n in eff_ref.items()}


# ---------------------------------------------------------------------------
# Signatures de modèles
# ---------------------------------------------------------------------------
# Grammaire : Concept{(k1,k2,...);(k1,...)}|ref(a,b)|...
#             une clé peut être un sous-document : nom_cv(k1,k2,...,autre_cv(...))

@dataclass
class Item:
    nom: str
    enfants: list["Item"] | None = None    # None = clé simple ; liste = sous-document

    @property
    def imbrique(self) -> bool:
        return self.enfants is not None


@dataclass
class Collection:              # une « row » du simulateur = une collection physique
    concept: str
    items: list[Item] = field(default_factory=list)


def _lire_items(s: str, i: int) -> tuple[list[Item], int]:
    """Lit 'a,b,c_cv(...),...)' à partir de s[i] (après la parenthèse ouvrante)."""
    items: list[Item] = []
    nom = ""
    while i < len(s):
        ch = s[i]
        if ch == "(":
            enfants, i = _lire_items(s, i + 1)
            items.append(Item(nom.strip(), enfants))
            nom = ""
        elif ch == ",":
            if nom.strip():
                items.append(Item(nom.strip()))
            nom = ""
            i += 1
        elif ch == ")":
            if nom.strip():
                items.append(Item(nom.strip()))
            return items, i + 1
        else:
            nom += ch
            i += 1
    raise ValueError(f"parenthèse non fermée : {s}")


def parser_signature(sig: str) -> list[Collection]:
    collections: list[Collection] = []
    for part in sig.strip().split("|"):
        if "{" not in part:
            continue                      # référence (orders(...), serves(...)) : pas de stockage
        concept, corps = part.split("{", 1)
        corps = corps.rstrip("}")
        for row in _split_rows(corps):
            items, _ = _lire_items(row, 1)   # row = '(...)'
            collections.append(Collection(concept, items))
    return collections


def _split_rows(corps: str) -> list[str]:
    """Découpe '(..);(..)' au niveau 0 uniquement."""
    rows, prof, cur = [], 0, ""
    for ch in corps:
        if ch == ";" and prof == 0:
            rows.append(cur)
            cur = ""
            continue
        prof += (ch == "(") - (ch == ")")
        cur += ch
    if cur:
        rows.append(cur)
    return rows


def premiere_cle(items: list[Item]) -> str:
    return items[0].nom


def concepts_initiaux(sig_base: str) -> dict[str, str]:
    """Clé -> concept du modèle relationnel de départ (InfoCptsInit dans le Java)."""
    m: dict[str, str] = {}
    for col in parser_signature(sig_base):
        for it in col.items:
            m[it.nom] = col.concept
    return m


# ---------------------------------------------------------------------------
# Taille des données (réplique DataModelGenerator.readConcept/readRow/readKeyComplex)
# ---------------------------------------------------------------------------

def _multiplicite(cle_parent: str, cle_enfant: str, cpt_init, eff) -> int:
    """Nombre d'éléments imbriqués par document parent (division entière Java, plancher 1)."""
    m = eff[cpt_init[cle_enfant]] // eff[cpt_init[cle_parent]]
    return m if m > 1 else 1


def _taille_items(items: list[Item], tailles, cpt_init, eff) -> float:
    total = 0.0
    for it in items:
        if it.imbrique:
            m = _multiplicite(premiere_cle(items), premiere_cle(it.enfants), cpt_init, eff)
            total += tailles.get(it.nom, 0) + m * _taille_items(it.enfants, tailles, cpt_init, eff)
        else:
            total += tailles.get(it.nom, 0)
    return total


def nb_documents(col: Collection, cpt_init, eff) -> int:
    return eff[cpt_init[premiere_cle(col.items)]]


def taille_donnees(collections: list[Collection], tailles, cpt_init, eff) -> float:
    return sum(_taille_items(c.items, tailles, cpt_init, eff) * nb_documents(c, cpt_init, eff)
               for c in collections)


# ---------------------------------------------------------------------------
# Index
# ---------------------------------------------------------------------------

@dataclass
class Index:
    collection: str          # libellé de la collection (concept + n° de fragment)
    cle: str
    niveau: int              # 0 = champ de premier niveau, 1+ = sous-document (index multiclé)
    primaire: bool           # clé primaire de la collection (_id)
    entrees: int
    octets_entree: int

    @property
    def octets(self) -> float:
        return float(self.entrees) * self.octets_entree


def inventaire_index(collections: list[Collection], tailles, infos: dict[str, InfoIndex],
                     cpt_init, eff, pointeur: int = 8) -> list[Index]:
    """Règle A : toute clé « yes » de index.txt, à chaque endroit où elle apparaît."""
    res: list[Index] = []
    rang_fragment: dict[str, int] = {}
    for col in collections:
        rang_fragment[col.concept] = rang_fragment.get(col.concept, 0) + 1
        libelle = f"{col.concept}#{rang_fragment[col.concept]}"
        ndoc = nb_documents(col, cpt_init, eff)

        def parcourir(items: list[Item], elements: int, niveau: int) -> None:
            for j, it in enumerate(items):
                if it.imbrique:
                    m = _multiplicite(premiere_cle(items), premiere_cle(it.enfants), cpt_init, eff)
                    parcourir(it.enfants, elements * m, niveau + 1)
                    continue
                info = infos.get(it.nom)
                if info is None or not info.indexe:
                    continue
                res.append(Index(libelle, it.nom, niveau, niveau == 0 and j == 0,
                                 elements, tailles.get(it.nom, 0) + pointeur))

        parcourir(col.items, ndoc, 0)
    return res


# ---------------------------------------------------------------------------
# costs.txt et classement (même calcul que lib/scenarios.sc_compute_rankings)
# ---------------------------------------------------------------------------

_ETOILES = re.compile(r"^\*{5,}\s*$")


def lire_costs(path: Path) -> list[dict]:
    blocs, lignes, i = [], path.read_text(encoding="utf-8", errors="ignore").splitlines(), 0
    while i < len(lignes):
        if not _ETOILES.match(lignes[i].strip()):
            i += 1
            continue
        b: dict = {}
        i += 1
        while i < len(lignes) and not _ETOILES.match(lignes[i].strip()):
            k, _, v = lignes[i].partition(":")
            if k.strip() == "Data Volume":
                b["volume"] = int(float(v))
            elif k.strip() == "Data Model Size":
                b["data_model_size"] = float(v)
            elif k.strip() == "#servers":
                b["servers"] = int(float(v))
            i += 1
        i += 1
        while i < len(lignes) and not _ETOILES.match(lignes[i].strip()):
            if lignes[i].strip().startswith("All queries (Total Cost)"):
                i += 1
                while i < len(lignes) and lignes[i].strip():
                    k, _, v = lignes[i].strip().partition(":")
                    if v:
                        try:
                            b["total_" + k.strip().lower().replace(" ", "_")] = float(v)
                        except ValueError:
                            pass
                    i += 1
            i += 1
        blocs.append(b)
    return blocs


def _eq14(valeurs: dict[str, float]) -> dict[str, float]:
    """Normalisation logarithmique de l'Eq. 14 : 0 = meilleur, 1 = pire."""
    lo = math.log1p(min(valeurs.values()))
    hi = math.log1p(max(valeurs.values()))
    den = hi - lo
    if den < 1e-30:
        return {k: 0.0 for k in valeurs}
    return {k: (math.log1p(v) - lo) / den for k, v in valeurs.items()}


def classement(blocs_par_modele: dict[str, list[dict]], volume: int) -> dict[str, dict]:
    """Rang composite (Eq. 14, poids égaux, coûts moyennés sur les tailles de cluster)
    et D-tilde (Eq. 16-17), comme la page Scenario Analysis."""
    moy: dict[str, dict[str, float]] = {}
    for m, blocs in blocs_par_modele.items():
        bs = [b for b in blocs if b.get("volume") == volume]
        moy[m] = {k: sum(b[k] for b in bs) / len(bs) for k in METRIQUES}
    norm = {k: _eq14({m: moy[m][k] for m in moy}) for k in METRIQUES}
    composite = {m: sum(norm[k][m] for k in METRIQUES) / 3 for m in moy}

    # D-tilde : score C par (volume, serveurs), normalisé sur toutes les lignes
    lignes = [(m, b) for m, blocs in blocs_par_modele.items()
              for b in blocs if b.get("volume") == volume]
    n_lignes = {k: _eq14({i: b[k] for i, (_, b) in enumerate(lignes)}) for k in METRIQUES}
    scores: dict[str, list[float]] = {}
    for i, (m, _) in enumerate(lignes):
        scores.setdefault(m, []).append(sum(n_lignes[k][i] for k in METRIQUES) / 3)
    dtilde = {}
    for m, s in scores.items():
        paires = list(combinations(s, 2))
        delta = sum(abs(a - b) for a, b in paires) / len(paires) if paires else 0.0
        dtilde[m] = 0.5 * delta + 0.5 * sum(s) / len(s)

    def rangs(d: dict[str, float]) -> dict[str, int]:   # rank(method="min")
        vals = sorted(d.values())
        return {m: vals.index(v) + 1 for m, v in d.items()}

    r_c, r_d = rangs(composite), rangs(dtilde)
    return {m: {"composite": composite[m], "rang": r_c[m],
                "d_tilde": dtilde[m], "rang_d_tilde": r_d[m], **moy[m]} for m in moy}


# ---------------------------------------------------------------------------
# Effet sur le filtre de Mohamed Ali (aperçu ; le tableau officiel est celui de Sacha)
# ---------------------------------------------------------------------------

def charger_filtre(root: Path):
    """Charge lib/filtre_memoire.py du dépôt analysé (Mohamed Ali)."""
    import sys
    spec = importlib.util.spec_from_file_location("filtre_memoire", root / "lib" / "filtre_memoire.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod          # requis par @dataclass
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# Programme principal
# ---------------------------------------------------------------------------

def lire_signatures(path: Path) -> list[tuple[str, str]]:
    """[(identifiant de modèle, signature)] dans l'ordre du fichier (= numérotation M0, M1...)."""
    lignes = [l.rstrip("\n") for l in path.read_text(encoding="utf-8").splitlines()]
    res = []
    for sig, chemin in zip(lignes[0::2], lignes[1::2]):
        rel = chemin.strip()
        for prefixe in ("Output/GeneratedDMs", "GeneratedDMs"):
            if rel.startswith(prefixe):
                rel = rel[len(prefixe):]
                break
        rel = rel.strip("/")
        res.append((rel or "TPC_C.xml", sig.strip()))
    return res


def main() -> None:
    p = argparse.ArgumentParser(description="Taille des données et des index, modèle par modèle.")
    p.add_argument("--root", type=Path, default=PROJECT_ROOT)
    p.add_argument("--volume", type=int, default=1000, help="nombre d'entrepôts (scénario commun : 1000)")
    p.add_argument("--top", type=int, default=10)
    p.add_argument("--pointeur", type=int, default=8, help="octets de pointeur par entrée d'index")
    p.add_argument("--out", type=Path, default=None, help="dossier de sortie (défaut : Phase2_Analyse)")
    a = p.parse_args()
    root, out = a.root, a.out or a.root / "Phase2_Analyse"
    out.mkdir(parents=True, exist_ok=True)

    tailles = lire_keys(root / "conf" / "keys.txt")
    infos = lire_index(root / "conf" / "index.txt")
    vol_ref, eff_ref = lire_config(root / "conf" / "config.txt")
    modeles = lire_signatures(root / "Input" / "signatures_TPC_C.txt")
    cpt_init = concepts_initiaux(modeles[0][1])
    label = {mid: f"M{i}" for i, (mid, _) in enumerate(modeles)}

    # 1. costs.txt
    gdm = root / "Output" / "GeneratedDMs"
    blocs = {}
    for mid, _ in modeles:
        f = (gdm if mid == "TPC_C.xml" else gdm / mid) / "costs.txt"
        if not f.exists():
            raise SystemExit(f"costs.txt manquant : {f}\nRelancer DMgeneration.jar puis CostCalculation.jar.")
        blocs[mid] = lire_costs(f)

    # 2. Validation : notre lecture des modèles redonne la Data Model Size du JAR,
    #    pour tous les modèles et tous les volumes.
    volumes = sorted({b["volume"] for bs in blocs.values() for b in bs})
    n_ok = n_tot = 0
    ecart_max = 0.0
    for mid, sig in modeles:
        cols = parser_signature(sig)
        for v in volumes:
            jar = next(b["data_model_size"] for b in blocs[mid] if b["volume"] == v)
            nous = taille_donnees(cols, tailles, cpt_init, effectifs_au_volume(vol_ref, eff_ref, v))
            e = abs(nous - jar) / jar
            ecart_max = max(ecart_max, e)
            n_ok += e < 1e-6
            n_tot += 1
    print(f"Validation Data Model Size : {n_ok}/{n_tot} identiques (écart relatif max {ecart_max:.1e})")

    # 3. Tailles au volume du scénario
    eff = effectifs_au_volume(vol_ref, eff_ref, a.volume)
    rk = classement(blocs, a.volume)
    lignes, detail = [], []
    for mid, sig in modeles:
        cols = parser_signature(sig)
        idx = inventaire_index(cols, tailles, infos, cpt_init, eff, a.pointeur)
        donnees = next(b["data_model_size"] for b in blocs[mid] if b["volume"] == a.volume)
        index_go = sum(i.octets for i in idx) / GO
        pk_go = sum(i.octets for i in idx if i.primaire) / GO
        r = rk[mid]
        lignes.append({
            "rang": r["rang"], "modele": label[mid],
            "donnees_go": round(donnees / GO, 4), "index_go": round(index_go, 4),
            "total_go": round(donnees / GO + index_go, 4),
            "index_pk_go": round(pk_go, 4),
            "nb_index": len(idx), "nb_index_imbriques": sum(i.niveau > 0 for i in idx),
            "nb_collections": len(cols),
            "ratio_index_donnees": round(index_go / (donnees / GO), 3),
            "rang_d_tilde": r["rang_d_tilde"], "score_composite": round(r["composite"], 5),
            "chemin": mid, "signature": sig,
        })
        for i in idx:
            detail.append({"modele": label[mid], "collection": i.collection, "cle": i.cle,
                           "niveau": i.niveau, "primaire": int(i.primaire), "entrees": i.entrees,
                           "octets_entree": i.octets_entree, "taille_go": round(i.octets / GO, 6)})
    lignes.sort(key=lambda l: (l["rang"], int(l["modele"][1:])))

    champs = list(lignes[0].keys())
    with open(out / "tailles_modeles_135.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=champs)
        w.writeheader()
        w.writerows(lignes)
    top = [l for l in lignes if l["rang"] <= a.top]
    with open(out / "tailles_modeles.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=champs)
        w.writeheader()
        w.writerows(top)
    top_ids = {l["modele"] for l in top}
    with open(out / "index_par_modele.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(detail[0].keys()))
        w.writeheader()
        w.writerows(d for d in detail if d["modele"] in top_ids)

    # 4. Aperçu : effet des index sur le nombre de nœuds (filtre de Mohamed Ali)
    fm = charger_filtre(root)
    vms = {"4 Go": (4, 32), "16 Go": (16, 128)}
    effet = []
    for l in top:
        for cle_pol in ("mongodb", "cassandra_stcs"):
            pol = fm.POLITIQUES[cle_pol]
            for nom_vm, (ram, ssd) in vms.items():
                kw = dict(ram_noeud_go=ram, disque_noeud_go=ssd, mem_utile_noeud_go=pol.mem_utile(ram),
                          compression=pol.compression, surcout_format=pol.surcout_format, copies=pol.copies,
                          taux_disque=fm.taux_disque_effectif(0.60, pol.reserve_disque))
                sans = fm.n_min(l["donnees_go"], index_go=0.0, **kw)
                plancher = fm.n_min(l["donnees_go"], index_go=l["index_pk_go"], **kw)
                avec = fm.n_min(l["donnees_go"], index_go=l["index_go"], **kw)
                effet.append({"rang": l["rang"], "modele": l["modele"], "base": pol.base, "vm": nom_vm,
                              "noeuds_sans_index": sans.noeuds, "noeuds_index_pk": plancher.noeuds,
                              "noeuds_avec_index": avec.noeuds,
                              "contrainte_avec_index": avec.contrainte_active,
                              "working_set_go": avec.working_set_go})
    with open(out / "effet_index_filtre.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(effet[0].keys()))
        w.writeheader()
        w.writerows(effet)

    # Résumé console
    print(f"\nScénario : {a.volume} entrepôts, top {a.top} (rang composite Eq. 14)")
    print(f"{'rang':>4} {'modèle':>6} {'données':>9} {'index':>8} {'total':>8} {'nb idx':>6} {'coll.':>5}")
    for l in top:
        print(f"{l['rang']:>4} {l['modele']:>6} {l['donnees_go']:>8.3f}G {l['index_go']:>7.3f}G "
              f"{l['total_go']:>7.3f}G {l['nb_index']:>6} {l['nb_collections']:>5}")
    nbs = sorted({l["nb_index"] for l in lignes})
    print(f"\nNombre d'index sur les 135 modèles : de {nbs[0]} à {nbs[-1]} ({len(nbs)} valeurs distinctes)")
    print(f"Fichiers écrits dans {out}")


if __name__ == "__main__":
    main()
