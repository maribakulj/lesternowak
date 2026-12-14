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
