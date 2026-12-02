from datetime import date

import pytest
from werkzeug.security import generate_password_hash

from app import _profile_summary
from database.queries import get_summary_stats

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


@pytest.fixture
def seeded(temp_db, user, other_user):
    add_expense(temp_db, user, 100, TODAY)
    add_expense(temp_db, user, 250.5, TODAY)
    add_expense(temp_db, user, 1000, "2020-01-15")
    add_expense(temp_db, other_user, 5000, TODAY)
    return user


def test_summary_stats_current_month(seeded):
    stats = get_summary_stats(seeded)
    assert stats == {
        "total_spent": 1350.5,
        "month_spent": 350.5,
        "expense_count": 3,
    }


def test_summary_stats_with_explicit_today(seeded):
    stats = get_summary_stats(seeded, today=date(2020, 1, 20))
    assert stats["month_spent"] == 1000.0
    assert stats["total_spent"] == 1350.5
    assert stats["expense_count"] == 3


def test_summary_stats_no_expenses(user):
    stats = get_summary_stats(user)
    assert stats == {"total_spent": 0.0, "month_spent": 0.0, "expense_count": 0}
    assert isinstance(stats["total_spent"], float)
    assert isinstance(stats["month_spent"], float)
    assert isinstance(stats["expense_count"], int)


def test_same_month_different_year_not_counted(temp_db, user):
    add_expense(temp_db, user, 300, "2025-03-10")
    add_expense(temp_db, user, 700, "2024-03-10")
    stats = get_summary_stats(user, today=date(2025, 3, 31))
    assert stats["month_spent"] == 300.0
    assert stats["total_spent"] == 1000.0
    assert stats["expense_count"] == 2


def test_profile_summary_keys(seeded):
    summary = _profile_summary(seeded)
    assert set(summary) == {"total_spent", "month_spent", "expense_count"}
    assert summary["total_spent"] == 1350.5
    assert summary["month_spent"] == 350.5
    assert summary["expense_count"] == 3
