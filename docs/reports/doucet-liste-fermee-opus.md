# Doucet 1912 (partie 1) : rattachement des planches sans légende lue, par liste fermée et deux lecteurs Opus

**Suggestion de modèle (`model_suggested`), pas une preuve directe ni une validation humaine.** 2026-12-22.

- Cas : les 49 images `unresolved` (légende absente de l'OCR, souvent planche imprimée en travers).
- Liste fermée : les planches suivent l'ordre des lots ; pour chaque image, les candidates sont les notices non
  encore illustrées dont le numéro est compris entre ceux des planches lues de part et d'autre (1 à 9 candidates,
  passages exacts de chaque notice fournis). Le lecteur peut répondre `none` ; consigne : jamais de choix par
  élimination seule, un accord positif entre image et description est exigé.
- Deux lecteurs indépendants (ordre inverse) : **accord total, 45 choix identiques, 4 `none` identiques**
  (un portrait rond hors des lots 11-14, un bal à l'Opéra, deux paysages : œuvres sans notice candidate,
  probablement hors catalogue ou d'une autre partie). Ces 4 restent `unresolved`.
- Cas fragiles notés par les deux : 44 contre 44 bis (même composition, départagés par la signature citée) ;
  lot 68 décrit deux dessins (a, b) reçus par deux images.
- Limites : pas de pièges dans ce lot ; la fiabilité des lecteurs repose sur les lots précédents (26/26 pièges
  repérés). Trois images n'avaient qu'une seule candidate : test faible pour elles.

Décisions (identifiants seulement) : `reports/images/doucet-closed-list-opus.jsonl`. Appliquées à l'export par `export-pairs --closed-list`.
