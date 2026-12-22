# J2 — ablation B0/B1/B2 sur Terracottas (référence MODÈLE, provisoire)

**Statut : provisoire, non probant.** La référence est une pré-annotation par un modèle (assistant
d'annotation, ADR 0001), enregistrée comme `model_suggested` hors Git
(`data/annotation/terracottas-model-suggested.jsonl`). Elle n'est pas un gold : ces chiffres mesurent
l'accord avec un modèle, pas la vérité. Ils seront remplacés par la mesure sur la vérification humaine.

Corpus : Ancient Terracottas cats. 1–4 (Getty, CC BY), 48 paragraphes, 122 couples (paragraphe ×
œuvre candidate) ; 3 couples `unsure` exclus. Référence modèle : about 36, group 25, context 24,
mentions 4, not_about 30. Citations de justification vérifiées automatiquement (122/122 sous-chaînes
exactes).

| Règle | Strict (about) : précision [Wilson 95 %] | rappel | Tolérant (about ∪ group) : précision | rappel | Couverture |
|---|---|---|---|---|---|
| B0 (structure seule) | 0,30 [0,23–0,39] | 1,00 | 0,51 [0,42–0,60] | 1,00 | 1,00 |
| B1 (mentions explicites) | 0,95 [0,78–0,99] | 0,58 | 0,95 [0,78–0,99] | 0,34 | 0,18 |
| B2 (B1 + groupe + continuité) | 0,53 [0,40–0,65] | 0,83 | 0,77 [0,65–0,86] | 0,72 | 0,48 |
| B2, liens `about` seuls | 0,88 [0,71–0,96] | 0,64 | — | — | — |

Lecture :
- B0 rattache chaque paragraphe de discussion aux trois statues : 70 % de faux positifs en strict.
- B1 est très précis mais s'abstient beaucoup. B2 restreint aux liens `about` garde une précision
  élevée avec un meilleur rappel ; ses liens `group` doivent être évalués avec la vue tolérante.
- Désaccords B2 / référence modèle (40) : group→abstention 11, context→group 8, about→group 7,
  about→abstention 6, context→about 3, mentions→group 2, unsure 3. Pistes : alias manquants
  (« Getty group », « the other siren », « Orpheus figure »…) et alias trop génériques
  (« the sirens », « the poet », « the group »), à trancher à la relecture du lexique (H2a).

Vérification humaine réduite : `data/review/queue-terracottas-reduced.jsonl`, 70 éléments = les
40 désaccords + 30 accords tirés au hasard (graine 20261214) pour mesurer la fiabilité de la
pré-annotation elle-même.

## Seconde lecture par un modèle (2026-12-22) et correction des chiffres

À la demande du porteur, l'assistant a relu lui-même les 48 paragraphes et réétiqueté les 122 couples.
Étiquettes des deux lectures (identifiants seuls, statut `model_suggested`, **pas un gold**) :
`reports/j2/terracottas-model-labels.jsonl`.

Accord entre les deux lectures : relation 96 % (kappa 0,95) ; fonction 98 % (kappa 0,97) ; `about` ou
non : 100 %. Les 5 écarts portent sur deux paragraphes et ne touchent aucun `about`.
**Limites :** les deux lecteurs sont des modèles de la même famille, leurs erreurs peuvent être communes.
La seconde lecture n'est pas pleinement indépendante : l'assistant a conçu les règles B1/B2 et avait lu
le résumé des cas difficiles de la première. Cet accord mesure la constance, pas la justesse.

**Correction.** Le tableau ci-dessus inclut les 9 couples des sections « Description », justes par
construction (règle E1, inchangée par le J2) : il surestime B1 et B2. Sur les seules discussions de
groupe (113 couples, mêmes résultats avec les deux lectures pour B1 et B2 `about`) :

| Règle | Précision `about` [Wilson 95 %] | Rappel |
|---|---|---|
| B0 | 0,24 [0,17–0,33] | 1,00 |
| B1 | 0,92 (12/13) [0,67–0,99] | 0,44 (12/27) |
| B2, liens `about` seuls | 0,82 (14/17) [0,59–0,94] | 0,52 (14/27) |

Erreurs de B2 `about` contre la seconde lecture :
- 3 faux positifs : 2 par continuité (sur 4 liens de continuité), 1 par « the poet » générique ;
- 13 manqués : 6 « the two sirens » / « the sirens » classés `group` alors que le guide les compte
  `about` pour cats. 2 et 3 ; 1 « the group » ; 6 abstentions, dont « the Getty Orpheus »,
  « the Orpheus figure », « the Getty figure » absents du lexique.

Corriger le lexique d'après ces erreurs puis remesurer ici serait une mesure sur données d'ajustement :
il faudra un autre catalogue à discussions de groupe pour confirmer.
