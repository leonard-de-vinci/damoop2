"""
filtre_memoire.py - Filtre mémoire et disque : nombre minimal de nœuds.

Tâche 2 (Mohamed Ali) du découpage « Prochaine réunion ».
Transforme la formule N_min de la note T5 en calcul Python, avec les
hypothèses du prof :
  - warm start : le working set tient en mémoire vive ;
  - au plus 60 % de la mémoire utilisable par la base ;
  - au plus 60 % du stockage, après compression.

Working set (définition MongoDB Atlas) = documents fréquemment accédés + index.

Deux contraintes, on retient la plus forte :
  mémoire : part_chaude × données + index  ≤  taux_ram × mem_utile_noeud × N
            (× copies si memoire_par_copie=True)
  disque  : données × surcoût_format × compression × copies  ≤  taux_disque × disque_noeud × N

Lecture retenue (à confirmer par le prof) : les copies se comptent sur le
disque, la mémoire ne contient qu'une fois le working set, réparti sur le
cluster. Le paramètre `memoire_par_copie` permet de basculer sur l'autre
lecture sans toucher au reste.

Toutes les tailles sont en Go.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, asdict


# ---------------------------------------------------------------------------
# Mémoire utilisable par la base
# ---------------------------------------------------------------------------

def cache_wiredtiger(ram_go: float) -> float:
    """Taille par défaut du cache WiredTiger (MongoDB) :
    max(50 % × (RAM − 1 Go), 256 Mo).
    Valeur provisoire, à remplacer par parametres_bdd.csv (Geani)."""
    return max(0.5 * (ram_go - 1.0), 0.25)


# ---------------------------------------------------------------------------
# Résultat
# ---------------------------------------------------------------------------

@dataclass
class ResultatFiltre:
    noeuds: int                 # nombre de nœuds retenu
    shards: int                 # nœuds ÷ copies
    copies: int
    n_memoire: int              # nœuds exigés par la contrainte mémoire (brut)
    n_disque: int               # nœuds exigés par la contrainte disque (brut)
    contrainte_active: str      # "mémoire", "disque" ou "copies"
    working_set_go: float
    stockage_total_go: float    # sur disque, compression et copies compris
    occupation_ram: float       # part de la mémoire utilisable occupée (0-1)
    occupation_disque: float    # part du stockage occupée (0-1)

    def as_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# Fonction principale
# ---------------------------------------------------------------------------

def n_min(
    donnees_go: float,
    *,
    ram_noeud_go: float,
    disque_noeud_go: float,
    part_chaude: float = 1.0,
    index_go: float = 0.0,
    mem_utile_noeud_go: float | None = None,
    compression: float = 1.0,
    surcout_format: float = 1.0,
    copies: int = 3,
    taux_ram: float = 0.60,
    taux_disque: float = 0.60,
    memoire_par_copie: bool = False,
    arrondi_copies: bool = True,
) -> ResultatFiltre:
    """Nombre minimal de nœuds pour un modèle de données.

    Paramètres
    ----------
    donnees_go         : taille des données (Data Model Size de costs.txt).
    ram_noeud_go       : RAM de la VM (catalogue de Malo).
    disque_noeud_go    : capacité SSD de la VM (catalogue de Malo).
    part_chaude        : part des données dans le working set (1.0 = warm start strict).
    index_go           : taille des index (Abderraouf).
    mem_utile_noeud_go : mémoire utilisable par la base sur un nœud (Geani).
                         Par défaut : règle du cache WiredTiger.
    compression        : taille compressée / taille brute (ex. 0.5 = moitié).
    surcout_format     : surcoût BSON / WiredTiger ou Cassandra sur disque (ex. 1.1).
    copies             : facteur de réplication.
    taux_ram, taux_disque : plafonds d'occupation (60 % par défaut).
    memoire_par_copie  : False = notre lecture (working set compté une fois) ;
                         True = chaque copie garde son working set en mémoire.
    arrondi_copies     : arrondit N au multiple de `copies` supérieur, pour que
                         chaque shard ait toutes ses copies (shards = N / copies).
    """
    if not 0 < part_chaude <= 1:
        raise ValueError("part_chaude doit être dans ]0, 1]")
    if copies < 1:
        raise ValueError("copies doit être ≥ 1")

    if mem_utile_noeud_go is None:
        mem_utile_noeud_go = cache_wiredtiger(ram_noeud_go)

    # Contrainte mémoire
    working_set = part_chaude * donnees_go + index_go
    besoin_ram = working_set * (copies if memoire_par_copie else 1)
    capa_ram_noeud = taux_ram * mem_utile_noeud_go
    n_mem = math.ceil(besoin_ram / capa_ram_noeud - 1e-9)

    # Contrainte disque (index stockés aussi sur disque)
    stockage = (donnees_go * surcout_format * compression + index_go) * copies
    capa_disque_noeud = taux_disque * disque_noeud_go
    n_disk = math.ceil(stockage / capa_disque_noeud - 1e-9)

    n = max(n_mem, n_disk, copies)
    if arrondi_copies:
        n = math.ceil(n / copies) * copies

    if n == n_mem and n_mem >= n_disk and n_mem >= copies:
        active = "mémoire"
    elif n_disk >= n_mem and n_disk >= copies:
        active = "disque"
    elif max(n_mem, n_disk) < copies:
        active = "copies"
    else:
        active = "mémoire" if n_mem >= n_disk else "disque"

    return ResultatFiltre(
        noeuds=n,
        shards=n // copies if arrondi_copies else math.ceil(n / copies),
        copies=copies,
        n_memoire=n_mem,
        n_disque=n_disk,
        contrainte_active=active,
        working_set_go=round(working_set, 3),
        stockage_total_go=round(stockage, 3),
        occupation_ram=round(besoin_ram / (n * mem_utile_noeud_go), 3),
        occupation_disque=round(stockage / (n * disque_noeud_go), 3),
    )


# ---------------------------------------------------------------------------
# Politiques de stockage : plusieurs bases, plusieurs stratégies
# ---------------------------------------------------------------------------
# Demande du prof : tester plusieurs politiques de stockage pour obtenir
# plusieurs dimensionnements, puis optimiser. Chaque politique dit :
#   - quelle mémoire de la VM est réellement utilisable par la base ;
#   - quel facteur appliquer aux données sur disque (compression, format,
#     marge de compactage) ;
#   - combien de copies par défaut ;
#   - si la base se dimensionne en nœuds (MongoDB, Cassandra) ou si elle est
#     gérée/serverless (Firestore, Snowflake), auquel cas le filtre nœuds ne
#     s'applique pas et seul le stockage est calculé.
#
# TOUTES LES VALEURS NUMÉRIQUES SONT PROVISOIRES : elles seront remplacées
# par parametres_bdd.csv (Geani), avec leurs sources.

def memoire_cassandra(ram_go: float) -> float:
    """Mémoire retenue pour Cassandra (parametres_bdd.csv, Geani) :
    RAM − heap Java (50 % de la RAM) − réserve OS (1 Go sous 8 Go de RAM, 2 Go sinon).
    Donne 1 Go pour une VM de 4 Go et 6 Go pour une VM de 16 Go.
    Hypothèse de simulation, pas une mesure."""
    heap = 0.5 * ram_go
    reserve_os = 1.0 if ram_go < 8 else 2.0
    return max(ram_go - heap - reserve_os, 0.25)


@dataclass
class Politique:
    nom: str
    base: str
    type_dim: str                 # "noeuds" ou "serverless"
    mem_utile: callable | None    # RAM VM (Go) -> mémoire utilisable (Go)
    compression: float            # taille compressée / brute (1 = aucun gain supposé)
    surcout_format: float         # journal, oplog, métadonnées... (1 = neutre, non mesuré)
    reserve_disque: float         # part du disque à garder libre (compactage, etc.)
    copies: int
    note: str = ""


# Valeurs de parametres_bdd.csv (Geani, version 1 du 18/12/2026).
# Compression et surcoûts à 1 : aucun gain ni surcoût supposé sans mesure.
POLITIQUES = {
    "mongodb": Politique(
        "MongoDB (WiredTiger, snappy)", "MongoDB", "noeuds", cache_wiredtiger,
        compression=1.0, surcout_format=1.0, reserve_disque=0.30, copies=3,
        note="replica set de 3 membres ; réserve disque 30 % (hypothèse)"),
    "cassandra_stcs": Politique(
        "Cassandra (STCS, LZ4)", "Cassandra", "noeuds", memoire_cassandra,
        compression=1.0, surcout_format=1.0, reserve_disque=0.50, copies=3,
        note="RF = 3 ; réserve disque 50 % (hypothèse prudente STCS)"),
    "firestore": Politique(
        "Firebase Firestore", "Firestore", "serverless", None,
        compression=1.0, surcout_format=1.0, reserve_disque=0.0, copies=1,
        note="serverless : pas de nœuds à choisir, réplication gérée"),
    "snowflake": Politique(
        "Snowflake", "Snowflake", "serverless", None,
        compression=1.0, surcout_format=1.0, reserve_disque=0.0, copies=1,
        note="serverless ; calcul en tailles d'entrepôt (XS, S...) ; compression non supposée"),
}


def taux_disque_effectif(taux_disque: float, reserve_disque: float) -> float:
    """Convention proposée par Geani pour ne pas compter deux fois la marge disque :
    seuil effectif = min(taux maximal, 1 − réserve disque)."""
    return min(taux_disque, 1.0 - reserve_disque)


def dimensionner_politiques(
    donnees_go: float,
    vms: dict[str, tuple],
    *,
    index_go: float = 0.0,
    politiques: list[str] | None = None,
    parts_chaudes=(1.0,),
    copies_possibles: tuple | None = None,
    taux_ram: float = 0.60,
    taux_disque: float = 0.60,
    memoire_par_copie: bool = False,
) -> list[dict]:
    """Calcule un dimensionnement pour chaque combinaison
    politique × VM × part chaude × copies, puis les classe.

    vms : {nom: (RAM Go, SSD Go)} ou {nom: (RAM Go, SSD Go, prix horaire)}.
    Le classement se fait sur le coût horaire si les prix sont fournis
    (catalogue de Malo), sinon sur la RAM totale provisionnée.
    """
    lignes = []
    for cle in politiques or POLITIQUES:
        p = POLITIQUES[cle]
        if p.type_dim == "serverless":
            lignes.append({
                "politique": p.nom, "base": p.base, "vm": "-", "part_chaude": None,
                "copies": "gérées", "noeuds": None, "shards": None,
                "stockage_total_go": round(donnees_go * p.compression * p.surcout_format + index_go, 3),
                "contrainte_active": "-", "cout_horaire": None, "ram_totale_go": None,
                "note": p.note,
            })
            continue
        for vm, spec in vms.items():
            ram, ssd = spec[0], spec[1]
            prix = spec[2] if len(spec) > 2 else None
            for h in parts_chaudes:
                for c in copies_possibles or (p.copies,):
                    r = n_min(
                        donnees_go, ram_noeud_go=ram, disque_noeud_go=ssd,
                        part_chaude=h, index_go=index_go,
                        mem_utile_noeud_go=p.mem_utile(ram),
                        compression=p.compression,
                        surcout_format=p.surcout_format,
                        copies=c, taux_ram=taux_ram,
                        taux_disque=taux_disque_effectif(taux_disque, p.reserve_disque),
                        memoire_par_copie=memoire_par_copie,
                    )
                    lignes.append({
                        "politique": p.nom, "base": p.base, "vm": vm, "part_chaude": h,
                        "copies": c, "noeuds": r.noeuds, "shards": r.shards,
                        "stockage_total_go": r.stockage_total_go,
                        "contrainte_active": r.contrainte_active,
                        "occupation_ram": r.occupation_ram,
                        "occupation_disque": r.occupation_disque,
                        "cout_horaire": round(r.noeuds * prix, 4) if prix else None,
                        "ram_totale_go": r.noeuds * ram,
                        "note": p.note,
                    })

    def cle_tri(l):
        if l["noeuds"] is None:
            return (1, 0)
        return (0, l["cout_horaire"] if l["cout_horaire"] is not None else l["ram_totale_go"])

    lignes.sort(key=cle_tri)
    for rang, l in enumerate(lignes, 1):
        l["rang"] = rang if l["noeuds"] is not None else None
    return lignes


# ---------------------------------------------------------------------------
# Ancienne formule T5 (pour comparaison avec la diapo 08)
# ---------------------------------------------------------------------------

def n_min_t5(ws_go, s_go, rf, cache_noeud_go, disque_noeud_go, u=0.7, k_compaction=1.0):
    """N_min = max(⌈WS×RF/(cache×u)⌉, ⌈S×RF×k/(disque×u)⌉, RF) - formule de la note T5."""
    return max(
        math.ceil(ws_go * rf / (cache_noeud_go * u)),
        math.ceil(s_go * rf * k_compaction / (disque_noeud_go * u)),
        rf,
    )


# ---------------------------------------------------------------------------
# Démo : diapo 08 refaite + analyse de sensibilité
# ---------------------------------------------------------------------------

# Hypothèses provisoires, à remplacer au jour 3 par les fichiers de l'équipe.
VM_PROVISOIRES = {
    # nom : (RAM Go, SSD Go) - B2s = machine du simulateur actuel
    "B2s (4 Go)": (4, 32),
    "VM 16 Go": (16, 128),
}


def _ligne(label, r: ResultatFiltre) -> str:
    return (f"{label:<38} {r.noeuds:>5} {r.shards:>6} {r.n_memoire:>6} {r.n_disque:>6}  "
            f"{r.contrainte_active:<8} {r.occupation_ram:>6.0%} {r.occupation_disque:>7.0%}")


def demo() -> list[dict]:
    lignes = []
    entete = (f"{'Cas':<38} {'Nœuds':>5} {'Shards':>6} {'N_mem':>6} {'N_disk':>6}  "
              f"{'Active':<8} {'RAM':>6} {'Disque':>7}")

    ram, ssd = VM_PROVISOIRES["B2s (4 Go)"]
    cache = cache_wiredtiger(ram)

    print("=== Diapo 08 refaite : 5 Go de données, 3 copies, B2s ===")
    print(f"Cache WiredTiger B2s : {cache:.2f} Go ; SSD supposé : {ssd} Go\n")
    ancien = n_min_t5(5, 5, 3, cache, ssd, u=0.7)
    print(f"Ancienne formule T5 (mémoire × copies, 70 %) : {ancien} nœuds\n")

    print(entete)
    cas = [
        ("Ancienne lecture (mém. × copies), 60 %", dict(memoire_par_copie=True)),
        ("Notre lecture (WS une fois), 60 %", dict(memoire_par_copie=False)),
    ]
    for label, kw in cas:
        r = n_min(5, ram_noeud_go=ram, disque_noeud_go=ssd, copies=3, **kw)
        print(_ligne(label, r))
        lignes.append({"analyse": "diapo08", "cas": label, "vm": "B2s (4 Go)", **r.as_dict()})

    print("\n=== Sensibilité à la part chaude (5 Go, 3 copies, notre lecture) ===")
    print(entete)
    for vm, (ram, ssd) in VM_PROVISOIRES.items():
        for h in (1.0, 0.5, 0.2):
            r = n_min(5, ram_noeud_go=ram, disque_noeud_go=ssd, part_chaude=h, copies=3)
            label = f"{vm}, part chaude {h:.0%}"
            print(_ligne(label, r))
            lignes.append({"analyse": "part_chaude", "cas": label, "vm": vm,
                           "part_chaude": h, **r.as_dict()})

    print("\n=== Sensibilité au plafond de RAM (B2s, part chaude 100 %) ===")
    print(entete)
    ram, ssd = VM_PROVISOIRES["B2s (4 Go)"]
    for t in (0.5, 0.6, 0.7, 0.8):
        r = n_min(5, ram_noeud_go=ram, disque_noeud_go=ssd, taux_ram=t, copies=3)
        label = f"B2s, taux RAM {t:.0%}"
        print(_ligne(label, r))
        lignes.append({"analyse": "taux_ram", "cas": label, "vm": "B2s (4 Go)",
                       "taux_ram": t, **r.as_dict()})

    print("\n=== Politiques de stockage (5 Go, part chaude 100 %, paramètres de Geani) ===")
    print(f"{'Rang':>4} {'Politique':<30} {'VM':<11} {'Nœuds':>5} {'Shards':>6} "
          f"{'Disque Go':>9} {'RAM tot.':>8}  Active")
    for l in dimensionner_politiques(5, VM_PROVISOIRES):
        print(f"{l['rang'] or '-':>4} {l['politique']:<30} {l['vm']:<11} "
              f"{l['noeuds'] if l['noeuds'] is not None else '-':>5} "
              f"{l['shards'] if l['shards'] is not None else '-':>6} "
              f"{l['stockage_total_go']:>9} "
              f"{l['ram_totale_go'] if l['ram_totale_go'] is not None else '-':>8}  "
              f"{l['contrainte_active']}")
        lignes.append({"analyse": "politiques", "cas": l["politique"], **{
            k: v for k, v in l.items() if k != "politique"}})
    return lignes


if __name__ == "__main__":
    import csv
    import sys

    lignes = demo()
    sortie = sys.argv[1] if len(sys.argv) > 1 else "sensibilite_filtre.csv"
    champs = sorted({k for l in lignes for k in l}, key=lambda k: (k not in ("analyse", "cas", "vm"), k))
    with open(sortie, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=champs)
        w.writeheader()
        w.writerows(lignes)
    print(f"\nRésultats écrits dans {sortie}")
