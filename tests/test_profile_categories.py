from datetime import date

import pytest
from werkzeug.security import generate_password_hash

from app import _profile_categories
from database.queries import get_category_breakdown

TODAY = date.today().isoformat()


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


def test_breakdown_sorted_by_total_with_percentages(temp_db, user):
    add_expense(temp_db, user, 300, TODAY, "Food")
    add_expense(temp_db, user, 100, TODAY, "Food")
    add_expense(temp_db, user, 600, TODAY, "Bills")

    assert get_category_breakdown(user) == [
        {"category": "Bills", "total": 600.0, "percent": 60},
        {"category": "Food", "total": 400.0, "percent": 40},
    ]


def test_equal_totals_ordered_by_name(temp_db, user):
    add_expense(temp_db, user, 50, TODAY, "Other")
    add_expense(temp_db, user, 50, TODAY, "Health")

    assert get_category_breakdown(user) == [
        {"category": "Health", "total": 50.0, "percent": 50},
        {"category": "Other", "total": 50.0, "percent": 50},
    ]


def test_empty_for_user_without_expenses(temp_db, user):
    assert get_category_breakdown(user) == []


def test_other_users_expenses_excluded(temp_db, user, other_user):
    add_expense(temp_db, user, 200, TODAY, "Food")
    add_expense(temp_db, other_user, 800, TODAY, "Bills")
    add_expense(temp_db, other_user, 500, TODAY, "Food")

    assert get_category_breakdown(user) == [
        {"category": "Food", "total": 200.0, "percent": 100},
    ]


def test_percent_is_int(temp_db, user):
    add_expense(temp_db, user, 1, TODAY, "Food")
    add_expense(temp_db, user, 2, TODAY, "Bills")

    for row in get_category_breakdown(user):
        assert type(row["percent"]) is int


def test_profile_categories_wraps_list(temp_db, user):
    add_expense(temp_db, user, 300, TODAY, "Food")

    assert _profile_categories(user) == {
        "categories": [{"category": "Food", "total": 300.0, "percent": 100}]
    }


def test_profile_categories_empty(temp_db, user):
    assert _profile_categories(user) == {"categories": []}
