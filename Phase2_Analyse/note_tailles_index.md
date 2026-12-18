# Taille des données et des index, modèle par modèle

| | |
|---|---|
| **Tâche** | 4 : taille des index et des données, modèle par modèle |
| **Auteur** | Abderraouf LAARBI |
| **Destinataires** | Mohamed Ali (filtre), Sacha (moteur de dimensionnement), toute l'équipe |
| **Date, version** | 18 décembre 2026, version 1 |
| **Fichiers** | `lib/tailles_modeles.py` ; dans `Phase2_Analyse/` : `tailles_modeles.csv`, `tailles_modeles_135.csv`, `index_par_modele.csv`, `effet_index_filtre.csv` |

## 1. En bref

- **Le simulateur ne calcule aucune taille d'index.** La « Data Model Size » de `costs.txt` ne contient que les données. Le champ `indexSize` de `conf/index.txt` n'est pas une taille d'index : c'est le nombre d'octets lus dans l'index à chaque accès.
- J'ai donc estimé les index moi-même, pour les 135 modèles. Pour vérifier ma lecture des modèles, je recalcule d'abord la taille des données : elle est **identique à celle du JAR sur 810 valeurs sur 810** (135 modèles × 6 volumes).
- **Les index pèsent 1,5 à 2,3 fois les données.** Pour le scénario commun, le working set (données + index) va de **9,2 à 30 Go**, alors que le filtre utilise aujourd'hui `index_go = 0`.
- **Le nombre d'index varie d'un modèle à l'autre** (13 à 20). Les index départagent des modèles que le filtre jugeait équivalents : le classement peut donc changer (section 5).

## 2. Ce que fait le simulateur aujourd'hui

| Élément | Où | Ce qu'il représente |
|---|---|---|
| Data Model Size | `DataModelGenerator.readConcept()` | Σ (taille de la ligne × nombre de documents), **sans index** |
| `indexSize` (3e champ de `index.txt`) | `DataModelCost.filterCost()` | Octets lus par accès : `Vram = indexSize + rowSize × …`. Ce n'est pas une empreinte |
| Drapeau « indexé » | `readKey()` | Posé selon le nom de la clé, où qu'elle se trouve, même dans un sous-document |
| Stockage (CO₂) | `DataModelCost`, `VssdE = dm.getSize() × copies` | Les données seules, sans index |

Dans `damoop2`, `index.txt` déclare **les 13 clés indexées** (DaMoOp1 en avait 10).

## 3. Méthode d'estimation

- **Règle A (estimation principale).** Chaque clé marquée « yes » dans `index.txt` est indexée partout où elle apparaît dans le modèle. C'est ce que le simulateur suppose déjà sans le dire. Une clé placée dans un sous-document donne un index multiclé, avec une entrée par élément du tableau.
- **Taille d'un index** = nombre d'entrées × (taille de la clé + 8 octets de pointeur, le RecordId de WiredTiger). Je n'applique ni compression ni surcoût de page (facteur 1), comme Geani pour les données.
- **Plancher** : on ne garde que l'index de clé primaire (`_id`) de chaque collection. Il figure dans la colonne `index_pk_go`.
- **Les 10 modèles** sont pris au classement de la page *Scenario Analysis* (Eq. 14, poids égaux, coûts moyennés sur les 7 tailles de cluster), restreint à 1 000 entrepôts. Le classement D̃ (Eq. 16-17) donne **les mêmes 10 modèles**.

## 4. Résultats (1 000 entrepôts)

| Rang | Modèle | Données (Go) | Index (Go) | Total (Go) | Nb d'index | Collections |
|---|---|---|---|---|---|---|
| 1 | M134 | 11,88 | 18,12 | 30,00 | 13 | 1 |
| 2 | M132 | 5,16 | 9,48 | 14,64 | 13 | 2 |
| 3 | M129 | 3,06 | 6,18 | 9,24 | 13 | 2 |
| 4 | M124 | 5,16 | 9,48 | 14,64 | 14 | 3 |
| 5 | M121 | 3,06 | 6,18 | 9,24 | 14 | 3 |
| 6 | M126 | 8,88 | 14,64 | 23,52 | 14 | 2 |
| 7 | M116 | 5,16 | 9,48 | 14,64 | 15 | 4 |
| 8 | M118 | 5,88 | 11,16 | 17,04 | 15 | 3 |
| 9 | M113 | 3,06 | 6,18 | 9,24 | 15 | 4 |
| 10 | M128 | 6,42 | 10,50 | 16,92 | 13 | 2 |

Ce qui compte, c'est **où se trouve l'index, plus que leur nombre**. Un fragment de Warehouse en plus ajoute un index sur 1 000 documents, soit 12 Ko. En revanche, imbriquer Customer dans Order recopie les clés de Customer pour chaque commande : 60 millions d'entrées au lieu de 30. L'index sur `c_last` (50 octets) passe ainsi de 1,74 à 3,48 Go.

## 5. Effet sur le filtre : le classement peut changer

Nombre de nœuds donné par `n_min()` (Mohamed Ali), avec MongoDB sur des VM de 4 Go, 3 copies et 60 % de RAM :

| Rang | Modèle | Sans index | Index `_id` seuls | Index, règle A |
|---|---|---|---|---|
| 1 | M134 | 15 | 15 | **36** |
| 2 | M132 | 6 | 9 | **18** |
| 3 | M129 | 6 | 6 | **12** |
| 4 / 5 | M124 / M121 | 6 / 6 | 9 / 6 | **18 / 12** |
| 7 / 9 | M116 / M113 | 6 / 6 | 9 / 6 | **18 / 12** |

- **Sans index, M132 et M129 demandent tous deux 6 nœuds. Avec les index, M129 en demande un tiers de moins (12 contre 18).** On retrouve le même écart dans les paires M124/M121 et M116/M113. Dans chaque paire, le modèle où Customer contient ses commandes est plus léger que celui où chaque commande recopie son client. Les deux modèles d'une même paire sont presque à égalité au classement actuel : un coût de cluster suffira à inverser leur ordre.
- **Le n° 1 actuel (M134, tout dans une seule collection) devient le plus cher à héberger : 36 nœuds**, soit 3 fois plus que M129. Sur des VM de 16 Go, il en faut 9 contre 3.
- Le tableau officiel avant/après, avec les prix, reste celui de Sacha. Ces chiffres sont un aperçu.

## 6. Limites

- Une estimation, pas une mesure : la compression de préfixe de WiredTiger réduit les index, le remplissage partiel des pages les augmente.
- La règle A indexe tout ce que déclare `index.txt`. La bonne valeur se trouve entre le plancher (`_id`) et la règle A, et dépend des index qu'on décide vraiment de créer. **Question au prof : les 13 index déclarés sont-ils voulus ?**
- Je compte les index une seule fois dans la mémoire, comme le working set dans la lecture de Mohamed Ali, à confirmer.

## 7. Référence : Ernest (Venkataraman et al., NSDI 2016)

**Ce qu'elle dit.** Ernest prédit le temps d'un job d'analytique (Spark) en fonction du nombre de machines, avec
`temps = θ0 + θ1 × (échelle / machines) + θ2 × log(machines) + θ3 × machines` :
un coût fixe, du calcul parallèle, une agrégation en arbre et une communication tous-vers-un. Les θ sont **calés par moindres carrés non négatifs** sur quelques exécutions réelles faites sur des échantillons (0,1 % à 10 % des données, 1 à 16 machines). Les essais sont choisis par **plan d'expérience optimal**. Résultats annoncés : erreur moyenne inférieure à 20 %, inférieure à 12 % pour la plupart des jobs, et un coût d'entraînement inférieur à 5 % pour les jobs longs. L'outil sert à choisir le nombre de machines (16 au lieu de 64, soit un coût 4 fois plus faible sur un pipeline) et le type d'instance.

**Ce qu'on garde.** Notre modèle de coût a **la même forme**. Le temps d'un filtre vaut a/N (lecture répartie) + b × N (communication). C'est le terme θ1 + θ3 d'Ernest, d'où ma formule N\* = √(a/b). La différence est que nos coefficients sont des **constantes écrites en dur** (`cramT`, `ccomT`…), dont certaines sont fausses ou écrasées (diapo bonus). L'idée à reprendre est de **caler ces constantes sur quelques essais réels** choisis par plan d'expérience, au lieu de les fixer à la main.

**Ce qu'on écarte.** Ernest ne prédit que le temps d'un job batch : pas la mémoire, pas le CO₂, pas le modèle de données. Il suppose aussi de pouvoir exécuter le vrai système, alors que DaMoOp compare 135 modèles **sans les déployer**. Le terme log(machines) (agrégation en arbre) ne correspond à aucune de nos requêtes.

## 8. Suite

- Sacha et Mohamed Ali : brancher `tailles_modeles.csv`. La colonne `index_go` remplace le `0` provisoire, `index_pk_go` sert de borne basse.
- Ajouter un paramètre « index créés » (règle A ou `_id` seuls) au filtre, selon la réponse du prof.
- Diapo bonus sur les constantes : voir `diapo_tailles_index.pptx`.
