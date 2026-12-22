# Série Delteil (six tomes, 1920-1926) : vérification par deux lecteurs Sonnet

Jugement de modèle (`model_suggested`), **pas une validation humaine**. Premier lot vérifié selon le protocole de
`lecteurs-moins-chers.md` : échantillon tiré au hasard (120 paires sur 1 320 proposées) + 24 pièges, deux lecteurs
Sonnet, le second en ordre inverse.

- Pièges : **24/24 repérés par chacun** ; accord 139/144.
- Paires : **110 justes, 3 fausses, 7 non tranchées**.
  - Fausses : un lettrage seul (« Crapaud », Lautrec), un registre manuscrit (Goya), une composition d'un autre
    artiste reproduite dans le tome Daumier. Deux sur trois ne sont pas des œuvres : défaut de détection, pas de lien.
  - Non tranchées : portraits sans lettre (Lautrec, Pissarro) et petits paysages (Frélaut) ; le texte ne permet pas
    de reconnaître le modèle. Ce ne sont pas des erreurs constatées.
- Estimation pour les 1 200 paires non lues : environ 2,5 % d'erreurs (3/120 ; intervalle large sur un si petit
  échantillon), surtout des images qui ne sont pas des œuvres.

| Tome | justes | fausses | non tranchées |
|---|---|---|---|
| Toulouse-Lautrec | 28 | 1 | 4 |
| Goya | 21 | 1 | 0 |
| Pissarro | 13 | 0 | 1 |
| Daumier t.20 | 18 | 1 | 0 |
| Daumier t.22 | 10 | 0 | 0 |
| Frélaut | 20 | 0 | 2 |

Verdicts : `reports/images/delteil-serie-verification-sonnet.jsonl`.
