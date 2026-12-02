import pytest

import app as app_module
import machines
import report
import storage


@pytest.fixture
def client():
    storage.reset_memory()
    app_module.app.config["TESTING"] = True
    c = app_module.app.test_client()
    login(c)
    return c


@pytest.fixture
def anon():
    storage.reset_memory()
    return app_module.app.test_client()


def login(c, name="sara", apartment="b12", code="1234", theme=None):
    data = {"name": name, "apartment": apartment, "code": code}
    if theme:
        data["theme"] = theme
    return c.post("/login", data=data)


def start(c, machine, minutes, room="basement"):
    return c.post(f"/api/rooms/{room}/machines/{machine}/start", json={"minutes": minutes})


# ---------- login ----------


def test_pages_require_login(anon):
    res = anon.get("/")
    assert res.status_code == 302 and res.headers["Location"].endswith("/login")
    assert anon.get("/api/rooms/basement").status_code == 401
    assert anon.get("/health").status_code == 200  # probes stay public


def test_login_page_renders(anon):
    res = anon.get("/login")
    assert res.status_code == 200
    assert b"SpinSpot" in res.data and b"Your colour" in res.data


def test_wrong_code_rejected(anon):
    res = login(anon, code="0000")
    assert res.status_code == 401
    assert b"Wrong residence code" in res.data
    assert anon.get("/api/rooms/basement").status_code == 401


def test_bad_apartment_rejected(anon):
    assert login(anon, apartment="12B!").status_code == 401


def test_login_then_logout(anon):
    assert login(anon).status_code == 302
    page = anon.get("/").data
    assert b"Sara" in page
    anon.post("/logout")
    assert anon.get("/").status_code == 302


# ---------- colour ----------


def test_colour_chosen_at_login(anon):
    login(anon, theme="blue")
    assert b'data-theme="blue"' in anon.get("/").data


def test_default_colour_is_pink(client):
    assert b'data-theme="pink"' in client.get("/").data


def test_switch_colour(client):
    assert client.post("/theme", json={"theme": "blue"}).status_code == 200
    assert b'data-theme="blue"' in client.get("/").data
    assert client.post("/theme", json={"theme": "purple"}).status_code == 400


@pytest.mark.parametrize("theme", ["pink", "blue", "green", "none"])
def test_every_colour_can_be_chosen(anon, theme):
    login(anon, theme=theme)
    assert f'data-theme="{theme}"'.encode() in anon.get("/").data
    assert anon.post("/theme", json={"theme": theme}).status_code == 200


def test_login_offers_four_colours(anon):
    page = anon.get("/login").data
    for label in (b"Pink", b"Blue", b"Green", b"No colour"):
        assert label in page


def test_unknown_colour_ignored_at_login(anon):
    login(anon, theme="purple")
    assert b'data-theme="pink"' in anon.get("/").data


def test_colour_kept_after_logout(anon):
    login(anon, theme="blue")
    anon.post("/logout")
    assert b'data-theme="blue"' in anon.get("/login").data


# ---------- machines ----------


def test_machine_numbering():
    names = [m["name"] for m in machines.machines_of("basement")]
    assert names == [
        "Washer #1", "Washer #2", "Washer #3", "Washer #4",
        "Dryer #5", "Dryer #6", "Dryer #7",
    ]  # fmt: skip


def test_all_machines_available_at_start(client):
    data = client.get("/api/rooms/basement").get_json()
    assert len(data["machines"]) == 7
    assert all(m["available"] for m in data["machines"])


def test_start_machine(client):
    res = start(client, "washer-2", 45)
    assert res.status_code == 200
    washer = next(m for m in res.get_json()["machines"] if m["id"] == "washer-2")
    assert not washer["available"]
    assert 44 * 60 < washer["remaining_seconds"] <= 45 * 60
    assert washer["program"] == "Normal"
    assert washer["started_by_name"] == "Sara" and washer["mine"] is True


def test_cannot_start_running_machine(client):
    assert start(client, "dryer-5", 60).status_code == 200
    assert start(client, "dryer-5", 60).status_code == 409


def test_rooms_are_independent(client):
    start(client, "washer-1", 30)
    ground = client.get("/api/rooms/ground").get_json()["machines"]
    assert all(m["available"] for m in ground)


def test_invalid_program_rejected(client):
    assert start(client, "washer-1", 7).status_code == 400
    assert start(client, "washer-1", 40).status_code == 400  # dryer program on a washer


def test_unknown_room_or_machine(client):
    assert client.get("/api/rooms/attic").status_code == 404
    assert start(client, "washer-99", 30).status_code == 404


def test_only_owner_can_free_machine(client):
    start(client, "washer-1", 30)
    other = app_module.app.test_client()
    login(other, name="tom", apartment="a3")
    assert other.get("/api/rooms/basement").get_json()["machines"][0]["mine"] is False
    assert other.post("/api/rooms/basement/machines/washer-1/stop").status_code == 403
    assert client.post("/api/rooms/basement/machines/washer-1/stop").status_code == 200


# ---------- usage report ----------


def test_report_counts_hours():
    cycles = [{"room": "basement", "hour": 19, "minutes": 45}] * 5 + [
        {"room": "basement", "hour": 9, "minutes": 30},
        {"room": "ground", "hour": 12, "minutes": 30},
    ]
    data = report.build(cycles, machines.ROOMS)
    basement = data["rooms"]["basement"]
    assert basement["total_cycles"] == 6
    assert basement["busiest_hour"] == 19
    assert 19 not in basement["quiet_hours"] and len(basement["quiet_hours"]) == 3
    assert data["rooms"]["ground"]["total_cycles"] == 1


def test_report_empty():
    data = report.build([], machines.ROOMS)
    assert data["rooms"]["basement"]["total_cycles"] == 0
    assert data["rooms"]["basement"]["busiest_hour"] is None


def test_started_cycles_feed_the_report(client):
    start(client, "washer-1", 30)
    start(client, "dryer-5", 60)
    usage = client.get("/api/rooms/basement/usage").get_json()
    assert usage["total_cycles"] == 2
    assert b"Best time to come" in client.get("/").data


def test_reporter_job_saves_report(client):
    import reporter

    start(client, "washer-1", 30)
    assert reporter.main() == 0
    assert storage.load_report()["rooms"]["basement"]["total_cycles"] == 1


# ---------- misc ----------


def test_health(client):
    assert client.get("/health").get_json() == {"status": "ok"}


def test_home_page(client):
    res = client.get("/")
    assert res.status_code == 200
    assert b"Room Status" in res.data and b"Washers" in res.data and b"Dryers" in res.data
