# cloud_costs — catalogue d'hébergeurs (brouillon)

> [!IMPORTANT]
> **Axe Cloud** (PI² DaMoOp). Module Python sans dépendance externe (bibliothèque standard uniquement). Il prépare la comparaison théorique des coûts (€, ressources, CO₂) entre Azure, AWS, GCP, Scaleway et OVHcloud. La documentation complète est dans `pi2-damoop/documentation/04-axe-cloud/` : fiches par hébergeur, `methodologie.md`, ADR 0002 à 0004.

## Contenu

| Fichier | Rôle |
|---|---|
| `providers.json` | Catalogue **généré** : une entrée par hébergeur, avec les constantes du modèle de coût (`cssdF`, `ccomF`, `cramE`…). Chaque valeur porte sa source, sa date et son mode (`api`, `page`, `estimate`). Contient aussi les constantes de l'article (`legacy_constants`). |
| `build_providers.py` | Valeurs relevées + calculs dérivés (USD → EUR, `cssdF` = €/h × 24, CO₂) → écrit `providers.json`. |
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
python -m cloud_costs.build_providers                      # régénère providers.json

# relevés en ligne (lecture seule, API publiques)
python -m cloud_costs.fetch_azure Standard_B2s Standard_D4as_v5
python -m cloud_costs.fetch_aws t3a.medium                 # lit ~162 Mio en flux
python -m cloud_costs.fetch_scaleway BASIC3-X2C-4G
python -m cloud_costs.fetch_ovh c3-4 b3-16
python -m cloud_costs.fetch_carbon ademe
python -m cloud_costs.fetch_carbon boavizta azure standard_b2s
```

Les scripts `fetch_*` affichent du JSON et **ne modifient pas** le catalogue. Pour mettre à jour : comparer leur sortie avec `PROVIDERS` dans `build_providers.py`, corriger, régénérer, relire le diff.

Aucune clé ni aucun secret n'est nécessaire. Si une source à clé est ajoutée plus tard, sa clé passera par une variable d'environnement, documentée ici.

## Limites du brouillon

- `cramT` est la valeur de l'article pour tous les hébergeurs, faute de banc d'essai.
- `ccomT` et `cssdT` d'Azure ne sont pas renseignés.
- Les constantes CO₂ sont dérivées d'un modèle **proposé** (ADR 0003), 40 à 10⁵ fois plus faibles que celles de l'article. `cssdE` y est exprimée **par jour**.
- Le recalcul des coûts d'un run pour chaque hébergeur n'est pas encore implémenté (prochaine étape, `04-axe-cloud/README.md` §4).
