from datetime import date, timedelta

import pytest
from werkzeug.datastructures import MultiDict
from werkzeug.security import generate_password_hash

from app import DATE_FORMAT_ERROR, DATE_ORDER_ERROR, parse_date_range
from database.queries import (
    get_category_breakdown,
    get_recent_expenses,
    get_summary_stats,
)

NOV = {"start": "2026-11-01", "end": "2026-11-30"}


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


def sign_in(client, user_id, name="Asha Rao"):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["user_name"] = name


def page(client, query="", status=200):
    resp = client.get("/profile" + query)
    assert resp.status_code == status
    return resp.data.decode("utf-8")


@pytest.fixture
def ranged(temp_db, user, other_user):
    add_expense(temp_db, user, 100, "2026-10-31", "Food", "row-oct31")
    add_expense(temp_db, user, 200, "2026-11-01", "Bills", "row-nov01")
    add_expense(temp_db, user, 300, "2026-11-15", "Food", "row-nov15")
    add_expense(temp_db, user, 400, "2026-11-30", "Health", "row-nov30")
    add_expense(temp_db, user, 500, "2026-12-01", "Food", "row-dec01")
    add_expense(temp_db, other_user, 9000, "2026-11-15", "Food", "row-other")
    return user


# ------------------------------------------------------------------ #
# Query layer                                                         #
# ------------------------------------------------------------------ #

def test_summary_range_is_inclusive(ranged):
    stats = get_summary_stats(ranged, **NOV)
    assert stats["total_spent"] == 900.0
    assert stats["expense_count"] == 3


@pytest.mark.parametrize(
    "bounds, total, count",
    [({"start": "2026-11-15"}, 1200.0, 3), ({"end": "2026-11-01"}, 300.0, 2)],
)
def test_summary_one_sided(ranged, bounds, total, count):
    stats = get_summary_stats(ranged, **bounds)
    assert stats["total_spent"] == total
    assert stats["expense_count"] == count


def test_month_spent_ignores_range(ranged):
    today = date(2026, 11, 20)
    assert get_summary_stats(ranged, today=today)["month_spent"] == 900.0
    assert get_summary_stats(ranged, today=today, start="2026-11-30")["month_spent"] == 900.0


def test_recent_in_range_newest_first(ranged):
    rows = get_recent_expenses(ranged, **NOV)
    assert [r["description"] for r in rows] == ["row-nov30", "row-nov15", "row-nov01"]


def test_breakdown_in_range(ranged):
    assert get_category_breakdown(ranged, **NOV) == [
        {"category": "Health", "total": 400.0, "percent": round(400 / 900 * 100)},
        {"category": "Food", "total": 300.0, "percent": round(300 / 900 * 100)},
        {"category": "Bills", "total": 200.0, "percent": round(200 / 900 * 100)},
    ]


def test_no_bounds_matches_old_behaviour(ranged):
    assert get_summary_stats(ranged, start=None, end=None) == get_summary_stats(ranged)
    assert get_recent_expenses(ranged, start=None, end=None) == get_recent_expenses(ranged)
    assert get_category_breakdown(ranged, start=None, end=None) == get_category_breakdown(ranged)
    assert get_summary_stats(ranged)["total_spent"] == 1500.0


def test_other_users_expenses_excluded(ranged):
    assert get_summary_stats(ranged, **NOV)["total_spent"] == 900.0
    assert "row-other" not in [r["description"] for r in get_recent_expenses(ranged, **NOV)]
    assert sum(c["total"] for c in get_category_breakdown(ranged, **NOV)) == 900.0


def test_single_day_range(ranged):
    stats = get_summary_stats(ranged, start="2026-11-15", end="2026-11-15")
    assert stats["total_spent"] == 300.0
    assert stats["expense_count"] == 1


def test_empty_range_gives_zero_and_empty(ranged):
    bounds = {"start": "2030-01-01", "end": "2030-12-31"}
    stats = get_summary_stats(ranged, **bounds)
    assert (stats["total_spent"], stats["expense_count"]) == (0.0, 0)
    assert list(get_recent_expenses(ranged, **bounds)) == []
    assert get_category_breakdown(ranged, **bounds) == []


def test_limit_still_applies_with_range(ranged):
    rows = get_recent_expenses(ranged, limit=2, **NOV)
    assert [r["description"] for r in rows] == ["row-nov30", "row-nov15"]


def test_start_and_end_are_keyword_only(ranged):
    with pytest.raises(TypeError):
        get_summary_stats(ranged, None, "2026-11-01")
    with pytest.raises(TypeError):
        get_recent_expenses(ranged, 5, "2026-11-01")
    with pytest.raises(TypeError):
        get_category_breakdown(ranged, "2026-11-01")


def table_counts(temp_db):
    conn = temp_db.get_db()
    try:
        return tuple(
            conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("users", "expenses")
        )
    finally:
        conn.close()


def test_sql_injection_in_bound_is_inert(temp_db, ranged):
    before = table_counts(temp_db)
    evil = "2026-11-01'; DROP TABLE expenses; --"
    # Bound as data, the string is compared as text: it sorts just after
    # "2026-11-01", leaving the 15 Nov, 30 Nov and 1 Dec rows. Nothing is executed.
    assert get_summary_stats(ranged, start=evil)["expense_count"] == 3
    assert table_counts(temp_db) == before


# ------------------------------------------------------------------ #
# parse_date_range                                                    #
# ------------------------------------------------------------------ #

@pytest.mark.parametrize(
    "args, expected",
    [
        ({}, (None, None, None)),
        ({"start": " 2026-11-01 "}, ("2026-11-01", None, None)),
        ({"end": "2026-11-30"}, (None, "2026-11-30", None)),
        ({"start": "", "end": ""}, (None, None, None)),
        ({"start": "2026-11-01", "end": "2026-11-01"}, ("2026-11-01", "2026-11-01", None)),
        ({"start": "2026-11-30", "end": "2026-11-01"}, (None, None, DATE_ORDER_ERROR)),
        ({"start": "01/11/2026"}, (None, None, DATE_FORMAT_ERROR)),
        ({"end": "2026-02-30"}, (None, None, DATE_FORMAT_ERROR)),
        ({"start": "20261101"}, (None, None, DATE_FORMAT_ERROR)),
        ({"start": "2026-W45-1"}, (None, None, DATE_FORMAT_ERROR)),
        ({"start": "2026-1-5"}, (None, None, DATE_FORMAT_ERROR)),  # unpadded
        ({"start": "２０２６-11-01"}, (None, None, DATE_FORMAT_ERROR)),  # non-ASCII digits
        ({"start": "2030-01-01"}, ("2030-01-01", None, None)),  # future is fine
    ],
)
def test_parse_date_range(args, expected):
    assert parse_date_range(MultiDict(args)) == expected


def test_format_error_wins_over_order_error():
    args = MultiDict({"start": "2026-11-30", "end": "bad"})
    assert parse_date_range(args) == (None, None, DATE_FORMAT_ERROR)


# ------------------------------------------------------------------ #
# Route                                                               #
# ------------------------------------------------------------------ #

def test_signed_out_redirects(client):
    resp = client.get("/profile?start=2026-11-01")
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/login")


def test_filtered_page(client, ranged):
    sign_in(client, ranged)
    html = page(client, "?start=2026-11-01&end=2026-11-30")
    assert "₹900.00" in html
    assert ">3<" in html
    assert "01 Nov 2026 – 30 Nov 2026" in html
    assert "₹9,000.00" not in html
    assert "row-oct31" not in html
    assert "row-dec01" not in html
    for desc in ("row-nov01", "row-nov15", "row-nov30"):
        assert desc in html


def test_one_sided_labels(client, ranged):
    sign_in(client, ranged)
    assert "From 15 Nov 2026" in page(client, "?start=2026-11-15")
    assert "Up to 01 Nov 2026" in page(client, "?end=2026-11-01")


@pytest.mark.parametrize(
    "query, message, echoed",
    [
        ("?start=2026-11-30&end=2026-11-01", DATE_ORDER_ERROR, 'value="2026-11-30"'),
        ("?start=01/11/2026", DATE_FORMAT_ERROR, 'value="01/11/2026"'),
    ],
)
def test_errors(client, ranged, query, message, echoed):
    sign_in(client, ranged)
    html = page(client, query, status=400)
    assert message in html
    assert "₹1,500.00" in html  # unfiltered total
    assert echoed in html


def test_error_input_is_escaped(client, ranged):
    sign_in(client, ranged)
    html = page(client, "?start=<script>", status=400)
    assert "&lt;script&gt;" in html
    assert 'value="<script>"' not in html


def test_all_time_active_without_filter(client, ranged):
    sign_in(client, ranged)
    html = page(client)
    assert 'pf-chip pf-chip--active" aria-current="true">All time' in " ".join(html.split())
    assert ">Clear</a>" not in html
    assert "All time" in html


def test_clear_link_with_filter(client, ranged):
    sign_in(client, ranged)
    assert ">Clear</a>" in page(client, "?start=2026-11-01")


def test_preset_hrefs_and_active(client, ranged):
    today = date.today()
    week = f"start={(today - timedelta(days=6)).isoformat()}&amp;end={today.isoformat()}"
    year = f"start={today.replace(month=1, day=1).isoformat()}&amp;end={today.isoformat()}"
    sign_in(client, ranged)
    html = page(client)
    assert week in html
    assert year in html

    active = page(client, "?" + week.replace("&amp;", "&"))
    flat = " ".join(active.split())
    assert 'pf-chip pf-chip--active" aria-current="true">Last 7 days' in flat


def test_filtered_empty_state(client, ranged):
    sign_in(client, ranged)
    html = page(client, "?start=2030-01-01")
    assert "No expenses in this period." in html
    assert "Clear filter" in html
    assert "Add your first expense" not in html


def test_first_run_empty_state_unchanged(client, user):
    sign_in(client, user)
    html = page(client)
    assert "No expenses yet." in html
    assert "No expenses in this period." not in html


def test_tile_order_with_filter_card(client, ranged):
    sign_in(client, ranged)
    html = page(client, "?start=2026-11-01")
    assert html.index("This month") < html.index("Total spent")


# ------------------------------------------------------------------ #
# Access, side effects and escaping                                   #
# ------------------------------------------------------------------ #

def test_stale_session_with_filter_is_cleared(client, user):
    sign_in(client, 999)
    resp = client.get("/profile?start=2026-11-01")
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/login")
    with client.session_transaction() as sess:
        assert dict(sess) == {}


def test_filtered_get_does_not_modify_database(client, temp_db, ranged):
    before = table_counts(temp_db)
    sign_in(client, ranged)
    page(client, "?start=2026-11-01&end=2026-11-30")
    page(client, "?start=bad", status=400)
    assert table_counts(temp_db) == before


def test_sql_injection_in_query_string_is_rejected(client, temp_db, ranged):
    before = table_counts(temp_db)
    sign_in(client, ranged)
    page(client, "?start=2026-11-01%27%3B%20DROP%20TABLE%20expenses%3B--", status=400)
    assert table_counts(temp_db) == before


def test_quote_breakout_is_escaped(client, ranged):
    sign_in(client, ranged)
    html = page(client, '?end="onfocus=x', status=400)
    assert "onfocus=x" not in html.replace("&#34;onfocus=x", "")
    assert 'value=""onfocus' not in html


def test_echoed_input_is_capped(client, ranged):
    sign_in(client, ranged)
    html = page(client, "?start=" + "A" * 500, status=400)
    assert 'value="AAAAAAAAAA"' in html
    assert "A" * 11 not in html


# ------------------------------------------------------------------ #
# Page details                                                        #
# ------------------------------------------------------------------ #

def test_this_month_tile_unaffected_by_filter(client, temp_db, user):
    today = date.today()
    add_expense(temp_db, user, 777, today.isoformat())
    sign_in(client, user)
    old_range = page(client, "?start=2000-01-01&end=2000-12-31")
    assert "₹777.00" in old_range  # the This month tile, though the range is empty
    assert "No expenses in this period." in old_range


def test_empty_values_treated_as_all_time(client, ranged):
    sign_in(client, ranged)
    html = page(client, "?start=&end=")
    assert "₹1,500.00" in html
    assert ">Clear</a>" not in html


def test_form_is_get_and_inputs_optional_and_prefilled(client, ranged):
    sign_in(client, ranged)
    html = page(client, "?start=2026-11-01&end=2026-11-30")
    flat = " ".join(html.split())
    assert '<form method="GET" action="/profile" class="pf-filter-form">' in flat
    assert 'name="start" class="form-input" value="2026-11-01">' in flat
    assert 'name="end" class="form-input" value="2026-11-30">' in flat


def test_custom_range_activates_no_chip(client, ranged):
    sign_in(client, ranged)
    assert "pf-chip--active" not in page(client, "?start=2026-11-01&end=2026-11-30")


def test_last_30_days_href(client, ranged):
    today = date.today()
    sign_in(client, ranged)
    expected = f"start={(today - timedelta(days=29)).isoformat()}&amp;end={today.isoformat()}"
    assert expected in page(client)


def test_category_card_hidden_when_range_empty(client, ranged):
    sign_in(client, ranged)
    assert "Spending by category" in page(client, "?start=2026-11-01")
    assert "Spending by category" not in page(client, "?start=2030-01-01")


def test_filtered_user_without_expenses_gets_period_state(client, user):
    sign_in(client, user)
    html = page(client, "?start=2026-11-01")
    assert "No expenses in this period." in html
    assert "No expenses yet." not in html
