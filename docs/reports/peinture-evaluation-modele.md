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
