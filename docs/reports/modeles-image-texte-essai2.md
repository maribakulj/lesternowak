# Modèles image-texte, deuxième essai : jina-reranker-m0 et Qwen3-VL-4B sur CPU

Mesure du 2026-12-25, même banc d'essai que SigLIP (`modele-image-texte-mesure.md`). Aucun changement de l'export ni des
statuts : un score ou une réponse prise dans une liste fermée, jamais de texte réutilisé. La référence reste faite de
verdicts de lecteurs modèles (`model_suggested`), pas d'un gold humain.

**Décision proposée (ADR 0001) : ne rien intégrer.** jina-reranker-m0 bat nettement SigLIP, mais ne démontre pas le
seuil de 1 % d'erreur, ne remplace pas un lecteur et n'est pas mesuré sur un document tenu à l'écart. Qwen3-VL-4B,
comme lecteur, est à écarter : il manque la moitié des pièges de la liste fermée.

## Comparaison

| Mesure | SigLIP | jina-reranker-m0 | Qwen3-VL-4B | Lecteurs Sonnet |
|---|---|---|---|---|
| a. top-1 / top-3 parmi 11 (220 paires `yes`, mêmes pour les deux) | 0,43 / 0,71 | **0,63 / 0,83** | non mesuré | non mesuré |
| b. acceptables sans relecture, 0 erreur observée (un seuil) | 13/220 (6 %) | **46/220 (21 %)** | sans objet (pas de score) | sans objet |
| b. à ce seuil : `no` réels / pièges qui passent | 0/7 ; 0/102 | 1/7 ; 0/102 | — | — |
| b. jugement oui/non : pièges rejetés | — | — | 17/23 | 28/28 (autre lot) |
| c. liste fermée, mêmes 85 items à plusieurs candidates | 52/85 (61 %) | **74/85 (87 %)** | 69/85 (81 %) | Doucet p2 : 43/44 |
| c. pièges des paquets répondus `none` | impossible | impossible sans seuil | **7/14** | 14/14 |
| d. temps (4 cœurs) | 0,15 s par image | ≈ 33 s par image et 11 notices | 10 à 15 s par item | non mesuré |

Les chiffres SigLIP de ce tableau sont recalculés sur le même sous-ensemble à partir de ses `scores.jsonl` ; sur ses
782 paires, le rapport donnait 0,35 / 0,65 et 4 %. Les « 14/14 » et « 43/44 » viennent des lots déjà lus
(`lecteurs-moins-chers.md`, `rouart-liste-fermee-sonnet.md`). Sur Rouart les lecteurs Sonnet **sont** la référence :
aucun chiffre d'accord indépendant n'y est donné pour eux.

## Modèles et méthode

| | jina-reranker-m0 | Qwen3-VL-4B-Instruct |
|---|---|---|
| Licence | CC BY-NC 4.0 (recherche non commerciale) | Apache-2.0 |
| Révision | `94bfe0aeb2d4dd7978362699cddd5893d4e0adc8` | `ebb281ec70b05090aa6165b016eac8ec08e71b17` |
| Sortie | score par couple image/notice | un numéro, `none`, `unsure` (ou `yes`/`no`/`unsure`) |

- torch 2.16.0 CPU (bfloat16, AMX), transformers 5.27.1, torchvision 0.29.2 : **pas de conflit** entre les deux modèles.
  `torchvision` est ajouté au groupe facultatif `vision`. Poids dans `data/models/` (hors Git, environ 13 Go).
- Image limitée à 602 112 pixels (valeur de la fiche jina), la même pour les deux.
- **jina** : image = requête, notice (titre + passages exacts) = document, le sens « image querying for textual
  documents » de la fiche. Notice coupée vers 1 250 jetons (SigLIP : 64). L'image est encodée une seule fois pour ses
  notices (scores identiques à ceux sans cache, vérifié sur un cas). Variante « titre seul » non mesurée (temps).
- **Qwen** : consigne des lecteurs (accord positif, jamais par élimination ; `none` ; `unsure`), passages complets,
  décodage glouton contraint à la liste, analyse stricte, sans raisonnement écrit avant la réponse.

### Code distant de jina (relu avant exécution)

`modeling.py` ne contient que du calcul de modèle : ni réseau propre, ni écriture de fichier, ni sous-processus, ni
`eval`. Une réserve : il passe les images à `load_image` de transformers, qui télécharge si on lui donne une URL (seuls
des chemins locaux lui sont donnés). `custom_transformer.py` (voie sentence-transformers) n'est ni téléchargé par le
code ni exécuté.

**Piège de chargement** : avec transformers 5, ce code distant (écrit pour 4.47) se charge **sans aucun poids du modèle
de langue** (338 tenseurs tirés au hasard, simple avertissement). Il faut renommer les clés (`key_mapping`) ;
`JinaScorer` refuse désormais tout poids manquant. Scores du premier cas : ≈ 0,1 sans les poids, 0,88 avec, pour la
bonne notice.

## Échantillon

Le budget (≈ 5 h de calcul) n'a pas permis les 1 077 cas pour jina : les 138 items de liste fermée, puis un échantillon
aléatoire alterné par famille et nature (graine 2027) : **220 `yes`, 102 pièges, les 7 `no` réels**, soit 467 cas.
S'y ajoutent les 125 items des paquets Doucet p2 et Rouart (pièges compris), mêmes pour jina et Qwen. Jugement oui/non
de Qwen : 70 `yes`, les 7 `no` réels, 23 pièges. Aucun document tenu à l'écart n'a été lu.

## a et b. jina par famille (SigLIP sur les mêmes paires entre parenthèses)

| Famille | Paires `yes` | Top-1 | Top-3 | Sans relecture, 0 erreur | Volume laissé de côté : acceptées, fausses |
|---|---|---|---|---|---|
| Ventes (Doucet, Rouart) | 54 | 0,67 (0,57) | 0,93 (0,83) | 48 % (13 %) | 26, 1 |
| Hurll | 56 | 0,91 (0,55) | 1,00 (0,80) | 89 % (16 %) | 49, 0 |
| Hill | 55 | 0,53 (0,31) | 0,73 (0,73) | 11 % (4 %) | non mesurable (un volume) |
| Delteil | 55 | 0,40 (0,29) | 0,65 (0,49) | 5 % (4 %) | 3, 1 |
| Toutes, un seul seuil | 220 | 0,63 (0,43) | 0,83 (0,71) | 21 % (6 %) | 47, 1 (2,1 %) |

- Seuils réglés sur les données mesurées (colonne « 0 erreur ») : optimistes. Seuil unique : 0,10 de marge.
- **1 % non démontré** : 0 erreur sur 46 laisse une borne haute à 95 % d'environ 6,5 % ; sur les 50 de Hurll, 6 %. Il
  faudrait au moins 300 acceptations sans erreur. Volume laissé de côté : 2,1 %, au-dessus du seuil.
- Sans seuil, jina classe première la mauvaise notice pour **5 des 7 `no` réels** (SigLIP : 4) et 7/102 pièges : il ne
  détecte pas les vraies erreurs.
- Score absolu au lieu de la marge (complément) : 16/220 à 0 erreur, moins bon.
- Hurll : œuvres très célèbres ; le bon résultat peut venir de ce que le modèle les connaît, et ne se transpose pas
  aux volumes Delteil (états et croquis proches), qui sont le gros du corpus.

## c. Liste fermée

- Sur les 127 items du protocole SigLIP : jina retrouve la notice des lecteurs **98 fois (77 %)**, SigLIP 73 (57 %),
  hasard 0,24. Paquet Doucet p2 : jina 41/44, Sonnet 43/44 ; paquet Rouart : jina 41/49 (items à une candidate inclus).
- Avec un seuil de marge qui rejette tous les pièges et tous les `none` des paquets (0,15) : jina accepte 20/93 choix,
  tous justes (seuil réglé sur ces mêmes items).

Qwen sur les 125 items des paquets :

| Référence | Items | Qwen : même réponse | Autre numéro | `none` |
|---|---|---|---|---|
| Une notice choisie | 93 | 76 | 13 | 4 |
| `none` des deux lecteurs | 13 | 4 | 9 | — |
| Pièges (attendu `none`) | 14 | **7** | 7 | — |

(Restent 4 items non tranchés par la référence, et 1 absent du JSONL de référence.) La règle des lecteurs écarte tout
lecteur qui manque plus d'un piège : **Qwen est écarté**. Il choisit une notice là où il faut s'abstenir.

## e. Qwen : jugement oui/non (100 paires)

| Référence | `yes` | `no` | `unsure` |
|---|---|---|---|
| `yes` (70) | 61 | 9 | 0 |
| `no` réel (7) | 4 | 3 | 0 |
| Piège (23) | 6 | 17 | 0 |

10 des 71 « oui » portent sur une paire que la référence rejette. Il n'a jamais répondu `unsure`. Écarté par la même
règle (6 pièges manqués).

## d. Temps

- jina : 13 s médiane pour une image de liste fermée (quelques notices), 33 s pour une image et 11 notices (3 s par
  couple) ; 4 h 20 de calcul au total. Toutes les paires exportées (≈ 3 700) prendraient environ 34 h.
- Qwen : 14,7 s par item de liste fermée (≈ 1 600 jetons en entrée, au plus 34 s), 10 s par paire ; 50 min au total.
  Le temps n'est pas le frein : c'est la fiabilité.
- Mémoire : environ 7 Go (jina), 11 Go (Qwen) ; les deux ne tiennent pas en même temps dans 15 Go.

## Décision proposée

1. **Qwen3-VL-4B : écarter** (7/14 pièges en liste fermée, 6/23 en oui/non). Non essayé : raisonnement avant la
   réponse, deux ordres des candidates, image plus grande ; chacun demanderait la même mesure, pièges compris.
2. **jina-reranker-m0 : ne pas intégrer.** Il gagne contre SigLIP, pas contre les lecteurs ; il ne sait pas répondre
   `none` ; le 1 % n'est pas établi ; la licence interdit un usage commercial ; le protocole relit un échantillon par
   volume, donc accepter des paires sur score ne supprime aucun lot de lecture.
3. Ce qui mériterait un essai, si le porteur le souhaite : jina comme **ordre de relecture** (marges faibles d'abord)
   ou comme proposition de candidate en liste fermée, mesuré sur un volume nouveau, seuil gelé à l'avance. Ce serait une
   `suggestion de modèle`, jamais une preuve.

## Limites

- Référence produite par des modèles ; 7 `no` réels seulement.
- Échantillon pour jina (467 cas), pas les 1 077 ; les chiffres par famille reposent sur 54 à 56 paires.
- Certaines découpes contiennent une légende imprimée (vu sur des planches Delteil), que jina et Qwen peuvent lire ;
  des planches sont imprimées en travers et n'ont pas été redressées.
- Une seule consigne par modèle, une seule résolution, pas de mesure sur document tenu à l'écart.

## Reproduire

```bash
uv sync --group vision
P=data/image-text-eval/essai2/packs
uv run --group vision python -m lesternowak.image_text_vlm qwen --slices data/slices/* \
  --pack $P/doucet2-cl $P/doucet2-cl-key.json --pack $P/rcl15 $P/rcl15-key.json
uv run --group vision python -m lesternowak.image_text_vlm jina --slices data/slices/* \
  --pack $P/doucet2-cl $P/doucet2-cl-key.json --pack $P/rcl15 $P/rcl15-key.json --seconds 15300
```

Sorties (hors Git) : `data/image-text-eval/essai2/{jina-cases,jina-packs,qwen-closed,qwen-pairs}.jsonl`. Les paquets
`closed-list-pack` utilisés sont recopiés dans `essai2/packs/`.
La mesure a été lancée par des scripts équivalents avant leur regroupement dans le module (échantillons et ordre des
cas vérifiés identiques) ; `--seconds` borne le temps des cas jina, et la passe reprend où elle s'est arrêtée.

## Décision (2026-12-25)

Rien n'est intégré. Code (`image_text.py`, `image_text_vlm.py`, groupe `vision`) retiré de la branche, conservé au commit 7d590e2. Piste ouverte : réentraîner un petit modèle sur les paires du dataset.
