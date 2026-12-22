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
