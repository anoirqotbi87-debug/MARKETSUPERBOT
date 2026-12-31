# Guide utilisateur — MarketSuperBot (Windows)

Ce guide s'adresse aux utilisateurs finaux : aucune ligne de commande, aucun code.
Vous installez une application, vous connectez MetaTrader 5, vous choisissez un mode, le dashboard s'ouvre dans votre navigateur.

## 1. Ce qu'il vous faut

- Windows 10 ou 11 (64 bits), connecté à Internet.
- MetaTrader 5 installé et **connecté** sur ce PC au compte que vous voulez utiliser
  (pour le mode réel uniquement). Le bot se sert de la session déjà ouverte dans MetaTrader 5 :
  il ne vous demande jamais votre mot de passe et ne l'enregistre pas.
- Le PC doit rester allumé, connecté, et la fenêtre MarketSuperBot ouverte pendant que le bot travaille.

## 2. Installer (une seule fois)

1. Téléchargez `MarketSuperBot-Setup.exe` depuis la page **Releases** du dépôt.
2. Double-cliquez sur le fichier. Si Windows affiche un avertissement bleu « Windows a protégé votre ordinateur »,
   cliquez sur **Informations complémentaires** puis **Exécuter quand même**
   (l'exécutable n'est pas signé par un certificat payant, c'est normal).
3. Suivez l'assistant (Suivant → Installer → Terminer). Aucun droit administrateur n'est demandé.
   Un raccourci **MarketSuperBot** est créé sur le Bureau et dans le menu Démarrer.

**Langue (Français / English).** L'installeur est disponible en français et en anglais : une petite
fenêtre « Select Setup Language » s'ouvre au début, choisissez la langue. C'est ce choix qui sera
appliqué à toute l'application (fenêtre du lanceur **et** dashboard). Vous pourrez en changer à tout
moment avec les boutons **FR / EN** en haut de la fenêtre MarketSuperBot ou dans la barre latérale
du dashboard ; le choix est mémorisé dans `%LOCALAPPDATA%\MarketSuperBot\language.txt`.
Sans fichier de langue, le logiciel suit la langue de Windows (français → FR, toute autre → EN).

Alternative sans installation : téléchargez `MarketSuperBot-Portable.zip`, décompressez-le où vous voulez
(par exemple sur le Bureau) puis ouvrez le dossier `MarketSuperBot-Portable` et lancez `MarketSuperBot.exe`.
Ne décompressez pas le zip directement dans un dossier qui contient déjà l'installateur : gardez son dossier `MarketSuperBot-Portable`.

## 3. Premier lancement

1. Si vous avez choisi le **mode réel** : ouvrez MetaTrader 5, connectez-vous à votre compte, laissez-le ouvert.
2. Double-cliquez sur le raccourci **MarketSuperBot**.
3. L'assistant pose une seule question : **Simulation** ou **Compte réel MT5**.
   Elle est posée **à chaque lancement** : rien ne démarre tant que vous n'avez pas cliqué,
   et le mode réel n'est jamais lancé automatiquement (une confirmation est toujours demandée).

| Mode | Ce que fait le bot | Ce qu'il faut |
| --- | --- | --- |
| **Simulation** (recommandé pour découvrir) | Simule avec des données factices, aucun ordre réel | Rien d'autre |
| **Compte réel MT5** | Traite sur le compte connecté dans MetaTrader 5 (ordres réels possibles) | MetaTrader 5 ouvert et connecté, confirmation explicite |

4. Après quelques secondes, la fenêtre affiche « Bot démarré — dashboard prêt » et le dashboard s'ouvre
   dans votre navigateur à l'adresse `http://127.0.0.1:8000/`. Vous n'avez pas de mot de passe à saisir :
   le dashboard n'est accessible que depuis ce PC.
5. Laissez la fenêtre MarketSuperBot ouverte. Elle contient trois boutons :
   **Ouvrir le dashboard**, **Changer de mode**, **Arrêter le bot et quitter**.

## 4. Utilisation quotidienne

- Le lendemain : ouvrez MetaTrader 5 (mode réel), puis double-cliquez sur **MarketSuperBot**.
  La fenêtre vous redemande le mode : cliquez sur **Démarrer en simulation** ou sur
  **Démarrer avec mon compte MT5 connecté (réel)** (confirmation demandée). Le dashboard se rouvre ensuite.
- Si la fenêtre ne s'ouvre pas, un message d'erreur s'affiche (journal : `%LOCALAPPDATA%\MarketSuperBot\logs\launcher.log`) ;
  vous pouvez toujours démarrer sans fenêtre avec `MarketSuperBot.exe --no-gui --mode simulation`.
- Pour arrêter : bouton **Arrêter le bot et quitter** (ou fermer la fenêtre).
- Les réglages fins (symboles, risque, etc.) se font dans l'onglet de configuration du dashboard.
  Ils sont conservés dans `%LOCALAPPDATA%\MarketSuperBot`.

## 5. Garde-fous automatiques

En mode réel, le bot s'arrête de prendre de nouvelles entrées (sans jamais fermer ni modifier vos positions,
y compris vos positions manuelles) si :

- perte journalière du bot ≥ 10 % de l'équité de début de journée, ou drawdown du bot ≥ 20 %
  (reprise automatique le lendemain à 00:00 UTC) ;
- compteur de stop-loss consécutifs du bot : chaque SL ajoute 1, chaque trade gagnant en déduit 1 (plancher 0).
  Tant qu'il reste sous 4, le trading est permis ; à 4, les nouvelles entrées sont gelées **sans kill-switch** et la reprise
  est automatique dès qu'un trade gagnant ramène le compteur sous 4 (ou le lendemain à 00:00 UTC). Réinitialiser le
  kill-switch remet aussi ce compteur à zéro ;
- niveau de marge du compte < 200 % ou équité du compte ayant baissé de 50 % depuis le début de journée
  (arrêt **permanent** : il faut cliquer sur « Réinitialiser les compteurs » dans l'onglet Risque du dashboard pour repartir).

## 6. Où sont mes fichiers

Tout est dans `%LOCALAPPDATA%\MarketSuperBot` (par défaut `C:\Users\<vous>\AppData\Local\MarketSuperBot`) :

- `.env` : configuration générée par l'assistant, avec un jeton d'accès local aléatoire. **Ne le partagez pas.**
- `language.txt` : langue choisie (`fr` ou `en`), partagée entre la fenêtre du lanceur et le dashboard.
- `logs\bot.log` et `logs\launcher.log` : journaux utiles en cas de problème.
- `runtime\` : état du risque et données du bot.

## 7. Désinstaller

Paramètres Windows → Applications → MarketSuperBot → Désinstaller (ou menu Démarrer → MarketSuperBot → Désinstaller).
Les données de `%LOCALAPPDATA%\MarketSuperBot` sont conservées lors d'une mise à jour ; supprimez ce dossier
manuellement si vous voulez tout effacer.

## 8. Limites à connaître

- **Windows uniquement, PC allumé** : le bot ne peut pas tourner sur Vercel ou un hébergement web classique,
  car MetaTrader 5 et son terminal sont des logiciels Windows locaux. Le dashboard reste local (`127.0.0.1`).
- **Aucun accès à distance** : le dashboard n'est pas publié sur Internet ; il n'y a pas de compte en ligne.
- **Risque de perte** : le trading automatisé comporte un risque réel de perte en capital. Commencez par la simulation.
- **Problème au démarrage** : consultez `logs\launcher.log` et `logs\bot.log` dans `%LOCALAPPDATA%\MarketSuperBot`.
  En mode réel, la cause la plus fréquente est un terminal MetaTrader 5 fermé ou non connecté.
