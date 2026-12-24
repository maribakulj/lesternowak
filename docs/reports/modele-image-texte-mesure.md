# Modèle image-texte local sur CPU : peut-il réduire les relectures ?

Mesure du 2026-12-24. Aucun changement de l'export ni des statuts : le modèle donne un score, jamais de texte, et ce
score n'est pas une preuve.

**Décision proposée : écarter** ce modèle comme pré-tri. Il classe bien mieux que le hasard, mais la part de paires
acceptable sans relecture est faible (4 % toutes familles) et le seuil de 1 % d'erreur n'est pas démontrable.

## Modèle et méthode

- `google/siglip-base-patch16-256-multilingual`, Apache-2.0 (fiche Hugging Face), révision
  `8952a4eafcde3cb7ab46b1dd629b33f8784ca9c6` ; poids dans `data/models/` (hors Git). torch 2.16.0 CPU,
  transformers 5.27.1, 4 cœurs.
- Score : similarité entre la découpe et le texte de la notice (titre + passages liés exacts), tronqué à **64 jetons**
  par le modèle : seul le début du premier passage est lu. Variante d'ablation : titre seul.
- Référence : verdicts `yes`/`no` des lecteurs Opus et Sonnet de `reports/images/` (782 `yes`, 7 `no` réels,
  150 pièges ; 4 verdicts sans paire ou notice retrouvée), et 138 choix communs en liste fermée. Ce sont des jugements de
  modèles, pas un gold humain.
- Candidates : la notice et ses 10 voisines dans l'ordre du volume. Une égalité compte contre la notice.
- Seules les tranches Doucet, Rouart, Hurll, Hill et Delteil sont lues ; aucun document tenu à l'écart.

## a. Classement (paires `yes` ; hasard top-1 = 0,09)

| Famille | Paires | Top-1 titre + passages | Top-3 titre + passages | Top-1 titre seul | Top-3 titre seul |
|---|---|---|---|---|---|
| Ventes (Doucet, Rouart) | 119 | 0,56 | 0,89 | 0,33 | 0,65 |
| Hurll | 102 | 0,56 | 0,85 | 0,67 | 0,87 |
| Hill | 60 | 0,35 | 0,75 | 0,38 | 0,68 |
| Delteil | 501 | 0,25 | 0,54 | 0,29 | 0,56 |
| Toutes | 782 | 0,35 | 0,65 | 0,35 | 0,62 |

Aucune variante ne gagne partout : les passages aident les ventes (descriptions de ce qu'on voit), le titre seul
convient mieux à Hurll.

## b. Tri par la marge

Marge = score de la notice proposée − meilleur score des voisines. On accepte sans relecture si la notice est première
avec une marge au moins égale au seuil. Erreur = part des acceptations où la première du modèle n'est pas la bonne
(autrement dit, une proposition fausse qu'il aurait laissée passer).

Courbe, titre + passages, toutes familles (782 paires) :

| Seuil | Acceptées | Fausses | Couverture (justes / 782) | Erreur |
|---|---|---|---|---|
| 0 | 782 | 510 | 35 % | 65 % |
| 0,0045 | 586 | 357 | 29 % | 61 % |
| 0,013 | 391 | 210 | 23 % | 54 % |
| 0,025 | 196 | 88 | 14 % | 45 % |
| 0,040 | 79 | 24 | 7 % | 30 % |
| 0,070 | 13 | 0 | 1,7 % | 0 % |

Couverture maximale à erreur ≤ 1 % (seuil choisi sur les mêmes données, donc optimiste). « Pièges » = notice tirée
au hasard, erreur plus facile à voir qu'une notice voisine.

| Famille | Titre + passages : couverture (acceptées) | `no` réels / pièges qui passent | Titre seul : couverture (acceptées) | `no` réels / pièges qui passent |
|---|---|---|---|---|
| Ventes | 9,2 % (11) | 0/0 ; 0/17 | 6,7 % (8) | 0/0 ; 0/17 |
| Hurll | 13,7 % (14) | **1/1** ; 0/20 | 9,8 % (10) | 0/1 ; 0/20 |
| Hill | 5,0 % (3) | 0/0 ; 0/10 | 1,7 % (1) | 0/0 ; 0/10 |
| Delteil | 0,8 % (4) | 0/6 ; 0/103 | 3,4 % (17) | 0/6 ; 0/103 |
| Toutes (un seul seuil) | 1,7 % (13) | 0/7 ; 0/150 | 4,2 % (33) | 0/7 ; 0/150 |

- Seuil choisi sur les autres volumes puis appliqué au volume laissé de côté (titre + passages) : ventes 15
  acceptées dont 1 fausse (6,7 %) ; Hurll 13, 0 fausse ; Delteil 3, 0 fausse ; toutes familles 13, 1 fausse (7,7 %).
  Titre seul, toutes familles : 32, 0 fausse (4,1 %). Hill (un seul volume) : non mesurable.
- Sans seuil (marge ≥ 0), 4 des 7 `no` réels passent dans les deux variantes, et 13 (titre + passages) ou 14 (titre
  seul) des 150 pièges.

## c. Liste fermée (ventes seulement)

138 items décidés par les lecteurs, dont 11 à une seule candidate (écartés) : 127 comparés, hasard 0,24.

| Variante | Même notice que les lecteurs | Avec marge ≥ 0,05 |
|---|---|---|
| Titre + passages | 73/127 (57 %) | 31/34 (91 %) |
| Titre seul | 54/127 (43 %) | 12/13 (92 %) |

Le modèle ne peut pas répondre « aucune ». Il ne remplace pas un lecteur (Sonnet retrouvait 43/44 choix d'Opus sans
en contredire un, `lecteurs-moins-chers.md`).

## d. Temps sur CPU (4 cœurs)

0,15 s par image une à une (30 images), 0,13 à 0,18 s en lots de 8 (1 049 images, deux passages, lecture comprise) ;
0,03 s par texte ; chargement du modèle environ 3 s. Le coût n'est pas le frein. Poids : environ 1,4 Go.

## Décision selon l'ADR 0001

Gardé seulement s'il gagne à l'ablation : ce n'est pas le cas.

- Le gain en relectures serait d'environ 4 % (33/782, meilleure variante, seuil ajusté sur les données mesurées).
- « ≤ 1 % » n'est pas établi : avec 0 erreur sur 33 acceptations, la borne haute à 95 % est d'environ 9 % (règle de
  trois), et d'environ 20 % pour les 14 de Hurll. Le prouver demanderait au moins 300 acceptations sans erreur.
- Le protocole actuel relit un échantillon par volume (20 paires + 5 pièges), pas chaque paire : accepter quelques
  paires sur score ne supprime aucun lot de lecture.

La dépendance reste facultative (`uv sync --group vision`) et le code ne sert qu'à la mesure. Le porteur peut aussi
demander de les retirer. Pistes non essayées, à juger avec la même commande : modèle plus grand, texte découpé en
plusieurs fenêtres de 64 jetons, comparaison image ↔ image quand une reproduction de référence existe.

## Limites

- Référence produite par des modèles ; 7 `no` réels seulement, trop peu pour mesurer les vraies erreurs.
- La référence porte sur des paires que les règles savaient rattacher ; les images `unresolved` (hors liste fermée) ne
  sont pas mesurées.
- Certaines découpes contiennent une légende imprimée, que le modèle peut lire : les chiffres peuvent en profiter.
- Deux variantes comparées et seuils réglés sur les mêmes données : les meilleurs chiffres sont optimistes.
- Les passages tronqués à 64 jetons sont du texte OCR brut.

## Reproduire

```bash
uv sync --group vision
uv run --group vision lesternowak image-text-eval --slices data/slices/* \
  --model-dir data/models --out data/image-text-eval   # report.json et scores.jsonl
```

## Décision (2026-12-24)

Écarté : le gain ne justifie pas la dépendance. Le code (`image_text.py`, groupe `vision`) est retiré de la branche ; il reste lisible et réutilisable au commit 286acdd.
