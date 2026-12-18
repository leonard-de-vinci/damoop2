# Filtre mémoire et disque : premiers résultats

Les résultats viennent de `filtre_memoire.py`. Les paramètres MongoDB et Cassandra viennent de la tâche 3 (Geani). Les index et le catalogue de machines restent à intégrer.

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

## Plusieurs politiques de stockage (paramètres de Geani, tâche 3)

La mémoire utilisable par nœud est le cache WiredTiger pour MongoDB. Pour Cassandra, c'est la RAM moins le heap Java (50 %) et une réserve système de 1 ou 2 Go. Aucun gain de compression n'est supposé. Le seuil disque effectif vaut min(60 %, 1 − réserve disque) : 60 % pour MongoDB (réserve de 30 %), 50 % pour Cassandra (réserve de 50 %, STCS).

| Politique | Mémoire utilisable (4 / 16 Go) | B2s 4 Go | VM 16 Go |
|---|---|---|---|
| MongoDB (WiredTiger, snappy) | 1,5 / 7,5 Go | 6 nœuds | 3 nœuds |
| Cassandra (STCS, LZ4) | 1 / 6 Go | 9 nœuds | 3 nœuds |
| Firestore | serverless | 5 Go stockés | – |
| Snowflake | serverless | 5 Go stockés | – |

Ces résultats concordent avec le rapport de la tâche 3. Le disque (15 Go répliqués) n'est limitant dans aucun cas.

## Pour la suite

- Au jour 3, brancher les trois CSV. `n_min()` prend déjà tous les paramètres en argument.
- Au jour 4, envoyer à Malo et Sacha les nœuds, la RAM et le disque pour les 10 modèles TPC-C (environ 3 Go à 1 000 entrepôts).
- Vérifier la formule contre la documentation MongoDB Atlas (working set = documents fréquents + index).
