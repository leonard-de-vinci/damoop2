# cloud_costs — catalogue d'hébergeurs (brouillon)

> [!IMPORTANT]
> **Axe Cloud** (PI² DaMoOp). Module Python sans dépendance externe (bibliothèque standard uniquement). Il prépare la comparaison théorique des coûts (€, ressources, CO₂) entre Azure, AWS, GCP, Scaleway et OVHcloud. La documentation complète est dans `pi2-damoop/documentation/04-axe-cloud/` : fiches par hébergeur, `methodologie.md`, ADR 0002 à 0004.

## Contenu

| Fichier | Rôle |
|---|---|
| `catalogue_vm.csv` | **Liste des VM comparées** (source) : 2 tailles par provider (`small` 2 vCPU / 4 Go, `large` 4 vCPU / 16 Go), prix, date du relevé, source, mode (`api` ou `page`). Mis à jour par `refresh.py`. |
| `refresh.py` | **Rafraîchit les prix** depuis les API (Azure, AWS, Scaleway, OVHcloud) et le taux BCE ; réécrit le CSV et `providers.json` ; rapport dans `last_refresh.json`. |
| `cluster_cost.py` | Coût d'un cluster par provider : scaling **horizontal** (petites VM) ou **vertical** (grosses VM). |
| `vm_catalog.py` | Lecture, écriture et validation de `catalogue_vm.csv`. |
| `fetch_ecb.py` | Taux EUR / USD du jour (BCE, sans clé). |
| `providers.json` | Catalogue **généré** : une entrée par hébergeur, avec les constantes du modèle de coût (`cssdF`, `ccomF`, `cramE`…). Chaque valeur porte sa source, sa date et son mode (`api`, `page`, `estimate`). Contient aussi les constantes de l'article (`legacy_constants`). |
| `build_providers.py` | Prix des VM lus dans `catalogue_vm.csv` + autres valeurs relevées (trafic, SSD, PUE, CO₂…) + calculs dérivés (USD → EUR, `cssdF` = €/h × 24, CO₂) → écrit `providers.json`. |
| `catalog.py` | Chargement, validation, conversions (730 h/mois). |
| `co2.py` | Modèle CO₂ énergie × PUE × intensité + fabrication amortie (ADR 0003). |
| `fetch_azure.py` | Azure Retail Prices API (sans clé). |
| `fetch_aws.py` | AWS Price List Bulk API, fichiers régionaux lus en flux (sans clé). |
| `fetch_scaleway.py` | Catalogue public Scaleway (sans clé). |
| `fetch_ovh.py` | Catalogue de commande public OVHcloud (sans clé). |
| `fetch_carbon.py` | ADEME (mix électrique FR), Boavizta (puissance, fabrication), CSV carbone de Google. |
| `tests/` | Tests `unittest` hors ligne, sur des extraits réels des API (`tests/fixtures/`). |

Pas de script pour GCP : la Cloud Billing API exige une clé liée à un projet Google Cloud. Les prix GCP sont saisis à la main depuis les pages de tarifs (ADR 0004).

## Utilisation

```bash
# depuis la racine de damoop2
python -m unittest discover -s cloud_costs/tests -t .      # tests hors ligne
python -m cloud_costs.refresh                              # rafraîchit les prix (API) + providers.json
python -m cloud_costs.refresh --skip aws --dry-run         # plus rapide, sans rien écrire
python -m cloud_costs.build_providers                      # régénère providers.json depuis le CSV
python -m cloud_costs.cluster_cost                         # horizontal / vertical, exemple de référence

# relevés en ligne (lecture seule, API publiques)
python -m cloud_costs.fetch_azure Standard_B2s Standard_D4as_v5
python -m cloud_costs.fetch_aws t3a.medium                 # lit ~162 Mio en flux
python -m cloud_costs.fetch_scaleway BASIC3-X2C-4G
python -m cloud_costs.fetch_ovh c3-4 b3-16
python -m cloud_costs.fetch_carbon ademe
python -m cloud_costs.fetch_carbon boavizta azure standard_b2s
```

Les scripts `fetch_*` affichent du JSON. C'est `refresh.py` qui les appelle pour mettre à jour `catalogue_vm.csv` : si une API ne répond pas, l'ancien prix est gardé et l'échec est signalé. Google Cloud reste en saisie manuelle (`mode = page`). Les autres valeurs (trafic sortant, SSD, PUE, CO₂) restent dans `PROVIDERS` de `build_providers.py`, relevées le 2026-11-13 ; seuls leurs montants en USD sont reconvertis au taux du jour.

Dans l'application Streamlit : page **Cloud Catalog** (`views/cloud_catalog.py`), avec le bouton « Refresh prices » et la comparaison horizontal / vertical.

Aucune clé ni aucun secret n'est nécessaire. Si une source à clé est ajoutée plus tard, sa clé passera par une variable d'environnement, documentée ici.

## Limites du brouillon

- `cramT` est la valeur de l'article pour tous les hébergeurs, faute de banc d'essai.
- `ccomT` et `cssdT` d'Azure ne sont pas renseignés.
- Les constantes CO₂ sont dérivées d'un modèle **proposé** (ADR 0003), 40 à 10⁵ fois plus faibles que celles de l'article. `cssdE` y est exprimée **par jour**.
- `cluster_cost.py` utilise des règles **provisoires** (cache WiredTiger, remplissage 70 %, exemple de référence : 5 Go en cache, 15 Go sur disque, 3 nœuds), à remplacer par le filtre mémoire de l'équipe. Le trafic réseau et le CO₂ n'y sont pas comptés.
- Le recalcul des coûts d'un run pour chaque hébergeur n'est pas encore implémenté (prochaine étape, `04-axe-cloud/README.md` §4).
