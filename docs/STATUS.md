# État courant

Mis à jour à chaque fin de lot. Une nouvelle session commence par lire `CLAUDE.md`, ce fichier,
`docs/PLAN_CORPUS.md` et `docs/PLAN.md`.

## Où on en est (2026-12-22)

- **Modèles image-texte, essai 2 (2026-12-25)** : jina-reranker-m0 bat SigLIP (top-1 0,63 contre 0,43 ; liste fermée
  74/85 contre 52) mais ne sait pas répondre `none` et le 1 % n'est pas démontré ; Qwen3-VL-4B en lecteur local rate
  7 pièges sur 14 (exclu). **Rien d'intégré** ; code retiré, conservé au commit 7d590e2
  (`docs/reports/modeles-image-texte-essai2.md`). Lecteurs Sonnet maintenus.
- **Modèle image-texte local mesuré (2026-12-24)** : SigLIP multilingue sur CPU, `lesternowak image-text-eval`,
  groupe facultatif `vision`. Top-1 0,35 parmi 11 notices ; 4 % des paires justes acceptables sans relecture, seuil
  de 1 % non démontrable. **Écarté** (ADR 0001) ; code et dépendance retirés, conservés au commit 286acdd
  (`docs/reports/modele-image-texte-mesure.md`). Export et statuts inchangés.
- **Export (2026-12-22, 21 h)** : **3 717 paires, 45 volumes**. Liste fermée outillée (`closed-list-pack`,
  `closed-list-score`) et confiée à deux lecteurs Sonnet (Sonnet = Opus sur Doucet p2 : 43/44, 0 autre notice) ;
  Rouart : 49 planches non lues rattachées, 8/8 pièges.
- **Export (2026-12-22, 20 h 30)** : **3 668 paires, 45 volumes** (vente Rouart 1912, tableaux et dessins : 48/50
  justes, 8/8 pièges ; premières notices qui décrivent l'œuvre). Biron 1914 et Aynard 1913 construits mais hors
  export (droits du texte non établis : Jules Mannheim, Leman).
- **Export (2026-12-22, 20 h)** : **3 618 paires, 43 volumes** (série Hurll complète : Murillo, Corrège,
  Michel-Ange, 31/31 justes, 6/6 pièges ; une paire écartée pour une note étrangère en fin de scan). Deux essais de
  règles pour les images non rattachées écartés faute de gain (`docs/reports/lecteurs-moins-chers.md`).
- **Export (2026-12-22, 19 h 30)** : **3 588 paires, 39 volumes** (Daumier t.27-29, Barye, Carpeaux, Rodin, Huet :
  78/80 justes, 16/16 pièges). Série Delteil couverte pour tous les tomes repérés d'artistes morts avant 1956.
  Essai de liaison par la légende OCR écarté (0 paire). 3 162 images `unresolved` restent le principal gisement.
- **Export (2026-12-22, 19 h)** : **3 086 paires, 32 volumes** (Daumier t.23-26 ajoutés : 76/80 justes, 1 fausse,
  16/16 pièges, deux lecteurs Sonnet comparant légende imprimée et légende citée). 2 232 paires `unresolved` restent
  hors export (abstention : numéro non lu, mise en page ambiguë).
- **Export (2026-12-22, 18 h)** : **2 590 paires, 28 volumes** (Raffaëlli ajouté après correction des pages à deux
  colonnes : texte de la colonne voisine retiré de 163 notices, dont 7 paires que les lecteurs avaient jugées justes,
  limite des lecteurs notée dans `docs/reports/delteil-serie2-verification-sonnet.md`).
- **Export (2026-12-22, fin de soirée)** : **2 469 paires, 27 volumes** (sept volumes Delteil de plus : Leheutre,
  Daubigny, Géricault, Leys, De Braekeleer, Ensor, Besnard ; 106/110 justes, 22/22 pièges, deux lecteurs Sonnet).
  Rejet des écritures (lettrages, pages de texte, registres) ajouté. Raffaëlli construit mais hors export (passages
  possiblement décalés sur pages à deux colonnes). 1 832 paires restent `machine_proposed`.
- **Export (2026-12-22, nuit)** : **1 912 paires, 20 volumes** (six tomes Delteil de plus : Lautrec, Goya, Pissarro,
  Daumier ×2, Frélaut). Voie numérotée corrigée à l'échelle (reprise de séquence, bandes de bord, 4 chiffres).
  Nouveau protocole : échantillon + pièges lus par deux lecteurs Sonnet (`docs/reports/lecteurs-moins-chers.md`) ;
  série Delteil 110/120 justes, 3 fausses (surtout des images qui ne sont pas des œuvres), 24/24 pièges.
  1 366 paires restent `machine_proposed` (non lues une à une), avec une erreur estimée par volume dans les rapports.
- **Export (2026-12-22, soir)** : **595 paires, 14 volumes** (Delteil ×3, Doucet ×2, Hill, Hurll ×8) ; 411 lues par
  deux lecteurs Opus (326 jugées justes, 85 par liste fermée), 166 non relues (surtout Meryon), 18 non tranchées.
  Voie chapitres corrigée après l'essai sur six volumes Hurll (6 paires fautives sur 43 avant correction ; 52/52 justes
  après, 8/8 pièges). Série Delteil (tomes supplémentaires) en cours.
- **Hurll, Rembrandt 1899 et Millet 1900, peinture et estampe en anglais, quatrième disposition (2026-12-22,
  non relu)** : voie `ia_djvu_chapters` (planche titrée hors texte + chapitre titré ; `plate_title` : égalité des
  deux titres après normalisation, sinon `unresolved`). `config/catalogues/hurll-{rembrandt-1899,millet-1900}.yaml`,
  `data/slices/hurll-*`. Rembrandt : 15 planches, 11 `machine_proposed`, 4 `unresolved` (3 légendes sans OCR, 1
  « PORTRAIT OI' SASKJA ») ; 158 passages dans les paires (28 `describes`, 22 `comments`, 14 `biography`, 6
  `reference`, 88 `unclassified`) ; frontispice absent de la numérisation. Millet : 16 images, 9
  `machine_proposed`, 7 `unresolved` (6 planches en travers à légende non lue, frontispice titré du nom du
  peintre) ; 121 passages (26, 31, 2, 10, 52). Export d'essai : 20 paires, droits `allow` (texte : Hurll
  1863-1924, Library of Congress nr95022025 ; images : art. 14, maisons Hanfstaengl et Braun). Limites : un
  paragraphe à cheval sur deux pages donne deux passages ; bruit de marge dans l'OCR ; récits (Bible) non
  classés ; aucune lecture par modèles (`verify-pack`), contrôle à l'œil d'un agent sur la planche-contact.
  Non-régression : 138/13, 83/1, 64/37, 46/49, 42/50, 75/26.
- **Export v0 mis à jour (2026-12-22, fin de journée)** : 6 volumes, Hill 1909 (sculptures, anglais) ajouté ; liste
  fermée Doucet p2 (44 accords, 6/6 pièges « aucune ») ; Hill 60/60 justes, Doucet p2 25/25, Degas 41/45 selon deux
  lecteurs Opus. Rapports `docs/reports/*-opus.md`. Commande d'export dans `data/exports/pairs-v0/export_report.json`.
- **Hill 1909, premier volume en anglais, sculpture (2026-12-22, non relu)** : voie `ia_djvu_plates`
  (`config/catalogues/hill-1909.yaml`, `data/slices/hill-1909/`) ; notice « PLATE N » en regard de la planche,
  lien par le numéro lu des deux côtés (`plate_number`), veto si titre contradictoire ou notice à plus de 2 vues.
  99 notices (numéro lu 98 ; 52 lu « 53 », 66 illisible, 67 absent), 97 pages de planche, 101 images, 75
  `machine_proposed`, 26 `unresolved` (surtout numéro de coin non reconnu par l'OCR, et le frontispice sans numéro).
  Export d'essai : 65 paires (10 à droit d'image `unknown` : photographes nommés ou noms isolés). Texte Hill
  (1867-1948, BnF cb122990255) `allow`. Limites : planches en travers non redressées ; légendes verticales parfois
  dans la découpe ; planches 1, 26, 27, 67 non retrouvées dans la numérisation ; introduction non reliée ; contrôle
  à l'œil d'un agent sur la planche-contact, pas une validation. Non-régression : 138/13, 83/1, 64/37, 46/49, 42/50.
- **Export v0 (2026-12-22)** : `export-pairs` sur 5 tranches → **418 paires** (Doucet p1 91 dont 45 par liste fermée,
  Doucet p2 42, Meryon 138, Degas 83, Corot 64) ; aucune `validated`. Texte Doucet p1 passé à `yes` après lecture des
  dates d'auteurs sur IdRef (décision de l'agent principal, révocable). Exemples tirés au hasard (6 par volume) :
  https://claude.ai/artifact/2vqcGMnuHQDh6aSRXPaysR . Suite : vérifier Doucet p2 et Degas par lecteurs Opus
  (`verify-pack`), redresser les planches en travers, tri des passages par volume, catalogues anglais (Hurll, Hill).
- **Liste fermée appliquée à l'export et Doucet 1912, 2e partie (2026-12-22, non relu)** :
  `export-pairs --closed-list` (statut `model_suggested_closed_list`, jamais `validated`). Partie 2
  (`collectionjacque02unse`, `config/catalogues/doucet-1912-p2.yaml`, `data/slices/doucet-p2/`) : 102
  notices (92-195 ; 99 et 186 absorbées par leurs voisines, marquées suspectes), 92 découpes, 42
  `machine_proposed`, 50 `unresolved` (42 sans texte OCR près de l'image). Contrôle à l'œil d'un agent
  sur la planche, pas une validation. Défauts : deux découpes de papier vide (vue 81), planches en
  travers non redressées, « 117 » lu « 147 » (deux images `unresolved`). Droits du texte `allow` (Vitry,
  Nicolle : notices IdRef). Export 5 tranches : 327 paires (138, 83, 64, 0, 42) ; la partie 1 reste
  exclue (texte `unknown` ; Nicolle désormais lu dans IdRef, décision à reprendre). La tranche
  `doucet-p1` a été reconstruite (46/49 inchangé).
- **Lot I6 (export), 2026-12-22** : `lesternowak export-pairs --slices … --verdicts reports/images/*.jsonl --out
  data/exports/pairs-v0` (hors Git, sans réseau). 285 paires (Meryon 138, Degas 83, Corot 64, Doucet 0) ; écartées :
  100 `unresolved`, 46 Doucet (texte `tdm` `unknown`). Aucune `validated`. Droits pris au plus restrictif entre
  tranche et fiche : la tranche `doucet-p1` porte encore `allow` sur le texte (construite avant la fiche actuelle),
  à reconstruire. Fiche : `data/exports/pairs-v0/DATA_CARD.md`. Reste d'I6 : page d'exemples, relecture du diff.
- **2026-12-22, bilan images** (jugements de modèles, jamais `validated`) : Meryon 39/40 paires justes (8/8 pièges) ;
  Degas, volume de mise au point ; **Corot, volume jamais vu, règles gelées `images-gel-1`** : 51/52 paires tranchées
  justes, 14 non tranchées, 10/10 pièges ; **Doucet 1912 (dessins et pastels) : 46/46 justes, notices descriptives**,
  49 images sans légende lue. Rapports dans `docs/reports/` (`*-verification-opus.md`, `corot-test-gele.md`).
  `continuation` refusée après un numéro manquant (Corot 64/37). Vérification outillée : `verify-pack`, `verify-score`,
  consignes `docs/verification-lecteurs.md` ; pièges pris hors du paquet. Droits du texte Doucet : `unknown`.
- **Doucet 1912, 1re partie (`collectionjacque01douc`, volume de mise au point)** : voie `ia_djvu_lots`
  (`config/catalogues/doucet-1912-p1.yaml`, `data/slices/doucet-p1/`) ; notices de lot, reproductions sur planches
  liées par le numéro imprimé sous l'image (`plate_caption_number`). 96 notices (numéro lu 34, déduit de la séquence
  59, inconnu 3 : 36 ter, 37, 38) ; 95 images, 48 légendes lues, 46 paires `machine_proposed` (dont 35 avec numéro
  de notice déduit), 49 `unresolved` : 43 sans aucun texte OCR sous l'image, 4 légendes illisibles, 37 et 38 sans
  notice. Toute paire proposée est à une vue de sa notice. Tri des passages des paires : 53 descriptions, 42
  commentaires, 200 références (fiche technique, cadre, bibliographie), 18 provenance, 30 non classés. Contrôle à
  l'œil d'un agent sur la planche-contact, pas une validation. Limites : planches en travers (images à 90°, légende
  non lue) ; prix manuscrits de l'exemplaire dans certains passages OCR. Prochain pas possible : lire les légendes
  manquantes par un OCR local sur la découpe (dépendance à décider). Partie 2 non traitée.
- **But rappelé par le porteur (2026-12-22), à appliquer avant tout le reste** : produire des **paires image de l'œuvre +
  texte qui parle d'elle**, pour entraîner des modèles. Un lien sans image n'a pas d'intérêt. Un volume entre donc
  dans le corpus s'il contient les reproductions, ou si l'image libre de l'œuvre peut être retrouvée. Lille 1902,
  Villot et Berthomieu n'ont pas de reproductions des œuvres : **en pause**, lot de vérification Lille abandonné
  (le porteur ne souhaite pas juger lui-même ; aucun lien ne devient `validated` pour autant).
- **Lot I1 fait, relu** : `uv run lesternowak pairs` (après `ia-build`) écrit `pairs.jsonl`, les découpes
  et une planche-contact dans `data/slices/delteil-meryon/`. Delteil, vues 37-193 : 100 notices, 151 images, 99 notices avec
  image (sans : 74-A), 138 paires `machine_proposed`, 13 `unresolved` (numéros 38 et 73 non lus, doublon 63, trou après 61,
  une image de titre de section). Contrôle à l'œil par un agent sur la planche, pas une validation. Les passages ne sont
  pas encore triés (lot I2). La planche double du n° 73 donne deux demi-images.
- **Second volume Delteil (t. 9, Degas, 1919 ; volume de mise au point)** : `config/catalogues/delteil-1919-degas.yaml`,
  `data/slices/delteil-degas/`. 64 notices, 84 images, 83 paires `machine_proposed`, 1 `unresolved` (n° 44) ; tri :
  144 états, 45 provenance ou vente, 28 commentaires, 13 renvois, 16 non classés. Sans référentiel. Meryon inchangé.
  Limites : texte commun aux n° 44 et 45 (côte à côte) lié au 45 seul ; le fac-similé en héliogravure du n° 17 est
  apparié comme une image de l'œuvre ; contrôle à l'œil d'un agent sur la planche, pas une validation. Corot reste
  réservé comme volume jamais vu.
- **Images disponibles aujourd'hui** (œuvres distinctes) : Met 1926 33 (images CC0 du musée), Rococo 21 (mobilier),
  Mummy Portraits 3. **Delteil/Meryon : le livre reproduit les estampes à côté du texte** ; essai de découpe
  automatique (hors dépôt, non intégré) : image trouvée pour presque toutes les 100 notices, contrôle à l'œil sur
  planches-contact, défauts connus : 44 (cadre trop grand), notices à deux images, 74-A sans image, n° 38 dont
  l'image tombe dans la notice 37. Page d'exemples privée (22 paires) :
  https://claude.ai/artifact/3nYsx9chvA25yAZmzdM39o
- **Prochain pas proposé** : intégrer la découpe d'image et la paire image-texte au système (Delteil d'abord), trier
  les passages (écarter états, ventes, dimensions), puis chercher d'autres catalogues illustrés libres de droits.
- **Segmentation peinture corrigée et remesurée** (jugements de modèle, pas un gold ; mêmes volumes que les
  réglages) : `docs/reports/peinture-evaluation-modele.md`. Nouveau tirage de 30 liens par volume, passages
  justes : Villot 1875 30, Berthomieu 30, Met 1926 30, **Villot 1849 25** (OCR trop dégradé : artiste laissé
  vide, volume à écarter). Met : 166 fiches rattachées. Drapeau `no_analysis` pour les titres et crédits seuls.
- **File de vérification** : régénérée avec Lille, sans Villot 1849
  (`data/review/queue-all.jsonl`, 6 745 éléments dont 1 012 à l'aveugle).
- **Volume jamais vu (Lille 1902)**, mesuré en deux fois sur des pages non lues, règles gelées à chaque fois. Seconde mesure
  (193 notices) : passages justes 60/60, aucune notice manquée trouvée, aucun numéro faux non signalé, artistes justes
  185/193 (2 vides, 6 « Inconnu » donnés au peintre précédent). Ce défaut et quatre pages sautées sont corrigés ensuite,
  sans nouvelle mesure. État final : 421 passages utilisables, 329 œuvres.
- **Lot de vérification Lille (abandonné, aucune réponse)** : 40 liens (32 tirés au hasard parmi 416 passages
  utilisables, graine 20261229 ; 8 choisis parce que délicats, `draw: targeted`), page privée ouvrable sans
  installation : https://claude.ai/artifact/1Vkzw27b4nX8sTcKT5VgVC. Identifiants :
  `reports/peinture/lot-verification-lille.jsonl`. Le taux d'erreur se calcule sur les 32 tirés seulement. Le lien
  proposé est visible (pas d'aveugle) : le vérificateur peut être influencé. La fiche (artiste, titre, numéro) est
  jugée à part (`record_check`). Réponses : collection `decisions` de la page, à lire puis importer :
  `lesternowak review-import --queue data/review/lot-lille.jsonl --decisions FICHIER.json --events
  data/review/events.jsonl --annotator NOM` (file du lot : éléments de `gallica_items` dont l'identifiant est listé).
- **Conteneur renouvelé le 2026-12-14** : `data/` perdu ; seule la tranche Terracottas est
  régénérée. Reconstruit le jour même : Villot 1875, Villot 1849, Berthomieu, Rococo, Delteil, puis
  (voie CSV officielle, sans API) référentiel Met, **Met 1926** (1 511 notices, 1 753 liens, 135
  résolutions E2) et **Mummy Portraits** (106 liens, 3 objets Met résolus). File
  `data/review/queue-all.jsonl` : 6 122 éléments dont 918 à l'aveugle. Images Met : à chercher plus
  tard par `ref-images` (voir `docs/sources/referentiels.md`).

- **Lots C0–C7 du plan corpus faits**, en exécution autonome. Chiffres : `reports/corpus/2026-11-17.md`.
- Avant ces corrections, la file contenait 5 351 puis 6 122 éléments ; elle est périmée.
- **Aucun lien `validated`** : tout attend le porteur. Précision et temps de vérification non mesurés.

Lancer le pilote :

```bash
uv run lesternowak review-serve --queue data/review/queue-all.jsonl --events data/review/events.jsonl --annotator NOM
```

(127.0.0.1:8765.) Les sorties sous `data/` ne sont pas dans Git ; elles se régénèrent avec les commandes
`build`, `ia-build`, `slice` et `review-queue` (voir `docs/PLAN_CORPUS.md` et `--help`).

## Sélection et volumes tenus à l'écart

- Sélection : `docs/sources/inventory/selection.yaml`. Droits : `docs/sources/rights/`.
- **Tenus à l'écart, gelés** (`gold/heldout-volumes.yaml`, sha256 9370…ca7, ne jamais ouvrir avant le
  gel des règles) : Durrieu–Benoît 1903, Met 1922 (même famille que Met 1926 : test « même famille »
  seulement), vente Luminais 1898, *Conserving Canvas*.
- Les mentions de *Roman Mosaics* et *Mummy Portraits* comme tenus à l'écart dans `docs/PLAN.md`
  (J4/J5) sont **remplacées** par ce gel (`docs/PLAN_CORPUS.md` §6) : *Mummy Portraits* est un volume
  de développement.
- Exclus : Ribes-Christofle 1928 (droits du texte inconnus), Cariatide et Heidelberg (contrôle
  anti-robot, non contourné), textes sous droits, corpus en allemand.

## Décisions prises par l'orchestrateur pendant l'exécution autonome (à relire par le porteur)

1. CC BY-NC accepté (usage de recherche non commercial) : *Rococo*, *Conserving Canvas* ; drapeau NC
   dans les exports.
2. Œuvres anonymes ou collectives : domaine public si publiées au plus tard en 1955 (CPI L123-3).
3. Identification en deux niveaux (ADR 0003) : passage ↔ œuvre de la notice (E1), puis œuvre locale ↔
   référentiel (E0 ou E2 composite, crédit et année = un seul signal).
4. Notice à numérotation trouée → liens `unresolved` plutôt que proposés.
5. Vague 3 Cariatide/Heidelberg remplacée par des catalogues de vente Gallica.

## Limites connues

- OCR dégradé : Berthomieu (38 % de numéros manquants), Villot 1849 (33 %, 617 spans de faible qualité).
- Louvre : aucune source ouverte des anciens numéros → aucune résolution externe pour les catalogues
  français.
- Met 1926 : 135 résolutions sur 1 511 notices ; le référentiel ne couvre que les peintures européennes
  (les peintures américaines manquent).
- Périodiques : un seul article de la *Gazette* dont l'auteur est vérifié dans le domaine public
  (Wikidata a limité les requêtes) ; seconde passe à faire lentement.
- Incident : après un 403 du Met, un agent a tenté une requête avec un autre User-Agent ; elle a été
  bloquée et abandonnée. La règle de non-contournement est rappelée dans tous les briefs.

## Met : images (2026-12-14, 22 h 21 UTC)

Relance unique autorisée par le porteur : `ref-images met`, 1 req/s. 34 URL d'images obtenues, puis
**403 à la 35e requête** (met:436118) ; arrêt, aucun nouvel essai, User-Agent inchangé. Met 1926
reconstruit : 135 résolutions E2, dont **33 avec image CC0 affichable**. Les 102 autres restent sans
image. Ne pas relancer l'API ; voie proposée : écrire à openaccess@metmuseum.org (le porteur décide).

## Historique

- Gravure, premier volume (2026-12-14, repris après relecture indépendante) : Delteil, *Le peintre-graveur
  illustré*, t. 2 (Meryon, 1907), IA `lepeintregraveur02delt`, config
  `config/catalogues/delteil-1907-meryon.yaml` (voie `ia_djvu_numbered`, `ia_numbered.py`). 100 notices
  (n° 1-102 ; manquants 38, 62, 73 ; notices doubles 88-89 et 97-98 ; suffixes 17-A, 74-A). Numéro lu
  deux fois de suite (« 63 » aux vues 147 et 148 : la 62 lue « 63 ») : les **deux** notices sont
  `numbering_suspect`, sans `catalogue_number` affirmé, liens `unresolved`. Les notices doubles ou
  suffixées ne sont jamais résolues automatiquement. Fragments OCR illisibles (jetons implausibles ou
  symboles parasites) : gardés avec `quality_flag`, non liés. 801 liens (746 proposés, 55 unresolved ;
  avant : 816 / 762 / 54). Référentiel `data/ref/aic-meryon.jsonl` (`ref-build aic`, 275 estampes AIC de
  Meryon, 274 domaine public). Résolution E0 (Delteil, Meryon, numéro) : 26 objets uniques, 59 ambiguës
  (tous gardés, aucun choisi, aucune image), 15 sans objet. L'API AIC a répondu **403** : référentiel
  construit depuis le dump officiel (`docs/sources/rights/delteil-meryon-aic.md`). File
  `data/review/queue-delteil-meryon.jsonl` : 771 éléments dont 116 à l'aveugle ; un élément aveugle
  n'expose ni proposition, ni identifiant/candidats/fiche/image AIC, ni détail des droits d'image.
  Limites : OCR (159 passages à faible part de lettres + 32 à jetons implausibles non liés), numéro mal
  lu mais monotone et sans doublon non détectable, état AIC non rapproché, date de décès de Delteil non
  recoupée.

- J2 (L2.1–L2.3, 2026-12-14) : lexique `config/aliases/terracottas.yaml`, `mentions.py`, commande
  `link-mentions --mode b1|b2`. Règles seules ; spaCy non ajouté (matcher regex sur formes explicites,
  équivalent du PhraseMatcher, sans dépendance lourde). Sur les 37+2 paragraphes de discussion de groupe
  de Terracottas (113 couples candidats, ids identiques à B0) : B0 113 proposés ; B1 13 about,
  100 unresolved ; B2 17 about + 33 group, 63 unresolved. Après relecture indépendante : un alias
  faible seul (« Orpheus », souvent le personnage et non la statue) ne donne plus de lien ; la
  continuité E3 ne part que d'un `about` par mention forte et ne se chaîne pas. **Ablation B0/B1/B2
  non mesurée** : il faut le gold Terracottas (H1b), la relecture du lexique (H2a : « the poet »,
  « seated figure » sont des alias génériques à risque) et H2b. Listes « cats. 2, 3 » non reconnues.
- J2, mesure provisoire (référence = deux lectures par modèle, **pas un gold**) :
  `docs/reports/J2-ablation-provisoire.md`. Sur les discussions de groupe seules : précision `about`
  B0 0,24 ; B1 0,92 (rappel 0,44) ; B2 0,82 (rappel 0,52). Les chiffres antérieurs (0,95 / 0,88)
  incluaient les sections Description, justes par construction. Contrôle humain restant : un
  échantillon des étiquettes.
- J1 (guide d'annotation, feuille, import, banc d'évaluation, accord) : fait ; B0 non mesuré.
- Étape 2 : tranche verticale Terracottas.
