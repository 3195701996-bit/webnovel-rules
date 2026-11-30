"""Official acquisition aliases verified on 2026-11-30.

To recheck, start with the reviewed UNGLUE_FILE_PATHS in opds_audience_data.
Send HEAD to https://unglue.it/download_ebook/{id}/?feed=opds and follow each
Location with HEAD. Compare the GitHub release repository, tag and filename
and the final release-assets.githubusercontent.com repository/asset path.
Keep the signed URL in memory for that request and discard its query.

For entries pointing to PDF or MOBI, the same release listed book.epub at
https://api.github.com/repos/GITenberg/{repo}/releases/tags/{tag}.
Recheck that asset's browser_download_url with the same HEAD procedure.
"""

# Unglue file ID, GITenberg repository, release tag, filename, CDN repository/asset.
_UNGLUE_ASSETS = (
    (57325, "De-Hazen-en-de-Kabouters_51416", "0.1.0", "book.pdf",
     "148690588/fded6a00-b758-11e8-948c-2138ba49ac15"),
    (57325, "De-Hazen-en-de-Kabouters_51416", "0.1.0", "book.epub",
     "148690588/fd54d380-b758-11e8-8a9a-3a0e7d670501"),
    (60094, "Under-Blue-Skies-Verses-Pictures_52329", "0.1.0", "book.epub",
     "149192022/176a1b00-baa5-11e8-9dde-255bd9b34735"),
    (133543, "The-3-Little-Kittens_31342", "0.1.0", "book.epub",
     "22517156/80e46300-d1e4-11e8-95c6-17086f0d2ef4"),
    (143325, "Christmas-Roses_25634", "0.1.0", "book.epub",
     "22483241/5396c400-d27b-11e8-8abc-9b8d994a8de6"),
    (143370, "All-About-the-Little-Small-Red-Hen_25650", "0.1.0", "book.epub",
     "22483361/b4260100-d27b-11e8-9e22-4d59a4cb1953"),
    (145348, "Laboulaye-s-Fairy-Book_26386", "0.1.0", "book.epub",
     "22488139/50f19a00-d28e-11e8-990f-aad668efc787"),
    (150954, "The-Orbis-Pictus_28299", "0.1.0", "book.epub",
     "22503469/b2cdf600-d2c6-11e8-8a6d-6d0ab04ec7ca"),
    (151748, "The-Panjandrum-Picture-Book_28557", "0.1.0", "book.epub",
     "22504583/946bf880-d2ce-11e8-9686-45400764ec6d"),
    (153116, "Harrison-s-Amusing-Picture-and-Poetry-Book_22582", "0.1.0", "book.epub",
     "22448708/bf117d80-d2dd-11e8-966e-67ebfd6e6258"),
    (155734, "The-Twelve-Magic-Changelings_23527", "0.1.0", "book.epub",
     "22453128/9f854f80-d2f3-11e8-814e-7c4951a5b883"),
    (158281, "Jack-and-Jill-and-Old-Dame-Gill_24465", "0.1.0", "book.epub",
     "22474877/630f1f00-d306-11e8-922b-42406349fd4e"),
    (158476, "On-the-Tree-Top_24530", "0.1.0", "book.epub",
     "22475119/9f8f4a80-d307-11e8-8223-c95ed766cd52"),
    (158560, "The-Jingle-Book_24560", "0.1.0", "book.epub",
     "22475221/28a68180-d308-11e8-9e9d-0e1a9fcb147a"),
    (158596, "Der-Struwwelpeteroder-lustige-Geschichten-und-drollige-Bilder_24571", "0.1.0", "book.epub",
     "22475277/5ab7e380-d308-11e8-8b73-9d325dd7ad2a"),
    (158707, "The-Motor-Car-Dumpy-BookThe-Dumpy-Books-for-Children--32_24609", "0.1.0", "book.epub",
     "22475475/1aa53080-d309-11e8-93fa-88e6822e3213"),
    (158713, "Dumpy-Proverbs--13-Dumpy-Books-for-Children--24_24610", "0.1.0", "book.epub",
     "22475477/20027b00-d309-11e8-8354-0017a9d7e139"),
    (158716, "The-Adventures-of-Samuel-and-Selina_24611", "0.1.0", "book.epub",
     "22475483/242e9880-d309-11e8-84eb-26a7b4aa5e8a"),
    (158755, "Mother-GooseThe-Original-Volland-Edition_24623", "0.1.0", "book.epub",
     "22475538/5f30cc00-d309-11e8-802c-a90062ed5547"),
    (158764, "The-Tale-of-Jimmy-RabbitSleepy-TimeTales_24628", "0.1.0", "book.epub",
     "22475570/796aaa00-d309-11e8-90ed-feef8f66651a"),
    (158845, "Harry-s-Ladder-to-Learning_24644", "0.1.0", "book.epub",
     "22475638/eda54d80-d309-11e8-9382-ba118c3d461a"),
    (158971, "Tommy-TattersUncle-Toby-s-Series_24734", "0.1.0", "book.epub",
     "22476043/81c3e480-d30b-11e8-8786-d81054ccccf9"),
    (158977, "Peter-Pry-s-Puppet-ShowPart-the-II._24736", "0.1.0", "book.epub",
     "22476063/93a58780-d30b-11e8-9556-ff64832f164a"),
    (158980, "Pleasing-Stories-for-Good-Children-with-Pictures_24738", "0.1.0", "book.epub",
     "22476086/a029e000-d30b-11e8-8815-d5ecb61f9f96"),
    (159106, "The-National-Nursery-BookWith-120-illustrations_24778", "0.1.0", "book.epub",
     "22476500/fc413400-d30c-11e8-878e-92ada31c6d0a"),
    (159148, "An-Entertaining-History-of-Tom-ThumbWilliam-Raine-s-Edition_24795", "0.1.0", "book.epub",
     "22476649/740f5e80-d30d-11e8-9e9e-acbc255c7067"),
    (159299, "A-Little-Present-for-a-Good-Child_24849", "0.1.0", "book.epub",
     "22476971/c0a76980-d30e-11e8-8dab-ee18f8cebd7b"),
    (159362, "The-Tale-of-Master-Meadow-Mouse_24872", "0.1.0", "book.epub",
     "22477186/c00fd280-d310-11e8-8900-6fe49f9a68d4"),
    (159404, "The-Emperor-s-Rout_24894", "0.1.0", "book.epub",
     "22477321/b044be00-d311-11e8-8480-8a751c9c5bda"),
    (159428, "The-Tale-of-Grumpy-WeaselSleepy-Time-Tales_24881", "0.1.0", "book.epub",
     "22477245/35c86e00-d312-11e8-9765-4bffe7e28919"),
    (160550, "Funny-AlphabetUncle-Franks-Series_20286", "0.1.0", "book.pdf",
     "22430090/45e74a00-d320-11e8-8121-9fcabcc9e747"),
    (160550, "Funny-AlphabetUncle-Franks-Series_20286", "0.1.0", "book.epub",
     "22430090/45e74a00-d320-11e8-9d74-a9400f35690a"),
    (165660, "Harrison-s-New-Nursery-Picture-Book_22335", "0.1.0", "book.epub",
     "22447381/76dd7400-d34c-11e8-9829-8a0b0bf43261"),
    (167064, "Come-Lasses-and-Lads_18341", "0.1.0", "book.epub",
     "22422272/28ce6d80-d358-11e8-803e-836a30ca508b"),
    (167079, "The-Pied-Piper-of-Hamelin_18343", "0.1.0", "book.epub",
     "22422275/31bf3f00-d358-11e8-86ed-5392d6189673"),
    (167082, "The-Song-of-SixpencePicture-Book_18344", "0.1.0", "book.epub",
     "22422280/33890280-d358-11e8-93c3-046c5b0d1954"),
    (167205, "The-Farmer-s-BoyOne-of-R.-Caldecott-s-picture-books_18360", "0.1.0", "book.epub",
     "22422307/967a9980-d358-11e8-951d-ea939ac16a62"),
    (167382, "The-Great-Panjandrum-Himself_18417", "0.1.0", "book.epub",
     "5960346/025d0200-d359-11e8-9b61-b887f96fe91c"),
    (167712, "Denslow-s-Mother-Goose_18546", "0.1.0", "book.epub",
     "22422750/e4909c80-d35a-11e8-9785-96f8e22fd661"),
    (167856, "Ride-A-Cock-Horse-To-Banbury-Cross--amp--A-Farmer-Went-Trotting-Upon-His-Grey-MareR.-Caldecot__18596", "0.1.0", "book.epub",
     "22422938/e018b380-d35b-11e8-8f61-a570829fbb24"),
    (169612, "The-Babes-in-the-WoodOne-of-R.-Caldecott-s-Picture-Books_19361", "0.1.0", "book.epub",
     "22425037/edd53580-d369-11e8-9fa7-fbc608805e91"),
    (170889, "The-MilkmaidR.-Caldecott-s-Picture-Books_19868", "0.1.0", "book.epub",
     "22426583/b28b3480-d372-11e8-9f4e-d0fc834beea6"),
    (171258, "The-Fox-Jumps-Over-the-Parson-s-Gate_19991", "0.1.0", "book.epub",
     "22426847/c08d8500-d373-11e8-81c9-361146ef6106"),
    (171580, "An-Elegy-on-the-Death-of-a-Mad-Dog_17102", "0.1.0", "book.mobi",
     "22418932/3d732b80-d381-11e8-9740-2e9d77ccb6e6"),
    (171580, "An-Elegy-on-the-Death-of-a-Mad-Dog_17102", "0.1.0", "book.epub",
     "22418932/3cda9500-d381-11e8-8ce8-aadaa796b734"),
    (171615, "An-Elegy-on-the-Glory-of-Her-Sex-Mrs.-Mary-Blaize_17117", "0.1.0", "book.epub",
     "22418977/862ae480-d381-11e8-8a08-be72116add88"),
    (180402, "A-Frog-He-Would-A-Wooing-Go_14077", "0.1.0", "book.epub",
     "22411635/fca40280-d3d2-11e8-9d90-0a8f27a55161"),
    (180432, "The-Three-Jovial-Huntsmen_14081", "0.1.0", "book.epub",
     "22411644/20ffdf00-d3d3-11e8-88c4-5f583d002619"),
    (184315, "The-Queen-of-Hearts-and-Sing-a-Song-for-Sixpence_10634", "0.1.0", "book.epub",
     "22400327/5533c980-d3ec-11e8-95ef-76fd1b7238c6"),
    (184825, "The-World-Turned-Upside-Down--13-Or-No-News-and-Strange-News_10965", "0.1.0", "book.epub",
     "22401742/a98d7800-d3f1-11e8-9905-2629e5940a3d"),
    (187789, "Struwwelpeter--Merry-Stories-and-Funny-Pictures_12116", "0.1.0", "book.epub",
     "22407825/b320db00-d405-11e8-8478-04ddf7552ef2"),
    (188134, "Child-s-First-Picture-Book_12227", "0.1.0", "book.epub",
     "22408040/12cbb600-d407-11e8-85f6-8e16fd4286e1"),
    (270755, "Babes-of-the-Empire-An-alphabet-for-young-England_62730", "0.1.0", "book.epub",
     "284152015/afaed780-d37f-11ea-9db7-339261504483"),
    (270809, "A-Story-Garden-for-Little-Children_62748", "0.1.0", "book.epub",
     "284152491/a8d69380-d384-11ea-9383-b5c4366f88cb"),
    (271876, "The-Little-Princess-in-the-Wood_62877", "0.1.0", "book.epub",
     "287561219/6f486280-de31-11ea-94d8-d7545c763e8f"),
    (277097, "Familiar-Animals_63692", "0.1.0", "book.epub",
     "315970507/a7277180-2f19-11eb-9fef-8f67266f012b"),
    (340518, "The-Picture-Alphabet_10742", "0.1.0", "book.epub",
     "22400524/d2ac0980-d3ed-11e8-8db8-bb8d60c928d5"),
    (340536, "The-Circus-Procession_10749", "0.1.0", "book.epub",
     "22400543/f2433200-d3ed-11e8-83a0-fbd724e89ee0"),
    (341155, "The-House-That-Jack-BuiltOne-of-R.-Caldecott-s-Picture-Books_12109", "0.1.0", "book.epub",
     "22407809/cea4f680-d569-11e8-8e22-57eeee0afec7"),
    (342655, "Hey-Diddle-Diddle-and-Baby-BuntingR.-Caldecott-s-Picture-Books_19177", "0.1.0", "book.epub",
     "22424602/78b43100-d366-11e8-85d1-9ddd27f46bba"),
    (343537, "A-Phenomenal-Fauna_24673", "0.1.0", "book.epub",
     "22475789/51c81180-d30a-11e8-9cee-1337b1da9cf8"),
    (343600, "Peter-Prim-s-Profitable-PresentTo-the-little-misses-and-masters-of-the-United-States_24694", "0.1.0", "book.epub",
     "22475893/e16dc000-d30a-11e8-9555-d8b5d83018ab"),
    (402301, "Old-nurse-s-book-of-rhymes-jingles-and-ditties_70424", "0.1.0", "book.epub",
     "641989991/8077e7b8-da6f-4726-a51e-10e58d440afe"),
    (433500, "Mammy-s-baby_72695", "0.1.0", "book.epub",
     "756893893/1eb22cdb-9ca6-41a3-9510-77208118c4ef"),
)

_RELEASE_SOURCES = {
    (repo.lower(), f"releases/download/{tag}/{filename}"): f"/download_ebook/{number}/"
    for number, repo, tag, filename, _ in _UNGLUE_ASSETS
}
_CDN_SOURCES = {
    "/github-production-release-asset/" + asset: f"/download_ebook/{number}/"
    for number, _, _, _, asset in _UNGLUE_ASSETS
}


def unglue_redirect_source(host, path):
    """Return the official Unglue file path for an observed release or CDN alias."""
    if host == "github.com":
        parts = path.split("/", 3)
        if len(parts) == 4 and parts[1].lower() == "gitenberg":
            return _RELEASE_SOURCES.get((parts[2].lower(), parts[3]))
    if host == "release-assets.githubusercontent.com":
        return _CDN_SOURCES.get(path)
    return None
