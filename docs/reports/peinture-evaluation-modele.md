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
