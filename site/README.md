# MarketSuperBot — vitrine officielle

Site statique bilingue (FR / EN) de présentation et de téléchargement de **MarketSuperBot**, bot de trading MetaTrader 5 pour Windows.

- Page unique : `index.html` (thème sombre du dashboard, animation « trading » en canvas, respect de `prefers-reduced-motion`).
- Styles : `styles.css` — scripts : `app.js` (aucune dépendance, aucun build).
- Langues : bascule FR / EN, mémorisée dans le navigateur, ou `?lang=en` / `?lang=fr` dans l'URL.
- Téléchargements : liens `releases/latest/download/...` vers les Releases de ce dépôt :
  - `MarketSuperBot-Setup.exe` (installateur Windows, recommandé)
  - `MarketSuperBot-Portable.zip` (version portable)
  - `SHA256SUMS.txt` (empreintes SHA-256)
- Guide d'installation : [`GUIDE_INSTALLATION_FR-EN.md`](GUIDE_INSTALLATION_FR-EN.md).

## Hébergement

- **GitHub Pages** : publié automatiquement depuis la branche `main` (racine).
- **Vercel** : importable tel quel (projet statique, aucun build, répertoire racine). Les liens de téléchargement pointent vers les Releases GitHub.

## Mise à jour d'une version

1. Publier une Release GitHub sur ce dépôt avec les fichiers `MarketSuperBot-Setup.exe`, `MarketSuperBot-Portable.zip` et `SHA256SUMS.txt`.
2. Les liens `latest` de la vitrine pointent automatiquement vers la nouvelle version.
3. Si le numéro de version est affiché dans la page (`index.html`, `app.js`), le mettre à jour.
