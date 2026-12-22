# Plan recentré : paires image de l'œuvre + texte qui en parle

Décidé avec le porteur le 2026-12-22. Ce plan passe avant `PLAN_CORPUS.md` pour l'ordre des travaux ; les règles
de `CLAUDE.md` restent inchangées (aucun texte inventé, droits par usage, abstention, données hors dépôt).

## Produit

Une **paire** = l'image d'une œuvre + un ou plusieurs passages exacts qui parlent de cette œuvre, avec la page
source, la zone de l'image, la preuve du lien, les droits par usage et le statut. Un passage sans image n'est pas exporté.

Un volume entre dans le corpus seulement si :
1. il reproduit les œuvres qu'il commente, **ou** l'image libre de l'œuvre se retrouve par un identifiant sûr ;
2. ses textes disent quelque chose de l'œuvre (pas seulement titre, dimensions, prix) ;
3. les droits du texte et de l'image sont établis pour la recherche, chacun de son côté.

## Vérification sans humain

Des sous-agents Opus regardent l'image et lisent le texte. Leur avis est enregistré `model_suggested`, jamais
`validated` (réservé à une personne). Deux lecteurs indépendants ; ils ne voient pas l'avis de l'autre ni la règle qui a
produit la paire. Des paires volontairement fausses sont mêlées au lot : un lecteur qui ne les repère pas est écarté.
Désaccord : `unresolved`. Le taux annoncé est toujours dit « jugé par un modèle ».

## Lots

| Lot | Contenu | Critère de sortie |
|---|---|---|
| I1 | Découpe des reproductions dans les pages, rattachement à la notice, enregistrement `ImagePair`, export | Delteil/Meryon complet ; cas à deux images, sans image et à cheval sur deux pages traités ou `unresolved` |
| I2 | Tri des passages : garder ce qui parle de l'œuvre ; écarter tirages, ventes, dimensions, renvois | Tri mesuré sur un échantillon lu par deux agents |
| I3 | Recherche de catalogues illustrés libres de droits, vérifiés sur pages réelles | Au moins 5 volumes retenus, preuves de droits et pages vues |
| I4 | Vérification par sous-agents Opus, avec paires pièges | Taux de paires justes par volume, avec effectif |
| I5 | Volumes neufs, règles gelées avant la mesure | Mesure sur pages non lues ; défauts corrigés puis remesurés sur d'autres pages |
| I6 | Export du jeu, fiche descriptive, page d'exemples | Chaque paire s'ouvre à sa source ; droits et statuts présents |

Arrêt de la boucle : I6 atteint, ou plus de progrès mesurable sur deux tours, ou décision qui revient au porteur.
