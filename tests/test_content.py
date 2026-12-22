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
