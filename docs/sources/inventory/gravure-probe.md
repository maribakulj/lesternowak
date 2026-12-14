# Sonde gravure / estampe (2026-12-14)

Sonde de lecture seule : métadonnées Internet Archive (IA), Gallica (SRU via `openapi.bnf.fr`, 2 requêtes),
API Met, API Art Institute of Chicago (AIC) et extraits de quelques Ko de texte OCR lus en mémoire. Environ
44 requêtes au total (1 par seconde au plus, User-Agent `lesternowak-research/0.1`), aucun 403/429, rien écrit
sous `data/`. Les réponses brutes restent dans le scratchpad de session, hors dépôt. « Non vérifié » = non confirmé
pendant la sonde.

## Constats principaux

1. **Le Met ne convient pas comme référentiel d'estampes par numéro de catalogue.** Sur 9 objets lus (Dürer
   *Melencolia I* 336228 et 360018, Daumier 639339 et 644619, Bartsch comme *artiste* 372680, 371067, 391636, 627100,
   765045), aucun champ (`objectName`, `title`, `medium`, `tags`, `repository`, `portfolio`, `rightsAndReproduction`,
   `linkResource`) ne porte de numéro Bartsch ou Delteil. Seules mentions : `medium` = « Lithograph; third state of
   four (Delteil) » (nom sans numéro). `/v1/search` est retiré depuis 2026-10-01 (HTTP 410) : utiliser `/v1.1/search`.
   Sur 2 des 4 estampes non-Bartsch, `isPublicDomain` est faux (Daumier) : l'image CC0 n'est pas garantie.
2. **L'AIC est le référentiel qui cite ces identifiants.** Le champ `catalogue_display` (HTML, un renvoi par
   `<p>`) contient des numéros typés, et `is_public_domain` + `image_id` donnent l'image (IIIF). Les données sont
   déclarées CC0 (champ `info.license_text` de l'API ; `description` en CC BY 4.0).
   Exemples lus : *Melencolia I* (id 28260) « Bartsch 74 » ; Daumier (id 9484) « Delteil 1748 I/III » ;
   Meryon *La Pompe Notre-Dame* « Delteil 31 VI/IX » ; Rembrandt « Bartsch 118 II/II ».
   Comptes (requêtes POST `match_phrase` sur `catalogue_display` + `is_public_domain`) : Bartsch 1 794 (avec filtre
   estampe) ; Delteil 2 697 ; Robert-Dumesnil 194 ; Passavant 147 ; Hollstein 2 936 (non DP côté texte, voir plus bas).
   Les formes varient : « Bartsch 74 » (par artiste) ou « Bartsch XV.22.1 » (volume.page.numéro), « Passavant
   VI.243.97 » : le résolveur doit lire artiste + volume éventuel + numéro. « Delteil & Wright 22 » (Meryon) est un
   **autre** ouvrage (Wright, anglais) ; ne pas le confondre avec « Delteil 31 ».
3. **Concordance vérifiée sur un cas** : AIC « Delteil 31 » (Pompe Notre-Dame) = entrée « 31. — LA POMPE NOTRE-DAME »
   dans le texte OCR de Delteil vol. 2 (IA `lepeintregraveur02delt`).
4. NGA (open data) : non vérifié (données publiées en CSV sur GitHub, pas d'API testée). Gallica ALTO : non testé ici.

## Candidats

Score /5 = identifiabilité de l'œuvre (numéro citable par un référentiel image libre) + droits + qualité du texte +
densité analytique + effort technique, jugement qualitatif de la sonde (pas une mesure).

| Candidat | Auteur, décès | Langue | Droits texte, preuve | Accès texte, OCR observé | Structure de notice | Identifiant citable | Référentiel image libre qui le cite | Score |
|---|---|---|---|---|---|---|---|---|
| **Delteil, *Le peintre-graveur illustré* (XIXe-XXe s.), vol. 1-31 (1906-1926)** | Loÿs Delteil, 1869-1927 (IA `creator` ; décès non recoupé avec une autorité) : domaine public. Vol. 32 (annexe/glossaire, supervision H. J. Wechsler) : **exclu**, auteur et date non vérifiés | FR | Auteur mort depuis plus de 70 ans (source : métadonnées IA). IA ne porte pas de champ de licence (`licenseurl` absent). Droits des images des sujets (Zorn, Raffaëlli, Besnard, Frélaut...) à examiner par artiste | IA `*_djvu.txt` et `_djvu.xml` (3,3 Mo) ; vol. 2 : 218 vues, texte 291 Ko. OCR moyen : espacement doublé, chiffres altérés (« iSjo », « lyoi) », « Strygc »), numéros d'entrée lisibles | **Très structurée** : « 24. — LE PETIT PONT », dimensions, « (Cat. Ph. Burty, n° 38) », états numérotés (1er, 2e...), collections, ventes ; préface d'artiste analytique (ex. Meryon) | « Delteil n » par artiste (volume = artiste) | **AIC** : « Delteil 1748 I/III », « Delteil 31 VI/IX » (2 697 estampes DP) ; concordance vérifiée sur 1 cas. Met : non (nom seul, sans numéro) | **4,5** |
| **Bartsch, *Le Peintre graveur*, 21 vol. (1803-1821)** | Adam von Bartsch, 1757-1821 : domaine public | FR | IA `gri_000733125001964267` (vol. 7) : `possible-copyright-status` = NOT_IN_COPYRIGHT ; autres éditions IA : Weigel/Heller (1866-1876, scans Google, texte de Bartsch + ajouts, auteurs ajoutés non vérifiés), `lepeintregraveur12bart` | IA djvu.txt (vol. 7 : 566 Ko, 583 vues). OCR **bon** sur les 30 Ko lus (accents, tirets conservés) ; vol. 7 (Dürer) lu. Le titre IA `lepeintregraveu01weiggoog` annonce Passavant mais le passage lu est Bartsch (Hondius) : **métadonnées IA peu fiables, vérifier chaque volume** | Entrées numérotées : « 43, Guillaume, électeur de Saxe... » + description physique + « Hauteur : 4p. 6 lig. Largeur : ... » ; notices d'artiste avec jugement critique (ex. Hondius). Densité analytique faible à moyenne | « B. n » ou « Bartsch n » par artiste ; AIC : « Bartsch XV.22.1 » (vol.page.n) | **AIC** : « Bartsch 74 » (Dürer), « Bartsch 118 » (Rembrandt), 1 794 estampes DP. Met : non | **4** |
| **Robert-Dumesnil, *Le peintre-graveur français*, 11 vol. (1835-1871)** + Baudicour (suite, 1859-1861) | Robert-Dumesnil : 1864 selon la notice Gallica (à recouper) ; Baudicour : date non vérifiée | FR | Gallica `bpt6k939974r` (série) et `bpt6k2050014` : champ « domaine public » dans la notice SRU. IA a des miroirs (`bnf-bpt6k6557892z`, tome 8) | Gallica texte/ALTO non testé ; miroir IA via `bnf-*` non lu. Qualité OCR : non vérifié | Catalogue raisonné par artiste, numéros ; structure non lue | « Robert-Dumesnil n » | **AIC** : « Robert-Dumesnil 182 IV/IV » (194 estampes DP) | **3,5** (non vérifié côté texte) |
| **Passavant, *Le peintre-graveur*, 6 vol. (1860-1864)** | Johann David Passavant, 1787-1861 : domaine public | FR | IA `lepeintregraveu03duchgoog` etc. (scans Google) : `licenseurl` absent ; statut copyright non lu | Texte non lu (l'identifiant testé s'est révélé Bartsch) | Catalogue raisonné maîtres anciens ; structure non lue | « Passavant VI.243.97 » (vol.page.n) | **AIC** : 147 estampes DP | **3** (non vérifié côté texte) |
| Delteil & Wright, *Catalogue of the etchings of Charles Meryon* (en anglais) | Date de décès de Wright non vérifiée | EN | Non vérifié | Non cherché | Non lu | « Delteil & Wright n » | AIC (cité sur Meryon) | Exclu tant que les droits ne sont pas établis |
| Catalogues anglais (Koehler, MFA Boston, Grolier Club) | non vérifié | EN | non vérifié | **non sondé** (faute de budget de requêtes) | non lu | non lu | non vérifié | Non noté |
| Hollstein (*Dutch & Flemish Etchings, Engravings and Woodcuts*) | contemporain | EN | **Texte sous droits** : exclu par le filtre §2.1 | n/a | n/a | « Hollstein n » (AIC : 2 936) | AIC | Exclu |
| Gallica ALTO / SRU pour les volumes ci-dessus | n/a | n/a | Notices SRU : « domaine public » (champ `dc:rights` lu pour Robert-Dumesnil et Baudicour) | SRU : 2 requêtes, 200 ; ALTO non testé | n/a | n/a | n/a | n/a |

## Recommandation (ordre de construction)

1. **Delteil, vol. 1-31, en priorité sur Daumier (vol. 20-29) puis Meryon (vol. 2).** Seul candidat où structure
   native (« N. — TITRE »), numéro citable et image CC0 (AIC) sont tous vérifiés ensemble. Le volume Daumier (≈ 3 958
   numéros, lithographies sérielles) n'a pas été lu : sa densité analytique (légendes, dates de publication) est
   **non vérifiée** ; Meryon (vol. 2, lu) offre en plus une préface critique. Commencer par vol. 2.
2. **Bartsch (vol. 7 Dürer, puis Rembrandt)** : bon OCR, DP clair, 1 794 estampes AIC avec « Bartsch n ». Le lien est
   cependant à résoudre par (artiste, numéro) : le même numéro existe pour chaque artiste.
3. **Robert-Dumesnil** seulement après une sonde de texte (Gallica ALTO ou miroir IA) : droits et OCR non vérifiés.
   Passavant reste en réserve (confusions d'identifiants IA observées).

## Ce qu'il faudrait ajouter au code (sans l'écrire)

- Un référentiel `aic` (`ref-build aic`) : API `api.artic.edu/api/v1/artworks`, champs `id`, `title`, `artist_title`,
  `main_reference_number`, `catalogue_display`, `is_public_domain`, `image_id`, `artwork_type_title` ; limite
  observée dans l'en-tête `x-ratelimit-limit: 60` (par minute, à respecter). Parser le HTML de `catalogue_display` en
  couples (catalogue, volume éventuel, numéro, état).
- Résolveur E0 « numéro de catalogue d'estampe » : clé (catalogue, artiste normalisé, numéro) ; les états (I/III) ne
  sont pas la clé d'œuvre (plusieurs exemplaires AIC par numéro ; ne pas les fusionner sans règle).
- Un adaptateur de notice « numéro. — TITRE » avec tolérance au bruit OCR (espacement doublé, chiffres confondus) ; le
  numéro doit être validé par séquence croissante, pas lu aveuglément (OCR « iSjo » pour 1850).
- Concordance Met/estampes : non construisible avec l'API actuelle (pas de numéro de catalogue) ; ne pas l'inférer du titre.
- Vérifier avant tout traitement : texte complet de Delteil vol. 20 (Daumier), date de décès de Delteil recoupée avec une
  autorité hors IA, droits d'image par artiste sujet, et licence de réutilisation de l'API/images AIC (conditions
  d'utilisation du site, à consigner).
