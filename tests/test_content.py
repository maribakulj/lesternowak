from lesternowak.content import content_flag


def test_title_and_metadata_only_are_flagged():
    t = "55 - Saint-Jérôme.\nT. H. 0,80; L. 0,65. Fig. en buste.\nDon de l'auteur."
    assert content_flag(t, "fre", "55 - Saint-Jérôme.") == "no_analysis"
    t = "Ex coll.: R. Crawshay; Earl of Dudley.\n\nH. 28 in. W. 25 in. Canvas."
    assert content_flag(t, "eng") == "no_analysis"


def test_description_is_not_flagged():
    t = "Tête de jeune femme, vue de face. Elle porte un voile noir orné de petites perles."
    assert content_flag(t, "fre") is None
    t = "THE HILL. A garden\nGallery with an old gentleman on a ladder picking roses from a wall."
    assert content_flag(t, "eng", "THE HILL.") is None


def test_cross_reference_is_removed_alone_not_the_sentence():
    rest = " A low building stands among tall trees beside a quiet river at dusk."
    assert content_flag("(See Millet.)" + rest, "eng") is None
    t = "(Planche XII.) Une jeune femme debout porte un costume de vestale et tient une lampe."
    assert content_flag(t, "fre") is None
    t = "Étude d'atelier, homme nu assis sur un bloc de pierre et tenant un long bâton."
    assert content_flag(t, "fre") is None
    assert content_flag("Étude d'atelier.\n(Planche XII.) Voir le n° 12.", "fre") == "no_analysis"
