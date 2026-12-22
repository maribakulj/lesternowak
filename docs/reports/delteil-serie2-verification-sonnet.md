# Série Delteil, huit volumes de plus : vérification par deux lecteurs Sonnet

Jugement de modèle (`model_suggested`), **pas une validation humaine**. 2026-12-22. Échantillon tiré au hasard
(110 paires sur 674 proposées) + 22 pièges, deux lecteurs Sonnet (le second en ordre inverse), avec la consigne de
signaler aussi un texte décrivant une autre pièce. Règles du jour (rejet des écritures inclus).

- Pièges : **22/22 repérés par chacun** ; accord 130/132.
- Paires : **106 justes, 2 fausses, 2 non tranchées** ; aucun texte d'une notice voisine signalé.
  - Fausses : une découpe de page de texte (Daubigny), une planche sous la mauvaise notice (Besnard).
  - Non tranchées : une esquisse préparatoire reproduite dans la notice (Besnard), un paysage (Raffaëlli).

| Volume | justes | fausses | non tranchées |
|---|---|---|---|
| Leheutre | 21 | 0 | 0 |
| Daubigny | 25 | 1 | 0 |
| Raffaëlli | 16 | 0 | 1 |
| Géricault | 8 | 0 | 0 |
| Leys / De Braekeleer / Ensor | 5 / 4 / 4 | 0 | 0 |
| Besnard | 23 | 1 | 1 |

**Raffaëlli reste hors export** malgré ce résultat : l'agent qui a construit le volume a constaté des états attribués
à la notice voisine sur les pages à deux colonnes (n° 161 avec les états du n° 160) ; 17 paires tirées ne suffisent
pas à exclure ce défaut. À corriger dans la voie numérotée avant de l'exporter.

Verdicts : `reports/images/delteil-serie2-verification-sonnet.jsonl`.

## Mise à jour : correction des pages à deux colonnes (commit 950b20e)

Cause trouvée : sur les pages où l'OCR lit colonne par colonne alors que les en-têtes sont côte à côte, une notice
prenait le texte de la colonne voisine. Touchées : Raffaëlli 17 notices, Daumier t.20 12, Daumier t.22 131, Degas 2,
Frélaut 1. Raffaëlli entre dans l'export après correction.

**Limite des lecteurs mise au jour** : 7 paires Daumier/Frélaut jugées justes par les lecteurs Sonnet portaient du
texte de la colonne voisine (états d'une autre pièce, légendes communes). Les lecteurs repèrent bien une image
fausse, mal un passage d'états qui concerne une autre pièce : les descriptions d'états se ressemblent toutes. Ce
contrôle-là relève des règles de mise en page, pas de la relecture.
