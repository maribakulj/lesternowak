# Peinture — évaluation par un modèle sur échantillon (2026-12-22)

**Statut : jugements de modèle (`model_suggested`), pas un gold.** Un seul lecteur (l'assistant), sur le
texte OCR et l'ordre des pages, **sans regarder les scans**. Étiquettes par lien (identifiants seuls) :
`reports/peinture/model-labels-sample.jsonl`.

Échantillon : 30 liens `machine_proposed` tirés au hasard par volume (graine 20261222), 120 au total.
- **Passage juste** : le passage porte sur l'œuvre de la notice, et sur elle seule.
- **Artiste juste** : l'intitulé d'artiste attaché à l'œuvre est le bon.
- **Analytique** : passage juste qui décrit ou commente (pas un titre, une cote ou un crédit seul).

| Volume | Passage juste | Faux / mêlé | Artiste juste | Analytique | Les trois à la fois |
|---|---|---|---|---|---|
| Villot 1875 | 20/30 [0,49–0,81] | 5 / 5 | 20/30 [0,49–0,81] | 19/30 | 15/30 |
| Villot 1849 | 26/30 [0,70–0,95] | 4 / 0 | **1/30** [0,01–0,17] | 10/30 | 0/30 |
| Berthomieu 1923 | 28/30 [0,79–0,98] | 2 / 0 | 25/30 [0,66–0,93] | 8/30 | 7/30 |
| Met 1926 | 25/30 [0,66–0,93] | 2 / 3 | 22/30 [0,56–0,86] | 19/30 | 16/30 |

Intervalles de Wilson à 95 %.

## Met 1926 : les 135 rattachements à une fiche du Met (contrôle exhaustif)

Titre, artiste, dimensions et crédit comparés : **134/135 désignent un objet décrit par la notice**.
- 1 faux : « The Whale Ship » (Turner) est relié à « Venice, from the Porch of Madonna della Salute ».
  Deux notices ont été fusionnées : dimensions quasi identiques, crédit pris sur la seconde.
- 2 justes mais dont le texte contient aussi une seconde œuvre : Courbet « Pond in the Valley » +
  « Brook of the Black Well » ; Maes « Admiral Binkes » + « The Betrothed ».
- 1 juste avec deux légendes d'illustrations étrangères (« Young Woman Peeling Apples »).

## Causes identifiées

1. **Artiste, Villot 1875** : le titre courant en haut de page (« BONZI. », « CREDI. ») est pris pour
   l'intitulé d'artiste ; la notice suivante hérite du mauvais nom.
2. **Artiste, Villot 1849** : 8 intitulés seulement pour 216 notices ; « CORRÉGE (d'après le) » en couvre
   97, et « EXPLICATION DES ABRÉVIATIONS » 23. Champ inutilisable.
3. **Artiste, Berthomieu** : intitulés abîmés par l'OCR non reconnus (Caunes, Roger, Veyrassat) ; 39 notices
   sous « WATELET », dont la section des inconnus.
4. **Biographies d'artistes absorbées**, Villot 1875 : environ 38 passages sur 258 contiennent la
   biographie de l'artiste suivant. Les numéros « bis » (60 bis, 90 bis) ne sont pas reconnus.
5. **Notices fusionnées, Met 1926** : au moins 58 sur 1 511 (plusieurs dimensions ou crédits).
   83 titres sont suspects (dimension, date ou cote à la place du titre).
6. **Titres, cotes et crédits seuls** proposés comme passages : ils sont bien rattachés mais n'analysent rien.

## Conséquence

Ces volumes ne sont pas prêts pour un dataset ni pour une vérification humaine en l'état : corriger d'abord
les causes 1 à 5 et marquer 6. Mesurer ensuite sur un **nouveau** tirage, pas sur ces 120 liens.
Les jugements sont à confirmer par le porteur sur un échantillon.

---

# Après correction — nouveau tirage (2026-12-22)

**Toujours des jugements de modèle, pas un gold** : même lecteur que ci-dessus, qui connaissait les
corrections ; texte OCR seulement, sans les scans. 30 liens `machine_proposed` par volume (graine 20261223),
sans recouvrement avec les 120 premiers, tirés après gel du code (`0e42cb3`). Étiquettes :
`reports/peinture/model-labels-sample-2.jsonl`. **Mêmes volumes que ceux qui ont servi à régler les règles** :
ces chiffres disent que les défauts connus sont corrigés, pas que les règles se généralisent.

| Volume | Passage juste : avant → après | Artiste après : juste / abstention ou signalé / faux | Analytique après |
|---|---|---|---|
| Villot 1875 | 20/30 → 30/30 [0,89–1,00] | 29 / 1 / 0 (avant : 20 justes) | 29/30 |
| Villot 1849 | 26/30 → 25/30 [0,66–0,93] | 0 / 30 / 0 (avant : 1 juste) | 9/30 |
| Berthomieu 1923 | 28/30 → 30/30 [0,89–1,00] | 29 / 1 / 0 (avant : 25 justes) | 12/30 |
| Met 1926 | 25/30 → 30/30 [0,89–1,00] | 29 / 1 / 0 (avant : 22 justes) | 30/30 |

0 erreur sur 30 n'exclut pas un taux d'erreur réel allant jusqu'à environ 11 %.

- **Villot 1849 n'est pas amélioré** : l'OCR détruit les intitulés, donc 5 passages sur 30 sont encore
  des intitulés ou biographies d'un autre artiste. L'artiste y est désormais laissé vide.
- **Drapeau `no_analysis`** (passages justes des quatre volumes, 115) : 28 marqués avec raison, 1 à tort,
  7 oubliés. Il a été réglé sur les 120 premiers liens, pas sur ceux-ci.
- **Fiches Met** : 135 → 166 rattachements, tous relus (titre, artiste, dimensions, crédit) : aucune
  contradiction trouvée. Six ont un titre nettement différent (p. ex. « Constantinople » / « A Mosque »),
  plausible mais non vérifié sur image. « The Whale Ship » est corrigé.

## Passages utilisables par volume (compte automatique)

Lien proposé, artiste établi sans réserve, passage non marqué `no_analysis` :

| Volume | Passages | Œuvres | Liens `unresolved` |
|---|---|---|---|
| Villot 1875 (120 premières pages) | 225 | 174 | 8 |
| Berthomieu 1923 | 327 | 153 | 221 |
| Met 1926 | 1 581 | 1 481 | 58 |
| Villot 1849 | 0 | 0 | 495 |

## Restes connus

Berthomieu : numéros mal lus (« 1"92 »), dont les notices manquent ; noms gardés abîmés tels que lus
(« r.tONSERET »). Met : 41 notices sans titre lu, 5 fusions signalées, toutes `unresolved`. Villot 1875 :
17 notices sans artiste (l'intitulé d'Albani précède la première page traitée) et n° 31 absent.
L'écran de vérification n'affiche pas encore les drapeaux (`no_analysis`, `attribution_qualified`).
La prochaine mesure utile est sur un volume jamais utilisé pour les réglages.

# Volume jamais vu : Lille 1902 (peintres modernes)

Même lecteur (modèle), même méthode, texte OCR sans les scans. Étiquettes :
`reports/peinture/model-labels-sample-3-lille.jsonl`.

**Les règles ne se sont pas transposées sans changement.** Avant toute mesure, il a fallu :
1. un ajout de code : numéros dans le désordre (`segmentation.numbering: unordered`, départ confirmé par la
   ligne de dimensions). Sans lui, 10 départs retenus sur 451 candidats ;
2. une fiche de config : séparateur du numéro, folios, motifs de dimensions et de carrière, une forme
   d'intitulé sans parenthèse, quelques majuscules accentuées ;
3. la tolérance d'un manifeste IIIF absent (404), sans effet sur l'extraction.

Ces choix ont été faits sur les pages 0–38 du texte brut (vues ≤ 50), puis gelés (tag local
`lille-1902-gel-avant-mesure`, `2312de9`). La mesure porte sur les vues 51–98, jamais affichées avant le tirage.
70 pages utiles traitées sur 142 : la fin du volume reste **non lue**, pour mesurer une correction.

| Tirage (30 liens chacun) | Passage juste | Artiste : juste / abstention / faux | Numéro faux | Analytique |
|---|---|---|---|---|
| A : tous les liens proposés (graine 20261224) | 30/30 [0,89–1,00] | 29 / 1 / 0 | 2 | 7/30 |
| B : passages non marqués `no_analysis` (graine 20261225) | 30/30 [0,89–1,00] | 30 / 0 / 0 | 1 | 27/30 |

- **Drapeau `no_analysis`** (tirage A) : 21 marqués avec raison, 1 à tort, 2 oubliés.
- **Notices manquées** : 5 sur 142 (nos 192, 278, 442, 1155, 1182), à cause d'un caractère parasite avant ou après
  le numéro, ou d'un triptyque sans ligne de dimensions ordinaire. Compte fondé sur les lignes de dimensions :
  une notice sans dimensions et au numéro illisible échappe à ce contrôle. Trois manquent sans polluer
  leurs voisines ; les deux autres (278 et 1155) sont absorbées par le n° 277, dont les liens sont `unresolved`.
- **Numéros faux** : au moins 4 notices sur 137 (repérées par la suite des numéros, non contrôlées une à une). « l338 » lu 1338 au lieu de 338 ; 06, 07 et 08 (Flandrin), dont le premier
  chiffre manque, probablement 306 à 308. Le passage et le titre sont justes, mais une concordance par numéro
  échouerait. Rien ne le signale aujourd'hui.
- **Artistes, contrôle exhaustif** (137 notices des vues 51–98 comparées aux intitulés imprimés, après une relecture
  de code indépendante) : 133 justes, 3 vides (Flandrin, intitulé lu « PLANDRIN CJEAN-HIPPOLYTE) »),
  **1 faux non signalé** : n° 230, « Les vieux primeurs », donné à Pierre-Xavier De Cock au lieu de Jean-Henri
  De Cœne, car le motif d'intitulé n'admet pas « Œ ». L'échantillon de 60 ne l'avait pas montré. Parmi les
  justes, un nom est abîmé (n° 310, « RTIN » pour Fortin) et le n° 445 ne garde que Dupré, sans Lami.
- **Attribution perdue** (vue 40, hors mesure) : n° 76, « Attribué à ce maître », sort comme un Boilly sans réserve.
- **Risque reproduit sur un exemple fabriqué** : une notice sans dimensions, dont le numéro n'est proche d'aucun
  autre, est absorbée par la précédente sans signalement. Non observé dans la sortie de Lille.
- **Contenu** : descriptions courtes (médiane 20 mots), surtout iconographiques. Utilisables sur les 70 pages :
  200 passages pour 155 œuvres (compte automatique).

Limites : un volume, un seul lecteur, qui a aussi écrit la fiche ; OCR de bonne qualité et notices très
régulières, donc un cas plutôt favorable.
