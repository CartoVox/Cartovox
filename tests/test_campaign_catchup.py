import json

from studio_routes.world_reference_reads import get_campaign_catchup
from world import campaign, campaign_catchup, campaign_invite


def test_catchup_filters_receipts_and_every_linked_place(tmp_path, monkeypatch):
    a = campaign_invite.catchup_key("a" * 32)
    b = campaign_invite.catchup_key("b" * 32)
    s1 = {"id": "finished", "number": 4, "title": "GM session codenames",
          "start_day": 3, "summary": "GM recap", "hooks": "GM hook",
          "rewards": "GM reward", "notes": "GM notes", "secrets": [{"text": "GM secret", "found": True}]}
    s2 = {"id": "later", "number": 5, "start_day": 6, "end_day": 6}
    s3 = {"id": "another", "number": 4, "start_day": 1, "end_day": 3}

    def log(player, kind, text, **details):
        return {"player_key": player, "session_id": "finished", "session": 4,
                "day": 4, "by": "Same Name", "kind": kind, "text": text, **details}

    def link(id, label, kind="place", **details):
        return {"kind": kind, "id": id, "label": label, **details}

    def card(title, *links, **details):
        return {"id": title, "title": title, "lane": "play", "day": 4, "player_visible": True,
                "body": "GM body sentinel", "links": list(links), **details}

    published = card("The bell rang", link("port", "Untrusted link label"))
    in_fog = card("The ship at Hidden Bay", link("bay", "Hidden Bay"))
    secret_pin = card("Behind the Hidden Door", link("port", "Harbor"),
                      link("door", "Hidden Door", kind="pin"))
    hidden_category = card("Crow Hill", link("hill", "Crow Hill"))
    unsupported = card("The Fire Prophet", link("force", "Hidden force name", kind="force"))
    released = card("Broken link to the Harbor", link("port", "Released name", released=True))
    unresolved = card("Unresolved place", link("lost", "Orphaned place name"))
    path = tmp_path / "campaigns.json"
    path.write_text(json.dumps({
        "active_id": "campaign", "campaigns": [{
            "id": "campaign", "name": "GM campaign",
            "sessions": [s1, s2, s3], "clock": {"day": 5},
            "board": {"lanes": [{"id": "play", "title": "GM lane"}],
                      "cards": [published, in_fog, secret_pin, hidden_category, unsupported, released,
                                unresolved, {**card("Private card"), "player_visible": False},
                                {**card("Outside session"), "day": 6}, {**card("Undated card"), "day": None}]},
            "visible_lore_categories": ["ports", "story_pins"],
            "fog": {"enabled": True, "steps": [{"op": "reveal", "kind": "circle",
                                                "radius_km": 300, "points": [[-12, 10]]}]},
            "player_log": [log(a, "roll", "Roll payload"),
                           log(a, "journey", "Place snapshot", feature_id="port"),
                           log(a, "journey", "Hidden Bay", feature_id="bay"),
                           log(a, "roll", "Private roll", private=True),
                           log(b, "note", "Other player's note"),
                           {**log(a, "move", "Different session"), "session_id": "another"},
                           log("", "move", "Legacy record with the same name")]},
        ]}))
    monkeypatch.setattr(campaign_catchup, "build_lore_overlay", lambda _path, **_kw: {
        "features": [
            {"id": "port", "name": "North Harbor", "category": "ports", "lon": -12, "lat": 10},
            {"id": "bay", "name": "Hidden Bay", "category": "ports", "lon": 60, "lat": 10},
            {"id": "hill", "name": "Crow Hill", "category": "mountains", "lon": -12, "lat": 10},
            {"id": "door", "name": "Hidden Door", "category": "story_pins", "lon": -12, "lat": 10},
        ]})

    def read(session="finished", player="", target="campaign"):
        return get_campaign_catchup("fixture", str(tmp_path),
                                    {"campaign": [target], "session": [session], "player": [player]}, {})

    assert read(player=a).status == 404
    campaign.update_campaigns(str(tmp_path), {"action": "end_session", "campaign_id": "campaign"})
    saved = path.read_bytes()
    assert {row["key"] for row in read().body["players"]} == {a, b}
    first = read(player=a)
    assert first.status == 200 and first.cache_control == "no-store"
    assert first.body == {"recipient": "Same Name", "session": 4, "start_day": 3, "end_day": 5,
                          "events": [{"day": 4, "title": "The bell rang", "places": ["North Harbor"]}],
                          "activity": [{"kind": "roll", "day": 4},
                                       {"kind": "journey", "day": 4, "place": "North Harbor"}]}
    assert read(player=b).body["activity"] == [{"kind": "note", "day": 4}]
    assert read(session="later", player=a).body["events"] == []
    assert read(session="later", player=a).body["activity"] == []
    late_player = campaign_invite.catchup_key("c" * 32)
    late_report = campaign_catchup.build(str(tmp_path), "campaign", "finished", late_player,
                                         {late_player: "Tomorrow"})
    assert late_report["events"] == [] and late_report["activity"] == []
    assert read(player="guessed-key").status == 404
    assert read(target="another-campaign").status == 404
    assert path.read_bytes() == saved

    # A later reveal, card publication or card edit cannot add information
    # to what the table was shown at the end of the selected session.
    data = json.loads(saved)
    party = data["campaigns"][0]
    party["revealed_feature_ids"] = ["door"]
    party["board"]["cards"].append(card("New card after the session"))
    next(row for row in party["board"]["cards"] if row["title"] == "Private card")["player_visible"] = True
    path.write_text(json.dumps(data))
    assert read(player=a).body["events"] == first.body["events"]
    party["board"]["cards"][0]["title"] = "Edited later"
    path.write_text(json.dumps(data))
    assert read(player=a).body["events"] == []

    # The current visibility rules can also remove previously shared names.
    party["board"]["cards"][0]["title"] = "The bell rang"
    party["fog"]["steps"] = []
    path.write_text(json.dumps(data))
    report = read(player=a).body
    assert report["events"] == [] and report["activity"] == [{"kind": "roll", "day": 4}]


def test_invitation_receipt_keeps_exact_session_and_non_bearer_identity(tmp_path):
    data = campaign.update_campaigns(str(tmp_path), {"action": "create", "name": "Table"})
    identifier = data["active_id"]
    campaign.update_campaigns(str(tmp_path), {"action": "start_session", "campaign_id": identifier})
    invitation = object.__new__(campaign_invite.Invitation)
    invitation.note = lambda *_: None
    invitation._folder = lambda: tmp_path
    invitation.campaign_id = identifier
    token = "abcdef0123456789" * 2
    invitation._record({"id": token, "name": "A player"}, "journey", "Old place", feature_id="port")
    current = campaign.load_campaigns(str(tmp_path))["campaigns"][0]
    receipt, = current["player_log"]
    assert receipt["player_key"] == campaign_invite.catchup_key(token)
    assert receipt["session_id"] == current["sessions"][0]["id"]
    assert receipt["feature_id"] == "port"
    assert token not in (tmp_path / "campaigns.json").read_text()
