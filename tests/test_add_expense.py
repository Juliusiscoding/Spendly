"""Tests for Step 7: Add expense (GET/POST /expenses/add).

Written from .claude/specs/07-add-expense.md.
"""
import sqlite3
from datetime import date, timedelta

import pytest
from flask import url_for
from werkzeug.security import generate_password_hash

from database import db
from database.db import CATEGORIES

ERR_REQUIRED = "Amount, category and date are required."
ERR_AMOUNT_NUM = "Amount must be a number greater than 0."
ERR_AMOUNT_RANGE = "Enter an amount up to ₹10,00,00,000 with at most 2 decimals."
ERR_CATEGORY = "Please choose a valid category."
ERR_DATE = "Please enter the date as YYYY-MM-DD."
ERR_DESC = "Description must be 200 characters or fewer."


# ------------------------------------------------------------------ helpers

def _connect():
    conn = sqlite3.connect(db.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _make_user(name="Alice", email="alice@example.com", password="secret123"):
    conn = _connect()
    try:
        cur = conn.execute(
            "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
            (name, email, generate_password_hash(password)),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def _sign_in(client, user_id, name="Alice"):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["user_name"] = name


def _expenses(user_id=None):
    conn = _connect()
    try:
        if user_id is None:
            rows = conn.execute("SELECT * FROM expenses ORDER BY id").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM expenses WHERE user_id = ? ORDER BY id", (user_id,)
            ).fetchall()
        return rows
    finally:
        conn.close()


def _count():
    return len(_expenses())


def _form(**overrides):
    data = {
        "amount": "450.50",
        "category": "Food",
        "date": "2025-03-15",
        "description": "Lunch",
    }
    data.update(overrides)
    return {k: v for k, v in data.items() if v is not None}


def _post(client, **overrides):
    with client.application.test_request_context():
        url = url_for("add_expense")
    return client.post(url, data=_form(**overrides))


def _url(client):
    with client.application.test_request_context():
        return url_for("add_expense")


def _profile_url(client):
    with client.application.test_request_context():
        return url_for("profile")


def _login_url(client):
    with client.application.test_request_context():
        return url_for("login")


def _text(response):
    return response.get_data(as_text=True)


@pytest.fixture
def user_id():
    return _make_user()


@pytest.fixture
def signed_in(client, user_id):
    _sign_in(client, user_id)
    return client


# ------------------------------------------------------------------ GET

class TestGetForm:
    def test_get_signed_in_returns_200_with_form(self, signed_in):
        response = signed_in.get(_url(signed_in))
        body = _text(response)
        assert response.status_code == 200
        assert "Add an expense" in body
        assert 'method="POST"' in body.replace("'", '"') or 'method="post"' in body.lower()
        for field in ("amount", "category", "date", "description"):
            assert f'name="{field}"' in body, f"missing field {field}"

    def test_get_prefills_date_with_today(self, signed_in):
        body = _text(signed_in.get(_url(signed_in)))
        assert date.today().isoformat() in body, "date should default to today"

    def test_get_lists_all_seven_categories(self, signed_in):
        body = _text(signed_in.get(_url(signed_in)))
        for cat in CATEGORIES:
            assert f">{cat}</option>" in body, f"category {cat} missing"
        assert len(CATEGORIES) == 7

    def test_get_has_cancel_link_to_profile(self, signed_in):
        body = _text(signed_in.get(_url(signed_in)))
        assert "Cancel" in body
        assert f'href="{_profile_url(signed_in)}"' in body

    def test_get_does_not_insert_anything(self, signed_in):
        signed_in.get(_url(signed_in))
        assert _count() == 0


# ------------------------------------------------------------------ auth guards

class TestAuthGuards:
    def test_get_signed_out_redirects_to_login(self, client):
        response = client.get(_url(client))
        assert response.status_code == 302
        assert response.headers["Location"].endswith(_login_url(client))

    def test_post_signed_out_redirects_to_login_and_inserts_nothing(self, client, user_id):
        response = _post(client)
        assert response.status_code == 302
        assert response.headers["Location"].endswith(_login_url(client))
        assert _count() == 0

    def test_get_stale_session_deleted_user_redirects_to_login(self, client, user_id):
        _sign_in(client, user_id)
        conn = _connect()
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        conn.commit()
        conn.close()
        response = client.get(_url(client))
        assert response.status_code == 302
        assert response.headers["Location"].endswith(_login_url(client))

    def test_post_stale_session_deleted_user_redirects_and_inserts_nothing(self, client, user_id):
        _sign_in(client, user_id)
        conn = _connect()
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        conn.commit()
        conn.close()
        response = _post(client)
        assert response.status_code == 302
        assert response.headers["Location"].endswith(_login_url(client))
        assert _count() == 0
        with client.session_transaction() as sess:
            assert "user_id" not in sess, "stale session should be cleared"


# ------------------------------------------------------------------ happy path

class TestAddExpenseSuccess:
    def test_valid_post_redirects_to_profile(self, signed_in):
        response = _post(signed_in)
        assert response.status_code == 302
        assert response.headers["Location"].endswith(_profile_url(signed_in))

    def test_valid_post_inserts_row_with_submitted_values(self, signed_in, user_id):
        _post(signed_in, amount="450.50", category="Food", date="2025-03-15",
              description="Lunch")
        rows = _expenses()
        assert len(rows) == 1
        row = rows[0]
        assert row["user_id"] == user_id
        assert row["amount"] == pytest.approx(450.50)
        assert row["category"] == "Food"
        assert row["date"] == "2025-03-15"
        assert row["description"] == "Lunch"

    def test_follow_redirect_shows_flash_and_rupee_amount(self, signed_in):
        response = signed_in.post(
            _url(signed_in), data=_form(), follow_redirects=True
        )
        body = _text(response)
        assert response.status_code == 200
        assert "Expense added." in body
        assert "₹450.50" in body

    def test_flash_not_repeated_on_profile_refresh(self, signed_in):
        signed_in.post(_url(signed_in), data=_form(), follow_redirects=True)
        body = _text(signed_in.get(_profile_url(signed_in)))
        assert "Expense added." not in body
        assert _count() == 1, "refreshing must not resubmit"

    @pytest.mark.parametrize("desc", ["", "   ", None])
    def test_blank_description_stored_as_null(self, signed_in, desc):
        _post(signed_in, description=desc)
        rows = _expenses()
        assert len(rows) == 1
        assert rows[0]["description"] is None

    def test_future_date_allowed(self, signed_in):
        future = (date.today() + timedelta(days=400)).isoformat()
        response = _post(signed_in, date=future)
        assert response.status_code == 302
        assert _expenses()[0]["date"] == future

    @pytest.mark.parametrize("category", CATEGORIES)
    def test_every_category_accepted(self, signed_in, category):
        response = _post(signed_in, category=category)
        assert response.status_code == 302
        assert _expenses()[0]["category"] == category

    @pytest.mark.parametrize("amount,expected", [
        ("0.01", 0.01),
        ("100", 100.0),
        ("12.3", 12.3),
        ("100000000", 100000000.0),
        ("100000000.00", 100000000.0),
    ])
    def test_valid_amount_boundaries_accepted(self, signed_in, amount, expected):
        response = _post(signed_in, amount=amount)
        assert response.status_code == 302, _text(response)
        assert _expenses()[0]["amount"] == pytest.approx(expected)

    def test_whitespace_is_stripped(self, signed_in):
        _post(signed_in, amount="  75.25 ", category=" Bills ",
              date=" 2025-01-02 ", description="  Power  ")
        row = _expenses()[0]
        assert row["amount"] == pytest.approx(75.25)
        assert row["category"] == "Bills"
        assert row["date"] == "2025-01-02"
        assert row["description"] == "Power"

    def test_description_of_exactly_200_chars_accepted(self, signed_in):
        desc = "x" * 200
        response = _post(signed_in, description=desc)
        assert response.status_code == 302
        assert _expenses()[0]["description"] == desc

    def test_new_expense_appears_in_summary_total(self, signed_in):
        _post(signed_in, amount="1000", category="Food")
        _post(signed_in, amount="250.50", category="Food", description="Dinner")
        body = _text(signed_in.get(_profile_url(signed_in)))
        assert "₹1,250.50" in body, "total spent should include both expenses"

    def test_expense_visible_when_in_date_filter_range(self, signed_in):
        _post(signed_in, amount="321.00", date="2025-03-15", description="Inrange")
        with signed_in.application.test_request_context():
            url = url_for("profile")
        body = _text(signed_in.get(url, query_string={
            "start": "2025-03-01", "end": "2025-03-31"}))
        assert "Inrange" in body
        assert "₹321.00" in body


# ------------------------------------------------------------------ validation

VALIDATION_CASES = [
    # id, overrides, expected message
    ("missing-amount", {"amount": ""}, ERR_REQUIRED),
    ("missing-amount-key", {"amount": None}, ERR_REQUIRED),
    ("missing-category", {"category": ""}, ERR_REQUIRED),
    ("missing-category-key", {"category": None}, ERR_REQUIRED),
    ("missing-date", {"date": ""}, ERR_REQUIRED),
    ("missing-date-key", {"date": None}, ERR_REQUIRED),
    ("whitespace-amount", {"amount": "   "}, ERR_REQUIRED),
    ("amount-zero", {"amount": "0"}, ERR_AMOUNT_NUM),
    ("amount-zero-decimal", {"amount": "0.00"}, ERR_AMOUNT_NUM),
    ("amount-negative", {"amount": "-5"}, ERR_AMOUNT_NUM),
    ("amount-text", {"amount": "abc"}, ERR_AMOUNT_NUM),
    ("amount-nan", {"amount": "nan"}, ERR_AMOUNT_NUM),
    ("amount-NaN-case", {"amount": "NaN"}, ERR_AMOUNT_NUM),
    ("amount-inf", {"amount": "inf"}, ERR_AMOUNT_NUM),
    ("amount-neg-inf", {"amount": "-Infinity"}, ERR_AMOUNT_NUM),
    ("amount-3-decimals", {"amount": "12.345"}, ERR_AMOUNT_RANGE),
    ("amount-too-large", {"amount": "100000000.01"}, ERR_AMOUNT_RANGE),
    ("amount-way-too-large", {"amount": "999999999999"}, ERR_AMOUNT_RANGE),
    ("amount-exponent", {"amount": "1e2"}, ERR_AMOUNT_NUM),
    ("amount-plus-sign", {"amount": "+5"}, ERR_AMOUNT_NUM),
    ("amount-overlong", {"amount": "1" * 21}, ERR_AMOUNT_NUM),
    ("category-invalid", {"category": "Gambling"}, ERR_CATEGORY),
    ("category-wrong-case", {"category": "food"}, ERR_CATEGORY),
    ("date-slashes", {"date": "15/03/2025"}, ERR_DATE),
    ("date-us-slashes", {"date": "2025/03/15"}, ERR_DATE),
    ("date-no-padding", {"date": "2025-3-5"}, ERR_DATE),
    ("date-month-13", {"date": "2025-13-01"}, ERR_DATE),
    ("date-feb-30", {"date": "2025-02-30"}, ERR_DATE),
    ("date-text", {"date": "tomorrow"}, ERR_DATE),
    ("date-with-time", {"date": "2025-03-15T10:00"}, ERR_DATE),
    ("description-201-chars", {"description": "x" * 201}, ERR_DESC),
]


class TestValidation:
    @pytest.mark.parametrize(
        "overrides,message",
        [pytest.param(o, m, id=i) for i, o, m in VALIDATION_CASES],
    )
    def test_invalid_input_returns_400_with_message_and_inserts_nothing(
        self, signed_in, overrides, message
    ):
        response = _post(signed_in, **overrides)
        assert response.status_code == 400
        assert message in _text(response), f"expected {message!r}"
        assert _count() == 0, "no row should be inserted on validation error"

    def test_error_shown_in_auth_error_block(self, signed_in):
        body = _text(_post(signed_in, amount="abc"))
        assert 'class="auth-error"' in body
        assert ERR_AMOUNT_NUM in body

    def test_only_one_error_shown_first_failure_wins(self, signed_in):
        # Everything is wrong; the "required" check comes first.
        response = _post(signed_in, amount="", category="Nope", date="bad",
                         description="x" * 300)
        body = _text(response)
        assert response.status_code == 400
        assert ERR_REQUIRED in body
        for other in (ERR_AMOUNT_NUM, ERR_AMOUNT_RANGE, ERR_CATEGORY, ERR_DATE, ERR_DESC):
            assert other not in body

    def test_amount_error_takes_precedence_over_category_and_date(self, signed_in):
        body = _text(_post(signed_in, amount="abc", category="Nope", date="bad"))
        assert ERR_AMOUNT_NUM in body
        assert ERR_CATEGORY not in body
        assert ERR_DATE not in body

    def test_category_error_takes_precedence_over_date_and_description(self, signed_in):
        body = _text(_post(signed_in, category="Nope", date="bad",
                           description="x" * 300))
        assert ERR_CATEGORY in body
        assert ERR_DATE not in body
        assert ERR_DESC not in body

    def test_date_error_takes_precedence_over_description(self, signed_in):
        body = _text(_post(signed_in, date="bad", description="x" * 300))
        assert ERR_DATE in body
        assert ERR_DESC not in body

    def test_typed_values_kept_on_error(self, signed_in):
        response = _post(signed_in, amount="12.345", category="Health",
                         date="2025-06-07", description="Pharmacy run")
        body = _text(response)
        assert response.status_code == 400
        assert "12.345" in body
        assert "2025-06-07" in body
        assert "Pharmacy run" in body

    def test_selected_category_kept_on_error(self, signed_in):
        body = _text(_post(signed_in, amount="abc", category="Health"))
        # The Health option must carry the selected attribute.
        idx = body.index(">Health</option>")
        option_tag = body[body.rfind("<option", 0, idx):idx]
        assert "selected" in option_tag

    def test_submitted_date_not_replaced_by_today_on_error(self, signed_in):
        body = _text(_post(signed_in, amount="abc", date="2020-02-02"))
        assert "2020-02-02" in body

    def test_error_page_still_lists_all_categories(self, signed_in):
        body = _text(_post(signed_in, amount="abc"))
        for cat in CATEGORIES:
            assert f">{cat}</option>" in body


# ------------------------------------------------------------------ security

class TestSecurity:
    def test_user_id_from_form_is_ignored(self, client):
        alice = _make_user("Alice", "alice@example.com")
        bob = _make_user("Bob", "bob@example.com")
        _sign_in(client, alice, "Alice")
        response = _post(client, user_id=str(bob))
        assert response.status_code == 302
        assert len(_expenses(alice)) == 1
        assert len(_expenses(bob)) == 0

    def test_nonexistent_user_id_in_form_is_ignored(self, signed_in, user_id):
        response = _post(signed_in, user_id="99999")
        assert response.status_code == 302
        assert len(_expenses(user_id)) == 1

    def test_error_page_escapes_description_html(self, signed_in):
        payload = "<script>alert('xss')</script>"
        body = _text(_post(signed_in, amount="abc", description=payload))
        assert payload not in body, "raw script tag must not be echoed"
        assert "&lt;script&gt;" in body

    def test_error_page_escapes_amount_and_date_html(self, signed_in):
        payload = '"><img src=x onerror=alert(1)>'
        body = _text(_post(signed_in, amount=payload, date=payload))
        assert payload not in body
        assert "<img src=x" not in body

    def test_sql_injection_in_description_stored_literally(self, signed_in, user_id):
        payload = "'); DROP TABLE expenses; --"
        response = _post(signed_in, description=payload)
        assert response.status_code == 302
        rows = _expenses()
        assert len(rows) == 1
        assert rows[0]["description"] == payload

    def test_sql_injection_in_category_rejected(self, signed_in):
        response = _post(signed_in, category="Food' OR '1'='1")
        assert response.status_code == 400
        assert ERR_CATEGORY in _text(response)
        assert _count() == 0


# ------------------------------------------------------------------ DB side effects

class TestDatabaseEffects:
    def test_each_post_creates_exactly_one_row(self, signed_in):
        _post(signed_in)
        assert _count() == 1
        _post(signed_in, amount="10", description="Second")
        assert _count() == 2

    def test_other_users_expenses_unaffected(self, client):
        alice = _make_user("Alice", "alice@example.com")
        bob = _make_user("Bob", "bob@example.com")
        conn = _connect()
        conn.execute(
            "INSERT INTO expenses (user_id, amount, category, date, description) "
            "VALUES (?, ?, ?, ?, ?)",
            (bob, 99.0, "Bills", "2025-01-01", "Bob's bill"),
        )
        conn.commit()
        conn.close()

        _sign_in(client, alice, "Alice")
        _post(client)

        assert len(_expenses(alice)) == 1
        bob_rows = _expenses(bob)
        assert len(bob_rows) == 1
        assert bob_rows[0]["amount"] == pytest.approx(99.0)
        assert bob_rows[0]["description"] == "Bob's bill"

    def test_other_users_profile_does_not_show_new_expense(self, client):
        alice = _make_user("Alice", "alice@example.com")
        bob = _make_user("Bob", "bob@example.com")
        _sign_in(client, alice, "Alice")
        _post(client, amount="777.77", description="AliceOnlyItem")

        _sign_in(client, bob, "Bob")
        body = _text(client.get(_profile_url(client)))
        assert "AliceOnlyItem" not in body
        assert "₹777.77" not in body

    def test_amount_stored_as_two_decimal_value(self, signed_in):
        _post(signed_in, amount="0.10")
        assert _expenses()[0]["amount"] == pytest.approx(0.10)

    def test_date_stored_as_iso_string(self, signed_in):
        _post(signed_in, date="2024-02-29")
        assert _expenses()[0]["date"] == "2024-02-29"

    def test_get_with_query_params_does_not_insert(self, signed_in):
        signed_in.get(_url(signed_in), query_string=_form())
        assert _count() == 0


def test_session_cookie_is_samesite_lax(app):
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"


def test_description_maxlength_matches_server_limit(signed_in):
    body = _text(signed_in.get("/expenses/add"))
    assert 'maxlength="200"' in body
