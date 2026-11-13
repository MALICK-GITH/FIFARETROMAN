# Moteurs de prédiction inactifs — archivés le 2026-11-12

Ces modules ne sont importés par aucun fichier de production. La recherche
d'imports du 2026-11-12 ne trouve que leurs propres tests (déplacés ici avec
eux) et quelques documents historiques.

## Pourquoi ils sont ici

- `systeme_prediction_simple.py`, `systeme_prediction_quantique.py` : deux
  variantes de la même classe `SystemePredictionQuantique`, jamais instanciées
  par `fifa1.py` ni par les routes.
- `systeme_alternatifs_avance.py`, `maitre_pronostics.py`, `bots_alternatifs.py` :
  heuristiques de paris alternatifs remplacées par le consensus d'API.
- `prediction_apis.py` : ancienne façade des quatre APIs. `fifa1.py` garde la
  constante `PREDICTION_APIS_AVAILABLE = False` : le chemin est fermé depuis
  longtemps.
- `ai_models_manager.py` : sauvegarde/chargement de modèles sérialisés. Aucun
  modèle n'existe sur disque et aucun code ne l'appelle.

Les tests déplacés ici testaient uniquement ces modules : les laisser à la
racine aurait cassé la collecte des tests.

## Restauration

Depuis la racine du dépôt :

```bash
mv archive/moteurs_inactifs_2026-11-12/*.py .
```

Attention : ces fichiers s'importent entre eux par leur nom de module et
supposent être à la racine. Les déplacer dans un sous-dossier sans restaurer le
`sys.path` casse leurs imports relatifs.

## Ce qui n'est pas archivé

`match_prediction_consensus.py`, `oracxpred_engine.py`,
`hybrid_prediction_engine.py`, `smart_market_selector.py`, `pitch_oracle.py`,
`patterno_api.py` et `coupon_engine_router.py` restent à la racine : le moteur
hybride et le Smart Market Selector ne servent que les routes de test admin,
mais ils dépendent de modules actifs et sont appelés par `fifa1.py`.
