from datetime import date

import pytest
from werkzeug.security import check_password_hash, generate_password_hash

from database.queries import email_in_use, get_user_by_id

TODAY = date.today().isoformat()
PASSWORD = "supersecret"


def _insert_user(temp_db, name, email, password=PASSWORD):
    conn = temp_db.get_db()
    try:
        cur = conn.execute(
            "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
            (name, email, generate_password_hash(password)),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


@pytest.fixture
def user(temp_db):
    return _insert_user(temp_db, "Asha Rao", "asha@example.com")


@pytest.fixture
def other_user(temp_db):
    return _insert_user(temp_db, "Ravi Kumar", "ravi@example.com")


def add_expense(temp_db, user_id, amount, day, category="Food", description=""):
    conn = temp_db.get_db()
    try:
        conn.execute(
            "INSERT INTO expenses (user_id, amount, category, date, description) "
            "VALUES (?, ?, ?, ?, ?)",
            (user_id, amount, category, day, description),
        )
        conn.commit()
    finally:
        conn.close()


def sign_in(client, user_id, name="Asha Rao"):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["user_name"] = name


def session_data(client):
    with client.session_transaction() as sess:
        return dict(sess)


def user_row(temp_db, user_id):
    conn = temp_db.get_db()
    try:
        return conn.execute(
            "SELECT name, email, password_hash FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    finally:
        conn.close()


def stored_hash(temp_db, user_id):
    return user_row(temp_db, user_id)["password_hash"]


# ------------------------------------------------------------------ #
# Query helpers owned by the main section                             #
# ------------------------------------------------------------------ #

def test_get_user_by_id(user):
    row = get_user_by_id(user)
    assert row["name"] == "Asha Rao"
    assert row["email"] == "asha@example.com"
    assert "password_hash" not in row.keys()
    assert get_user_by_id(999) is None


def test_email_in_use(user, other_user):
    assert email_in_use("asha@example.com", user) is False
    assert email_in_use("ravi@example.com", user) is True
    assert email_in_use("nobody@example.com", user) is False


# ------------------------------------------------------------------ #
# Category breakdown on the page                                      #
# ------------------------------------------------------------------ #

def test_breakdown_card_on_page(client, temp_db, user):
    add_expense(temp_db, user, 600, TODAY, category="Bills")
    add_expense(temp_db, user, 400, TODAY, category="Food")
    sign_in(client, user)
    html = client.get("/profile").data.decode("utf-8")
    assert "Spending by category" in html
    assert "pf-bar--amber" in html
    assert "width: 60%" in html
    assert "₹600.00" in html


def test_breakdown_card_absent_without_expenses(client, user):
    sign_in(client, user)
    html = client.get("/profile").data.decode("utf-8")
    assert "Spending by category" not in html


def test_settings_forms_prefilled(client, user):
    sign_in(client, user)
    html = client.get("/profile").data.decode("utf-8")
    assert 'action="/profile/details"' in html
    assert 'action="/profile/password"' in html
    assert 'value="Asha Rao"' in html
    assert 'value="asha@example.com"' in html


# ------------------------------------------------------------------ #
# POST /profile/details                                               #
# ------------------------------------------------------------------ #

def post_details(client, **data):
    form = {"name": "Asha Rao", "email": "asha@example.com", **data}
    return client.post("/profile/details", data=form)


def test_details_signed_out_redirects(client, user):
    resp = post_details(client)
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/login")


def test_details_stale_session(client, user):
    sign_in(client, 999)
    resp = post_details(client)
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/login")
    assert session_data(client) == {}


def test_details_success(client, temp_db, user):
    sign_in(client, user)
    resp = post_details(client, name="  New Name ", email=" ASHA.NEW@Example.com ")
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/profile")

    row = user_row(temp_db, user)
    assert row["name"] == "New Name"
    assert row["email"] == "asha.new@example.com"
    assert session_data(client)["user_name"] == "New Name"

    html = client.get("/profile").data.decode("utf-8")
    assert "Your details have been updated." in html
    assert "Hi, New Name" in html


def test_details_same_email_ok(client, temp_db, user):
    sign_in(client, user)
    resp = post_details(client, name="Asha R")
    assert resp.status_code == 302
    assert user_row(temp_db, user)["name"] == "Asha R"


@pytest.mark.parametrize(
    "name, email, message",
    [
        ("", "asha@example.com", "Name and email are required."),
        ("Asha Rao", "", "Name and email are required."),
        ("Asha Rao", "not-an-email", "Please enter a valid email address."),
        ("Asha Rao", "ravi@example.com", "An account with that email already exists."),
    ],
)
def test_details_validation(client, temp_db, user, other_user, name, email, message):
    sign_in(client, user)
    resp = post_details(client, name=name, email=email)
    assert resp.status_code == 400
    html = resp.data.decode("utf-8")
    assert message in html
    assert f'value="{email}"' in html
    row = user_row(temp_db, user)
    assert (row["name"], row["email"]) == ("Asha Rao", "asha@example.com")


def test_details_get_not_allowed(client, user):
    sign_in(client, user)
    assert client.get("/profile/details").status_code == 405


# ------------------------------------------------------------------ #
# POST /profile/password                                              #
# ------------------------------------------------------------------ #

def post_password(client, **data):
    form = {
        "current_password": PASSWORD,
        "new_password": "newsecret123",
        "confirm_password": "newsecret123",
        **data,
    }
    return client.post("/profile/password", data=form)


def test_password_signed_out_redirects(client, user):
    resp = post_password(client)
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/login")


def test_password_stale_session(client, user):
    sign_in(client, 999)
    resp = post_password(client)
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/login")
    assert session_data(client) == {}


def test_password_success(client, temp_db, user):
    sign_in(client, user)
    resp = post_password(client)
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/profile")
    assert check_password_hash(stored_hash(temp_db, user), "newsecret123")
    assert "Your password has been changed." in client.get("/profile").data.decode("utf-8")

    client.get("/logout")
    old = client.post("/login", data={"email": "asha@example.com", "password": PASSWORD})
    assert old.status_code == 401
    new = client.post("/login", data={"email": "asha@example.com", "password": "newsecret123"})
    assert new.status_code == 302


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"current_password": ""}, "All password fields are required."),
        ({"confirm_password": ""}, "All password fields are required."),
        ({"new_password": "short1", "confirm_password": "short1"},
         "New password must be at least 8 characters."),
        ({"confirm_password": "different123"}, "New passwords do not match."),
        ({"current_password": "wrongpass99"}, "Current password is incorrect."),
        ({"new_password": PASSWORD, "confirm_password": PASSWORD},
         "New password must be different from your current password."),
    ],
)
def test_password_validation(client, temp_db, user, overrides, message):
    before = stored_hash(temp_db, user)
    sign_in(client, user)
    resp = post_password(client, **overrides)
    assert resp.status_code == 400
    html = resp.data.decode("utf-8")
    assert message in html
    assert stored_hash(temp_db, user) == before
    submitted = {"current_password": PASSWORD, "new_password": "newsecret123",
                 "confirm_password": "newsecret123", **overrides}
    for value in submitted.values():
        if value:
            assert value not in html


def test_short_demo_password_can_be_changed(client, temp_db):
    demo = _insert_user(temp_db, "Demo User", "demo@example.com", password="demo123")
    sign_in(client, demo, "Demo User")
    resp = post_password(client, current_password="demo123")
    assert resp.status_code == 302
    assert check_password_hash(stored_hash(temp_db, demo), "newsecret123")
