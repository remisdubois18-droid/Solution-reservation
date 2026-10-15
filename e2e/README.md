# Tests de bout en bout (navigateur réel)

Ce script pilote l'application dans Chromium comme le ferait une famille ou un agent :
réservation complète, lien personnel (consulter, déplacer, annuler), connexion avec double
authentification, agenda, administration, rapports, affichage sur téléphone (390 px), et
audit d'accessibilité **axe-core** (WCAG 2.2 AA) de chaque page. Il échoue au moindre
problème : erreur JavaScript, violation de la politique de sécurité du contenu (CSP),
requête en échec, défilement horizontal sur téléphone, violation d'accessibilité.

Ce que les tests Django (`manage.py test`) ne peuvent pas voir : le comportement réel du
navigateur (en-tête `Origin` des formulaires, exécution de la preuve anti-robot, CSP,
rendu à 320 px, focus clavier).

## Utilisation

```bash
cd e2e && npm install                      # une fois (axe-core et playwright)
npx playwright install chromium            # ou utiliser un Chromium déjà installé
# base de recette avec des données de démonstration :
createdb resco_e2e
RESCO_ENV=dev RESCO_DB_NAME=resco_e2e ../.venv/bin/python ../manage.py migrate
RESCO_ENV=dev RESCO_DB_NAME=resco_e2e ../.venv/bin/python ../manage.py seed_demo
# serveur :
RESCO_ENV=dev RESCO_DB_NAME=resco_e2e RESCO_SITE_URL=http://127.0.0.1:8801 \
  ../.venv/bin/python ../manage.py runserver 127.0.0.1:8801 --noreload &
# test (captures d'écran dans e2e/shots/) :
node run.cjs
```

Variables : `E2E_BASE` (adresse du site), `E2E_DB` (base utilisée pour lire les e-mails et le
secret TOTP de démonstration), `E2E_OUT` (dossier des captures).

Les comptes et le secret TOTP de démonstration viennent de `manage.py seed_demo`
(interdit en production). Ne jamais lancer ce test contre la production.
