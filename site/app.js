/* MarketSuperBot — vitrine : bilingue FR/EN, révélation au défilement, animation « trading » du hero. */
(function () {
  "use strict";

  var I18N = {
    fr: {
      "a11y.skip": "Aller au contenu",
      "meta.title": "MarketSuperBot — Bot de trading MetaTrader 5 pour Windows",
      "meta.desc": "MarketSuperBot : bot de trading MetaTrader 5 pour Windows. Simulation gratuite illimitée, essai réel 14 jours, licence 59 € (achat unique).",
      "nav.features": "Fonctionnalités",
      "nav.pricing": "Tarifs",
      "nav.how": "Installation",
      "nav.security": "Sécurité",
      "nav.faq": "FAQ",
      "nav.cta": "Télécharger",
      "hero.badge": "Windows 10/11 · Français / English",
      "hero.title_grad": "Le trading automatisé, sous votre contrôle.",
      "hero.tagline": "Votre bot de trading <strong>MetaTrader 5</strong>, piloté depuis un <strong>dashboard local</strong>.",
      "hero.lead": "Téléchargez gratuitement, essayez en simulation sans limite, puis débloquez le mode réel avec un essai de 14 jours ou une licence à 59 €. Rien ne démarre sans votre clic.",
      "hero.cta_primary": "Télécharger l'installateur",
      "hero.cta_secondary": "Version portable (.zip)",
      "hero.note": "Simulation gratuite · Essai réel 14 jours · Licence 59 € (achat unique) · Sans droits administrateur · Aucun mot de passe stocké",
      "hero.chip1": "100 % local · 127.0.0.1",
      "hero.chip2": "Session MT5 déjà ouverte",
      "hero.chip3": "FR / EN",
      "hero.chip4": "Simulation gratuite · mode réel sur essai ou licence",
      "mock.subtitle": "Widget v1.6 · local",
      "mock.kicker": "SIMULATION · AUCUN ORDRE RÉEL",
      "mock.value": "En ligne · simulation",
      "mock.pnl": "P&L du jour",
      "mock.t_winrate": "WINRATE",
      "mock.t_winrate_sub": "24 clôtures · 30 j",
      "mock.t_sharpe": "SHARPE (30 J)",
      "mock.t_sharpe_sub": "6 jours actifs",
      "mock.t_dd": "DRAWDOWN MAX",
      "mock.t_dd_sub": "jour 0,3 % · lim. 5 %",
      "mock.t_pos": "POSITIONS OUVERTES",
      "mock.t_pos_sub": "bot 2 · manuel 0",
      "mock.eq_label": "ÉQUITÉ · 30 DERNIÈRES MINUTES",
      "mock.eq_live": "● temps réel",
      "mock.eq_pct": "+1,24 %",
      "mock.eq_range": "plage 1 012,40 — 1 050,10 USD",
      "mock.eq_last": "dernier relevé il y a 0,8 s",
      "mock.sim_title": "Simulation",
      "mock.sim_desc": "Argent fictif · sans MT5",
      "mock.sim_chip": "RECOMMANDÉ",
      "mock.real_title": "Compte réel",
      "mock.real_desc": "MT5 connecté · ordres réels",
      "mock.real_chip": "RÉEL",
      "mock.note": "Essai 14 j ou licence 59 € — activer une clé",
      "mock.foot_left": "100 % local · 127.0.0.1",
      "ticker.label": "Marchés suivis via MetaTrader 5",
      "how.eyebrow": "Installation en 3 étapes",
      "how.title": "De l'installation au premier démarrage",
      "how.sub": "Aucune ligne de commande, aucun code : un assistant graphique vous guide du téléchargement au choix du mode.",
      "how.s1_title": "Téléchargez et lancez l'installateur",
      "how.s1_text": "Double-cliquez sur <code>MarketSuperBot-Setup.exe</code>, choisissez la langue (Français ou English), puis suivez l'assistant. Un raccourci est créé sur le Bureau et dans le menu Démarrer.",
      "how.s2_title": "Connectez MetaTrader 5",
      "how.s2_text": "Pour le mode réel uniquement : ouvrez <strong>MetaTrader 5</strong> et connectez-vous à votre compte, puis laissez-le ouvert. Le bot utilise la session MT5 déjà active — aucun mot de passe ne lui est transmis.",
      "how.s3_title": "Choisissez votre mode",
      "how.s3_text": "La fenêtre MarketSuperBot s'ouvre : <strong>Simulation</strong> (gratuite) ou <strong>Compte réel MT5</strong> (essai 14 jours ou licence 59 €, confirmation demandée). Le dashboard s'affiche ensuite dans votre navigateur sur <code>http://127.0.0.1:8000/</code>.",
      "how.sm_title": "Windows affiche un avertissement SmartScreen ?",
      "how.sm_text": "C'est normal : l'exécutable n'est pas signé par un certificat payant. Cliquez sur <strong>Informations complémentaires</strong> puis <strong>Exécuter quand même</strong>.",
      "feat.eyebrow": "Fonctionnalités",
      "feat.title": "Pensé pour trader avec méthode",
      "feat.sub": "Un lanceur clair, un dashboard local complet et des garde-fous qui travaillent pour vous.",
      "feat.f1_title": "Choix du mode à chaque lancement",
      "feat.f1_text": "Le widget de démarrage vertical demande toujours Simulation ou Compte réel MT5. Le mode réel exige un clic explicite et une confirmation ; rien ne démarre automatiquement.",
      "feat.f2_title": "Widget KPI et dashboard local en temps réel",
      "feat.f2_text": "Winrate, Sharpe 30 j, drawdown max, positions ouvertes et courbe d'équité s'animent dans le widget pendant que le bot tourne. Le dashboard complet reste servi uniquement sur <code>127.0.0.1</code>, en FR / EN. Au lancement, le widget vérifie aussi les mises à jour et affiche un bandeau cliquable si une version plus récente est publiée.",
      "feat.f3_title": "Garde-fous intégrés",
      "feat.f3_text": "Plafonds de risque et de lots, pertes journalières, drawdown, kill-switch : le bot cesse de prendre de nouvelles entrées et ne ferme ni ne modifie jamais vos positions.",
      "feat.f4_title": "Vos positions restent les vôtres",
      "feat.f4_text": "Le bot gère uniquement ses propres ordres. Vos positions manuelles et celles ouvertes hors du bot restent intactes : vous gardez la main sur MetaTrader 5.",
      "feat.f5_title": "Journal de décisions lisible",
      "feat.f5_text": "Chaque symbole évalué est tracé dans <code>logs/bot.log</code> : rejet, blocage ou exécution, avec le motif. De quoi comprendre et affiner vos réglages.",
      "feat.f6_title": "Bilingue et mémorisé",
      "feat.f6_text": "Français ou English : votre choix s'applique à l'installeur, à la fenêtre de démarrage et au dashboard. L'interface reprend le thème sombre du dashboard.",
      "sec.eyebrow": "Vos données",
      "sec.title": "Tout reste sur votre PC",
      "sec.sub": "Pas de compte en ligne, pas de serveur distant : le bot et le dashboard tournent en local sur votre machine Windows.",
      "sec.p1": "<strong>Aucun mot de passe MT5</strong> n'est demandé ni stocké : le bot lit la session MetaTrader 5 déjà ouverte.",
      "sec.p2": "Le dashboard n'écoute que sur <code>127.0.0.1</code> ; il n'est pas accessible depuis Internet.",
      "sec.p3": "La configuration est générée localement dans <code>%LOCALAPPDATA%\\MarketSuperBot</code> (fichier <code>.env</code> à ne pas partager).",
      "sec.p4": "La désinstallation se fait par Windows (Applications → MarketSuperBot). Le dossier de données est conservé, supprimable à tout moment.",
      "sec.term_end": "prêt — choix du mode en attente dans la fenêtre",
      "dl.eyebrow": "Téléchargement",
      "dl.title": "Télécharger la version Simulation (gratuite)",
      "dl.sub": "Même application, mêmes fichiers : la simulation est libre et illimitée. Le mode réel MT5 se débloque ensuite dans le lanceur avec une clé d'essai 14 jours ou une licence. Vérifiez l'empreinte SHA-256 après téléchargement.",
      "dl.tag_rec": "Recommandé",
      "dl.setup_title": "Installateur Windows",
      "dl.setup_desc": "Installation par utilisateur, sans droits administrateur. Assistant bilingue FR / EN, raccourci Bureau et menu Démarrer, désinstalleur propre.",
      "dl.setup_btn": "Télécharger l'installateur",
      "dl.tag_port": "Portable",
      "dl.zip_title": "Version portable",
      "dl.zip_desc": "Décompressez, ouvrez le dossier MarketSuperBot-Portable et lancez MarketSuperBot.exe. Aucune installation, mêmes données que la version installée.",
      "dl.zip_btn": "Télécharger le .zip",
      "dl.sha_title": "Empreintes de contrôle",
      "dl.sha_desc": "Comparez l'empreinte de votre fichier avec celle publiée. Sous Windows : <code>certutil -hashfile MarketSuperBot-Setup.exe SHA256</code>.",
      "dl.sha_btn": "Voir les empreintes",
      "dl.more": "Toutes les versions publiées →",
      "dl.guide": "Guide d'installation complet (FR / EN) →",
      "dl.note": "Les liens « latest » pointent toujours vers la dernière version publiée. Le mode réel nécessite une clé d'essai ou une licence (cf. Tarifs).",
      "pricing.eyebrow": "Tarifs",
      "pricing.title": "Essayez gratuitement, achetez seulement si vous êtes convaincu",
      "pricing.sub": "La simulation est gratuite et illimitée. Le mode réel se débloque avec un essai de 14 jours ou une licence à 59 €.",
      "pricing.free_tag": "Inclus",
      "pricing.free_title": "Simulation illimitée",
      "pricing.free_price": "0 €",
      "pricing.free_desc": "Le bot complet en simulation : dashboard, KPI, journal de décisions. Sans clé, sans compte MT5, sans limite de durée.",
      "pricing.free_btn": "Télécharger la version Simulation",
      "pricing.trial_tag": "Essai",
      "pricing.trial_title": "Essai réel 14 jours",
      "pricing.trial_price": "0 € sur demande",
      "pricing.trial_desc": "Mode réel MT5 débloqué 14 jours sur un poste (compte démo conseillé). Une clé d'essai vous est envoyée par e-mail.",
      "pricing.trial_btn": "Demander mon essai",
      "pricing.buy_tag": "Recommandé",
      "pricing.buy_title": "Licence MarketSuperBot",
      "pricing.buy_price": "59 €",
      "pricing.buy_desc": "Achat unique : à vie pour la version majeure achetée, mises à jour incluses 12 mois. 1 poste, activation par clé dans le lanceur.",
      "pricing.buy_btn": "Acheter — 59 €",
      "pricing.note": "Commande et clé par e-mail dans l'attente du paiement sécurisé en ligne. Clé liée à votre poste (HWID) ; réinstallation possible sur le même PC.",
      "faq.eyebrow": "Questions fréquentes",
      "faq.title": "Tout ce qu'il faut savoir avant d'installer",
      "faq.q1": "Windows affiche « Windows a protégé votre ordinateur », que faire ?",
      "faq.a1": "L'exécutable n'est pas signé par un certificat payant, Windows affiche donc un avertissement SmartScreen. Cliquez sur <strong>Informations complémentaires</strong>, puis <strong>Exécuter quand même</strong>. Vous pouvez vérifier l'empreinte SHA-256 du fichier avant de le lancer.",
      "faq.q2": "Faut-il un compte MetaTrader 5 pour utiliser le bot ?",
      "faq.a2": "Pour le mode Simulation, non : le bot fonctionne avec des données factices, gratuitement et sans clé. Pour le mode Compte réel, oui : ouvrez MetaTrader 5, connectez-vous à votre compte et laissez le terminal ouvert (essai 14 jours ou licence requis). Le bot utilise cette session, sans jamais demander ni stocker votre mot de passe.",
      "faq.q3": "Le bot peut-il démarrer tout seul en mode réel ?",
      "faq.a3": "Non. À chaque lancement, la fenêtre MarketSuperBot demande de choisir Simulation ou Compte réel MT5. Le mode réel exige une licence valide (essai 14 jours ou licence achetée) et n'est lancé que par un clic explicite suivi d'une confirmation. Sans fenêtre (--no-gui), le lanceur démarre en simulation par défaut.",
      "faq.q4": "Où sont stockées mes données ? Sont-elles envoyées en ligne ?",
      "faq.a4": "Tout reste sur votre PC, dans <code>%LOCALAPPDATA%\\MarketSuperBot</code> : configuration (<code>.env</code>), langue (<code>language.txt</code>), journaux (<code>logs\\</code>) et données d'exécution (<code>runtime\\</code>). Le dashboard n'écoute que sur <code>127.0.0.1</code> et n'est pas accessible depuis Internet. Ne partagez jamais votre fichier <code>.env</code>.",
      "faq.q5": "Puis-je l'utiliser sans installer (version portable) ?",
      "faq.a5": "Oui. Décompressez <code>MarketSuperBot-Portable.zip</code> (clic droit → Extraire tout), ouvrez le dossier <code>MarketSuperBot-Portable</code> et double-cliquez sur <code>MarketSuperBot.exe</code>. Le premier démarrage peut prendre 1 à 2 minutes (analyse antivirus). La version portable partage le même dossier de données que la version installée.",
      "faq.q6": "Comment désinstaller MarketSuperBot ?",
      "faq.a6": "Paramètres Windows → Applications → MarketSuperBot → Désinstaller. Vos données dans <code>%LOCALAPPDATA%\\MarketSuperBot</code> sont conservées ; supprimez ce dossier pour tout effacer.",
      "faq.q7": "Quelles versions de Windows sont prises en charge ?",
      "faq.a7": "Windows 10 et Windows 11 (64 bits), avec MetaTrader 5 installé pour le mode réel. Aucune configuration Python ou Node.js n'est nécessaire : l'installateur contient tout le nécessaire.",
      "faq.q8": "Le bot peut-il tourner sur Vercel ou un serveur cloud ?",
      "faq.a8": "Non. MetaTrader 5 est un terminal Windows local : le bot doit tourner sur votre PC. Cette vitrine est un site statique, hébergé en ligne et aussi importable dans Vercel, mais elle ne sert qu'à présenter et télécharger l'application.",
      "faq.q9": "Y a-t-il un essai gratuit du mode réel ?",
      "faq.a9": "Oui : un essai réel de 14 jours, gratuit sur demande. Dans le lanceur, cliquez sur « Demander mon essai 14 jours » : un e-mail pré-rempli part avec l'identifiant machine (HWID), et vous recevez votre clé d'essai en réponse. Un seul essai par poste, compte démo MT5 conseillé.",
      "faq.q10": "Combien coûte la licence et que comprend-elle ?",
      "faq.a10": "59 € en achat unique : licence à vie pour la version majeure achetée, mises à jour incluses 12 mois, pour un poste (clé liée au HWID). Vous l'activez dans le lanceur, sans compte en ligne ni abonnement.",
      "faq.q11": "Comment activer ma clé ? Que se passe-t-il sans clé en mode réel ?",
      "faq.a11": "Dans le lanceur, cliquez sur la barre de licence, collez votre clé puis « Activer la clé ». Sans clé valide, le mode réel MT5 est verrouillé (le lanceur propose l'essai ou l'achat) ; la simulation reste gratuite et illimitée.",
      "risk.title": "Avertissement sur les risques",
      "risk.text": "Le trading comporte un risque de perte en capital. Les performances passées ne préjugent pas des résultats futurs. MarketSuperBot est un outil d'automatisation : vous restez responsable de son utilisation, de vos réglages et des ordres passés sur votre compte. Testez d'abord en mode simulation.",
      "footer.about": "Bot de trading MetaTrader 5 pour Windows, avec assistant de démarrage, dashboard local et garde-fous intégrés.",
      "footer.col1": "Application",
      "footer.l1": "Installateur Windows",
      "footer.l2": "Version portable (.zip)",
      "footer.l3": "Empreintes SHA-256",
      "footer.l4": "Toutes les versions",
      "footer.col2": "Aide",
      "footer.h1": "Installation",
      "footer.h2": "FAQ",
      "footer.h3": "Guide complet FR / EN",
      "footer.h4": "Tarifs & licence",
      "footer.rights": "© 2026 MarketSuperBot. Tous droits réservés.",
      "footer.made": "Conçu pour Windows 10/11 et MetaTrader 5 · FR / EN"
    },
    en: {
      "a11y.skip": "Skip to content",
      "meta.title": "MarketSuperBot — MetaTrader 5 trading bot for Windows",
      "meta.desc": "MarketSuperBot: MetaTrader 5 trading bot for Windows. Free unlimited simulation, 14-day live trial, €59 one-time license.",
      "nav.features": "Features",
      "nav.pricing": "Pricing",
      "nav.how": "Install",
      "nav.security": "Security",
      "nav.faq": "FAQ",
      "nav.cta": "Download",
      "hero.badge": "Windows 10/11 · Français / English",
      "hero.title_grad": "Automated trading, under your control.",
      "hero.tagline": "Your <strong>MetaTrader 5</strong> trading bot, driven from a <strong>local dashboard</strong>.",
      "hero.lead": "Download for free, test in simulation without limits, then unlock live mode with a 14-day trial or a €59 license. Nothing starts without your click.",
      "hero.cta_primary": "Download the installer",
      "hero.cta_secondary": "Portable version (.zip)",
      "hero.note": "Free simulation · 14-day live trial · €59 license (one-time) · No administrator rights · No password stored",
      "hero.chip1": "100% local · 127.0.0.1",
      "hero.chip2": "Existing MT5 session",
      "hero.chip3": "FR / EN",
      "hero.chip4": "Free simulation · live mode via trial or license",
      "mock.subtitle": "Widget v1.6 · local",
      "mock.kicker": "SIMULATION · NO REAL ORDER",
      "mock.value": "Online · simulation",
      "mock.pnl": "Today's P&L",
      "mock.t_winrate": "WIN RATE",
      "mock.t_winrate_sub": "24 closed · 30 d",
      "mock.t_sharpe": "SHARPE (30 D)",
      "mock.t_sharpe_sub": "6 active days",
      "mock.t_dd": "MAX DRAWDOWN",
      "mock.t_dd_sub": "day 0.3% · lim. 5%",
      "mock.t_pos": "OPEN POSITIONS",
      "mock.t_pos_sub": "bot 2 · manual 0",
      "mock.eq_label": "EQUITY · LAST 30 MINUTES",
      "mock.eq_live": "● live",
      "mock.eq_pct": "+1.24%",
      "mock.eq_range": "range 1,012.40 — 1,050.10 USD",
      "mock.eq_last": "last reading 0.8 s ago",
      "mock.sim_title": "Simulation",
      "mock.sim_desc": "Fictional money · no MT5",
      "mock.sim_chip": "RECOMMENDED",
      "mock.real_title": "Live account",
      "mock.real_desc": "MT5 connected · real orders",
      "mock.real_chip": "LIVE",
      "mock.note": "14-day trial or €59 license — activate a key",
      "mock.foot_left": "100% local · 127.0.0.1",
      "ticker.label": "Markets tracked via MetaTrader 5",
      "how.eyebrow": "Install in 3 steps",
      "how.title": "From installation to first launch",
      "how.sub": "No command line, no code: a graphical wizard guides you from download to mode selection.",
      "how.s1_title": "Download and run the installer",
      "how.s1_text": "Double-click <code>MarketSuperBot-Setup.exe</code>, choose your language (Français or English) and follow the wizard. A shortcut is created on the Desktop and in the Start menu.",
      "how.s2_title": "Connect MetaTrader 5",
      "how.s2_text": "For live mode only: open <strong>MetaTrader 5</strong> and log in to your account, then leave it open. The bot uses the already active MT5 session — no password is ever passed to it.",
      "how.s3_title": "Choose your mode",
      "how.s3_text": "The MarketSuperBot window opens: <strong>Simulation</strong> (free) or <strong>Live MT5 account</strong> (14-day trial or €59 license, confirmation required). The dashboard then opens in your browser at <code>http://127.0.0.1:8000/</code>.",
      "how.sm_title": "Windows shows a SmartScreen warning?",
      "how.sm_text": "This is normal: the executable is not signed with a paid certificate. Click <strong>More info</strong> then <strong>Run anyway</strong>.",
      "feat.eyebrow": "Features",
      "feat.title": "Built to trade methodically",
      "feat.sub": "A clear launcher, a complete local dashboard and safeguards that work for you.",
      "feat.f1_title": "Mode chosen at every launch",
      "feat.f1_text": "The vertical startup widget always asks Simulation or Live MT5 account. Live mode requires an explicit click and a confirmation; nothing starts automatically.",
      "feat.f2_title": "Live KPI widget and local dashboard",
      "feat.f2_text": "Win rate, 30-day Sharpe, max drawdown, open positions and the equity curve animate inside the widget while the bot runs. The full dashboard is still served only on <code>127.0.0.1</code>, in French / English. On launch, the widget also checks for updates and shows a clickable banner when a newer version is published.",
      "feat.f3_title": "Built-in safeguards",
      "feat.f3_text": "Risk and lot caps, daily loss, drawdown, kill-switch: the bot stops taking new entries and never closes or modifies your positions.",
      "feat.f4_title": "Your positions stay yours",
      "feat.f4_text": "The bot only manages its own orders. Your manual positions and those opened outside the bot remain untouched: you stay in control on MetaTrader 5.",
      "feat.f5_title": "Readable decision log",
      "feat.f5_text": "Every evaluated symbol is logged in <code>logs/bot.log</code>: rejected, blocked or executed, with the reason. Everything you need to understand and tune your settings.",
      "feat.f6_title": "Bilingual and remembered",
      "feat.f6_text": "Français or English: your choice applies to the installer, the startup window and the dashboard. The interface mirrors the dashboard's dark theme.",
      "sec.eyebrow": "Your data",
      "sec.title": "Everything stays on your PC",
      "sec.sub": "No online account, no remote server: the bot and the dashboard run locally on your Windows machine.",
      "sec.p1": "<strong>No MT5 password</strong> is ever requested or stored: the bot reads the already open MetaTrader 5 session.",
      "sec.p2": "The dashboard only listens on <code>127.0.0.1</code>; it is not reachable from the Internet.",
      "sec.p3": "Configuration is generated locally in <code>%LOCALAPPDATA%\\MarketSuperBot</code> (an <code>.env</code> file — do not share it).",
      "sec.p4": "Uninstall through Windows (Apps → MarketSuperBot). The data folder is kept and can be deleted at any time.",
      "sec.term_end": "ready — waiting for mode selection in the window",
      "dl.eyebrow": "Download",
      "dl.title": "Download the Simulation edition (free)",
      "dl.sub": "Same application, same files: simulation is free and unlimited. Live MT5 mode is then unlocked in the launcher with a 14-day trial key or a license. Check the SHA-256 fingerprint after downloading.",
      "dl.tag_rec": "Recommended",
      "dl.setup_title": "Windows installer",
      "dl.setup_desc": "Per-user installation, no administrator rights. Bilingual FR / EN wizard, Desktop and Start menu shortcut, clean uninstaller.",
      "dl.setup_btn": "Download the installer",
      "dl.tag_port": "Portable",
      "dl.zip_title": "Portable version",
      "dl.zip_desc": "Extract, open the MarketSuperBot-Portable folder and run MarketSuperBot.exe. No installation, same data folder as the installed version.",
      "dl.zip_btn": "Download the .zip",
      "dl.sha_title": "Checksums",
      "dl.sha_desc": "Compare your file's fingerprint with the published one. On Windows: <code>certutil -hashfile MarketSuperBot-Setup.exe SHA256</code>.",
      "dl.sha_btn": "View checksums",
      "dl.more": "All published releases →",
      "dl.guide": "Full installation guide (FR / EN) →",
      "dl.note": "The “latest” links always point to the latest published version. Live mode requires a trial key or a license (see Pricing).",
      "pricing.eyebrow": "Pricing",
      "pricing.title": "Try for free, buy only if convinced",
      "pricing.sub": "Simulation is free and unlimited. Live mode unlocks with a 14-day trial or a €59 license.",
      "pricing.free_tag": "Included",
      "pricing.free_title": "Unlimited simulation",
      "pricing.free_price": "€0",
      "pricing.free_desc": "The full bot in simulation: dashboard, KPIs, decision log. No key, no MT5 account, no time limit.",
      "pricing.free_btn": "Download the Simulation edition",
      "pricing.trial_tag": "Trial",
      "pricing.trial_title": "14-day live trial",
      "pricing.trial_price": "€0 on request",
      "pricing.trial_desc": "Live MT5 mode unlocked for 14 days on one PC (demo account recommended). A trial key is sent to you by e-mail.",
      "pricing.trial_btn": "Request my trial",
      "pricing.buy_tag": "Recommended",
      "pricing.buy_title": "MarketSuperBot license",
      "pricing.buy_price": "€59",
      "pricing.buy_desc": "One-time payment: lifetime for the purchased major version, 12 months of updates included. 1 PC, activated by key in the launcher.",
      "pricing.buy_btn": "Buy — €59",
      "pricing.note": "Order and key handled by e-mail while the secure online checkout is being set up. Key bound to your PC (HWID); reinstall possible on the same machine.",
      "faq.eyebrow": "Frequently asked questions",
      "faq.title": "Everything to know before installing",
      "faq.q1": "Windows says “Windows protected your PC”, what should I do?",
      "faq.a1": "The executable is not signed with a paid certificate, so Windows shows a SmartScreen warning. Click <strong>More info</strong>, then <strong>Run anyway</strong>. You can verify the file's SHA-256 fingerprint before running it.",
      "faq.q2": "Do I need a MetaTrader 5 account to use the bot?",
      "faq.a2": "For Simulation mode, no: the bot runs on fake data, free and without a key. For Live account mode, yes: open MetaTrader 5, log in to your account and leave the terminal open (14-day trial or license required). The bot uses that session and never asks for or stores your password.",
      "faq.q3": "Can the bot start by itself in live mode?",
      "faq.a3": "No. At every launch, the MarketSuperBot window asks you to choose Simulation or Live MT5 account. Live mode requires a valid license (14-day trial or purchased license) and only starts after an explicit click and a confirmation. Without the window (--no-gui), the launcher starts in simulation by default.",
      "faq.q4": "Where is my data stored? Is anything sent online?",
      "faq.a4": "Everything stays on your PC, in <code>%LOCALAPPDATA%\\MarketSuperBot</code>: configuration (<code>.env</code>), language (<code>language.txt</code>), logs (<code>logs\\</code>) and runtime data (<code>runtime\\</code>). The dashboard only listens on <code>127.0.0.1</code> and is not reachable from the Internet. Never share your <code>.env</code> file.",
      "faq.q5": "Can I use it without installing (portable version)?",
      "faq.a5": "Yes. Extract <code>MarketSuperBot-Portable.zip</code> (right-click → Extract All), open the <code>MarketSuperBot-Portable</code> folder and double-click <code>MarketSuperBot.exe</code>. The first launch may take 1–2 minutes (antivirus scan). The portable version shares the same data folder as the installed version.",
      "faq.q6": "How do I uninstall MarketSuperBot?",
      "faq.a6": "Windows Settings → Apps → MarketSuperBot → Uninstall. Your data in <code>%LOCALAPPDATA%\\MarketSuperBot</code> is kept; delete that folder to erase everything.",
      "faq.q7": "Which Windows versions are supported?",
      "faq.a7": "Windows 10 and Windows 11 (64-bit), with MetaTrader 5 installed for live mode. No Python or Node.js setup is required: the installer bundles everything needed.",
      "faq.q8": "Can the bot run on Vercel or a cloud server?",
      "faq.a8": "No. MetaTrader 5 is a local Windows terminal: the bot must run on your PC. This showcase is a static site, hosted online and also importable into Vercel, but it only presents and distributes the application.",
      "faq.q9": "Is there a free trial of live mode?",
      "faq.a9": "Yes: a 14-day live trial, free on request. In the launcher, click “Request my 14-day trial”: a pre-filled e-mail opens with your machine ID (HWID), and you receive your trial key in reply. One trial per PC, MT5 demo account recommended.",
      "faq.q10": "How much does the license cost and what does it include?",
      "faq.a10": "€59 as a one-time payment: lifetime license for the purchased major version, 12 months of updates included, for one PC (key bound to HWID). Activate it in the launcher, no online account or subscription.",
      "faq.q11": "How do I activate my key? What happens without a key in live mode?",
      "faq.a11": "In the launcher, click the license bar, paste your key and click “Activate key”. Without a valid key, live MT5 mode is locked (the launcher offers the trial or the purchase); simulation stays free and unlimited.",
      "risk.title": "Risk warning",
      "risk.text": "Trading involves the risk of losing capital. Past performance does not guarantee future results. MarketSuperBot is an automation tool: you remain responsible for how you use it, your settings and the orders placed on your account. Always test in simulation mode first.",
      "footer.about": "MetaTrader 5 trading bot for Windows, with a startup wizard, local dashboard and built-in safeguards.",
      "footer.col1": "Application",
      "footer.l1": "Windows installer",
      "footer.l2": "Portable version (.zip)",
      "footer.l3": "SHA-256 checksums",
      "footer.l4": "All releases",
      "footer.col2": "Help",
      "footer.h1": "Installation",
      "footer.h2": "FAQ",
      "footer.h3": "Full guide FR / EN",
      "footer.h4": "Pricing & license",
      "footer.rights": "© 2026 MarketSuperBot. All rights reserved.",
      "footer.made": "Designed for Windows 10/11 and MetaTrader 5 · FR / EN"
    }
  };

  var STORAGE_KEY = "msb-site-lang";

  function detectLang() {
    try {
      var params = new URLSearchParams(window.location.search);
      var q = (params.get("lang") || "").toLowerCase();
      if (q === "fr" || q === "en") return q;
      var saved = window.localStorage.getItem(STORAGE_KEY);
      if (saved === "fr" || saved === "en") return saved;
    } catch (e) { /* stockage indisponible */ }
    var nav = (navigator.language || "fr").toLowerCase();
    return nav.indexOf("en") === 0 ? "en" : "fr"; // navigateur anglophone -> EN, sinon FR
  }

  function applyLang(lang) {
    var dict = I18N[lang] || I18N.fr;
    document.documentElement.lang = lang;
    document.title = dict["meta.title"];
    var meta = document.querySelector('meta[name="description"]');
    if (meta) meta.setAttribute("content", dict["meta.desc"]);
    document.querySelectorAll("[data-i18n]").forEach(function (el) {
      var key = el.getAttribute("data-i18n");
      if (dict[key] != null) el.textContent = dict[key];
    });
    document.querySelectorAll("[data-i18n-html]").forEach(function (el) {
      var key = el.getAttribute("data-i18n-html");
      if (dict[key] != null) el.innerHTML = dict[key];
    });
    document.querySelectorAll(".lang-switch button").forEach(function (btn) {
      btn.setAttribute("aria-pressed", btn.getAttribute("data-lang") === lang ? "true" : "false");
    });
    try {
      window.localStorage.setItem(STORAGE_KEY, lang);
      var url = new URL(window.location.href);
      if (url.searchParams.has("lang")) {
        url.searchParams.set("lang", lang);
        window.history.replaceState(null, "", url.toString());
      }
    } catch (e) { /* ignore */ }
  }

  function initLang() {
    var lang = detectLang();
    applyLang(lang);
    document.querySelectorAll(".lang-switch button").forEach(function (btn) {
      btn.addEventListener("click", function () {
        applyLang(btn.getAttribute("data-lang"));
      });
    });
  }

  function initTicker() {
    var track = document.getElementById("ticker-track");
    if (!track) return;
    // Duplique le contenu pour un defilement continu (-50%).
    track.innerHTML += track.innerHTML;
  }

  function initReveal() {
    var items = document.querySelectorAll(".reveal");
    if (!("IntersectionObserver" in window)) {
      items.forEach(function (el) { el.classList.add("in"); });
      return;
    }
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          entry.target.classList.add("in");
          io.unobserve(entry.target);
        }
      });
    }, { rootMargin: "0px 0px -8% 0px", threshold: 0.08 });
    items.forEach(function (el) { io.observe(el); });
  }

  /* ------------------------------------------------------------------ animation « trading » du hero */
  function initMarketCanvas() {
    var canvas = document.getElementById("market-canvas");
    if (!canvas || !canvas.getContext) return;
    var ctx = canvas.getContext("2d");
    var reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    var W = 0, H = 0, dpr = 1;

    function mulberry32(seed) {
      var a = seed >>> 0;
      return function () {
        a |= 0; a = (a + 0x6D2B79F5) | 0;
        var t = Math.imul(a ^ (a >>> 15), 1 | a);
        t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
      };
    }

    // Serie de bougies normalisee (open, high, low, close dans 0..1), deterministe.
    var rng = mulberry32(20261230);
    var raw = [];
    var price = 0;
    for (var i = 0; i < 220; i++) {
      var drift = (rng() - 0.47) * 1.25;
      var open = price;
      var close = price + drift;
      var high = Math.max(open, close) + rng() * 0.4;
      var low = Math.min(open, close) - rng() * 0.4;
      raw.push([open, high, low, close]);
      price = close;
    }
    var lo = Infinity, hi = -Infinity;
    raw.forEach(function (c) { lo = Math.min(lo, c[2]); hi = Math.max(hi, c[1]); });
    var span = Math.max(hi - lo, 1e-6);
    var candles = raw.map(function (c) { return [(c[0] - lo) / span, (c[1] - lo) / span, (c[2] - lo) / span, (c[3] - lo) / span]; });

    var particles = [];
    for (var p = 0; p < 42; p++) {
      particles.push({ x: rng(), y: rng(), r: 0.6 + rng() * 1.4, s: 0.00012 + rng() * 0.00030, a: 0.10 + rng() * 0.26, c: rng() < 0.5 ? "96,165,250" : "52,211,153" });
    }

    var STEP = 17;
    var offset = 0;
    var last = 0;

    function resize() {
      var rect = canvas.getBoundingClientRect();
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      W = Math.max(320, Math.round(rect.width));
      H = Math.max(320, Math.round(rect.height));
      canvas.width = Math.round(W * dpr);
      canvas.height = Math.round(H * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      draw();
    }

    function draw() {
      ctx.clearRect(0, 0, W, H);
      var baseY = H - 6;
      var bandTop = H * 0.30;
      var bandH = H * 0.66;

      // Particules lumineuses montantes.
      ctx.save();
      for (var k = 0; k < particles.length; k++) {
        var pt = particles[k];
        var px = pt.x * W;
        var py = pt.y * H;
        var g = ctx.createRadialGradient(px, py, 0, px, py, pt.r * 4);
        g.addColorStop(0, "rgba(" + pt.c + "," + pt.a.toFixed(3) + ")");
        g.addColorStop(1, "rgba(" + pt.c + ",0)");
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(px, py, pt.r * 4, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();

      // Bougies defilantes.
      var count = Math.ceil(W / STEP) + 3;
      var startIndex = Math.floor(offset / STEP) % candles.length;
      var shift = offset % STEP;
      var points = [];
      var lastX = 0, lastY = 0;
      for (var i = 0; i < count; i++) {
        var c = candles[(startIndex + i) % candles.length];
        var x = i * STEP - shift;
        var cx = x + STEP / 2;
        var yOf = function (v) { return bandTop + (1 - v) * bandH; };
        var up = c[3] >= c[0];
        var bodyTop = yOf(Math.max(c[0], c[3]));
        var bodyBot = yOf(Math.min(c[0], c[3]));
        var bodyH = Math.max(2, bodyBot - bodyTop);
        if (cx > -STEP && cx < W + STEP) {
          ctx.strokeStyle = up ? "rgba(31,110,94,0.55)" : "rgba(112,52,62,0.55)";
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(cx, yOf(c[1]));
          ctx.lineTo(cx, yOf(c[2]));
          ctx.stroke();
          ctx.fillStyle = up ? "rgba(22,86,74,0.62)" : "rgba(85,38,45,0.62)";
          ctx.fillRect(cx - 3.5, bodyTop, 7, bodyH);
          points.push([cx, yOf(c[3])]);
        }
        lastX = cx;
        lastY = yOf(c[3]);
      }

      // Ligne de prix.
      if (points.length > 1) {
        ctx.save();
        ctx.beginPath();
        ctx.moveTo(points[0][0], points[0][1]);
        for (var j = 1; j < points.length; j++) ctx.lineTo(points[j][0], points[j][1]);
        ctx.strokeStyle = "rgba(59,130,246,0.55)";
        ctx.lineWidth = 1.8;
        ctx.shadowColor = "rgba(59,130,246,0.55)";
        ctx.shadowBlur = 12;
        ctx.stroke();
        ctx.restore();
      }

      // Point lumineux sur le dernier close visible.
      if (lastX > 0) {
        var halo = ctx.createRadialGradient(lastX, lastY, 0, lastX, lastY, 22);
        halo.addColorStop(0, "rgba(59,130,246,0.45)");
        halo.addColorStop(1, "rgba(59,130,246,0)");
        ctx.fillStyle = halo;
        ctx.beginPath();
        ctx.arc(lastX, lastY, 22, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = "#60a5fa";
        ctx.beginPath();
        ctx.arc(lastX, lastY, 3.2, 0, Math.PI * 2);
        ctx.fill();
      }

      // Fondu bas vers la section suivante.
      var fade = ctx.createLinearGradient(0, baseY - 150, 0, H);
      fade.addColorStop(0, "rgba(9,12,16,0)");
      fade.addColorStop(1, "rgba(9,12,16,0.92)");
      ctx.fillStyle = fade;
      ctx.fillRect(0, baseY - 150, W, 150 + 6);
    }

    function frame(ts) {
      rafId = 0;
      if (!visible) return;
      if (!last) last = ts;
      var dt = Math.min(48, ts - last);
      last = ts;
      offset += dt * 0.022;
      for (var k = 0; k < particles.length; k++) {
        var pt = particles[k];
        pt.y -= pt.s * dt;
        if (pt.y < -0.03) { pt.y = 1.03; pt.x = Math.random(); }
      }
      draw();
      rafId = window.requestAnimationFrame(frame);
    }

    var visible = true;
    var rafId = 0;

    function start() {
      if (reduced || rafId || !visible) return;
      last = 0;
      rafId = window.requestAnimationFrame(frame);
    }

    if ("IntersectionObserver" in window) {
      new IntersectionObserver(function (entries) {
        visible = entries[0].isIntersecting;
        if (visible) {
          start();
        } else if (rafId) {
          window.cancelAnimationFrame(rafId);
          rafId = 0;
        }
      }, { threshold: 0.02 }).observe(canvas);
    }

    resize();
    window.addEventListener("resize", resize);
    if (reduced) return; // une seule image statique, deja dessinee par resize()
    start();
  }

  function onReady(fn) {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", fn);
    else fn();
  }

  onReady(function () {
    initLang();
    initTicker();
    initReveal();
    initMarketCanvas();
  });

  // Expose pour verification (tests manuels en console).
  window.__msbSite = { i18n: I18N, applyLang: applyLang };
})();
