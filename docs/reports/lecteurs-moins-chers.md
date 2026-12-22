# Lecteurs moins chers : Sonnet et Haiku comparés aux lecteurs Opus

2026-12-22. Trois lots déjà lus par deux lecteurs Opus, redonnés avec la même consigne à un lecteur Sonnet et à un
lecteur Haiku. Référence = verdict commun des deux lecteurs Opus (`unsure` s'ils divergent). Ce n'est pas un gold :
on mesure l'accord avec Opus et la capacité à repérer les pièges.

| Lot | Lecteur | Pièges repérés | Accord sur les vraies paires | « oui » d'Opus retrouvés | oui là où Opus disait non |
|---|---|---|---|---|---|
| Doucet p2 + Degas (70 + 10) | Sonnet | 10/10 | 68/70 | 66/66 | 0 |
| | Haiku | 10/10 | 61/70 | 57/66 | 0 |
| Hurll, six volumes (52 + 8) | Sonnet | 8/8 | 52/52 | 52/52 | 0 |
| | Haiku | 8/8 | 52/52 | 52/52 | 0 |
| Corot, paysages proches (66 + 10) | Sonnet | 10/10 | 57/66 | 45/51 | 0 |
| | Haiku | **6/10** | 35/66 | 24/51 | 0 (mais 4 pièges non vus) |

- **Sonnet fait comme Opus** sur les trois lots : 28/28 pièges, aucun « oui » sur une paire qu'Opus rejetait ; il a
  repéré seul la vraie erreur de Corot (image du n° 99 sous le n° 98). Ses écarts sont des `yes` là où les deux
  Opus étaient partagés ou prudents (Degas : planches de composition très proche), et quelques `unsure` de plus
  sur les paysages.
- **Haiku suffit sur les volumes faciles** (planche et texte sans ambiguïté : Hurll), s'abstient davantage sur
  Doucet/Degas, et **échoue sur Corot** (4 pièges manqués : lecteur écarté par la règle).
- Tokens consommés par lecteur et par lot : du même ordre pour les trois modèles (≈ 140 000 à 250 000, surtout
  les images) ; l'économie vient du prix par token, pas du volume.

## Protocole retenu

1. Nouveau volume d'une disposition déjà mesurée : échantillon de 20 paires + 5 pièges, **deux lecteurs Sonnet**.
2. Nouvelle disposition, ou volume où les deux Sonnet divergent ou ratent un piège : lecteurs Opus.
3. Haiku : seulement en premier filtre sur des volumes faciles, jamais seul pour décider.
4. Les pièges restent obligatoires : c'est eux qui disent si un lecteur est fiable sur ce volume-là.

## Essai écarté : liaison par la légende lue sous l'image (2026-12-22)

Règle `caption_text_match` (OCR sous l'image comparé aux titres et légendes citées des notices voisines, rapidfuzz,
score ≥ 80, marge ≥ 15). Banc : 420 paires jugées justes, numéro supposé non lu → 7 décisions, 7 justes (couverture
1,7 %). Appliquée aux 21 tranches Delteil : **0 paire ajoutée** (1 604 images `unresolved` sans aucune ligne de légende
lue par l'OCR, 504 sans notice nettement en tête). Code non conservé (pas d'architecture sans gain). Les images
`unresolved` restantes demandent une autre source de preuve (ordre des planches, ou un modèle image-texte local).

## Essai écarté : règle plus fine pour les numéros manquants (2026-12-22)

En-tête lu au-dessus de l'image, numérotation trouée : proposer si rien ne s'intercale et si le numéro suivant est lu
sur la même page ou en tête de la suivante. Résultat : **+17 paires** sur 3 300 (non relues) ; 570 refus parce que le
numéro suivant n'est lu que deux pages plus loin ou au-delà, ce qui laisse réellement la place à une notice non lue.
Code non conservé. Les 498 paires jugées justes n'étaient pas touchées.

## Liste fermée : Sonnet comparé à Opus (2026-12-22)

Lot Doucet p2 déjà traité par deux lecteurs Opus (50 planches non lues + 6 pièges où la bonne notice est retirée),
redonné à un lecteur Sonnet avec la même consigne (accord positif, jamais par élimination).

- Pièges : **6/6** répondus `none`.
- Sur les 44 planches tranchées par les deux Opus : **43 même notice, 0 autre notice**, 1 abstention (`none`).
- Sur les 6 planches non tranchées par Opus : Sonnet s'abstient aussi (5 `none`, 1 `unsure`).

Conclusion : la liste fermée peut être confiée à deux lecteurs Sonnet, pièges obligatoires, Opus en recours.

## Essai écarté : liste fermée pour les volumes Delteil (2026-12-22)

Extension de `closed-list-pack` à la voie numérotée : 2 630 images `unresolved` auraient une liste de candidates
(≤ 8), mais **seules 54 ont une candidate dont le texte est exportable** : les notices voisines d'un trou de
numérotation ont elles-mêmes leurs passages en `unresolved` (ils peuvent contenir le texte d'une notice non lue,
ADR 0003). Le goulot des volumes Delteil est donc le lien notice ↔ texte, pas image ↔ notice. Aucun lecteur lancé,
code non conservé.
