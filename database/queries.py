"""Read and write helpers for the profile page.

Each function opens its own connection with db.get_db() (so the test fixture's
DB_PATH monkeypatch applies), uses ? placeholders, and closes in try/finally.
"""
from datetime import date

from database import db


def get_user_by_id(user_id):
    """Return the user's id, name, email and created_at, or None. Never the hash."""
    conn = db.get_db()
    try:
        return conn.execute(
            "SELECT id, name, email, created_at FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    finally:
        conn.close()


# ==== BEGIN: transaction history (subagent 1) ====
def get_recent_expenses(user_id, limit=5):
    """Return the user's most recent expenses, newest first."""
    conn = db.get_db()
    try:
        return conn.execute(
            "SELECT date, category, description, amount FROM expenses "
            "WHERE user_id = ? ORDER BY date DESC, id DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
    finally:
        conn.close()
# ==== END: transaction history ====


# ==== BEGIN: summary stats (subagent 2) ====
def get_summary_stats(user_id, today=None):
    """Return total spent, this month's spend, and expense count for a user."""
    if today is None:
        today = date.today()
    conn = db.get_db()
    try:
        row = conn.execute(
            "SELECT COUNT(*) AS count, COALESCE(SUM(amount), 0) AS total "
            "FROM expenses WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        month_row = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) AS total "
            "FROM expenses WHERE user_id = ? AND date LIKE ?",
            (user_id, today.strftime("%Y-%m") + "-%"),
        ).fetchone()
    finally:
        conn.close()
    return {
        "total_spent": float(row["total"]),
        "month_spent": float(month_row["total"]),
        "expense_count": int(row["count"]),
    }
# ==== END: summary stats ====


# ==== BEGIN: category breakdown (subagent 3) ====
def get_category_breakdown(user_id):
    """Return per-category totals and integer percentages for a user, largest first."""
    conn = db.get_db()
    try:
        rows = conn.execute(
            "SELECT category, SUM(amount) AS total FROM expenses "
            "WHERE user_id = ? GROUP BY category ORDER BY total DESC, category ASC",
            (user_id,),
        ).fetchall()
    finally:
        conn.close()

    grand = sum(row["total"] for row in rows)
    if not rows or not grand:
        return []
    return [
        {
            "category": row["category"],
            "total": float(row["total"]),
            "percent": int(round(row["total"] / grand * 100)),
        }
        for row in rows
    ]
# ==== END: category breakdown ====


# ==== BEGIN: account (main) ====
def get_password_hash(user_id):
    """Return the user's password hash, or None if the user doesn't exist."""
    conn = db.get_db()
    try:
        row = conn.execute(
            "SELECT password_hash FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    finally:
        conn.close()
    return row["password_hash"] if row else None


def email_in_use(email, exclude_user_id):
    """Return True if a user other than exclude_user_id has this email."""
    conn = db.get_db()
    try:
        row = conn.execute(
            "SELECT 1 FROM users WHERE email = ? AND id != ?", (email, exclude_user_id)
        ).fetchone()
    finally:
        conn.close()
    return row is not None


def update_user_details(user_id, name, email):
    """Update name and email. sqlite3.IntegrityError propagates on a duplicate email."""
    conn = db.get_db()
    try:
        conn.execute(
            "UPDATE users SET name = ?, email = ? WHERE id = ?", (name, email, user_id)
        )
        conn.commit()
    finally:
        conn.close()


def update_password(user_id, password_hash):
    """Store an already-hashed password for the user."""
    conn = db.get_db()
    try:
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, user_id)
        )
        conn.commit()
    finally:
        conn.close()
# ==== END: account ====
