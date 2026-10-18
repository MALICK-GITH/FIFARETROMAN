# Nouveau fournisseur de prédictions

Le site ne contacte plus les anciens fournisseurs ni les anciens moteurs
locaux.

Le point unique à compléter est `prediction_provider.py` :

- `provider_status()` active l’interface lorsque le nouvel API est prêt ;
- `predict_match(match, options)` recevra le match du flux Starz Relay Dash et
  les filtres choisis dans la page coupon ;
- la réponse normalisée devra contenir les choix, probabilités, marché,
  sélection, ligne éventuelle et cote réelle associée.

Pendant cette attente, la page détail et le générateur de coupon ne révèlent
aucune ancienne prédiction et ne consomment aucun crédit.
