# Traduction anglaise

Le texte de l'appli est écrit en français dans le code. En anglais, `app/static/i18n.js`
remplace chaque texte affiché grâce au dictionnaire `app/static/i18n-en.js`, généré ici.

- `tr/js*.tsv`, `tr/py.tsv` : traductions par numéro de ligne de `jslist.json` / `pylist.json`.
- `tr/extra*.tsv` : paires « français<TAB>anglais » ajoutées à la main. `{0}`, `{1}`… sont des valeurs.
- Après un ajout : `python3 tools/i18n/build.py` (régénère `i18n-en.js`).

Pour un nouveau texte, le plus simple est d'ajouter une ligne dans un fichier `tr/extra*.tsv`.
