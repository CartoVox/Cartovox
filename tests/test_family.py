"""Family trees (F-2): parents, spouses, children and houses from the characters' own pages."""
from world import family


def rows():
    def person(name, aliases=(), **fields):
        return {"id": name, "name": name, "aliases": list(aliases), "fields": fields}
    return [
        person("Alda Venn", ("Alda",), house="Venn", parents="Old Tam", spouses="Brun Holt", born="290"),
        person("Brun Holt", house="Holt", born="288", died="330"),
        person("Mara Venn", parents="Alda, Brun Holt", born="312"),
        person("Tobbe", parents="Alda Venn; Brun Holt", born="309", spouses="Ilse"),
        person("Kit", parents="Mara Venn, Somebody, Third Parent", born="340"),
    ]


def test_names_and_aliases_find_their_pages_and_an_unwritten_parent_is_still_kin():
    g = family.graph(rows())
    assert g["parents"]["Mara Venn"] == ["Alda Venn", "Brun Holt"]
    assert g["parents"]["Alda Venn"] == ["named:Old Tam"]
    assert g["people"]["named:Old Tam"]["page"] is False
    assert g["parents"]["Kit"] == ["Mara Venn", "named:Somebody"]          # two parents at most
    assert g["spouses"]["Brun Holt"] == ["Alda Venn"] and g["spouses"]["named:Ilse"] == ["Tobbe"]
    # A child without a house of its own is of its first-named parent's.
    assert g["people"]["Mara Venn"]["house"] == "Venn" and g["people"]["Mara Venn"]["house_inherited"]
    assert g["people"]["Kit"]["house"] == "Venn"


def test_relatives_come_in_the_order_they_were_born():
    g = family.graph(rows())
    kin = family.relatives(g, "Mara Venn")
    assert kin["parents"] == ["Alda Venn", "Brun Holt"] and kin["siblings"] == ["Tobbe"]
    assert family.relatives(g, "Alda Venn")["children"] == ["Tobbe", "Mara Venn"]
    assert family.relatives(g, "Alda Venn")["house"] == ["Tobbe", "Mara Venn", "Kit"]


def test_a_tree_holds_ancestors_descendants_and_every_spouse_beside_their_partner():
    g = family.graph(rows())
    tree = family.tree(g, "Mara Venn")
    levels = {node["id"]: node["generation"] for node in tree["nodes"]}
    assert levels == {"named:Old Tam": -2, "Alda Venn": -1, "Brun Holt": -1, "Mara Venn": 0, "Kit": 1,
                      "named:Somebody": 0}
    assert {"from": "Alda Venn", "to": "Mara Venn", "kind": "parent"} in tree["edges"]
    assert {"from": "Alda Venn", "to": "Brun Holt", "kind": "spouse"} in tree["edges"]
    assert tree["root"] == "Mara Venn"


def test_the_dossier_carries_the_family(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world.gazetteer import build_gazetteer_entry
    from world.manuscript.characters import create_character
    world = build_professionalization_world(tmp_path)
    for row in rows():
        create_character(str(world), row["name"], {**row["fields"], "aliases": ", ".join(row["aliases"])})
    dossier = build_gazetteer_entry(str(world), "characters:Mara Venn")
    facts = {row["label"]: row["value"] for row in next(s for s in dossier["sections"] if s["id"] == "family")["facts"]}
    assert facts["Parents"] == "Alda Venn, Brun Holt" and facts["Brothers and sisters"] == "Tobbe"
    assert facts["House"] == "Venn (by birth)" and facts["Children"] == "Kit"
    assert dossier["family_tree"]["root"] == "Mara Venn"
    assert {"id": "characters:Alda Venn", "name": "Alda Venn", "kind": "characters", "relation": "parent"} in dossier["related"]
    alda = build_gazetteer_entry(str(world), "characters:Alda Venn")
    alda_facts = {row["label"]: row["value"] for row in next(s for s in alda["sections"] if s["id"] == "family")["facts"]}
    assert alda_facts["Parents"] == "Old Tam (no page yet)" and alda_facts["Married to"] == "Brun Holt"


def test_chart_expansion_keeps_deep_generations_and_late_pages():
    pages = [{"id": str(i), "name": str(i), "fields": {"parents": str(i-1) if i else ""}}
             for i in range(410)]
    g = family.graph(pages)
    preview = family.tree(g, "405", up=2, down=2)
    assert preview["more_up"] and preview["more_down"]
    all_kin = family.tree(g, "405", up=1000, down=1000)
    assert len(all_kin["nodes"]) == 410
    assert not all_kin["more_up"] and not all_kin["more_down"]
    assert {p["id"]: p["generation"] for p in all_kin["nodes"]}["0"] == -405


def test_chart_can_include_siblings_and_survives_a_cycle_in_an_old_page():
    g = family.graph(rows())
    chart = family.tree(g, "Mara Venn", include_siblings=True)
    assert ("Tobbe", 0) in [(n["id"], n["generation"]) for n in chart["nodes"]]
    g["parents"]["Alda Venn"].append("Mara Venn")
    chart = family.tree(g, "Mara Venn", 10000, 10000, include_siblings=True)
    assert len(chart["nodes"]) == len({node["id"] for node in chart["nodes"]})


def test_chart_keeps_couples_and_siblings_together_and_uses_a_page_portrait(tmp_path):
    from world.family_chart import read
    from world.manuscript.characters import create_character
    for name, fields in (("Mara", {"spouses": "Zed"}), ("Zed", {}),
                         ("Alda", {"parents": "Mara, Zed"}), ("Bryn", {"parents": "Mara, Zed"})):
        create_character(str(tmp_path), name, fields, summary="![Portrait](<../pictures/My portrait.png>)")
    pictures = tmp_path / "codex" / "pictures"
    pictures.mkdir()
    (pictures / "My portrait.png").touch()
    nodes = {n["id"]: n for n in read(str(tmp_path), "Alda")["nodes"]}
    assert nodes["Alda"]["portrait"] == "codex/pictures/My portrait.png"
    assert nodes["Alda"]["y"] == nodes["Bryn"]["y"] > nodes["Mara"]["y"] == nodes["Zed"]["y"]
    assert nodes["Mara"]["x"] < nodes["Zed"]["x"]
    assert nodes["Alda"]["x"] < nodes["Bryn"]["x"]


def test_chart_portrait_stays_in_the_vault(tmp_path):
    from world.family_chart import read
    from world.manuscript.characters import create_character
    (tmp_path / "outside.png").touch()
    create_character(str(tmp_path), "Solo", {}, summary="![local](../../outside.png) ![remote](https://example.org/a.png)")
    assert read(str(tmp_path), "Solo")["nodes"][0]["portrait"] == ""


def test_dynasty_kin_joins_pages_by_id_without_overwriting_authored_relations(tmp_path):
    import json
    from world.family_chart import read
    from world.manuscript.characters import create_character
    create_character(str(tmp_path), "Rue", {"spouses": "Lin"})
    create_character(str(tmp_path), "Lin")
    path = tmp_path / "dynasties.json"
    path.write_text(json.dumps({"members": {"Rue": {"spouses": ["Lin", "noble-1"], "house": "West"},
                                           "noble-1": {"name": "Tam", "house": "Reed"},
                                           "noble-2": {"name": "Kit", "parents": ["Rue"], "branch": "illegitimate"}}}))
    before = path.read_bytes()
    chart = read(str(tmp_path), "Rue")
    people = {n["id"]: n for n in chart["nodes"]}
    assert people["noble-2"]["house"] == "West"
    assert people["noble-1"]["name"] == "Tam" and not people["noble-1"]["page"]
    assert {e["to"] for e in chart["edges"] if e.get("source") == "dynasty"} == {"noble-1", "noble-2"}
    assert next(e for e in chart["edges"] if e["kind"] == "parent")["status"] == "illegitimate"
    assert path.read_bytes() == before


def test_player_chart_removes_secret_parents_and_inferred_siblings_and_house():
    g = family.graph(rows())
    g["relations"] = {family.edge_key("parent", p, "Mara Venn"): {"secret": True}
                      for p in g["parents"]["Mara Venn"]}
    safe = family.player_graph(g)
    visible = family.tree(safe, "Mara Venn", include_siblings=True)
    assert not {"Alda Venn", "Brun Holt", "Tobbe"} & {n["id"] for n in visible["nodes"]}
    assert not safe["people"]["Mara Venn"]["house"]
    assert g["people"]["Mara Venn"]["house"] == "Venn"


def test_chart_print_uses_vector_paths_and_printable_names(tmp_path):
    from world.family_chart import export, read
    from world.manuscript.characters import create_character
    create_character(str(tmp_path), "Rue", {"parents": "Lin"})
    chart = read(str(tmp_path), "Rue")
    png = export(str(tmp_path), chart, "png")
    assert png.startswith(b"\x89PNG")
    pdf = export(str(tmp_path), chart, "pdf")
    assert pdf.startswith(b"%PDF-") and b"/Font" in pdf and b"/Subtype /Image" not in pdf
