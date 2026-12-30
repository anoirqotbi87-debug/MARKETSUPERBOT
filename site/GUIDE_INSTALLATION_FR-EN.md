# MarketSuperBot 1.3.0 — Installation & langues (FR / EN)

## Contenu de ce dossier / Folder contents

- `MarketSuperBot-Setup.exe` — installateur Windows (recommandé, sans droits administrateur).
- `MarketSuperBot-Portable.zip` — version portable : décompressez, ouvrez le dossier `MarketSuperBot-Portable` et lancez `MarketSuperBot.exe`.
- `SHA256SUMS.txt` — empreintes SHA-256 des deux fichiers ci-dessus.
- `GUIDE_INSTALLATION_FR-EN.md` — ce guide.

> Nouveauté 1.3.0 : la fenêtre de démarrage devient un **widget vertical** assorti au thème sombre du dashboard
> (420 × 760). Une fois le bot lancé, il affiche les **KPI en temps réel** : Winrate, Sharpe 30 j, drawdown max,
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
3. Dans le widget, choisissez à chaque lancement : **Simulation** (aucun ordre réel) ou **Compte réel** (MT5 connecté, ordres réels — confirmation toujours demandée). Aucun mode ne démarre tout seul. Le widget affiche ensuite les KPI en temps réel (winrate, Sharpe 30 j, drawdown max, positions ouvertes, équité).
4. Le dashboard s'ouvre dans le navigateur sur `http://127.0.0.1:8000/` (ou le premier port libre). Laissez le widget MarketSuperBot ouvert : il maintient le bot en marche.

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
Le bot arrête de prendre de nouvelles entrées (sans jamais fermer ni modifier vos positions, y compris manuelles) si : perte journalière ≥ 10 %, drawdown ≥ 20 %, 4 stop-loss consécutifs (reprise le lendemain 00:00 UTC) ; ou si marge < 200 % / équité −50 % (arrêt permanent, à réarmer depuis l'onglet Risque du dashboard).

### Désinstaller
Paramètres Windows → Applications → MarketSuperBot → Désinstaller. Les données de `%LOCALAPPDATA%\MarketSuperBot` sont conservées (supprimez ce dossier pour tout effacer).

---

## English

### Install
1. Double-click `MarketSuperBot-Setup.exe`.
2. If Windows shows "Windows protected your PC": **More info** then **Run anyway** (the executable is not signed with a paid certificate).
3. At the very start, a **Select Setup Language** window opens: choose **English** or **Français**. That choice applies to the installer, to the MarketSuperBot startup window **and** to the dashboard. It is saved in `%LOCALAPPDATA%\MarketSuperBot\language.txt`.
4. Follow the wizard (Next → Install → Finish). A **MarketSuperBot** shortcut is created on the Desktop and in the Start menu.

### Run
1. Live mode only: open **MetaTrader 5** and log in to your account, leave it open. The bot never asks for your login or password: it uses the MT5 session already open.
2. Double-click **MarketSuperBot**.
3. In the widget, choose **every time you launch it**: **Simulation** (no real order) or **Live account** (MT5 connected, real orders — confirmation always required). No mode ever starts by itself. The widget then shows live KPIs (win rate, 30-day Sharpe, max drawdown, open positions, equity).
4. The dashboard opens in your browser at `http://127.0.0.1:8000/` (or the first free port). Keep the MarketSuperBot widget open: it keeps the bot running.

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
The bot stops taking new entries (it never closes or modifies your positions, including manual ones) if: daily loss ≥ 10 %, drawdown ≥ 20 %, 4 consecutive stop-losses (resumes next day 00:00 UTC); or if margin < 200 % / equity −50 % (permanent halt, re-arm it from the Risk tab of the dashboard).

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
