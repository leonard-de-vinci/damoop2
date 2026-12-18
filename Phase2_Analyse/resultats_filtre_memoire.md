# Filtre mémoire et disque : premiers résultats

Les résultats viennent de `filtre_memoire.py`. Les valeurs sont provisoires jusqu'au jour 3.

## Hypothèses provisoires (à remplacer par les fichiers de l'équipe)

| Paramètre | Valeur provisoire | Remplacé par |
|---|---|---|
| Mémoire utilisable par nœud | Cache WiredTiger `max(50 % × (RAM − 1 Go), 256 Mo)`, soit 1,5 Go sur une B2s | `parametres_bdd.csv` (Geani) |
| Compression, surcoût BSON | 1,0 (aucun effet) | `parametres_bdd.csv` (Geani) |
| Index | 0 Go | `tailles_modeles.csv` (Abderraouf) |
| VM | B2s (4 Go RAM, 32 Go SSD) et une VM de 16 Go (128 Go SSD) | `catalogue_vm.csv` (Malo) |
| Plafonds | 60 % de RAM, 60 % de disque | Hypothèses du prof |

Le nombre de nœuds est arrondi au multiple supérieur du nombre de copies, pour que chaque shard ait toutes ses copies.

## Diapo 08 refaite (5 Go, 3 copies, B2s)

| Cas | Nœuds | Shards | RAM occupée |
|---|---|---|---|
| Diapo 08 d'origine (mémoire × copies, 70 %) | **15** | – | – |
| Même lecture, à 60 % | 18 | 6 | 56 % |
| **Notre lecture** (working set compté une fois), à 60 % | **6** | 2 | 56 % |

La formule de T5 retrouve bien les 15 nœuds de la diapo 08. Le passage à 60 % ajoute 3 nœuds. Notre lecture divise le besoin par 3, puisque les copies ne pèsent plus que sur le disque. La question au prof est donc décisive : elle fait passer le besoin de 18 à 6 nœuds.

Le disque n'est jamais la contrainte active à ce volume (moins de 10 % occupés).

## Sensibilité à la part chaude (notre lecture, 3 copies)

| Part chaude | B2s (4 Go) | VM 16 Go |
|---|---|---|
| 100 % | 6 nœuds, contrainte mémoire | 3 nœuds, plancher des copies |
| 50 % | 3 nœuds, contrainte mémoire | 3 nœuds, plancher des copies |
| 20 % | 3 nœuds, plancher des copies | 3 nœuds, plancher des copies |

En dessous de 50 % de part chaude, le plancher des 3 copies décide seul. Avec une VM de 16 Go, 3 nœuds suffisent même en warm start strict. Pour Malo, c'est l'argument du scaling vertical à petit volume.

## Sensibilité au plafond de RAM (B2s, part chaude 100 %)

| Plafond | 50 % | 60 % | 70 % | 80 % |
|---|---|---|---|---|
| Nœuds | 9 | 6 | 6 | 6 |

L'arrondi au multiple de 3 lisse l'effet : de 60 % à 80 %, on reste à 6 nœuds.

## Plusieurs politiques de stockage (demande du prof)

`dimensionner_politiques()` calcule un dimensionnement pour chaque combinaison politique × VM × part chaude × copies, puis classe les résultats. Le classement suit le coût horaire si le catalogue de Malo fournit les prix, sinon la RAM totale provisionnée. Exemple avec 5 Go et une part chaude de 100 % (valeurs provisoires) :

| Politique | B2s : nœuds / disque | VM 16 Go : nœuds / disque |
|---|---|---|
| MongoDB, snappy | 6 / 8,3 Go | 3 / 8,3 Go |
| MongoDB, zstd | 6 / 5,8 Go | 3 / 5,8 Go |
| Cassandra, STCS | 6 / 11,3 Go | 3 / 11,3 Go |
| Cassandra, LCS | 6 / 8,3 Go | 3 / 8,3 Go |
| Firestore | serverless : 5 Go stockés | |
| Snowflake | serverless : 1,5 Go stockés (compression en colonnes) | |

À ce volume, la mémoire décide pour toutes les politiques. La politique change surtout le disque. Elle comptera davantage pour TPC-C à grand volume.

Firestore et Snowflake n'ont pas de nœuds à choisir : le filtre nœuds ne s'y applique pas. Pour eux, il faudra un modèle de coût à l'usage (stockage plus opérations ou crédits).

## Pour la suite

- Au jour 3, brancher les trois CSV. `n_min()` prend déjà tous les paramètres en argument.
- Au jour 4, envoyer à Malo et Sacha les nœuds, la RAM et le disque pour les 10 modèles TPC-C (environ 3 Go à 1 000 entrepôts).
- Vérifier la formule contre la documentation MongoDB Atlas (working set = documents fréquents + index).
