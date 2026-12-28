"""Copy library music to a drive: destinations, selection, plan, streamed copy."""


def test_destination_refuses_library_folders(client):
    for root in ("incoming", "music", "removed"):
        r = client.get("/fs/space", params={"root": root, "path": ""})
        assert r.status_code == 400 and r.json()["error"]["kind"] == "not_a_copy_destination"


def test_media_folder_not_on_a_drive_is_refused(client, roots):
    (roots.path("media") / "KINGSTON").mkdir()          # same filesystem as the media root in tests
    r = client.get("/fs/space", params={"root": "media", "path": "KINGSTON"})
    assert r.status_code == 400 and r.json()["error"]["kind"] == "not_on_a_drive"


def test_the_media_root_itself_is_never_a_drive(client, on_drive):
    r = client.get("/fs/space", params={"root": "media", "path": ""})
    assert r.status_code == 400 and r.json()["error"]["kind"] == "not_on_a_drive"


def test_media_folder_on_a_drive_reports_free_space(client, roots, on_drive):
    (roots.path("media") / "KINGSTON").mkdir()
    r = client.get("/fs/space", params={"root": "media", "path": "KINGSTON"})
    assert r.status_code == 200 and r.json()["free"] > 0


def test_targets_need_no_drive(client, roots):
    (roots.settings.targets_dir / "backup").mkdir()
    assert client.get("/fs/space", params={"root": "target:backup", "path": ""}).status_code == 200


def test_mkdir_creates_one_folder_and_refuses_existing(client, roots, on_drive):
    (roots.path("media") / "K").mkdir()
    r = client.post("/fs/mkdir", json={"root": "media", "path": "K", "name": "MUSIC"})
    assert r.status_code == 200 and r.json() == {"root": "media", "path": "K/MUSIC"}
    assert (roots.path("media") / "K" / "MUSIC").is_dir()
    again = client.post("/fs/mkdir", json={"root": "media", "path": "K", "name": "MUSIC"})
    assert again.status_code == 409


def test_mkdir_name_cannot_escape(client, roots, on_drive):
    (roots.path("media") / "K").mkdir()
    client.post("/fs/mkdir", json={"root": "media", "path": "K", "name": "../../evil"})
    assert not (roots.path("media").parent / "evil").exists()
    assert not (roots.path("media").parent.parent / "evil").exists()


def test_mkdir_refused_outside_copy_destinations(client, roots):
    r = client.post("/fs/mkdir", json={"root": "music", "path": "", "name": "X"})
    assert r.status_code == 400 and not (roots.path("music") / "X").exists()
