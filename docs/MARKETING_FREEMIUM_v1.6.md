# MarketSuperBot — Stratégie commerciale freemium & licence (v1.6.0)

Plan commercial et d'exécution du propriétaire (directeur commercial & marketing).
Objectif : **ne plus livrer le mode réel en téléchargement libre**, tout en laissant le
prospect **essayer réellement le produit avant d'acheter**, sans infrastructure lourde.

## 1. L'offre (3 paliers)

| Palier | Prix | Ce que le client obtient | Comment il y accède |
|---|---|---|---|
| **Simulation illimitée** | 0 € | Le bot complet en simulation (dashboard, KPI, stratégie, journal) sans clé, sans compte MT5 | Téléchargement direct sur le site (installeur ou portable) |
| **Essai réel 14 jours** | 0 € sur demande | Mode réel MT5 débloqué 14 jours sur 1 poste, compte démo conseillé | Clé d'essai signée (`MSBT1…`) demandée par e-mail (bouton dans le lanceur ou le site) |
| **Licence** | **59 €** achat unique | Mode réel MT5 débloqué à vie pour la version majeure achetée, **mises à jour incluses 12 mois** | Clé de licence signée (`MSBL1…`) ou clé Lemon Squeezy (UUID) |

Rationnel marketing :

- Le téléchargement reste **sans friction** (no-gate), ce qui préserve le référencement et
  l'essai gratuit ; le verrou n'est pas le fichier mais **le mode réel** (licence vérifiée
  au démarrage et au lancement du mode réel).
- L'essai réel de 14 jours est **donné par le propriétaire** (clé signée par e-mail après
  demande avec HWID) : pas de faux comptes, on garde un lien direct avec chaque prospect.
- La licence est perçue **rentable et honnête** : « 59 € une fois, à vie pour la version
  achetée, mises à jour 12 mois » (pas d'abonnement). L'achat unique convertit mieux les
  traders particuliers qu'un abonnement mensuel.
- Anti-partage : chaque clé est **liée au premier poste qui l'active** (HWID), donc une clé
  partagée ne fonctionne pas chez un autre utilisateur ; un seul essai par poste.

## 2. Parcours prospect

1. **Découverte** (site vitrine) : section Tarifs, FAQ, guide d'installation 1.6.0.
2. **Téléchargement** : installeur/portable v1.6.0, simulation libre.
3. **Essai réel** : dans le lanceur, bouton « Demander mon essai 14 jours » → message
   pré-rempli à `anoirqotbi87@gmail.com` avec le HWID affiché → le propriétaire répond
   avec une clé `MSBT1…` → l'utilisateur colle la clé dans le lanceur (« Activer la clé »).
4. **Conversion** : à J+14 (ou avant), l'essai expire ; bouton « Acheter — 59 € » →
   message pré-rempli, ou checkout Lemon Squeezy dès qu'il est en place.
5. **Activation licence** : clé `MSBL1…` (liée au HWID) ou clé Lemon Squeezy validée en ligne.

## 3. Contenu du site (déjà intégré en v1.6.0)

- Nav : « Tarifs » (`#pricing`).
- Hero : « Simulation gratuite · Essai réel 14 jours · Licence 59 € (achat unique) ».
- Section **Tarifs** : 3 cartes (Simulation 0 €, Essai réel 14 jours, Licence 59 € « Recommandé »).
- Section **Téléchargement** : renommée « Télécharger la version Simulation (gratuite) » avec
  explication que le mode réel est débloqué par essai ou licence.
- FAQ complétée : essai 14 jours, licence 59 € et mises à jour, renouvellement, installation
  sur un autre poste, clé perdue.

## 4. Modèles de réponse e-mail (propriétaire)

**Demande d'essai reçue** (sujet « Demande d'essai 14 jours — MarketSuperBot ») :

```
Bonjour,

Merci pour votre intérêt pour MarketSuperBot.
Voici votre clé d'essai 14 jours (valable sur ce poste, activez-la avant la date limite) :

<CLE MSBT1...>

Je vous conseille de l'activer sur un compte DEMO MT5 pour tester sereinement.
Suivez le guide d'installation pour les étapes (mode réel, DRY_RUN=false, dossier MT5).

Bon trading,
Anoir — MarketSuperBot
```

**Achat** (sujet « Achat licence MarketSuperBot — 59 € ») :

```
Bonjour,

Voici le lien de paiement sécurisé (Lemon Squeezy) : <URL checkout>
[coupon indispensable] Après paiement, vous recevrez immédiatement votre clé de licence par e-mail.
Si vous préférez, voici votre clé liée à votre poste : <CLE MSBL1...>

Merci pour votre confiance,
Anoir — MarketSuperBot
```

## 5. Passage au checkout Lemon Squeezy (quand il est prêt)

1. Créer une boutique sur app.lemonsqueezy.com.
2. Créer un produit **Type : License key / digitally delivered software, achat unique 59 €**,
   activer « Generate license keys » (clés UUID) et l'option d'activation.
3. Remplacer dans le site les `mailto:` du bouton « Acheter » par l'URL du checkout
   (class `btn primary`, `href="https://<boutique>.lemonsqueezy.com/checkout/buy/<id>"`).
   Les liens peuvent rester en `data-id` (pas de recontact manuel).
4. Le lanceur accepte déjà les clés Lemon Squeezy : il appelle
   `POST /v1/licenses/activate` puis `POST /v1/licenses/validate` (tolérance hors-ligne 5 jours).
5. Option bénéfice : les clés `MSBL1…` signées restent un plan B (vente manuelle, cadeau, SAV).

## 6. Émission des clés (outil propriétaire)

La clé privée Ed25519 **n'est pas dans le dépôt** : elle est dans
`%USERPROFILE%\MarketSuperBot_Licence\issuer_private.key` (sauvegardez-la hors-ligne ;
perdue = impossible de signer de nouvelles clés). La clé publique correspondante est dans
`src/core/licensing.py` (`PUBLIC_KEY_HEX`).

```powershell
# Essai 14 jours lié au poste du prospect (HWID affiché dans le lanceur / le message)
.venv\Scripts\python.exe scripts\issue_license.py trial --email client@exemple.fr --hwid ABCDEF0123456789

# Essai libre (se lie au premier poste qui l'active) — plus simple mais partageable une fois
.venv\Scripts\python.exe scripts\issue_license.py trial --email client@exemple.fr

# Licence 59 € (liée au poste, 12 mois de MAJ)
.venv\Scripts\python.exe scripts\issue_license.py full --email client@exemple.fr --hwid ABCDEF0123456789
```

- La clé s'affiche sur la sortie standard (uniquement la clé, jamais la clé privée).
- `--now` (horodatage) et `--days`, `--grace-days`, `--updates-months` permettent des ciblages
  précis (tests, geste commercial).
- Le propriétaire possède sa propre licence perenne illimitée (clé remise hors dépôt, ne pas
  la publier).

## 7. Règles techniques appliquées (rappel)

- **Simulation toujours libre** : `DRY_RUN=true` ou broker factice → aucun contrôle de licence.
- **Mode réel verrouillé** : `src/main.py:enforce_real_mode_license` (levée si licence absente
  ou invalide) + `desktop/launcher.py` (lancement `--mode real` refusé, code retour 3).
- **Licence locale** : `<data_dir>/license.json` (aucune donnée envoyée à l'éditeur, sauf
  validation Lemon Squeezy si clé UUID). Le HWID est `sha256("MSB-HWID|" + MachineGuid)[:16]`.
- **Interface** : barre de licence dans le lanceur + dialogue (HWID, champ clé, demander
  l'essai, acheter, activer) ; carte « Mode réel » verrouillée tant que non licencié
  (« Essai 14 j ou licence »). CLI : `--hwid`, `--license-status`, `--activate-key`, `--offline`.
- **Expiration de l'essai** : 14 jours **à partir de l'activation** (pas de l'émission), avec
  un plafond absolu `i + (d + 30 j)` pour éviter les clés dormantes ; un seul essai par poste ;
  la réinstallation ne réinitialise pas le compteur (fichier `license.json` dans le dossier de
  données ; supprimer le dossier réinitialise l'essai — risque résiduel accepté pour v1.6) ; la
  licence perenne ne se désactive jamais.
- **Mises à jour** : `updates_until = émission + 12 mois` ; le mode réel continue de fonctionner
  après (licence à vie), seule l'information « MAJ actives » bascule à faux.

## 8. Points d'attention / suite

- Détournement local de `license.json` possible (suppression/données modifiées) : accepté pour
  un produit solo à ce prix, le coût de contournement dépasse le prix. Durcir plus tard (serveur
  de validation) si nécessaire.
- Le lien « Acheter » reste un `mailto:` en attendant le checkout : à remplacer dès que la
  boutique Lemon Squeezy est ouverte (section 5).
- Mention légale/cgv : ajouter une page « Mentions légales / CGV » au site si la vente en ligne
  démarre (obligatoire pour la vente à distance).
