# Vente Rouart 1912 : planches non lues rattachées par liste fermée (deux lecteurs Sonnet)

Jugement de modèle (`model_suggested_closed_list`), **pas une validation humaine**. 2026-12-22. Outil :
`lesternowak closed-list-pack` / `closed-list-score` (commit f2f5fa3), au plus 15 candidates par planche.

- Paquet : 61 planches non lues encadrées par des planches de numéro connu + 8 pièges (planche lue montrée avec ses
  voisines, sans sa propre notice : réponse attendue `none`). 70 planches omises (59 avec plus de 15 candidates,
  11 non encadrées).
- Pièges : **8/8 répondus `none` par chacun**.
- Planches : **49 rattachées** (même notice chez les deux lecteurs, accord positif), 12 laissées `unresolved`
  (11 `none` communs, 1 désaccord `none`/numéro). Aucun cas où les deux lecteurs choisissent deux notices différentes.
- Base de confiance : sur le lot Doucet p2 traité avant par Opus, un lecteur Sonnet a refait 43/44 choix, sans autre
  notice (`lecteurs-moins-chers.md`).

Effet : vente Rouart 50 → 99 paires exportées. Verdicts : `reports/images/rouart-closed-list-sonnet.jsonl`.
