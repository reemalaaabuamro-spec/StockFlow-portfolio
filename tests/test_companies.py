"""One person in several companies, one at a time (ADR 0024)."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.auth import limits
from app.main import app

PASSWORD = "test-pass-123"
OMAR = "omar@x.example.com"
PAGE = {"Origin": "http://127.0.0.1:5173"}


def bearer(answer):
    assert answer.status_code in (200, 201), answer.text
    return {"Authorization": f"Bearer {answer.json()['access_token']}"}


def me(client, headers):
    return client.get("/me", headers=headers).json()


def invite(client, admin, email=OMAR, role="employee"):
    answer = client.post("/invitations", json={"email": email, "role": role}, headers=admin)
    assert answer.status_code == 201, answer.text
    return answer.json()["code"]


def accept(client, code, password=PASSWORD, name="Omar"):
    return client.post("/invitations/accept", json={"code": code, "name": name, "email": OMAR, "password": password})


def login(client, password=PASSWORD, headers=None):
    return client.post("/auth/login", json={"email": OMAR, "password": password}, headers=headers or {})


@pytest.fixture
def two(client, register):
    """Omar runs his own company and works in Noor's."""
    noor = register("Noor", "admin@noor.example.com")
    own = register("Omar's", OMAR)
    joined = bearer(accept(client, invite(client, noor), name="Somebody"))
    return noor, own, joined


def test_an_invitation_adds_a_company_and_keeps_the_account(client, two):
    noor, own, joined = two
    here = me(client, joined)
    assert (here["organization"]["name"], here["role"], here["name"]) == ("Noor", "employee", "Omar's")
    assert [(c["name"], c["role"]) for c in here["companies"]] == [("Noor", "employee"), ("Omar's", "admin")]
    assert me(client, own)["role"] == "admin"  # the first session goes on in its own company
    assert me(client, noor)["companies"] == [{"id": here["organization"]["id"], "name": "Noor", "role": "admin"}]


def test_only_the_password_of_the_account_joins_it(client, register):
    noor = register("Noor", "admin@noor.example.com")
    register("Omar's", OMAR)
    code = invite(client, noor)
    # The admin of Noor has the code as well: it must not be enough to get into Omar's account.
    refused = accept(client, code, "chosen-by-noor-1")
    assert refused.status_code == 401 and "password of that account" in refused.json()["detail"]
    assert login(client, "chosen-by-noor-1").status_code == 401
    assert accept(client, code).status_code == 201  # the invitation was not used up


def test_an_invitation_is_no_way_around_the_limit_on_guesses(client, register):
    noor = register("Noor", "admin@noor.example.com")
    register("Omar's", OMAR)
    code = invite(client, noor)
    assert [accept(client, code, f"wrong-pass-{i}").status_code for i in range(11)] == [401] * 10 + [429]


def test_switching_enters_the_other_company_with_its_role_and_data(client, two):
    _, own, joined = two
    noor_id, own_id = me(client, joined)["organization"]["id"], me(client, own)["organization"]["id"]
    client.post("/warehouses", json={"name": "Mine"}, headers=own)
    assert client.get("/warehouses", headers=joined).json() == []
    assert client.post("/warehouses", json={"name": "X"}, headers=joined).status_code == 403

    switched = bearer(client.post("/auth/switch", json={"company_id": own_id}, headers=joined))

    assert [w["name"] for w in client.get("/warehouses", headers=switched).json()] == ["Mine"]
    assert me(client, bearer(login(client)))["organization"]["id"] == own_id  # the next sign-in goes there too
    client.post("/auth/switch", json={"company_id": noor_id}, headers=switched)
    assert me(client, bearer(login(client)))["organization"]["id"] == noor_id


def test_nobody_switches_to_a_company_they_are_not_in(client, register, two):
    _, own, joined = two
    quds = me(client, register("Quds", "admin@quds.example.com"))["organization"]["id"]
    assert client.post("/auth/switch", json={"company_id": quds}, headers=own).status_code == 404
    noor = me(client, joined)["organization"]["id"]
    admin = bearer(client.post("/auth/login", json={"email": "admin@noor.example.com", "password": PASSWORD}))
    client.delete(f"/members/{me(client, joined)['id']}", headers=admin)
    assert client.post("/auth/switch", json={"company_id": noor}, headers=own).status_code == 404
    assert me(client, bearer(login(client)))["organization"]["name"] == "Omar's"


def test_a_tab_still_showing_the_other_company_cannot_act_in_this_one(two):
    with TestClient(app) as browser:
        assert login(browser, headers=PAGE).status_code == 200
        mine = browser.get("/me").json()
        noor, own = [c["id"] for c in mine["companies"]]
        tab = lambda company: {**PAGE, "X-Expected-User": str(mine["id"]), "X-Expected-Company": str(company)}  # noqa: E731
        assert browser.post("/auth/switch", json={"company_id": own}, headers=tab(noor)).json() == {"token_type": "cookie"}
        assert browser.post("/warehouses", json={"name": "Wrong"}, headers=tab(noor)).status_code == 409
        assert browser.get("/warehouses", headers=tab(own)).json() == []
        assert browser.post("/warehouses", json={"name": "Right"}, headers=tab(own)).status_code == 201


def test_someone_signed_in_makes_another_company(client, register, monkeypatch):
    monkeypatch.setattr(limits, "COMPANIES_PER_PERSON", 2)
    noor = register("Noor", "admin@noor.example.com")
    made = client.post("/companies", json={"name": "Second"}, headers=noor)
    assert made.status_code == 201 and made.json()["role"] == "admin"
    second = bearer(client.post("/auth/switch", json={"company_id": made.json()["id"]}, headers=noor))
    assert me(client, second)["organization"]["name"] == "Second"
    assert [client.post("/companies", json={"name": "X"}, headers=noor).status_code for _ in range(2)] == [201, 429]


def test_accepting_twice_at_once_joins_once(client, register):
    noor = register("Noor", "admin@noor.example.com")
    register("Omar's", OMAR)
    code = invite(client, noor)
    with ThreadPoolExecutor(5) as pool:
        codes = sorted(pool.map(lambda _: accept(client, code).status_code, range(5)))
    assert codes == [201] + [404] * 4
