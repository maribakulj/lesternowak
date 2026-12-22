# Droits : Delteil t. 2 (Meryon) et images de l'Art Institute of Chicago

Consultations du 2026-12-14 (3 requêtes de droits, User-Agent `lesternowak-research/0.1`, aucun 403/429 sur
ces pages). Ce n'est pas un avis juridique ; la décision par action est portée par les enregistrements
(`RightsDecision`), pas par ce fichier.

## Texte : Delteil, *Le peintre-graveur illustré*, t. 2 (Charles Meryon, Paris, 1907)

- Source : Internet Archive `lepeintregraveur02delt`, métadonnées `https://archive.org/metadata/lepeintregraveur02delt`
  (sha256 de la réponse 6504058c…201e, capturée le 2026-12-14).
- Champs lus : `creator` = « Delteil, Loys, 1869-1927 » (et « Albert H. Wiggin Collection (Boston Public
  Library) » pour le scan) ; `date` = 1906 (la page de titre, vue 13, porte 1907) ; `licenseurl`,
  `possible-copyright-status`, `rights` : **absents**.
- Décision : Delteil † 1927 (> 70 ans révolus au 1er janvier 2026), œuvre à un seul auteur nommé :
  texte en domaine public (`pd = yes`, règle 1 de `README.md`). **Limite** : la date de décès vient du
  champ Internet Archive, non recoupée avec une autorité (Wikidata/IdRef non interrogés dans ce lot) ;
  confiance `medium`. Les reproductions d'estampes insérées dans le volume relèvent de la
  section suivante (lot I1).
- Sujet : Charles Meryon † 1868 : ses estampes sont en domaine public (information de la fiche AIC
  `is_public_domain` ; décès non recoupé ici avec une autorité).

## Images : reproductions imprimées dans le volume (lot I1, 2026-12-22)

- Objet : les reproductions découpées dans les pages numérisées (`ImagePair`), distinctes des images AIC.
- Décision : `allow` par action image (affichage, publication, redistribution, TDM, LLM distant,
  entraînement), portée par le bloc `book_images` de `docs/sources/inventory/gravure.yaml` ; sans ce bloc,
  `unknown`. Base : volume de 1907, estampes de Meryon † 1868, Bracquemond † 1914 (17-A), Delteil † 1927,
  aucun photograveur nommé. Le scan vient de la Boston Public Library (Internet Archive), sans mention de
  licence.
- Appui supplémentaire : directive (UE) 2019/790, art. 14 (CPI, art. L. 112-2-1 depuis 2021) : la
  reproduction fidèle d'une œuvre d'art visuel tombée dans le domaine public n'est pas protégée, sauf
  création originale. Décision relue par l'agent principal le 2026-12-22 ; le porteur peut la revenir.
- Limites : dates de décès non recoupées avec une autorité ; l'auteur de chaque modèle copié dans les
  portraits n'est pas vérifié un à un ; ce n'est pas un avis juridique.

## API et images de l'Art Institute of Chicago (AIC)

- Conditions du site : `https://www.artic.edu/terms` (page lue le 2026-12-14, sha256 1002d21b…cf3). Passage
  pertinent : « Certain images of works in the collection believed to be in the public domain or to which
  the museum otherwise waives any copyright it might have been made available by AIC under the Creative
  Commons Zero (CC0) license. Additionally, certain data about the museum's collections [...] has been made
  available through AIC's Public API under the CC0 license. You are welcome to use any images or data with
  the label "CC0 Public Domain Designation," or otherwise stated as made available by AIC under the CC0
  license, for any purpose, including commercial and noncommercial uses, without additional permission
  from AIC. [...] it is the sole responsibility of the image user to identify and obtain any necessary
  third-party permissions ». Hors de ce cadre : usage non commercial éducatif/personnel et « fair use ».
- Documentation de l'API : `https://api.artic.edu/docs/` (lue le 2026-12-14, sha256 4f28ab0f…096). Points
  retenus : données de l'API en CC0 (champ `info.license_text`, `description` en CC BY 4.0) ; accès anonyme
  limité à 60 requêtes/minute ; au plus 1 requête/s pour du moissonnage, un seul fil ; « nous recommandons
  de n'utiliser que les images des œuvres marquées domaine public » (`is_public_domain`) ; les images
  hors domaine public servies par IIIF ne sont pas couvertes ; pour de gros volumes, préférer les dumps.
- **Règle appliquée** : une image AIC est autorisée (`allow`, affichage pilote et réutilisation) **seulement**
  si la fiche porte `is_public_domain = true` et un `image_id`. Sinon, toutes les actions image restent
  `unknown` (jamais `allow` par défaut). Une fiche AIC choisie parmi plusieurs candidats n'est jamais
  affichée (règle de résolution E0 : en-tête de `src/lesternowak/ia_numbered.py` et `docs/STATUS.md`).
- **Statut réseau de l'API** : `POST https://api.artic.edu/api/v1/artworks/search` depuis le client Python
  du dépôt a reçu un **HTTP 403** (page « Attention Required! | Cloudflare »), alors qu'une requête de
  même contenu depuis `curl` avait reçu 200 (sonde, puis un contrôle le 2026-12-14). Le 403 est consigné comme statut et n'a pas
  été contourné (pas de changement d'identité de client). Le référentiel a été construit à partir du **dump
  officiel hebdomadaire** que l'AIC recommande pour les lots larges :
  `https://artic-api-data.s3.amazonaws.com/artic-api-data.tar.bz2` (125 369 811 octets, sha256
  dbd50658501b2347abb28e65ba407fc8a73a037e97e772e02d71b044130e0169, `Last-Modified` 2026-12-13), archive
  lue en flux, jamais extraite, conservée hors Git sous `data/raw/aic/`. Le dump reproduit le schéma de
  l'API, donc les mêmes champs et la même licence de données.
