# MarketSuperBot 1.6.0 — Installation & langues (FR / EN)

## Contenu de ce dossier / Folder contents

- `MarketSuperBot-Setup.exe` — installateur Windows (recommandé, sans droits administrateur).
- `MarketSuperBot-Portable.zip` — version portable : décompressez, ouvrez le dossier `MarketSuperBot-Portable` et lancez `MarketSuperBot.exe`.
- `SHA256SUMS.txt` — empreintes SHA-256 des deux fichiers ci-dessus.
- `GUIDE_INSTALLATION_FR-EN.md` — ce guide.

> Nouveauté 1.6.0 : **MarketSuperBot devient freemium.** La **simulation reste gratuite et illimitée** (sans clé, sans MetaTrader 5). Le **mode réel MT5** demande désormais une **clé d'essai de 14 jours** (gratuite, sur demande par e-mail) ou une **licence 59 €** (achat unique, mises à jour incluses 12 mois). La clé s'active dans le widget via le bouton **Licence** (identifiant machine HWID, demande d'essai, achat, activation). Sans clé valide, le widget garde la carte « Compte réel » verrouillée (« Essai 14 j ou licence ») et le lancement en ligne de commande `--mode real` est refusé.
>
> Nouveauté 1.5.7 : le cooldown après perte (pause de 15 min sur le symbole après une clôture perdante du bot) ne reste plus bloqué indéfiniment quand un autre symbole a son marché fermé (Forex, métaux le week-end ou jour férié) : la pause ne dépasse plus sa durée configurée (LOSS_COOLDOWN_MINUTES) et le texte du cockpit parle désormais d'une perte (et non d'une série de pertes).
>
> Nouveauté 1.5.6 : le plafond de spread crypto du profil d'essai passe de 500 à 650 points (MAX_SPREAD_POINTS_CRYPTO=650) pour laisser passer les trades BTCUSDm quand le spread reste sous 650 points ; les plafonds Forex 20 et métaux 300 sont inchangés.
>
> Nouveauté 1.5.5 : la charte du cockpit reste en pleine largeur après un changement de position. La courbe d'équité n'étire plus l'échelle de temps en mode chandeliers : fini le fond noir avec seulement le volume et les bougies écrasées à droite ; le mode « Courbe d'équité » et le retour aux chandeliers s'affichent aussi en pleine largeur.
>
> Nouveauté 1.5.4 : la charte du cockpit s'affiche désormais pour chaque position cliquée. Les bougies, ticks, signaux et le sélecteur de symboles utilisent le symbole réel du broker (par ex. EURUSDMc sur les comptes Exness Cent), aligné sur les positions : plus d'écran « En attente des bougies… » figé quand on change de position.
>
> Nouveauté 1.5.3 : le profil d'essai 15 jours filtre davantage les entrées sans toucher aux garde-fous : ADX minimum 20, une seule position par symbole, spread crypto plafonné à 500 points. Le bouton de réinitialisation des SL consécutifs fonctionne aussi sans kill-switch actif.

> Nouveauté 1.5.2 : le garde-fou **SL consécutifs du bot** devient un **compteur déductible** : chaque SL ajoute 1,
> chaque trade gagnant du bot en déduit 1 (plancher 0). Le trading reste permis tant que le compteur est **sous le seuil**
> (4 par défaut) ; au seuil, les nouvelles entrées sont **gelées sans kill-switch** et la reprise est automatique dès qu'un
> trade gagnant ramène le compteur sous le seuil (ou au changement de journée UTC). **Réinitialiser le kill-switch remet aussi
> le compteur à zéro.**

> Nouveauté 1.5.1 : le témoin de statut devient **vert quand le compte réel est connecté** ("En ligne · MT5 connecté") —
> l'orange/ambre est désormais réservé aux états à surveiller : connexion en cours, MT5 non connecté, bot en pause.

> Nouveauté 1.5.0 : la fenêtre du widget devient **sans cadre** (fini le bandeau gris de Windows) :
> barre supérieure personnalisée pour **déplacer** la fenêtre (glisser sur le haut), avec boutons compacts
> **Réduire** et **Fermer**, coins arrondis et textes agrandis pour une meilleure lisibilité. La fenêtre
> (420 × 720) se place désormais **entièrement au-dessus de la barre des tâches** (plus de bas caché).

> Nouveauté 1.4.0 : le widget vérifie **automatiquement au lancement** s'il existe une version plus récente
> (lecture seule, non bloquant, silencieux hors-ligne). Si c'est le cas, un **bandeau bleu cliquable**
> « Mise à jour vX.Y.Z disponible — Télécharger » remplace la note en bas du widget : un clic ouvre la page de
> téléchargement dans votre navigateur. Rien n'est téléchargé ni installé automatiquement — vous gardez la main.
> Pour désactiver cette vérification : `--no-update-check` ou la variable d'environnement `MSB_NO_UPDATE_CHECK=1`.

> Nouveauté 1.3.0 : la fenêtre de démarrage devient un **widget vertical** assorti au thème sombre du dashboard
> (420 × 760, puis 420 × 720 sans cadre à partir de la 1.5.0). Une fois le bot lancé, il affiche les **KPI en temps réel** : Winrate, Sharpe 30 j, drawdown max,
> positions ouvertes et courbe d'équité animée (alimentés par l'endpoint local en lecture seule `/api/kpi`, protégé
> par le jeton local). Les boutons de mode sont compacts et toujours explicites : **Simulation** ou **Compte réel**.
> Comme depuis la 1.1.1, la fenêtre vous demande **à chaque lancement** de choisir le mode : rien ne démarre
> automatiquement et le mode réel n'est jamais lancé sans votre clic et une confirmation.

> Configuration requise / Requirements : Windows 10 ou 11 (64 bits) ; MetaTrader 5 (terminal Windows) pour le mode réel uniquement.

---

## Français

### Installer
1. Double-cliquez sur `MarketSuperBot-Setup.exe`.
2. Si Windows affiche « Windows a protégé votre ordinateur » : **Informations complémentaires** puis **Exécuter quand même** (l'exécutable n'est pas signé par un certificat payant).
3. Au tout début, une fenêtre **Select Setup Language** s'ouvre : choisissez **Français** ou **English**. Ce choix sera appliqué à l'installeur, à la fenêtre de démarrage MarketSuperBot **et** au dashboard. Il est mémorisé dans `%LOCALAPPDATA%\MarketSuperBot\language.txt`.
4. Suivez l'assistant (Suivant → Installer → Terminer). Un raccourci **MarketSuperBot** est créé sur le Bureau et dans le menu Démarrer.

### Lancer
1. Mode réel uniquement : ouvrez **MetaTrader 5** et connectez-vous à votre compte, laissez-le ouvert. Le bot ne demande ni mot de passe ni identifiant : il utilise la session MT5 déjà ouverte.
2. Double-cliquez sur **MarketSuperBot**.
3. Dans le widget, choisissez à chaque lancement : **Simulation** (gratuite, aucun ordre réel) ou **Compte réel** (MT5 connecté, ordres réels — confirmation toujours demandée ; requiert un essai de 14 jours ou une licence, voir ci-dessous). Aucun mode ne démarre tout seul. Le widget affiche ensuite les KPI en temps réel (winrate, Sharpe 30 j, drawdown max, positions ouvertes, équité).
4. Le dashboard s'ouvre dans le navigateur sur `http://127.0.0.1:8000/` (ou le premier port libre). Laissez le widget MarketSuperBot ouvert : il maintient le bot en marche.

### Licence & essai réel (v1.6.0)
- **Simulation (gratuite, illimitée)** : aucun contrôle de licence, aucun compte MT5 requis.
- **Essai réel 14 jours** : cliquez sur **Licence** dans le widget puis **Demander mon essai 14 jours** : un e-mail pré-rempli s'ouvre, il contient l'identifiant machine (HWID). Le propriétaire renvoie une clé d'essai (`MSBT1…`). Collez-la dans le champ **Clé d'activation** puis **Activer la clé**. L'essai démarre à l'activation (14 jours, 1 seul essai par poste, lié au premier poste qui l'active). Un compte **démo MT5** est conseillé.
- **Licence 59 € (achat unique)** : cliquez sur **Acheter — 59 €** (e-mail pré-rempli) ou saisissez la clé reçue (`MSBL1…` ou clé Lemon Squeezy). Licence à vie pour la version majeure achetée, mises à jour incluses 12 mois à partir de l'émission. Le mode réel continue de fonctionner après (seul le témoin « MAJ actives » passe à faux).
- **Ligne de commande** : `--hwid` (identifiant machine), `--license-status` (état de la licence), `--activate-key CLE`, option `--offline` pour éviter la vérification réseau (clés Lemon Squeezy : tolérance hors-ligne 5 jours).
- **Fichier licence** : `%LOCALAPPDATA%\MarketSuperBot\license.json` (ne pas partager ; le supprimer réinitialise l'essai sur ce poste).
- **Bon à savoir** : la réinstallation ou la mise à jour ne réinitialise pas l'essai ; un essai expiré ne se renouvelle pas sur le même poste, il faut une licence.

### Mises à jour
- À chaque ouverture, le widget interroge la dernière version publiée. Si une version plus récente existe, un bandeau **« Mise à jour vX.Y.Z disponible — Télécharger »** apparaît en bas du widget.
- Un clic sur ce bandeau ouvre la page de téléchargement dans votre navigateur ; téléchargez `MarketSuperBot-Setup.exe` puis relancez-le : vos données et votre configuration dans `%LOCALAPPDATA%\MarketSuperBot` sont conservées.
- Aucune mise à jour n'est téléchargée ni installée automatiquement, et rien ne s'affiche si vous êtes hors-ligne ou déjà à jour.
- Pour désactiver la vérification : `MarketSuperBot.exe --no-update-check` ou `MSB_NO_UPDATE_CHECK=1`. Pour l'afficher en ligne de commande : `MarketSuperBot.exe --check-update`.

### Changer de langue à tout moment
- **Fenêtre MarketSuperBot** : boutons **FR / EN** en haut à droite. La fenêtre change immédiatement de langue et le dashboard s'ouvre dans la langue choisie (`?lang=fr` ou `?lang=en`).
- **Dashboard** : boutons **FR / EN** dans la barre latérale (ou icône de langue quand la barre est rétractée). Le choix est mémorisé dans le navigateur et dans l'URL.
- Priorité de détection : bouton / URL `?lang=` > fichier `%LOCALAPPDATA%\MarketSuperBot\language.txt` > langue de Windows (français → FR, sinon EN) > français.
- Fichiers : `%LOCALAPPDATA%\MarketSuperBot\.env` (configuration générée, **ne pas partager**), `language.txt` (langue), `logs\bot.log`, `logs\launcher.log`, `runtime\`.

### Si la fenêtre ne s'ouvre pas
Un message d'erreur s'affiche et le détail est écrit dans `%LOCALAPPDATA%\MarketSuperBot\logs\launcher.log`.
Vous pouvez toujours démarrer le bot sans fenêtre (mode simulation uniquement par défaut) :
`MarketSuperBot.exe --no-gui --mode simulation` (ajoutez `--mode real` uniquement si vous le souhaitez explicitement).

### Garde-fous (mode réel)
Le bot arrête de prendre de nouvelles entrées (sans jamais fermer ni modifier vos positions, y compris manuelles) si : perte journalière ≥ 10 % ou drawdown ≥ 20 % (reprise automatique le lendemain 00:00 UTC) ; si le compteur de stop-loss consécutifs atteint 4 — chaque SL +1, chaque trade gagnant −1 (plancher 0) : gel des entrées **sans kill-switch**, levé automatiquement dès qu'un trade gagnant ramène le compteur sous 4 (ou le lendemain 00:00 UTC) ; ou si marge < 200 % / équité −50 % (arrêt permanent, à réarmer depuis l'onglet Risque du dashboard). Réinitialiser le kill-switch remet aussi le compteur de SL consécutifs à zéro.

### Désinstaller
Paramètres Windows → Applications → MarketSuperBot → Désinstaller. Les données de `%LOCALAPPDATA%\MarketSuperBot` sont conservées (supprimez ce dossier pour tout effacer).

---

## English

> What's new in 1.6.0: **MarketSuperBot goes freemium.** **Simulation stays free and unlimited** (no key, no MetaTrader 5). **Live MT5 mode** now requires either a **14-day trial key** (free, on request by e-mail) or a **€59 license** (one-time purchase, updates included for 12 months). The key is activated from the widget's **License** button (machine ID HWID, trial request, purchase, activation). Without a valid key, the widget keeps the "Live account" card locked ("Trial or license required") and the command-line `--mode real` start is refused.
>
> What's new in 1.5.7: the post-loss cooldown (15-minute pause on the symbol after a losing bot close) no longer gets stuck indefinitely when another symbol's market is closed (Forex, metals on weekends or holidays): the pause never exceeds its configured duration (LOSS_COOLDOWN_MINUTES) and the cockpit text now mentions a single loss (not a losing streak).
>
> What's new in 1.5.6: the trial profile crypto spread cap is raised from 500 to 650 points (MAX_SPREAD_POINTS_CRYPTO=650) so BTCUSDm trades can go through when the spread stays under 650 points; the Forex 20 and metals 300 caps are unchanged.
>
> What's new in 1.5.5: the cockpit chart stays full-width after switching positions. The equity curve no longer stretches the time scale in candlestick mode: no more black background with only volume and candles squeezed to the right; the "Equity curve" mode and switching back to candles are also full-width.
>
> What's new in 1.5.4: the cockpit chart now renders for every clicked position. Candles, ticks, signals and the symbol selector use the broker's real symbol (e.g. EURUSDMc on Exness Cent accounts), aligned with positions: no more frozen "Waiting for candles…" screen when switching positions.
>
> What's new in 1.5.3: the 15-day trial profile filters entries more strictly without touching any risk guardrail: minimum ADX 20, one position per symbol, crypto spread capped at 500 points. The consecutive-SL reset button also works when the kill-switch is not active.

> What's new in 1.5.2: the bot **consecutive SL** guard becomes a **deductible counter**: each SL adds 1,
> each winning bot trade removes 1 (floor 0). Trading stays allowed while the counter is **below the threshold**
> (4 by default); at the threshold, new entries are **gated without a kill-switch** and resume automatically as soon as a
> winning trade brings the counter back below the threshold (or at UTC day rollover). **Resetting the kill-switch also resets
> the counter to zero.**

> What's new in 1.5.1: the status light turns **green when the live account is connected** ("Online · MT5 connected") —
> amber is now reserved for states to watch: connecting, MT5 not connected, bot paused.

> What's new in 1.5.0: the widget window is now **frameless** (no more grey Windows title bar):
> a custom top bar lets you **drag** the window (grab the top area), with compact **Minimize** and **Close**
> buttons, rounded corners and larger, sharper text. The window (420 × 720) is now positioned
> **fully above the taskbar** (no more hidden bottom edge).

> What's new in 1.4.0: the widget **checks at launch** whether a newer version has been published
> (read-only, non-blocking, silent when offline). If so, a **clickable blue banner**
> "Update vX.Y.Z available — Download" replaces the footer note: one click opens the download page in your
> browser. Nothing is downloaded or installed automatically — you stay in control.
> To disable this check: `--no-update-check` or the `MSB_NO_UPDATE_CHECK=1` environment variable.

### Install
1. Double-click `MarketSuperBot-Setup.exe`.
2. If Windows shows "Windows protected your PC": **More info** then **Run anyway** (the executable is not signed with a paid certificate).
3. At the very start, a **Select Setup Language** window opens: choose **English** or **Français**. That choice applies to the installer, to the MarketSuperBot startup window **and** to the dashboard. It is saved in `%LOCALAPPDATA%\MarketSuperBot\language.txt`.
4. Follow the wizard (Next → Install → Finish). A **MarketSuperBot** shortcut is created on the Desktop and in the Start menu.

### Run
1. Live mode only: open **MetaTrader 5** and log in to your account, leave it open. The bot never asks for your login or password: it uses the MT5 session already open.
2. Double-click **MarketSuperBot**.
3. In the widget, choose **every time you launch it**: **Simulation** (free, no real order) or **Live account** (MT5 connected, real orders — confirmation always required; a 14-day trial or a license is required, see below). No mode ever starts by itself. The widget then shows live KPIs (win rate, 30-day Sharpe, max drawdown, open positions, equity).
4. The dashboard opens in your browser at `http://127.0.0.1:8000/` (or the first free port). Keep the MarketSuperBot widget open: it keeps the bot running.

### License & live trial (v1.6.0)
- **Simulation (free, unlimited)**: no license check, no MT5 account needed.
- **14-day live trial**: click **License** in the widget, then **Request my 14-day trial**: a pre-filled e-mail opens with your machine ID (HWID). The owner replies with a trial key (`MSBT1…`). Paste it into the **Activation key** field, then **Activate key**. The trial starts at activation (14 days, one trial per machine, bound to the first machine that activates it). A **MT5 demo account** is recommended.
- **€59 license (one-time purchase)**: click **Buy — €59** (pre-filled e-mail) or enter the key you received (`MSBL1…` or a Lemon Squeezy key). Lifetime license for the purchased major version, updates included for 12 months from issue. Live mode keeps working afterwards (only the "Updates active" indicator turns false).
- **Command line**: `--hwid` (machine ID), `--license-status` (license state), `--activate-key KEY`, option `--offline` to skip the network check (Lemon Squeezy keys: 5-day offline grace).
- **License file**: `%LOCALAPPDATA%\MarketSuperBot\license.json` (do not share; deleting it resets the trial on this machine).
- **Good to know**: reinstalling or updating does not reset the trial; an expired trial cannot be renewed on the same machine — a license is required.

### Updates
- On every launch, the widget queries the latest published version. When a newer version exists, a banner **"Update vX.Y.Z available — Download"** appears at the bottom of the widget.
- Clicking that banner opens the download page in your browser; download `MarketSuperBot-Setup.exe` and run it: your data and configuration in `%LOCALAPPDATA%\MarketSuperBot` are kept.
- Nothing is ever downloaded or installed automatically, and nothing is shown when offline or already up to date.
- To disable the check: `MarketSuperBot.exe --no-update-check` or `MSB_NO_UPDATE_CHECK=1`. To show it from the command line: `MarketSuperBot.exe --check-update`.

### Change language at any time
- **MarketSuperBot window**: **FR / EN** buttons at the top right. The window switches immediately and the dashboard opens in the chosen language (`?lang=fr` or `?lang=en`).
- **Dashboard**: **FR / EN** buttons in the sidebar (or the language icon when the sidebar is collapsed). The choice is stored in the browser and in the URL.
- Detection order: button / `?lang=` URL > `%LOCALAPPDATA%\MarketSuperBot\language.txt` > Windows language (French → FR, otherwise EN) > French.
- Files: `%LOCALAPPDATA%\MarketSuperBot\.env` (generated configuration, **do not share**), `language.txt` (language), `logs\bot.log`, `logs\launcher.log`, `runtime\`.

### If the window does not open
An error message is shown and details are written to `%LOCALAPPDATA%\MarketSuperBot\logs\launcher.log`.
You can still start the bot without its window (simulation only by default):
`MarketSuperBot.exe --no-gui --mode simulation` (add `--mode real` only if you explicitly want it).

### Safeguards (live mode)
The bot stops taking new entries (it never closes or modifies your positions, including manual ones) if: daily loss ≥ 10 % or drawdown ≥ 20 % (auto re-arm next day 00:00 UTC); if the consecutive stop-loss counter reaches 4 — each SL +1, each winning trade −1 (floor 0): entries are gated **without a kill-switch** and resume automatically as soon as a winning trade brings the counter back below 4 (or next day 00:00 UTC); or if margin < 200 % / equity −50 % (permanent halt, re-arm it from the Risk tab of the dashboard). Resetting the kill-switch also resets the consecutive SL counter to zero.

### Uninstall
Windows Settings → Apps → MarketSuperBot → Uninstall. Data in `%LOCALAPPDATA%\MarketSuperBot` is kept (delete that folder to erase everything).

---

## Portable version / Version portable

1. Extract `MarketSuperBot-Portable.zip` (right-click → **Extract All…**). It creates a single folder named `MarketSuperBot-Portable`.
   Do **not** extract it directly into the folder that already contains the installer: keep its own `MarketSuperBot-Portable` folder.
2. Open `MarketSuperBot-Portable` and double-click `MarketSuperBot.exe`.
   The first start can take 1–2 minutes (Windows antivirus scans the newly extracted files). No administrator rights needed.
3. The portable version shares the same data folder as the installed version (`%LOCALAPPDATA%\MarketSuperBot`).

1. Décompressez `MarketSuperBot-Portable.zip` (clic droit → **Extraire tout…**). Cela crée un seul dossier nommé `MarketSuperBot-Portable`.
   Ne décompressez pas le zip directement dans le dossier qui contient déjà l'installateur : gardez son propre dossier `MarketSuperBot-Portable`.
2. Ouvrez `MarketSuperBot-Portable` et double-cliquez sur `MarketSuperBot.exe`.
   Le premier démarrage peut prendre 1–2 minutes (l'antivirus Windows analyse les fichiers fraîchement extraits). Aucun droit administrateur nécessaire.
3. La version portable partage le même dossier de données que la version installée (`%LOCALAPPDATA%\MarketSuperBot`).
