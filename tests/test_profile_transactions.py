import pytest
from werkzeug.security import generate_password_hash

from app import _profile_transactions
from database.queries import get_recent_expenses


def _insert_user(temp_db, name, email):
    conn = temp_db.get_db()
    try:
        cur = conn.execute(
            "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
            (name, email, generate_password_hash("supersecret")),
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


def test_only_given_users_rows_returned(temp_db, user, other_user):
    add_expense(temp_db, user, 100, "2020-01-01", description="mine")
    add_expense(temp_db, other_user, 999, "2020-01-02", description="theirs")

    rows = get_recent_expenses(user)

    assert [r["description"] for r in rows] == ["mine"]


def test_default_limit_is_five(temp_db, user):
    for day in range(1, 9):
        add_expense(temp_db, user, day, f"2020-01-{day:02d}")

    assert len(get_recent_expenses(user)) == 5


def test_custom_limit(temp_db, user):
    for day in range(1, 5):
        add_expense(temp_db, user, day, f"2020-01-{day:02d}")

    assert len(get_recent_expenses(user, limit=2)) == 2


def test_newest_date_first(temp_db, user):
    add_expense(temp_db, user, 1, "2020-01-05")
    add_expense(temp_db, user, 2, "2020-03-01")
    add_expense(temp_db, user, 3, "2020-02-10")

    dates = [r["date"] for r in get_recent_expenses(user)]

    assert dates == ["2020-03-01", "2020-02-10", "2020-01-05"]


def test_same_date_later_insert_first(temp_db, user):
    add_expense(temp_db, user, 1, "2020-01-05", description="first")
    add_expense(temp_db, user, 2, "2020-01-05", description="second")

    descriptions = [r["description"] for r in get_recent_expenses(user)]

    assert descriptions == ["second", "first"]


def test_empty_for_user_without_expenses(temp_db, user, other_user):
    add_expense(temp_db, other_user, 50, "2020-01-01")

    assert list(get_recent_expenses(user)) == []


def test_profile_transactions_formats_rows(temp_db, user):
    add_expense(temp_db, user, 250.5, "2020-01-15", category="Bills", description="Electricity")

    result = _profile_transactions(user)

    assert result == {
        "recent_expenses": [
            {
                "display_date": "15 Jan 2020",
                "category": "Bills",
                "description": "Electricity",
                "amount": 250.5,
            }
        ]
    }


def test_profile_transactions_empty(temp_db, user):
    assert _profile_transactions(user) == {"recent_expenses": []}
