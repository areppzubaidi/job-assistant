CREDS = {"email": "Arepp@Example.com", "password": "a-long-enough-password"}


def test_register_login_me_logout(client):
    r = client.post("/auth/register", json=CREDS)
    assert r.status_code == 201
    assert r.json()["email"] == "arepp@example.com"

    assert client.get("/auth/me").status_code == 200

    client.post("/auth/logout")
    assert client.get("/auth/me").status_code == 401

    r = client.post("/auth/login", json=CREDS)
    assert r.status_code == 200
    assert client.get("/auth/me").json()["email"] == "arepp@example.com"


def test_duplicate_email_rejected(client):
    assert client.post("/auth/register", json=CREDS).status_code == 201
    assert client.post("/auth/register", json=CREDS).status_code == 409


def test_wrong_password_rejected(client):
    client.post("/auth/register", json=CREDS)
    bad = {**CREDS, "password": "totally-wrong-password"}
    assert client.post("/auth/login", json=bad).status_code == 401


def test_short_password_rejected(client):
    r = client.post("/auth/register", json={**CREDS, "password": "short"})
    assert r.status_code == 422


def test_me_requires_auth(client):
    assert client.get("/auth/me").status_code == 401


def test_tampered_cookie_rejected(client):
    client.cookies.set("session", "not-a-valid-token")
    assert client.get("/auth/me").status_code == 401
