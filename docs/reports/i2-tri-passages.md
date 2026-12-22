# I2 : tri des passages (Delteil/Meryon)

Le tri est fait par règles, sans modèle. Les libellés de référence de la mesure sont un **jugement de modèle**
(un seul lecteur, l'agent qui a écrit les règles) : ce n'est pas un gold, et rien ici n'est `validated`.

## Règles

Motifs dans `config/catalogues/delteil-1907-meryon.yaml` (`passage_triage`), moteur dans
`src/lesternowak/passage_triage.py`. Ordre d'essai, la première qui s'applique l'emporte : ventes, bruit, voix de
Meryon (première personne, lettres, « Mes observations »), états (section ou marqueur ou formule), copies et
reproductions, renvois et dimensions, origine et histoire de la planche, sort du cuivre et tirages, collections,
jugement esthétique, scène visible. Sinon `unclassified`. Chaque paire porte `passages[{span_id, category, rule}]`,
dans l'ordre de `span_ids`, qui est inchangé.

Conventions : un passage mêlé reçoit une seule catégorie (un état suivi de collectionneurs : `states`). « Copie
inversée d'une eau-forte de… » (la planche de Meryon copie un maître) est classé `comments` (origine de la planche),
pas `reference` (réservé ici aux copies faites d'après Meryon). Les dimensions vont en `reference`.

## Effectifs (800 passages distincts liés à une image, 151 paires)

| Catégorie | Passages |
|---|---|
| states | 286 |
| unclassified | 162 |
| provenance_sale | 148 |
| comments | 143 |
| reference | 52 |
| describes | 6 |
| noise | 3 |

## Mesure

60 passages tirés au hasard (`random.Random(20261222).sample` sur les identifiants triés). Les règles ont été écrites
en lisant des passages hors de ces 60 ; les 60 ont ensuite été lus et classés avant toute exécution des règles.
Après la mesure, une seule retouche : la règle des ventes passe avant celle du bruit (sans effet sur ces 60).

| référence \ règles | descr. | comm. | states | prov. | ref. | noise | uncl. | total |
|---|---|---|---|---|---|---|---|---|
| describes | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| comments | 0 | 15 | 0 | 1 | 0 | 0 | 3 | 19 |
| states | 0 | 0 | 24 | 3 | 0 | 0 | 2 | 29 |
| provenance_sale | 0 | 0 | 1 | 6 | 0 | 1 | 1 | 9 |
| reference | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 2 |

- Précision de `describes` + `comments` : **16/16** (borne basse de Wilson à 95 % : environ 0,81).
- Rappel sur ces deux catégories : 16/20. Accord toutes catégories : 46/60.

## Limites

- Petit effectif, un seul lecteur, qui connaissait les règles au moment de classer : mesure probablement optimiste.
- `describes` n'est presque pas mesuré (1 cas dans l'échantillon) et son rappel sur le volume est sans doute faible :
  des descriptions sont rangées en `comments` (Meryon parlant de sa planche), en `states` ou restent `unclassified`.
  Pour garder ce qui parle de l'œuvre, prendre `describes` + `comments`, et `states` à part.
- Les passages sont des blocs d'OCR : beaucoup mêlent état, description et collections, ou commencent au milieu
  d'une phrase. Une catégorie par bloc ne sépare pas ces contenus.
- Un relevé de ventes chiffré sans intitulé « VENTES » peut tomber en `noise`.
- Les motifs sont en français et ont été écrits sur ce seul volume ; leur transfert à un autre n'est pas mesuré.
