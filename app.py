import os
import re
import sqlite3
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from functools import wraps

from flask import Flask, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from database.db import CATEGORIES, get_db, init_db, seed_db
from database.queries import (
    add_expense as insert_expense,
    email_in_use,
    get_category_breakdown,
    get_password_hash,
    get_recent_expenses,
    get_summary_stats,
    get_user_by_id,
    update_password,
    update_user_details,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-only-change-me")
# Lax stops other sites from sending the session cookie with cross-site POSTs.
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024  # forms here are tiny

init_db()
seed_db()

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DUPLICATE_EMAIL_ERROR = "An account with that email already exists."
INVALID_LOGIN_ERROR = "Invalid email or password."
DATE_FORMAT_ERROR = "Please enter dates as YYYY-MM-DD."
DATE_ORDER_ERROR = "Start date must be on or before end date."
ISO_DATE = "%Y-%m-%d"
ISO_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
DISPLAY_DATE = "%d %b %Y"
MAX_ECHO_LEN = 10  # longest valid date; caps what a bad filter echoes back


# ------------------------------------------------------------------ #
# Helpers                                                             #
# ------------------------------------------------------------------ #

def login_required(view):
    """Redirect to the login page unless someone is signed in."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def format_inr(amount):
    """Format an amount as rupees with Indian digit grouping, e.g. 1,23,456.50."""
    integer, decimals = f"{float(amount):.2f}".split(".")
    if len(integer) > 3:
        head, tail = integer[:-3], integer[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        integer = ",".join(groups + [tail])
    return f"₹{integer}.{decimals}"


app.add_template_filter(format_inr, "inr")


def _initials(name):
    parts = name.split()
    if not parts:
        return "?"
    return "".join(part[0] for part in parts[:2]).upper()


def _parse_iso(value):
    """Parse a strict YYYY-MM-DD string to an ISO string; empty gives None.

    Raises ValueError for anything else. The regex rejects forms strptime would
    accept, such as unpadded "2026-1-5" or non-ASCII digits.
    """
    if not value:
        return None
    if not ISO_DATE_RE.fullmatch(value):
        raise ValueError(value)
    return datetime.strptime(value, ISO_DATE).date().isoformat()


def parse_date_range(args):
    """Read optional start/end (YYYY-MM-DD) from query args.

    Returns (start, end, error): ISO strings or None for an open side, and an error
    message or None. On error both dates are None.
    """
    try:
        start = _parse_iso(args.get("start", "").strip())
        end = _parse_iso(args.get("end", "").strip())
    except ValueError:
        return None, None, DATE_FORMAT_ERROR

    # Strict ISO strings compare in date order.
    if start and end and start > end:
        return None, None, DATE_ORDER_ERROR
    return start, end, None


def _date_presets(today):
    """Quick date ranges for the profile filter, relative to today.

    No preset may be labelled "This month": that phrase is reserved for the tile.
    """
    ranges = [
        ("Last 7 days", today - timedelta(days=6), today),
        ("Last 30 days", today - timedelta(days=29), today),
        ("This year", today.replace(month=1, day=1), today),
    ]
    presets = [
        {"label": label, "start": start.isoformat(), "end": end.isoformat()}
        for label, start, end in ranges
    ]
    presets.append({"label": "All time", "start": None, "end": None})
    return presets


def _display_date(iso):
    """Format an ISO date string (YYYY-MM-DD) as e.g. "04 Dec 2026"."""
    return datetime.strptime(iso, ISO_DATE).strftime(DISPLAY_DATE)


def _range_label(start, end):
    if start and end:
        return f"{_display_date(start)} – {_display_date(end)}"
    if start:
        return f"From {_display_date(start)}"
    if end:
        return f"Up to {_display_date(end)}"
    return "All time"


# ------------------------------------------------------------------ #
# Profile data                                                        #
# ------------------------------------------------------------------ #

# ==== BEGIN: transaction history (subagent 1) ====
def _profile_transactions(user_id, start=None, end=None):
    recent_expenses = [
        {
            "display_date": _display_date(row["date"]),
            "category": row["category"],
            "description": row["description"],
            "amount": row["amount"],
        }
        for row in get_recent_expenses(user_id, start=start, end=end)
    ]
    return {"recent_expenses": recent_expenses}
# ==== END: transaction history ====


# ==== BEGIN: summary stats (subagent 2) ====
def _profile_summary(user_id, start=None, end=None):
    stats = get_summary_stats(user_id, start=start, end=end)
    return {
        "total_spent": stats["total_spent"],
        "month_spent": stats["month_spent"],
        "expense_count": stats["expense_count"],
    }
# ==== END: summary stats ====


# ==== BEGIN: category breakdown (subagent 3) ====
def _profile_categories(user_id, start=None, end=None):
    return {"categories": get_category_breakdown(user_id, start=start, end=end)}
# ==== END: category breakdown ====


def _profile_filter(start=None, end=None):
    """Template context for the date-filter card."""
    presets = [
        dict(p, active=(p["start"] == start and p["end"] == end))
        for p in _date_presets(date.today())
    ]
    return {
        "filter_start": start or "",
        "filter_end": end or "",
        "filter_active": bool(start or end),
        "filter_error": None,
        "range_label": _range_label(start, end),
        "presets": presets,
    }


def _render_profile(user_id, status=200, start=None, end=None, **form_state):
    """Render profile.html for user_id, or return None if the user no longer exists.

    start/end (ISO strings or None) narrow the totals, breakdown and recent list.
    """
    user = get_user_by_id(user_id)
    if user is None:
        return None

    context = {
        "user": user,
        "initials": _initials(user["name"]),
        "member_since": datetime.strptime(user["created_at"][:10], ISO_DATE).strftime("%B %Y"),
        "form_name": user["name"],
        "form_email": user["email"],
        "details_error": None,
        "password_error": None,
    }
    context.update(_profile_transactions(user_id, start, end))
    context.update(_profile_summary(user_id, start, end))
    context.update(_profile_categories(user_id, start, end))
    context.update(_profile_filter(start, end))
    context.update(form_state)
    return render_template("profile.html", **context), status


# ------------------------------------------------------------------ #
# Routes                                                              #
# ------------------------------------------------------------------ #

@app.route("/")
def landing():
    return render_template("landing.html")


def _register_error(message, name, email):
    return render_template("register.html", error=message, name=name, email=email), 400


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return render_template("register.html")

    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    if not name or not email or not password:
        return _register_error("All fields are required.", name, email)
    if not EMAIL_RE.match(email):
        return _register_error("Please enter a valid email address.", name, email)
    if len(password) < 8:
        return _register_error("Password must be at least 8 characters.", name, email)

    conn = get_db()
    try:
        if conn.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            return _register_error(DUPLICATE_EMAIL_ERROR, name, email)
        conn.execute(
            "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
            (name, email, generate_password_hash(password)),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        return _register_error(DUPLICATE_EMAIL_ERROR, name, email)
    finally:
        conn.close()

    return redirect(url_for("login"))


def _login_error(message, email, status):
    return render_template("login.html", error=message, email=email), status


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id"):
        return redirect(url_for("profile"))

    if request.method == "GET":
        return render_template("login.html")

    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    if not email or not password:
        return _login_error("Email and password are required.", email, 400)

    conn = get_db()
    try:
        user = conn.execute(
            "SELECT id, name, password_hash FROM users WHERE email = ?", (email,)
        ).fetchone()
    finally:
        conn.close()

    if user is None or not check_password_hash(user["password_hash"], password):
        return _login_error(INVALID_LOGIN_ERROR, email, 401)

    session.clear()
    session["user_id"] = user["id"]
    session["user_name"] = user["name"]
    return redirect(url_for("profile"))


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("landing"))


@app.route("/profile")
@login_required
def profile():
    start, end, error = parse_date_range(request.args)
    status, overrides = 200, {}
    if error:
        # start/end are None here, so the figures render unfiltered. These
        # overrides replace _profile_filter's defaults so the form shows the
        # error and keeps (a capped copy of) what the user typed.
        status = 400
        overrides = {
            "filter_error": error,
            "filter_start": request.args.get("start", "")[:MAX_ECHO_LEN],
            "filter_end": request.args.get("end", "")[:MAX_ECHO_LEN],
        }
    page = _render_profile(session["user_id"], status, start=start, end=end, **overrides)
    if page is None:
        session.clear()
        return redirect(url_for("login"))
    return page


def _signed_out_redirect():
    session.clear()
    return redirect(url_for("login"))


@app.route("/profile/details", methods=["POST"])
@login_required
def update_profile():
    user_id = session["user_id"]
    if get_user_by_id(user_id) is None:
        return _signed_out_redirect()

    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip().lower()

    def error(message):
        return _render_profile(
            user_id, 400, details_error=message, form_name=name, form_email=email
        )

    if not name or not email:
        return error("Name and email are required.")
    if not EMAIL_RE.match(email):
        return error("Please enter a valid email address.")
    if email_in_use(email, user_id):
        return error(DUPLICATE_EMAIL_ERROR)
    try:
        update_user_details(user_id, name, email)
    except sqlite3.IntegrityError:
        return error(DUPLICATE_EMAIL_ERROR)

    session["user_name"] = name
    flash("Your details have been updated.", "success")
    return redirect(url_for("profile"))


@app.route("/profile/password", methods=["POST"])
@login_required
def change_password():
    user_id = session["user_id"]
    current_hash = get_password_hash(user_id)
    if current_hash is None:
        return _signed_out_redirect()

    current = request.form.get("current_password", "")
    new = request.form.get("new_password", "")
    confirm = request.form.get("confirm_password", "")

    def error(message):
        return _render_profile(user_id, 400, password_error=message)

    if not current or not new or not confirm:
        return error("All password fields are required.")
    if len(new) < 8:
        return error("New password must be at least 8 characters.")
    if new != confirm:
        return error("New passwords do not match.")
    if not check_password_hash(current_hash, current):
        return error("Current password is incorrect.")
    if new == current:
        return error("New password must be different from your current password.")

    update_password(user_id, generate_password_hash(new))
    flash("Your password has been changed.", "success")
    return redirect(url_for("profile"))


@app.route("/analytics")
@login_required
def analytics():
    return render_template("analytics.html")


@app.route("/terms")
def terms():
    return render_template("terms.html")


@app.route("/privacy")
def privacy():
    return render_template("privacy.html")


# ------------------------------------------------------------------ #
# Expenses                                                            #
# ------------------------------------------------------------------ #

MAX_AMOUNT = Decimal("100000000")
MAX_AMOUNT_LEN = 20  # longer input can't be a valid amount; skip parsing it
MAX_DESCRIPTION_LEN = 200
# Plain decimal only: no sign, exponent ("1e2"), "nan" or "inf".
AMOUNT_RE = re.compile(r"[0-9]+(\.[0-9]+)?|\.[0-9]+")

EXPENSE_REQUIRED_ERROR = "Amount, category and date are required."
EXPENSE_AMOUNT_ERROR = "Amount must be a number greater than 0."
EXPENSE_AMOUNT_RANGE_ERROR = (
    f"Enter an amount up to {format_inr(MAX_AMOUNT).removesuffix('.00')} "
    "with at most 2 decimals."
)
EXPENSE_CATEGORY_ERROR = "Please choose a valid category."
EXPENSE_DATE_ERROR = "Please enter the date as YYYY-MM-DD."
EXPENSE_DESCRIPTION_ERROR = (
    f"Description must be {MAX_DESCRIPTION_LEN} characters or fewer."
)


def _parse_amount(raw):
    """Parse a rupee amount string to a Decimal, or raise ValueError(message)."""
    if len(raw) > MAX_AMOUNT_LEN or not AMOUNT_RE.fullmatch(raw):
        raise ValueError(EXPENSE_AMOUNT_ERROR)
    amount = Decimal(raw)
    if amount <= 0:
        raise ValueError(EXPENSE_AMOUNT_ERROR)
    if amount.as_tuple().exponent < -2 or amount > MAX_AMOUNT:
        raise ValueError(EXPENSE_AMOUNT_RANGE_ERROR)
    return amount


def _validate_expense(form):
    """Return (amount, category, iso_date, description) or raise ValueError(message)."""
    if not form["amount"] or not form["category"] or not form["expense_date"]:
        raise ValueError(EXPENSE_REQUIRED_ERROR)
    amount = _parse_amount(form["amount"])
    if form["category"] not in CATEGORIES:
        raise ValueError(EXPENSE_CATEGORY_ERROR)
    try:
        iso_date = _parse_iso(form["expense_date"])
    except ValueError:
        raise ValueError(EXPENSE_DATE_ERROR) from None
    if len(form["description"]) > MAX_DESCRIPTION_LEN:
        raise ValueError(EXPENSE_DESCRIPTION_ERROR)
    return float(amount), form["category"], iso_date, form["description"]


def _render_expense_form(status=200, error=None, **values):
    context = {
        "categories": CATEGORIES,
        "max_description_len": MAX_DESCRIPTION_LEN,
        "error": error,
        "amount": "",
        "category": "",
        "expense_date": date.today().isoformat(),
        "description": "",
    }
    context.update(values)
    return render_template("add_expense.html", **context), status


@app.route("/expenses/add", methods=["GET", "POST"])
@login_required
def add_expense():
    user_id = session["user_id"]
    if get_user_by_id(user_id) is None:
        return _signed_out_redirect()

    if request.method == "GET":
        return _render_expense_form()

    form = {
        "amount": request.form.get("amount", "").strip(),
        "category": request.form.get("category", "").strip(),
        "expense_date": request.form.get("date", "").strip(),
        "description": request.form.get("description", "").strip(),
    }
    try:
        amount, category, iso_date, description = _validate_expense(form)
    except ValueError as exc:
        return _render_expense_form(400, error=str(exc), **form)

    insert_expense(user_id, amount, category, iso_date, description)
    flash("Expense added.", "success")
    return redirect(url_for("profile"))


# ------------------------------------------------------------------ #
# Placeholder routes — students will implement these                  #
# ------------------------------------------------------------------ #

@app.route("/expenses/<int:id>/edit")
def edit_expense(id):
    return "Edit expense — coming in Step 8"


@app.route("/expenses/<int:id>/delete")
def delete_expense(id):
    return "Delete expense — coming in Step 9"


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1", port=5001)
