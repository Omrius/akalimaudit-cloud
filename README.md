# AkalimAudit — contrôle comptable, fiscal et pilotage financier (PCG Maroc)

**AkalimAudit** est une application locale qui exploite les extractions **Grand Livre Sage 100 Cloud** et les **relevés bancaires** pour :

1. contrôler la **TVA** (PCG marocain, régime d'encaissement) ;
2. auditer les **délais de paiement Loi 69-21** et estimer les amendes ;
3. **rapprocher la banque** et proposer un **brouillard de pré-comptabilisation** (jamais d'écriture définitive sans validation) ;
4. suivre l'**avancement de la clôture** par société et par période (checklist, règles récurrentes) ;
5. produire une **situation provisoire** (CPC simplifié, trésorerie glissante, indice de complétude, estimations) ;
6. séparer les accès **Comptable** / **Vérificateur**, avec un **journal d'audit** immuable.

> Règle d'architecture : 100 % des montants, taux, dates, retards, rapprochements et agrégats sont calculés par du code
> déterministe (`Decimal`, arrondi HALF_UP) couvert par des tests. Aucun calcul n'est confié à une IA.

## Nouveautés v4 — contrôles complets et navigation par sous-pages

**Navigation** (menu à gauche, 6 groupes, 19 pages) — chaque page commence par un encadré « Comment utiliser cette page » (à quoi elle sert, comment la lire, bonne pratique), repliable :
- *Vue d'ensemble* : Tableau de bord · **À faire** (tous les points ouverts, regroupés par thème, triés par gravité, avec « Pourquoi » et « Que faire ») · **Guide d'utilisation** (cycle mensuel en 6 étapes, rôles, statuts, catalogue de tous les contrôles avec recherche).
- *TVA* : Contrôle des factures · **Déclaration mensuelle** (reconstituée au régime de l'encaissement, comparée à l'OD de TVA et aux montants déposés saisis) · **Importations** (DUM, TVA de douane 34552800).
- *Délais et échéances* : Loi 69-21 · Échéancier clients · Échéancier fournisseurs · **Effets (LCN)**.
- *Trésorerie* : **Rapprochement mensuel** (grille 12 mois par compte) · Relevés et brouillard · **Caisse et découvert** (+ TVA 10 % sur commissions).
- *Comptabilité* : **Qualité des écritures** · **Paie et charges sociales** · Situation provisoire.
- *Clôture* : Checklist · Règles récurrentes · Journal d'audit.

**Nouveaux contrôles** (moteurs déterministes, paramètres dans `config/rules_maroc.json`) :
| Contrôle | Moteur | Codes |
|---|---|---|
| LCN : date de paiement = date de débit de l'effet (4415 / 3425) | `loi6921.py` | `EFFET_CIRCULATION_LONGUE` |
| Rapprochement mensuel par compte, couverture au dernier jour, solde d'ouverture | `tresorerie.py` | `BQ_MOIS_NON_RAPPROCHE`, `BQ_MOIS_ECART`, `BQ_COUVERTURE`, `BQ_OUVERTURE`, `BQ_SANS_RELEVE` |
| Découvert non autorisé, caisse créditrice | `tresorerie.py` | `BQ_DECOUVERT`, `CAISSE_CREDITRICE` |
| TVA 10 % sur commissions bancaires (6147) | `tresorerie.py` | `BQ_TVA_COMMISSIONS` |
| Déclaration de TVA reconstituée (encaissements − paiements − crédit reporté) vs OD vs déclaré | `declaration_tva.py` | `TVA_DECL_ECART_COMPTA`, `TVA_DECL_ECART_DECLARE` |
| Importations : TVA de douane isolée et présente | `qualite.py` | `TVA_IMPORT_COMPTE`, `TVA_IMPORT_SANS_TVA` |
| CNSS/AMO avant le 10 de M+1, IR avant fin de M+1 | `social.py` | `SOC_NON_REGLE`, `SOC_RETARD` |
| Numérotation continue des factures de vente | `qualite.py` | `QUAL_NUMEROTATION_TROU`, `QUAL_NUMEROTATION_DOUBLON` |
| Compte habituel par tiers | `qualite.py` | `QUAL_COMPTE_INHABITUEL` |
| Montants à plus de 2 décimales (GL et relevés) | `qualite.py` | `GL_DECIMALES`, `BQ_DECIMALES` |

`app/engines/catalogue.py` décrit chaque code (titre, page, pourquoi, que faire) ; l'API enrichit chaque anomalie et expose `/api/catalogue`.
Les relevés de **tous** les comptes bancaires sont désormais rapprochés. Les déclarations déposées se saisissent via `PUT /api/entities/{id}/tva-declarations` (table `tva_declarations`, tracée dans le journal d'audit). L'export Excel ajoute les onglets Déclaration TVA, Rapprochement mensuel, Paie et charges sociales, Effets LCN.

## Nouveautés v2

- **Import automatique** : au démarrage puis toutes les 2 minutes, AkalimAudit parcourt le dossier parent (`comtpa`) et importe
  chaque Grand Livre (`GL …`, `.xlsx` préféré au `.txt`) et chaque relevé (`Relevé <SOCIÉTÉ> ….csv/.xlsx/.pdf`) dont l'empreinte
  SHA-256 est nouvelle. Le dossier de l'application, `samples/` et `data/` sont exclus. Paramètres : section `import_auto`.
- **Échéanciers clients et fournisseurs** : antériorité (échu > 90 j … à échoir > 30 j), calendrier sur 12 semaines, vue par tiers,
  **rappels** (échus et échéances à 7 jours, hors tiers relancés depuis moins de 15 jours), modèle de relance client / rappel de
  paiement fournisseur, suivi des relances (canal, note) tracé dans le journal d'audit. Cloche de rappels sur toutes les sociétés.
- **Interface** : accueil avec vue 3D du groupe (une colonne par société), cartes inclinables, tableau de bord par société
  (jauge de complétude, barres 3D mensuelles CA / charges, échéanciers, points critiques, trésorerie), menu latéral repliable
  regroupant TVA, Délais de paiement, Échéancier clients, Échéancier fournisseurs, Autres anomalies, puis Banque & brouillard,
  Situation provisoire, Clôture, Règles, Journal d'audit. Recherche rapide `Ctrl K`, transitions de page, mode mouvement réduit respecté.

## Adresse fixe (v5)

**Adresse publique : https://counterpaned-unsyntactically-libby.ngrok-free.dev** (domaine du compte ngrok, `data/ngrok_domain.txt`).

- ngrok est téléchargé automatiquement depuis le site officiel (`tools/ngrok`) s'il n'est pas installé.
- **`Lancer AkalimAudit en ligne.bat`** utilise désormais **ngrok** : l'adresse publique est celle du compte ngrok gratuit
  (`xxxx.ngrok-free.app` ou `.dev`, nom attribué par ngrok, **fixe**). Au premier lancement, la fenêtre demande le jeton
  du compte (« Your Authtoken » sur dashboard.ngrok.com) et l'enregistre dans `data/ngrok.yml`.
- Reconnexion automatique de l'agent en cas de coupure ; **`Demarrage automatique AkalimAudit.bat`** crée (ou supprime) une
  tâche planifiée qui lance l'accès en ligne, sans fenêtre, à chaque ouverture de session Windows.
- Le PC doit rester allumé et ne pas se mettre en veille. Les visiteurs voient une fois la page d'avertissement de ngrok (offre gratuite).
- Les requêtes relayées (en-tête `X-Forwarded-For`, hôte public) sont toujours traitées comme distantes : l'import par chemin reste réservé au poste.

## Mise en ligne sécurisée (v3)

- **`Lancer AkalimAudit en ligne.bat`** : démarre le serveur (écoute uniquement sur 127.0.0.1) puis un tunnel Cloudflare
  rapide en HTTPS. L'adresse `https://….trycloudflare.com` s'affiche, est copiée dans le presse-papiers et visible par
  l'administrateur (Utilisateurs et accès). Elle change à chaque relance ; fermer la fenêtre coupe l'accès. Le PC doit rester allumé.
- **Comptes** : rôles ADMIN (gère les comptes, ne valide pas), COMPTABLE, VÉRIFICATEUR. L'administrateur crée des
  sous-comptes avec mot de passe provisoire de 20 caractères, à changer à la première connexion.
- **Protections** : PBKDF2-SHA256 600 000 itérations ; 12 caractères mini avec majuscule, minuscule, chiffre, spécial ;
  verrouillage 15 min après 5 échecs, 30 tentatives max. par IP / 15 min ; sessions 4 h d'inactivité / 12 h max, jetons
  stockés hachés ; CSP, HSTS, X-Frame-Options DENY, no-referrer ; documentation d'API désactivée ; import par chemin
  réservé au poste local ; téléchargements sans jeton dans l'URL ; erreurs internes masquées ; tout est tracé.

## Démarrage (Windows)

```
double-clic sur run.bat
```
Le premier lancement crée l'environnement Python (`.venv`) et installe les dépendances (Python 3.10 ou plus requis).
L'application s'ouvre sur <http://localhost:8765>.

| Identifiant | Mot de passe | Rôle |
|---|---|---|
| `comptable` | `comptable` | Importe, rapproche, justifie, gère estimations et règles, prépare le brouillard |
| `verificateur` | `verificateur` | Valide / rejette / demande un complément, vise la clôture, modifie les paramètres |

Changez les mots de passe (`POST /api/password`) avant toute utilisation réelle.

**Premier import** : bouton « Importer des Grand Livres » puis, au choix, sélection des fichiers ou chemin du dossier
(ex. `C:\Users\admin\Desktop\ARTI\comtpa\GL GROUP 2026\GL GROUP`). Une carte par société est créée et analysée.
Quand une société a un `.txt` et un `.xlsx`, l'`.xlsx` est retenu.

Tests : `run_tests.bat` (ou `python -m pytest -v`).

## Architecture

```
config/rules_maroc.json     Paramètres réglementaires externalisés et versionnés (empreinte dans chaque analyse)
app/core/                   Decimal, dates (mois ou fraction de mois entamé), chargement de la configuration
app/ingestion/              Lecture txt/csv/xlsx/xls/pdf, détection d'encodage (cp850 DOS / cp1252 / UTF-8),
                            parseur GL Sage (format brut 9 colonnes ou édition avec en-têtes, ruptures, totaux),
                            parseur de relevés (doublons, ruptures de solde)
app/engines/pieces.py       Regroupement en pièces, classification par contenu (achat, vente, règlement, OD TVA, à-nouveau)
app/engines/tva.py          Contrôles TVA
app/engines/loi6921.py      Facture ↔ échéance ↔ règlement, règlements partiels, amendes, état trimestriel
app/engines/rapprochement.py Rapprochement relevé ↔ 514x, brouillard avec indice de confiance
app/engines/situation.py    CPC provisoire, trésorerie, indice de complétude
app/engines/analysis.py     Orchestrateur d'un dossier (société × période)
app/storage/db.py           SQLite : données normalisées, anomalies, brouillard, estimations, règles, checklist,
                            audit_log chaîné par SHA-256 et protégé par triggers (UPDATE/DELETE interdits)
app/services.py, api.py     Services et API FastAPI (RBAC)
app/exports.py              Pack Excel multi-onglets, synthèse PDF, brouillard CSV importable dans Sage
app/web/                    Interface (cartes sociétés, tableau de bord, revue)
samples/                    Jeu de test DEMO-SARL (GL Sage + relevé) avec anomalies injectées
tests/                      52 tests unitaires et d'intégration
app/engines/echeancier.py   Échéanciers, rappels et modèles de relance
app/web/scene3d.js          Scènes 3D (Three.js embarqué, aucun accès réseau)
```

Données : `data/` (base SQLite + `data/raw/` où chaque fichier importé est conservé à l'identique, en lecture seule,
nommé par son empreinte SHA-256 ; un ré-import identique est détecté).

## Contrôles implémentés

**TVA** — taux apparent vs taux légaux (20/14/10/7/0 %, tolérance paramétrable) avec détection des bases
partiellement taxables (débours) ; achats taxables sans TVA récupérable (hors comptes exclus : 616, 617, 6134…) ;
ventes sans TVA ; immobilisations avec TVA en 34552 au lieu de 34551 ; avoirs sans régularisation et sens
base/TVA incohérent ; soldes inversés (4455 débiteur, 3455/3456 créditeur, 4456 débiteur) ; chaîne du crédit de
TVA 3456 (imputation sans constitution) ; OD isolées mouvementant TVA et gestion ; **régime d'encaissement** : TVA
déduite (ligne 3455 lettrée avec une OD de TVA) sur facture fournisseur non réglée ou avant le mois du paiement ;
synthèse mensuelle des mouvements.

**Loi 69-21** — par compte tiers (fournisseurs 4411, clients 3421) : rapprochement par lettrage puis FIFO sur le
non-lettré (pas de FIFO sur compte collectif), règlements partiels évalués fraction par fraction, avoirs imputés.
Amende = TTC hors délai × (taux directeur BAM à la fin du 1er mois de retard + 0,85 % par mois ou fraction
supplémentaire). Historique des taux BAM dans la configuration. Exclusion des factures ≤ 10 000 DH TTC émises avant
le 01/01/2025. Factures échues non réglées à la date d'arrêté, état préparatoire trimestriel, dossiers > 180 jours
signalés « à qualifier » (litige / exclusion).

**Banque** — rapprochement certain (montant identique, ±3 j, candidat unique ou référence commune) puis probable
(±10 j), état de rapprochement avec écart résiduel, brouillard : frais, TVA sur commissions, agios, timbres,
encaissements / règlements reconnus par le nom du tiers et le reste dû, compte d'attente 4710 sinon.

**Situation provisoire** — CPC PCG Maroc (71/61 exploitation, 73/63 financier, 75/65 non courant, 67 IS) avec
bascule Grand Livre seul / Grand Livre + estimations, IS indicatif (taux et cotisation minimale paramétrables),
trésorerie à 7/15/30 jours et fin de mois depuis le solde du relevé (ou du GL), score de complétude pondéré
(rapprochement, fraîcheur, lettrage, poids des estimations).

## Limites connues de cette première itération

- Les exports Sage fournis n'ont **pas de date d'échéance** : l'échéance = date de pièce + délai (60 j par défaut,
  paramétrable par tiers dans `delais_par_tiers`). Pour les factures reprises en à-nouveau, la date d'origine est
  inconnue : le retard calculé est un minimum.
- Les exports n'incluent pas toujours les contreparties centralisées (banque, OD de TVA) : le contrôle d'équilibre est
  limité aux factures d'achat et de vente.
- Déclaration TVA : la comparaison avec SIMPL-TVA repose sur la saisie manuelle des montants déposés (pas de connexion DGI) ; pour les factures reprises en à-nouveau, la TVA est estimée au taux par défaut (20 %).
- Le format CSV du brouillard doit être déclaré une fois dans Sage (Fichier > Format import/export).
- Assistance IA (mapping de colonnes, explication d'anomalie, synthèse) : non activée dans cette itération.
- Barème IS indicatif et taux BAM : à faire valider par l'expert-comptable.
